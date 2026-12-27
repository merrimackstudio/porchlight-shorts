import unittest

import numpy as np

from porchlight.art.director import stage
from porchlight.art.vip_bus import VIP_SHOTS
from porchlight.models import Scene
from porchlight.storyboard import SHOTS


class VIPBusTests(unittest.TestCase):
    def test_shots_are_registered_and_valid(self):
        self.assertEqual(len(VIP_SHOTS), 12)
        for shot in VIP_SHOTS:
            self.assertIn(shot, SHOTS)
            scene = Scene(
                shot=shot,
                line="A wild day.",
                start=0,
                end=4,
                words=[
                    dict(text="A", start=0.1, end=0.2),
                    dict(text="wild", start=0.25, end=0.4),
                    dict(text="day.", start=0.4, end=0.7),
                ],
                direction=SHOTS[shot],
            )
            self.assertEqual(scene.shot, shot)

    def test_all_shots_safe_and_grounded(self):
        samples = 0
        for shot in VIP_SHOTS:
            for u in np.linspace(0, 1, 19):
                scene = stage(shot, float(u), float(u * 4), 4, "motion_v2")
                coords = np.asarray(scene.motion_audit["projected"])
                self.assertTrue((coords[:, 0] >= 0.08).all(), shot)
                self.assertTrue((coords[:, 0] <= 0.84).all(), shot)
                self.assertTrue((coords[:, 1] >= 0.24).all(), shot)
                self.assertTrue((coords[:, 1] <= 0.92).all(), shot)
                contacts = getattr(scene, "motion_contacts", [])
                self.assertTrue(all(v <= 0.011 for v in contacts), shot)
                samples += len(contacts)
        self.assertGreater(samples, 100)
