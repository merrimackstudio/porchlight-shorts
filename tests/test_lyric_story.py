import unittest

import numpy as np

from porchlight.art.clay_night import overlaps
from porchlight.art.lyric_story import THEMES, stage


class LyricStoryTests(unittest.TestCase):
    def test_unique_semantic_scenes(self):
        self.assertEqual(len(THEMES), len(set(THEMES)))
        self.assertEqual(len(THEMES), 22)
        object_counts = []
        for i, theme in enumerate(THEMES):
            with self.subTest(theme=theme):
                frame, _ = stage(1.0, i, 1.0, 2.5, 0.5)
                object_counts.append(len(frame.objects))
                self.assertGreater(len(frame.objects), 30)
        self.assertGreater(len(set(object_counts)), 10)

    def test_motion_and_clearances(self):
        for i, theme in enumerate(THEMES):
            with self.subTest(theme=theme):
                prev = None
                moving = False
                for local in np.linspace(0, 2.5, 11):
                    s, focus = stage(float(local), i, float(local), 2.5, 0.6)
                    self.assertTrue(np.isfinite(focus).all())
                    self.assertTrue((focus[:, 0] >= 0.07 - 1e-4).all())
                    self.assertTrue((focus[:, 0] <= 0.86 + 1e-4).all())
                    self.assertTrue((focus[:, 1] >= 0.22 - 1e-4).all())
                    self.assertTrue((focus[:, 1] <= 0.91 + 1e-4).all())
                    self.assertFalse(overlaps(s))
                    for a, b, error in getattr(s, "clay_arm_audit", []):
                        self.assertAlmostEqual(a, 0.43)
                        self.assertAlmostEqual(b, 0.43)
                        self.assertLess(error, 0.005)
                    if prev is not None and (
                        len(prev) != len(s.objects) or not np.allclose(prev, s.objects)
                    ):
                        moving = True
                    prev = s.objects
                self.assertTrue(moving)
