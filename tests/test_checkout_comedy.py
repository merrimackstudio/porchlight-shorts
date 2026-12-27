import unittest

import numpy as np

from porchlight.art.checkout_comedy import checkout_stage


class CheckoutAnimation(unittest.TestCase):
    def test_each_shot_sampled(self):
        for i in range(11):
            for u in np.linspace(0, 1, 21):
                stage, points, _ = checkout_stage(i, float(u), i * 4 + float(u) * 4, 4)
                self.assertLess(max(stage.contact_errors), 1e-5)
                self.assertLess(max((v[2] for v in stage.clay_arm_audit), default=0), 1e-5)
                self.assertTrue((points[:, 0] >= 0.07999).all() and (points[:, 0] <= 0.84001).all())
                self.assertTrue((points[:, 1] >= 0.23999).all() and (points[:, 1] <= 0.92001).all())

    def test_animated_props_follow_pose(self):
        for shot, name in (
            (0, "banana"),
            (1, "scanner"),
            (2, "banana"),
            (5, "keys"),
            (7, "scanner_transfer"),
            (10, "juice"),
        ):
            v = [
                checkout_stage(shot, float(u), shot * 4 + float(u) * 4, 4)[0].required_motion[name]
                for u in np.linspace(0.25, 0.95, 20)
            ]
            self.assertGreater(max(np.linalg.norm(np.subtract(v[0], x)) for x in v), 0.02)
