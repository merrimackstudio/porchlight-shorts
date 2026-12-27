"""The new lyric stage reuses grounded rig and mobile safe focus."""

import unittest

import numpy as np

from porchlight.art.kinetic_lyrics import scene


class KineticTests(unittest.TestCase):
    def test_pose_samples(self):
        count = 0
        for t in np.linspace(0, 15.999, 128):
            s, bar, u, p = scene(float(t))
            self.assertIn(bar, range(4))
            self.assertGreaterEqual(u, 0)
            self.assertTrue((p[:, 0] >= 0.08).all() and (p[:, 0] <= 0.86).all())
            self.assertTrue((p[:, 1] >= 0.29).all() and (p[:, 1] <= 0.80).all())
            contacts = getattr(s, "motion_contacts", [])
            self.assertTrue(all(e < 0.011 for e in contacts))
            count += len(contacts)
        self.assertGreater(count, 100)
