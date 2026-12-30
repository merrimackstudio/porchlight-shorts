"""Synthetic, deliberately not real PlotRoar data."""

import datetime as dt
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from porchlight.ops import audience_intelligence as a

BASE = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
AS_OF = (BASE + dt.timedelta(days=25)).isoformat()


def obs(i=0, age=24, **overrides):
    pub = BASE + dt.timedelta(days=i)
    r = dict(
        schema_version=1,
        source="youtube_owner_export",
        platform="youtube",
        owned=True,
        channel_id="example",
        video_id=f"video{i}",
        published_at=pub.isoformat(),
        observed_at=(pub + dt.timedelta(hours=age)).isoformat(),
        format="short",
        region="US",
        coverage="lifetime",
        duration_seconds=60,
        retention={
            "metric": "retained_viewers_percent",
            "denominator": "engaged_views",
            "sample_count": 500,
            "points": [
                {"at_seconds": 0, "value": 100},
                {"at_seconds": 3, "value": 95},
                {"at_seconds": 6, "value": 94},
            ],
        },
        timeline=[
            {"event_id": "hook1", "kind": "hook", "start_seconds": 0, "end_seconds": 3},
            {
                "event_id": "shot1",
                "kind": "shot",
                "start_seconds": 0,
                "end_seconds": 5,
                "shot_type": "wide",
            },
            {"event_id": "caption1", "kind": "caption", "start_seconds": 3, "end_seconds": 6},
        ],
        comments=[],
    )
    r.update(overrides)
    return r


def curve(
    metric="retained_viewers_percent",
    denominator="engaged_views",
    count=200,
    values=(100, 75, 74),
    times=(0, 3, 6),
):
    return {
        "metric": metric,
        "denominator": denominator,
        "sample_count": count,
        "points": [{"at_seconds": x, "value": y} for x, y in zip(times, values)],
    }


def candidate(x, video="video6", window="24h"):
    return next(r for r in x["owner_export_intelligence"][window] if r["video_id"] == video)


