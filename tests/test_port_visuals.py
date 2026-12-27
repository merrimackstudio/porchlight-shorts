"""Physical clearance and frame guides for the lyric vignette set."""

import unittest

import numpy as np

from porchlight.art.clay_night import overlaps
from porchlight.art.port_visuals import stage


class PortStageTests(unittest.TestCase):
    def test_staged_poses(self):
        a = f = obstacles = 0
        for i in range(12):
            for j, t in enumerate(np.linspace(0, 4, 21)):
                s, xy, _ = stage(float(t) + i * 4, i, float(t), 4, 0.3 + 0.6 * (j % 4) / 3)
                self.assertFalse(overlaps(s), (i, t))
                self.assertTrue((xy[:, 0] >= 0.08).all() and (xy[:, 0] <= 0.84).all())
                self.assertTrue((xy[:, 1] >= 0.28).all() and (xy[:, 1] <= 0.90).all())
                for upper, lower, error in getattr(s, "clay_arm_audit", []):
                    self.assertAlmostEqual(upper, 0.43, places=6)
                    self.assertAlmostEqual(lower, 0.43, places=6)
                    self.assertLessEqual(error, 0.005)
                    a += 1
                for error in getattr(s, "clay_foot_audit", []):
                    self.assertLessEqual(error, 0.005)
                    f += 1
                obstacles += sum(k == "furniture" for _, k, _, _ in getattr(s, "clay_volumes", []))
        self.assertGreater(a, 300)
        self.assertGreater(f, 300)
        self.assertGreater(obstacles, 100)
