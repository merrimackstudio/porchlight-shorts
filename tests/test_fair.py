import unittest

import numpy as np

from porchlight.art.director import stage
from porchlight.art.face import SHAPES
from porchlight.art.fair import FAIR_SHOTS
from porchlight.art.motion import planted_crouch, solve_limb
from porchlight.art.rigs import RIGS


class FairTests(unittest.TestCase):
    def test_rig_distinctiveness(self):
        self.assertEqual(len({r.style for r in RIGS.values()}), len(RIGS))
        self.assertEqual(len({(r.jacket, r.scale) for r in RIGS.values()}), len(RIGS))

    def test_crouch_retains_world_ankles(self):
        initial = planted_crouch(0)
        for amount in np.linspace(0, 1, 51):
            pose = planted_crouch(amount, amount * 0.10)
            for i, foot in zip((-1, 1), pose.feet, strict=True):
                self.assertTrue(foot.planted)
                self.assertEqual(foot.world, initial.feet[(i + 1) // 2].world)
                limb = solve_limb(
                    (i * 0.245, 0.96 + pose.pelvis_drop, 0), foot.local, 0.445, 0.445, (0, 0, 1)
                )
                self.assertLess(limb.error, 0.011)
                self.assertTrue(np.allclose(np.array(limb.end) + [pose.lateral, 0, 0], foot.world))

    def test_every_new_scene_stays_in_safe_bounds(self):
        for name in FAIR_SHOTS:
            for u in np.linspace(0, 1, 21):
                s = stage(name, u, u * 3, 3, "motion_v2")
                p = np.asarray(s.motion_audit["projected"])
                self.assertTrue(
                    (
                        (p[:, 0] >= 0.08) & (p[:, 0] <= 0.84) & (p[:, 1] >= 0.24) & (p[:, 1] <= 0.92)
                    ).all(),
                    name,
                )
                self.assertLess(max(getattr(s, "grip_contacts", [0])), 0.011, name)
                self.assertLess(max(getattr(s, "motion_contacts", [0])), 0.011, name)

    def test_dialogue_uses_new_cast(self):
        s = stage("proposal", 0.5, 1.5, 3, "motion_v2", speaker="father", speech=SHAPES["open"])
        self.assertEqual(s.speaking_actor, "father")
        self.assertGreater(len(s.grip_contacts), 0)
