import unittest

from porchlight.art.ownership import HandoffPlan, OwnershipFrame, audit_ownership


class OwnershipTest(unittest.TestCase):
    def test_overlap_pause(self):
        p = HandoffPlan("a", "b", (0, 0, 0), (0.4, 1, 0), (0.9, 1, 0))
        self.assertEqual(p.sample(0).owners, ("a",))
        self.assertEqual(p.sample(0.48).owners, ("a", "b"))
        self.assertEqual(p.sample(0.60).prop, (0.4, 1, 0))
        self.assertEqual(p.sample(1).owners, ("b",))

    def test_valid_transfer(self):
        p = HandoffPlan("a", "b", (0, 0, 0), (0.4, 0, 0), (0.9, 0, 0))
        frames = []
        for i in range(101):
            pose = p.sample(i / 100)
            frames.append(
                OwnershipFrame(i + 1, pose.prop, pose.owners, {n: 0.001 for n in pose.owners})
            )
        self.assertTrue(audit_ownership(frames)["passed"])

    def test_unowned_prop(self):
        with self.assertRaisesRegex(ValueError, "Unowned"):
            audit_ownership(
                [OwnershipFrame(1, (0, 0, 0), ("a",), {"a": 0}), OwnershipFrame(2, (0, 0, 0), (), {})]
            )

    def test_instant_transfer_fails(self):
        with self.assertRaisesRegex(ValueError, "without shared"):
            audit_ownership(
                [
                    OwnershipFrame(1, (0, 0, 0), ("a",), {"a": 0}),
                    OwnershipFrame(2, (0, 0, 0), ("b",), {"b": 0}),
                ]
            )

    def test_detached_grip_fails(self):
        with self.assertRaisesRegex(ValueError, "detached"):
            audit_ownership(
                [
                    OwnershipFrame(1, (0, 0, 0), ("a",), {"a": 0}),
                    OwnershipFrame(2, (0, 0, 0), ("a",), {"a": 0.02}),
                ]
            )

    def test_teleport_fails(self):
        with self.assertRaisesRegex(ValueError, "teleported"):
            audit_ownership(
                [
                    OwnershipFrame(1, (0, 0, 0), ("a",), {"a": 0}),
                    OwnershipFrame(2, (1, 0, 0), ("a",), {"a": 0}),
                ]
            )

    def test_free_motion_must_be_declared(self):
        a = OwnershipFrame(1, (0, 0, 0), ("a",), {"a": 0})
        b = OwnershipFrame(2, (0.05, 0, 0), (), {})
        c = OwnershipFrame(3, (0.10, 0, 0), ("b",), {"b": 0})
        self.assertTrue(audit_ownership([a, b, c], allowed_free=(2,))["passed"])
