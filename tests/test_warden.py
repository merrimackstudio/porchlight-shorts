import unittest
from math import pi

import numpy as np

from porchlight.art.engine import Stage
from porchlight.art.warden import WardenCue, link_matrix


class WardenTests(unittest.TestCase):
    def test_planted_feet_and_exact_joint_lengths(self):
        cue = WardenCue(1, 3, (2, 1, 4), pi / 2)
        initial = cue.sample(0)
        for time in np.linspace(0, 5, 121):
            pose = cue.sample(time)
            for leg, original in zip(pose.legs, initial.legs):
                self.assertEqual(cue.world(leg.end), cue.world(original.end))
            for limb in (*pose.legs, *pose.arms):
                self.assertAlmostEqual(
                    np.linalg.norm(np.subtract(limb.root, limb.hinge)), limb.upper, places=5
                )
                self.assertAlmostEqual(
                    np.linalg.norm(np.subtract(limb.end, limb.hinge)), limb.lower, places=5
                )
            self.assertGreaterEqual(min(leg.end[1] - 0.11 for leg in pose.legs), 0)

    def test_continuity_and_clearance(self):
        cue = WardenCue()
        prev = cue.sample(0)
        for t in np.linspace(0, cue.duration, 121):
            pose = cue.sample(t)
            for a, b in zip((*prev.arms, *prev.legs), (*pose.arms, *pose.legs)):
                for attr in ("root", "hinge", "end"):
                    self.assertLess(
                        np.linalg.norm(np.subtract(getattr(a, attr), getattr(b, attr))), 0.06
                    )
            for a, b in zip((*prev.arms, *prev.legs), (*pose.arms, *pose.legs)):
                for aa, ab, ba, bb in (
                    (a.root, a.hinge, b.root, b.hinge),
                    (a.hinge, a.end, b.hinge, b.end),
                ):
                    m, n = link_matrix(aa, ab), link_matrix(ba, bb)
                    self.assertGreater(np.dot(m[:3, 0], n[:3, 0]), 0.98)
                    self.assertGreater(np.dot(m[:3, 2], n[:3, 2]), 0.98)
            for side, arm in zip((-1, 1), pose.arms):
                self.assertGreaterEqual(side * arm.hinge[0], pose.torso_width / 2 + 0.08)
                self.assertGreaterEqual(side * arm.end[0], pose.torso_width / 2 + 0.12)
            prev = pose
        self.assertGreater(prev.head, 2.4)

    def test_light_source_motivated_and_rotated(self):
        cue = WardenCue(0, 3, (2, 1, 4), pi / 2)
        a, b = Stage(), Stage()
        cue.render(a, 0)
        pose = cue.render(b, 3)
        self.assertFalse(getattr(a, "vfx_lights", []))
        self.assertEqual(len(b.vfx_lights), 2)
        for side, source in zip((-1, 1), b.vfx_lights):
            self.assertEqual(source.position, cue.world((side * 0.094, pose.head + 0.045, 0.22)))
            self.assertLessEqual(source.radius, 1)

    def test_render_time_seek_determinism(self):
        cue = WardenCue(palette="cyan")
        a, b = Stage(), Stage()
        cue.render(a, 1.3)
        cue.render(Stage(), 2.5)
        cue.render(b, 1.3)
        np.testing.assert_array_equal(a.objects, b.objects)

    def test_bad_parameters(self):
        for kwargs in (
            {"duration": 0},
            {"origin": (0, float("nan"), 0)},
            {"palette": "fake"},
            {"heading": 8},
        ):
            with self.assertRaises(ValueError):
                WardenCue(**kwargs)
        with self.assertRaises(ValueError):
            WardenCue().sample(float("inf"))

    def test_real_render_change(self):
        from porchlight.art.effects import VFXRenderer
        from porchlight.art.engine import tr

        renderer = VFXRenderer(96, 170, "neon")
        frames = []
        try:
            for time in (0, 1.3, 3):
                s = Stage()
                s.cam((3, 2.4, 5), (0, 1.45, 0), 43)
                s.box(tr(), 0, -0.1, 0, 5, 0.2, 5, "2b3c45")
                WardenCue().render(s, time)
                frames.append(np.asarray(renderer.render(s)))
            for a, b in zip(frames, frames[1:]):
                self.assertGreater(float(np.abs(a.astype(float) - b).mean()), 0.2)
        finally:
            renderer.close()
