import unittest
from datetime import UTC, datetime, timedelta

from porchlight.trend_strategy import Pitch, Signal, Snapshot, matched_age, prioritize, summarize

NOW = datetime(2026, 12, 27, tzinfo=UTC)


def sig(platform, creator, days=2, vid=None):
    return Signal(
        platform, vid or creator, creator, NOW - timedelta(days=days), NOW, "animal-pov", 10000, 3.0
    )


class TrendStrategyTests(unittest.TestCase):
    def test_independent_creators_only_and_stale_dropped(self):
        data = [
            sig("tiktok", "one"),
            sig("tiktok", "one", vid="duplicate"),
            sig("tiktok", "two"),
            sig("tiktok", "old", days=40),
            sig("youtube", "three"),
        ]
        r = summarize(data, NOW)
        self.assertEqual(r["animal-pov"]["tiktok"]["independent_creators"], 2)
        self.assertFalse(r["animal-pov"]["tiktok"]["pattern_evidence"])
        self.assertEqual(r["animal-pov"]["youtube"]["independent_creators"], 1)

    def test_three_independent_sources_support_pattern(self):
        a = summarize([sig("tiktok", str(i)) for i in range(3)], NOW)
        self.assertTrue(a["animal-pov"]["tiktok"]["pattern_evidence"])

    def test_pitch_must_have_real_payoff_and_props(self):
        p = Pitch("a", "animal-pov", "Hook", "conflict", "change", "", ("router",), 5, 4, 5, 4, 4)
        with self.assertRaises(ValueError):
            prioritize([p], [], NOW)

    def test_editorial_scores_not_predicted_views(self):
        p = Pitch("a", "animal-pov", "Hook", "conflict", "change", "payoff", ("router",), 5, 4, 5, 4, 4)
        r = prioritize([p], [sig("tiktok", str(i)) for i in range(3)], NOW)[0]
        self.assertEqual(r["craft_score"], 22)
        self.assertEqual(r["supported_platforms"], 1)
        self.assertNotIn("predicted_views", r)

    def test_matched_age_does_not_mix_platforms_or_missed_metrics(self):
        current = Snapshot("youtube", "a", 24, 40, 1200, 40, None, 0.6, 32)
        prior = [Snapshot("youtube", str(i), 24, 40, 1000, 20, None, 0.5, 28) for i in range(3)]
        prior += [Snapshot("tiktok", "x", 24, 40, 999999), Snapshot("youtube", "old", 72, 40, 999999)]
        result = matched_age(current, prior)
        self.assertEqual(result["matched_peers"], 3)
        self.assertAlmostEqual(result["metrics"]["views"]["ratio_to_peer_median"], 1.2)
        self.assertIsNone(result["metrics"]["shares_per_1000"]["peer_median"])

    def test_tiny_channel_has_no_fake_baseline(self):
        r = matched_age(Snapshot("tiktok", "v", 1, 40, 40), [])
        self.assertEqual(r["confidence"], "insufficient baseline")
        self.assertIsNone(r["metrics"]["views"]["peer_median"])

    def test_multiple_snapshots_from_same_video_do_not_inflate_baseline(self):
        current = Snapshot("youtube", "a", 24, 40, 1200)
        prior = [Snapshot("youtube", "b", t, 40, 1000) for t in (23, 24, 25)]
        result = matched_age(current, prior)
        self.assertEqual(result["matched_peers"], 1)
        self.assertIsNone(result["metrics"]["views"]["peer_median"])
