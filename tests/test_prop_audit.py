import unittest

from porchlight.art.prop_audit import MotionSpan, audit_motion


class PropAudit(unittest.TestCase):
    def test_moving(self):
        r = audit_motion(
            {"lid": [(0,), (0.1,), (0.2,), (0.3,)]}, [MotionSpan("lid", 1, 4, 0.2, 0.2)], 4
        )
        self.assertTrue(next(iter(r.values()))["passed"])

    def test_static_prop_fails(self):
        with self.assertRaisesRegex(ValueError, "Motion gate failed"):
            audit_motion({"lid": [(0,)] * 4}, [MotionSpan("lid", 1, 4, 0.1, 0.2)], 4)

    def test_missing_prop_fails(self):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            audit_motion({}, [MotionSpan("lid", 1, 4, 0.1, 0.2)], 4)

    def test_teleport_even_outside_cue_fails(self):
        with self.assertRaisesRegex(ValueError, "Motion gate failed"):
            audit_motion({"lid": [(0,), (0.1,), (0.2,), (2,)]}, [MotionSpan("lid", 1, 3, 0.1, 0.2)], 4)

    def test_nonfinite_fails(self):
        with self.assertRaisesRegex(ValueError, "Invalid evaluated"):
            audit_motion({"lid": [(0,), (float("nan"),)]}, [MotionSpan("lid", 1, 2, 0.1, 0.2)], 2)

    def test_story_requires_every_interactive_prop(self):
        with self.assertRaisesRegex(ValueError, "Undeclared required"):
            audit_motion(
                {"button": [(0,), (0.1,)]},
                [MotionSpan("button", 1, 2, 0.05, 0.2)],
                2,
                required_names=("button", "lid"),
            )
