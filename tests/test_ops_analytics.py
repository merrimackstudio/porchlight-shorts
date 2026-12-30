import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from porchlight.ops import analytics_ops as a

BASE = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
NOW = BASE + dt.timedelta(days=28)


def row(
    n=0, age=24, *, source="youtube_owner_export", platform="youtube", channel="channel1", **kwargs
):
    pub = BASE + dt.timedelta(days=n)
    data = dict(
        schema_version=1,
        source=source,
        platform=platform,
        channel_id=channel,
        video_id=f"vid{n}",
        published_at=a.stamp(pub),
        observed_at=a.stamp(pub + dt.timedelta(hours=age)),
        format="short",
        region="US",
        coverage="lifetime",
        owned=source != "youtube_data_api",
        theme="town_rule" if source in a.EXPORTS else "",
        metrics={"views": 100, "engaged_views": 50, "shares": 2, "subscribers_gained": 1},
    )
    data.update(kwargs)
    return data


class TestAnalytics(unittest.TestCase):
    def test_ingest_idempotent_conflict_and_transaction(self):
        db = a.Store(":memory:")
        self.assertEqual(db.ingest([row(), row()], current=NOW), {"inserted": 1, "duplicates": 1})
        with self.assertRaises(ValueError):
            db.ingest([row(1), row(metrics={"views": 2})], current=NOW)
        self.assertEqual(len(db.rows(current=NOW)), 1)
        db.close()

    def test_strict_missing_values_and_zeros(self):
        r = a.normalize(row(metrics={"views": 0, "engaged_views": None, "shares": 0}))
        self.assertEqual(r["metrics"], {"views": 0, "shares": 0})
        self.assertNotIn("shares_per_1k_views", a.calculated(r))
        for invalid in [True, float("nan"), -1, 2.5]:
            with self.assertRaises(ValueError):
                a.normalize(row(metrics={"views": invalid}))
        with self.assertRaises(ValueError):
            a.normalize(row(format="vertical_guess"))
        with self.assertRaises(ValueError):
            a.normalize(row(observed_at="2026-12-03T00:00:00"))
        with self.assertRaises(ValueError):
            a.normalize(row(secret="not_allowed"))

    def test_source_guards_public_raw_only(self):
        public = a.normalize(row(source="youtube_data_api", metrics={"views": 10}))
        with self.assertRaises(ValueError):
            a.calculated(public)
        self.assertEqual(a.compare([public], "24h", as_of=a.stamp(NOW)), [])
        with self.assertRaises(ValueError):
            a.normalize(row(source="youtube_data_api"))
        with self.assertRaises(ValueError):
            a.normalize(row(owned=False))
        with self.assertRaises(ValueError):
            a.normalize(row(source="youtube_analytics_api"))
        with self.assertRaises(ValueError):
            a.normalize(
                row(source="tiktok_display_api", platform="tiktok", metrics={"followers_gained": 5})
            )

    def test_connector_rows_are_raw_only_and_expire(self):
        db = a.Store(":memory:")
        yt = row(source="youtube_vidiq_owned", metrics={"views": 15, "likes": 2})
        tt = row(source="tiktok_vidiq_owned", platform="tiktok", metrics={"views": 7, "shares": 0})
        self.assertEqual(db.ingest([yt, tt], current=NOW)["inserted"], 2)
        self.assertEqual(a.compare(db.rows(current=NOW), "24h", as_of=a.stamp(NOW)), [])
        with self.assertRaises(ValueError):
            a.normalize(row(source="youtube_vidiq_owned", owned=False, metrics={"views": 15}))
        with self.assertRaises(ValueError):
            a.normalize(
                row(
                    source="tiktok_vidiq_owned",
                    platform="tiktok",
                    metrics={"completion_percentage": 80},
                )
            )
        self.assertEqual(db.purge(current=NOW + dt.timedelta(days=40)), 2)
        db.close()

    def test_age_window_tie_and_missing_cohort(self):
        rs = [
            a.normalize(row(age=22)),
            a.normalize(row(age=26)),
            a.normalize(row(age=168)),
            a.normalize(row(1, age=30)),
            a.normalize(row(2, age=24, format="unknown")),
            a.normalize(row(3, age=24, region="unknown")),
        ]
        chosen = a.choose_cohort_rows(rs, "24h", as_of=a.stamp(NOW))
        self.assertEqual(len(chosen), 1)
        self.assertEqual(a.age_hours(chosen[0]), 22)
        self.assertEqual(a.age_hours(a.choose_cohort_rows(rs, "7d", as_of=a.stamp(NOW))[0]), 168)

    def test_same_channel_metric_baseline_historical_not_peers(self):
        rs = [row(n) for n in range(6)]
        rs.extend(
            [
                row(
                    6,
                    metrics={
                        "views": 1000,
                        "engaged_views": 200,
                        "shares": 20,
                        "subscribers_gained": 5,
                    },
                ),
                row(7, metrics={"views": 999999, "engaged_views": 999999}),
                row(1, channel="other", metrics={"views": 1, "engaged_views": 1}),
                row(2, region="GB", metrics={"views": 1, "engaged_views": 1}),
                row(3, format="long", metrics={"views": 1, "engaged_views": 1}),
                row(4, source="youtube_data_api", metrics={"views": 1}),
            ]
        )
        results = a.compare([a.normalize(r) for r in rs], "24h", as_of=a.stamp(NOW))
        cand = next(r for r in results if r["video_id"] == "vid6")
        self.assertEqual(cand["metrics"]["engaged_views"]["baseline_n"], 6)
        self.assertEqual(cand["metrics"]["engaged_views"]["multiple"], 4)
        self.assertEqual(cand["metrics"]["engaged_views"]["confidence"], "low")
        self.assertEqual(cand["metrics"]["shares_per_1k_engaged_views"]["value"], 100)
        self.assertTrue(cand["outlier"])
        self.assertIn("different consequence", cand["recommendation"])
        first = next(r for r in results if r["video_id"] == "vid0")
        self.assertIsNone(first["metrics"]["views"]["multiple"])

    def test_no_mix_public_views_and_engaged(self):
        rs = [row(n, metrics={"views": 10}) for n in range(6)]
        rs += [row(6, metrics={"engaged_views": 50, "views": 100, "shares": 1})]
        cand = next(
            r
            for r in a.compare([a.normalize(x) for x in rs], "24h", as_of=a.stamp(NOW))
            if r["video_id"] == "vid6"
        )
        self.assertEqual(cand["metrics"]["engaged_views"]["baseline_n"], 0)
        self.assertIsNone(cand["metrics"]["engaged_views"]["multiple"])
        self.assertFalse(cand["outlier"])

    def test_zero_baseline_is_not_infinity(self):
        rs = [row(n, metrics={"views": 0}) for n in range(5)] + [row(5, metrics={"views": 100})]
        out = [
            x
            for x in a.compare([a.normalize(r) for r in rs], "24h", as_of=a.stamp(NOW))
            if x["video_id"] == "vid5"
        ][0]
        self.assertEqual(out["metrics"]["views"]["baseline_median"], 0)
        self.assertIsNone(out["metrics"]["views"]["multiple"])

    def test_30_day_raw_retention_owner_persists(self):
        db = a.Store(":memory:")
        api = row(source="youtube_data_api", metrics={"views": 10})
        db.ingest([api, row()], current=NOW)
        self.assertEqual(db.purge(current=BASE + dt.timedelta(days=40)), 1)
        self.assertEqual(len(db.rows(current=BASE + dt.timedelta(days=40))), 1)
        with self.assertRaises(ValueError):
            db.ingest([api], current=BASE + dt.timedelta(days=40))
        self.assertEqual(db.delete_channel("youtube", "channel1"), 1)
        db.close()

    def test_calendar_report_actual_returned_dates_and_column_mapping(self):
        response = {
            "columnHeaders": [{"name": "engagedViews"}, {"name": "day"}, {"name": "shares"}],
            "rows": [[33, "2026-12-01", 0], [None, "2026-12-02", 1]],
        }
        rs = a.youtube_owner_rows(response, "channel1", "video1", a.stamp(BASE), a.stamp(NOW))
        self.assertEqual(rs[0]["metrics"], {"engaged_views": 33, "shares": 0})
        self.assertEqual(rs[1]["metrics"], {"shares": 1})
        self.assertEqual(rs[1]["period_end"], "2026-12-02")
        self.assertEqual(a.compare(rs, "24h", as_of=a.stamp(NOW)), [])

    def test_youtube_public_api_adapter_batch_dedupe_privacy(self):
        expected = "abcdefghijk"
        calls = []

        def transport(url, **kw):
            calls.append((url, kw))
            return {
                "items": [
                    {
                        "id": expected,
                        "snippet": {
                            "channelId": "channel1",
                            "publishedAt": a.stamp(BASE),
                            "title": "Example",
                        },
                        "statistics": {"viewCount": "5", "commentCount": "0"},
                        "status": {"privacyStatus": "public"},
                    },
                    {
                        "id": "private0000",
                        "snippet": {"channelId": "channel1", "publishedAt": a.stamp(BASE)},
                        "statistics": {"viewCount": "8"},
                        "status": {"privacyStatus": "private"},
                    },
                ]
            }

        rs = a.fetch_youtube_public([expected, expected], "test-credential", transport=transport)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1]["params"]["id"], expected)
        self.assertEqual(rs[0]["metrics"], {"views": 5, "comments": 0})
        self.assertEqual(len(rs), 1)
        self.assertNotIn("test-credential", json.dumps(rs))

    def test_owner_oauth_requires_channel_match_and_returned_day(self):
        calls = []
        vid = "abcdefghijk"

        def transport(url, **kw):
            calls.append((url, kw))
            if url.endswith("/channels"):
                return {"items": [{"id": "UCmychannel"}]}
            if url.endswith("/videos"):
                return {
                    "items": [
                        {
                            "id": vid,
                            "snippet": {"channelId": "UCmychannel", "publishedAt": a.stamp(BASE)},
                            "status": {"privacyStatus": "public"},
                        }
                    ]
                }
            return {
                "columnHeaders": [{"name": "day"}, {"name": "engagedViews"}],
                "rows": [["2026-12-01", 7]],
            }

        with patch.object(a, "now", return_value=NOW):
            rs = a.fetch_youtube_owner(
                vid,
                "2026-12-01",
                "2026-12-03",
                "fake-token",
                metrics=("engagedViews",),
                transport=transport,
            )
        self.assertEqual(rs[0]["period_end"], "2026-12-01")
        self.assertEqual(calls[-1][1]["params"]["ids"], "channel==UCmychannel")
        self.assertEqual(rs[0]["metrics"]["engaged_views"], 7)
        with self.assertRaises(ValueError):
            a.fetch_youtube_owner(
                vid, "2026-12-01", "2026-12-03", "fake-token", transport=lambda *t, **k: {"items": []}
            )

    def test_tiktok_owned_identity_and_query(self):
        calls = []

        def transport(url, **kw):
            calls.append((url, kw))
            if url.endswith("/user/info/"):
                return {"error": {"code": "ok"}, "data": {"user": {"open_id": "owner-id"}}}
            return {
                "error": {"code": "ok"},
                "data": {
                    "videos": [
                        {
                            "id": "123",
                            "create_time": int(BASE.timestamp()),
                            "view_count": 42,
                            "share_count": 3,
                        }
                    ]
                },
            }

        rs = a.fetch_tiktok_owned(["123", "123"], "fake-token", transport=transport)
        self.assertEqual(rs[0]["channel_id"], "owner-id")
        self.assertEqual(rs[0]["metrics"], {"views": 42, "shares": 3})
        self.assertEqual(calls[-1][1]["body"]["filters"]["video_ids"], ["123"])

    def test_cli_import_score_and_report(self):
        with tempfile.TemporaryDirectory() as p, patch.object(a, "now", return_value=NOW):
            data = Path(p) / "input.json"
            db = Path(p) / "data.sqlite3"
            data.write_text(json.dumps([row()]))
            from contextlib import redirect_stdout
            from io import StringIO

            buf = StringIO()
            with redirect_stdout(buf):
                self.assertEqual(a.cli(["--db", str(db), "import", str(data)]), 0)
            self.assertEqual(json.loads(buf.getvalue())["inserted"], 1)
            buf = StringIO()
            with redirect_stdout(buf):
                self.assertEqual(a.cli(["--db", str(db), "report"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["owner_export_cohorts"]["24h"]), 1)


if __name__ == "__main__":
    unittest.main()
