import math
import unittest

from porchlight.art.locomotion import WalkCue, smoothstep5, two_bone_joint


class TestLocomotion(unittest.TestCase):
    def test_walk_starts_and_finishes_in_double_support(self):
        c = WalkCue()
        first, last = c.sample(0), c.sample(c.end + 1)
        self.assertEqual(first.support, "both")
        self.assertEqual(last.support, "both")
        self.assertAlmostEqual(last.left[1], c.distance)
        self.assertEqual(last.left[1], last.right[1])

    def test_stance_is_fixed(self):
        c = WalkCue()
        for i in range(c.steps):
            poses = [
                c.sample(c.start + (i + p) * c.step_seconds) for p in (0.01, 0.25, 0.5, 0.75, 0.99)
            ]
            support = [p.right if p.support == "R" else p.left for p in poses]
            self.assertEqual(len(set(support)), 1)
            self.assertEqual(support[0][2], c.ankle_height)

    def test_swing_clears_floor_and_has_continuous_endpoints(self):
        c = WalkCue()
        for i in range(c.steps):
            boundary = c.start + i * c.step_seconds
            a, b = c.sample(boundary - 1e-7), c.sample(boundary + 1e-7)
            self.assertLess(math.dist(a.left, b.left), 1e-8)
            self.assertLess(math.dist(a.right, b.right), 1e-8)
            m = c.sample(boundary + c.step_seconds / 2)
            foot = m.left if m.swing == "L" else m.right
            self.assertAlmostEqual(foot[2] - c.ankle_height, c.lift)

    def test_knee_bones_keep_length(self):
        c = WalkCue()
        for f in range(160):
            p = c.sample(f / 48)
            for sign, target in ((-1, p.left), (1, p.right)):
                hip = (p.pelvis[0] + sign * 0.145, p.pelvis[1], p.pelvis[2])
                knee = two_bone_joint(hip, target, (0, 1, 0), 0.51, 0.51)
                self.assertAlmostEqual(math.dist(hip, knee), 0.51)
                self.assertAlmostEqual(math.dist(knee, target), 0.51)

    def test_root_motion_does_not_pause_at_internal_contacts(self):
        c = WalkCue()
        for i in range(1, c.steps):
            epsilon = 1e-5
            speed = (c.root_distance(i + epsilon) - c.root_distance(i - epsilon)) / (2 * epsilon)
            self.assertAlmostEqual(speed, c.stride, places=6)
        self.assertAlmostEqual(c.root_distance(0), 0)
        self.assertAlmostEqual(c.root_distance(c.steps), c.distance)

    def test_bad_cues_fail_closed(self):
        with self.assertRaises(ValueError):
            WalkCue(steps=3)
        with self.assertRaises(ValueError):
            two_bone_joint((0, 0, 0), (0, 0, 5), (0, 1, 0), 1, 1)
        self.assertEqual(smoothstep5(-1), 0)
        self.assertEqual(smoothstep5(2), 1)