class TestAudience(unittest.TestCase):
    def test_historical_age_matched_baseline_and_timestamp_alignment(self):
        rows = [obs(i) for i in range(6)] + [obs(6, retention=curve())]
        rows += [
            obs(7, retention=curve(values=(100, 0, 0))),
            obs(2, region="GB"),
            obs(3, format="long"),
            obs(4, channel_id="other"),
        ]
        out = candidate(a.report(rows, as_of=AS_OF))
        h = out["retention"]["hypotheses"][0]
        self.assertEqual((h["start_seconds"], h["end_seconds"]), (0, 3))
        self.assertEqual(h["baseline_n"], 6)
        self.assertEqual(h["baseline_median_drop_pp"], 5)
        self.assertEqual(h["drop_percentage_points"], 25)
        self.assertTrue(h["unusually_large_vs_baseline"])
        self.assertEqual(h["confidence"], "low")
        self.assertEqual(h["causality"], "unverified")
        self.assertIn("clearer first frame", h["hypothesis"])
        self.assertEqual([e["event_id"] for e in h["aligned_events"]], ["hook1", "shot1"])

    def test_ratio_rewatch_above_one_allowed(self):
        r = obs(
            retention=curve(
                metric="absolute_audience_watch_ratio", values=(1.2, 0.92, 0.9), denominator="views"
            )
        )
        h = candidate(a.report([r], as_of=AS_OF), video="video0")["retention"]["hypotheses"][0]
        self.assertEqual(h["drop_percentage_points"], 28)
        self.assertEqual(h["baseline_n"], 0)
        self.assertIsNone(h["baseline_median_drop_pp"])
        self.assertFalse(h["unusually_large_vs_baseline"])

    def test_relative_index_not_absolute_drop(self):
        row = obs(retention=curve(metric="relative_retention_index", values=(0.8, 0.1, 0.1)))
        ret = candidate(a.report([row], as_of=AS_OF), video="video0")["retention"]
        self.assertEqual(ret["hypotheses"], [])
        self.assertEqual(ret["raw_retention"]["metric"], "relative_retention_index")

    def test_aggregate_only_does_not_infer_curve(self):
        row = obs(retention=None, metrics={"views": 10000, "average_view_percentage": 20})
        ret = candidate(a.report([row], as_of=AS_OF), video="video0")["retention"]
        self.assertEqual(ret["status"], "insufficient_or_noncomparable")
        self.assertEqual(ret["hypotheses"], [])
        self.assertIsNone(ret["raw_retention"])

    def test_small_sample_missing_denom_or_unknown_count(self):
        for count, denom in [(99, "views"), (None, "views"), (500, "unknown")]:
            r = obs(retention=curve(count=count, denominator=denom))
            self.assertEqual(
                candidate(a.report([r], as_of=AS_OF), video="video0")["retention"]["hypotheses"], []
            )

    def test_age_windows_and_deterministic_tie(self):
        rows = [
            obs(age=22),
            obs(age=26),
            obs(age=168),
            obs(1, age=30),
            obs(2, age=25, region="unknown"),
        ]
        result = a.report(rows, as_of=AS_OF)["owner_export_intelligence"]
        self.assertEqual(
            [(r["video_id"], r["observed_age_hours"]) for r in result["24h"]], [("video0", 22)]
        )
        self.assertEqual(
            [(r["video_id"], r["observed_age_hours"]) for r in result["7d"]], [("video0", 168)]
        )

    def test_denominator_format_and_duration_not_mixed(self):
        rs = [obs(i, retention=curve(denominator="views", values=(100, 98, 96))) for i in range(6)]
        rs += [obs(6, retention=curve())]
        out = candidate(a.report(rs, as_of=AS_OF))["retention"]["hypotheses"][0]
        self.assertEqual(out["baseline_n"], 0)
        # Actual gaps too large: no interpolated points or fake timing.
        r = obs(retention=curve(times=(0, 20, 40)))
        self.assertEqual(
            candidate(a.report([r], as_of=AS_OF), video="video0")["retention"]["hypotheses"], []
        )

    def test_comments_dedup_sample_and_privacy(self):
        cs = [{"local_id": f"abc{i}", "themes": ["pacing_slow"] if i < 3 else []} for i in range(10)]
        cs.append(cs[0])
        cs.append(cs[1])
        result = a.report([obs(comments=cs)], as_of=AS_OF)
        c = candidate(result, video="video0")["comment_themes"]
        self.assertEqual(c["sample_count"], 10)
        self.assertEqual(c["themes"][0]["distinct_classified_comments"], 3)
        self.assertNotIn("abc0", json.dumps(result))
        self.assertNotIn("local_id", json.dumps(result))
        c = candidate(a.report([obs(comments=cs[:9])], as_of=AS_OF), video="video0")["comment_themes"]
        self.assertEqual(c["status"], "insufficient")
        self.assertEqual(c["themes"], [])

    def test_raw_connector_report_no_derived(self):
        r = obs(
            source="authorized_connector",
            comments=[{"local_id": "private123", "themes": ["twist_liked"]}],
        )
        result = a.report([r], as_of=AS_OF)
        self.assertEqual(result["owner_export_intelligence"]["24h"], [])
        self.assertEqual(len(result["raw_authorized_observations"]), 1)
        self.assertNotIn("local_id", json.dumps(result))
        self.assertNotIn("private123", json.dumps(result))

    def test_raw_api_age_pruning_and_calendar_guard(self):
        old = obs(source="tiktok_display_api", platform="tiktok", retention=None)
        far = (BASE + dt.timedelta(days=40)).isoformat()
        self.assertEqual(a.report([old], as_of=far)["raw_authorized_observations"], [])
        with self.assertRaises(ValueError):
            a.normalize(obs(source="youtube_analytics_api"))
        actual = a.normalize(
            obs(
                source="youtube_analytics_api",
                coverage="calendar_range",
                period_start="2026-12-01",
                period_end="2026-12-01",
            )
        )
        self.assertEqual(actual["period_end"], "2026-12-01")

    def test_duplicate_conflict_and_strict_schema(self):
        r = obs()
        self.assertEqual(len(a.unique_rows([r, r])), 1)
        with self.assertRaises(ValueError):
            a.unique_rows([r, obs(duration_seconds=70)])
        with self.assertRaises(ValueError):
            a.normalize(obs(comments=[{"local_id": "x", "themes": [], "text": "Raw message"}]))
        with self.assertRaises(ValueError):
            a.normalize(obs(retention=curve(times=(0, 0, 6))))
        with self.assertRaises(ValueError):
            a.normalize(obs(owned=False))
        with self.assertRaises(ValueError):
            a.normalize(obs(retention=curve(values=(100, 101, 90))))
        with self.assertRaises(ValueError):
            a.normalize(obs(coverage="calendar_range"))

    def test_tiktok_owner_export_not_mixed_with_youtube(self):
        t = obs(source="tiktok_owner_export", platform="tiktok", retention=curve())
        rs = [obs(i) for i in range(6)] + [t]
        result = a.report(rs, as_of=AS_OF)
        out = next(r for r in result["owner_export_intelligence"]["24h"] if r["platform"] == "tiktok")
        self.assertEqual(out["retention"]["hypotheses"][0]["baseline_n"], 0)

    def test_cli_read_only_entry_point(self):
        with tempfile.TemporaryDirectory() as p:
            f = Path(p) / "sample.json"
            f.write_text(json.dumps([obs()]))
            before = f.read_bytes()
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(a.cli([str(f), "--as-of", AS_OF]), 0)
            self.assertEqual(json.loads(buf.getvalue())["schema_version"], 1)
            self.assertEqual(f.read_bytes(), before)
            self.assertEqual(len(list(Path(p).iterdir())), 1)

    def test_future_rejected(self):
        with self.assertRaises(ValueError):
            a.report([obs(50)], as_of=AS_OF)


if __name__ == "__main__":
    unittest.main()
