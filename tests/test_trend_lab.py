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
