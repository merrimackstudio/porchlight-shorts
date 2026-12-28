import csv
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from porchlight.trend_lab import Observation, analyze, load_csv, youtube_discover


class TrendLabTests(unittest.TestCase):
    def setUp(self):
        self.time = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.base = Observation(
            "youtube",
            "a",
            "creator",
            "Title",
            self.time,
            self.time + timedelta(hours=24),
            100,
            "owner_export",
            "https://www.youtube.com/shorts/a",
            "short",
        )

    def test_age_matched_baseline(self):
        rows = [
            replace(
                self.base,
                video_id=str(i),
                views=v,
                published_at=self.time + timedelta(days=i),
                observed_at=self.time + timedelta(days=i + 1),
            )
            for i, v in enumerate([100, 200, 300, 1000])
        ]
        result = analyze(rows)
        self.assertEqual(result["videos"][-1]["breakout_multiple"], 5)
        self.assertIsNone(result["videos"][1]["median_views"])

    def test_different_platforms_and_ages_excluded(self):
        other = replace(self.base, platform="tiktok", video_id="t")
        late = replace(self.base, video_id="late", observed_at=self.time + timedelta(hours=48))
        result = analyze([self.base, other, late])
        self.assertEqual(result["observations"], 2)
        self.assertIsNone(result["videos"][0]["breakout_multiple"])

    def test_nearest_age_dedup(self):
        older = replace(self.base, observed_at=self.time + timedelta(hours=25), views=999)
        self.assertEqual(analyze([older, self.base])["videos"][0]["views"], 100)

    def test_series_ratio_not_retention(self):
        first = replace(self.base, series="series", part=1)
        second = replace(
            first,
            video_id="b",
            part=2,
            views=80,
            published_at=self.time + timedelta(days=1),
            observed_at=self.time + timedelta(days=2),
        )
        self.assertEqual(analyze([first, second])["series_pairs"][0]["part2_to_part1_view_ratio"], 0.8)
        self.assertIsNone(analyze([first])["videos"][0]["share_rate"])

    def test_zero_views(self):
        row = replace(self.base, views=0, shares=0)
        self.assertIsNone(analyze([row])["videos"][0]["share_rate"])

    def test_public_cannot_claim_private_metrics(self):
        fields = [
            "platform",
            "video_id",
            "creator",
            "title",
            "published_at",
            "observed_at",
            "views",
            "source",
            "url",
            "format",
            "stayed_to_watch",
        ]
        data = [
            "tiktok",
            "a",
            "creator",
            "Title",
            "2026-12-01T00:00:00Z",
            "2026-12-02T00:00:00Z",
            "100",
            "manual_public",
            "https://www.tiktok.com/@creator/video/1",
            "short",
            "55",
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sample.csv"
            with path.open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(fields)
                w.writerow(data)
            with self.assertRaisesRegex(ValueError, "private metrics"):
                load_csv(path)

    def test_api_keeps_raw_fields(self):
        raw = {"id": "a", "statistics": {"viewCount": "100"}}
        with patch(
            "porchlight.trend_lab.youtube_request",
            side_effect=[{"items": [{"id": {"videoId": "a"}}]}, {"items": [raw]}],
        ) as request:
            result = youtube_discover("Roblox stories", "key", "2026-12-01T00:00:00Z")
        self.assertEqual(result["items"], [raw])
        self.assertEqual(request.call_count, 2)
        self.assertNotIn("key", str(result))

    def test_unauthorized_key_fails_before_network(self):
        with self.assertRaises(ValueError):
            youtube_discover("Roblox stories", "", "2026-12-01T00:00:00Z")

    def test_repeat_order_and_exact_tie_are_deterministic(self):
        early = replace(self.base, observed_at=self.time + timedelta(hours=23), views=91)
        late = replace(self.base, observed_at=self.time + timedelta(hours=25), views=109)
        self.assertEqual(analyze([early, late]), analyze([late, early]))
        self.assertEqual(analyze([late, early])["videos"][0]["views"], 91)

    def test_separate_views_basis_source_region(self):
        rows = [
            replace(
                self.base,
                video_id=str(i),
                published_at=self.time + timedelta(days=i),
                observed_at=self.time + timedelta(days=i + 1),
                views=100 + i,
                views_basis="engaged_views",
            )
            for i in range(4)
        ]
        row = replace(rows[-1], views_basis="views")
        self.assertIsNone(analyze(rows[:-1] + [row])["videos"][-1]["median_views"])
        row = replace(rows[-1], source="manual_public")
        self.assertIsNone(analyze(rows[:-1] + [row])["videos"][-1]["median_views"])
        row = replace(rows[-1], audience_region="US")
        self.assertIsNone(analyze(rows[:-1] + [row])["videos"][-1]["median_views"])

    def test_unknown_retention_stays_unknown_in_segments(self):
        rows = [
            replace(
                self.base,
                video_id=str(i),
                hook="Problem first",
                average_percent_viewed=80 if i == 0 else None,
            )
            for i in range(4)
        ]
        r = analyze(rows)
        s = r["segments"][0]
        self.assertEqual(s["sample_size"], 4)
        self.assertEqual(s["metrics"]["average_percent_viewed"]["known"], 1)
        self.assertIsNone(s["metrics"]["average_percent_viewed"]["median"])
        self.assertEqual(r["coverage"]["average_percent_viewed"], 1)

    def test_three_part_series_no_crossing_missing_or_ambiguous(self):
        rows = [
            replace(
                self.base,
                video_id=str(i),
                series="series",
                part=i,
                published_at=self.time + timedelta(days=i),
                observed_at=self.time + timedelta(days=i + 1),
                views=100 * i,
            )
            for i in (1, 2, 3)
        ]
        r = analyze(rows)
        self.assertEqual([(x["from_part"], x["to_part"]) for x in r["series_pairs"]], [(1, 2), (2, 3)])
        self.assertFalse(analyze([rows[0], rows[2]])["series_pairs"])
        self.assertTrue(analyze([rows[0], rows[2]])["series_issues"])
        dup = replace(rows[1], video_id="duplicate")
        self.assertFalse(analyze(rows + [dup])["series_pairs"])

    def test_nan_and_negative_windows(self):
        for a, t in ((float("nan"), 1), (24, float("inf")), (0, 0), (24, -1)):
            with self.assertRaises(ValueError):
                analyze([self.base], a, t)

    def test_malformed_csv_and_conflicting_identity(self):
        from porchlight.trend_lab import COLUMNS

        row = dict(
            platform="youtube",
            video_id="a",
            creator="A",
            title="Title",
            published_at="2026-12-01T00:00:00Z",
            observed_at="2026-12-02T00:00:00Z",
            views="100",
            source="owner_export",
            url="https://www.youtube.com/shorts/a",
            format="short",
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "e.csv"

            def write(rows, fields=COLUMNS):
                with path.open("w", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=fields)
                    w.writeheader()
                    w.writerows(rows)

            write([row, row | {"creator": "B", "observed_at": "2026-12-03T00:00:00Z"}])
            with self.assertRaisesRegex(ValueError, "conflicting identity"):
                load_csv(path)
            write([row | {"url": "https://youtube.com.evil.example/a"}])
            with self.assertRaisesRegex(ValueError, "HTTPS source"):
                load_csv(path)
            write([row | {"source": "licensed_export"}])
            with self.assertRaisesRegex(ValueError, "license/evidence"):
                load_csv(path)
            write([row], fields=COLUMNS + ("views",))
            with self.assertRaisesRegex(ValueError, "duplicate CSV header"):
                load_csv(path)

    def test_normalize_owner_export_and_provenance(self):
        from porchlight.trend_lab import normalize_owner_export

        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp) / "studio.csv"
            original.write_text(
                "Video ID,Video title,Published at,Views,Average percentage viewed (%)\n"
                "abc,Original title,2026-12-01T00:00:00Z,100,85\n"
            )
            values = normalize_owner_export(
                original,
                platform="youtube",
                creator="A",
                observed_at="2026-12-02T00:00:00Z",
                format_name="short",
                views_basis="engaged_views",
            )
            target = Path(tmp) / "normalized.csv"
            target.write_text(values)
            rows = load_csv(target)
            self.assertEqual(rows[0].average_percent_viewed, 85)
            self.assertTrue(rows[0].evidence_ref.startswith("owner_csv_sha256:"))
            self.assertEqual(rows[0].views_basis, "engaged_views")
            self.assertEqual(rows[0].url, "https://www.youtube.com/watch?v=abc")
            original.write_text("Video ID,Video title,Published at,Views\nabc,Title,2026-12-01,100\n")
            with self.assertRaisesRegex(ValueError, "timezone"):
                normalize_owner_export(
                    original,
                    platform="youtube",
                    creator="A",
                    observed_at="2026-12-02T00:00:00Z",
                    format_name="short",
                    views_basis="views",
                )

    def test_markdown_unknown_and_escaping(self):
        from porchlight.trend_lab import markdown

        text = markdown(analyze([replace(self.base, title="A | <img>")]))
        self.assertIn("unknown", text)
        self.assertIn(r"A \| &lt;img&gt;", text)
        self.assertNotIn("<img>", text)

    def test_discover_filters_are_raw_and_local_validation(self):
        with patch("porchlight.trend_lab.youtube_request", return_value={"items": []}) as request:
            result = youtube_discover(
                "story",
                "key",
                "2026-12-01T00:00:00Z",
                before="2026-12-24T00:00:00Z",
                region="CA",
                language="fr",
                order="date",
            )
            self.assertEqual(result["items"], [])
            p = request.call_args.args[1]
            self.assertEqual(p["regionCode"], "CA")
            self.assertEqual(p["order"], "date")
            self.assertEqual(p["publishedBefore"], "2026-12-24T00:00:00Z")
            with self.assertRaises(ValueError):
                youtube_discover("story", "key", "2026-12-01T00:00:00Z", before="2026-11-24T00:00:00Z")
            self.assertEqual(request.call_count, 1)
