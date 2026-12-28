import unittest

import numpy as np

from porchlight.art.collision import (
    ContactAllowance,
    audit_frame,
    audit_sequence,
    geometry_group,
    instance_solid,
    penetration,
)


def box(name, group, x=0, angle=0, size=(1, 1, 1), scale=1):
    c, s = np.cos(angle), np.sin(angle)
    matrix = np.array([[c * scale, 0, s * scale, x], [0, scale, 0, 0], [-s * scale, 0, c * scale, 0]])
    return instance_solid(name, group, (*matrix.flat, *size, 0, 1, 1, 1, 0))


class Collision(unittest.TestCase):
    def test_touch_and_separation(self):
        a = box("a", "actor")
        self.assertEqual(penetration(a, box("b", "prop", 1)), 0)
        self.assertEqual(penetration(a, box("b", "prop", 2)), 0)
        self.assertAlmostEqual(penetration(a, box("b", "prop", 0.9)), 0.1)

    def test_rotated_scaled_geometry(self):
        a = box("a", "actor", angle=np.pi / 4, size=(0.2, 0.5, 0.2), scale=2)
        self.assertGreater(penetration(a, box("b", "prop", 0.7)), 0)
        self.assertEqual(penetration(a, box("b", "prop", 0.8)), 0)

    def test_exact_contact_only(self):
        a, b = box("a", "actor"), box("b", "prop", 0.9)
        rule = ContactAllowance("a", "b", 2, 4, 0.11)
        self.assertEqual(audit_frame([a, b], 2, allowances=[rule]), [])
        self.assertEqual(len(audit_frame([a, b], 1, allowances=[rule])), 1)
        self.assertEqual(len(audit_frame([a, box("b", "prop", 0.8)], 2, allowances=[rule])), 1)

    def test_every_frame(self):
        def geometry(frame):
            return [box("actor", "actor"), box("prop", "prop", 0.8 if frame == 3 else 2)]

        result = audit_sequence(geometry, 8)
        self.assertEqual([r["frame"] for r in result], [3])

    def test_native_mesh_bounds(self):
        pose = np.eye(4)[:3]
        entry = (*pose.flat, 2, 2, 2, 0, 1, 1, 1, 0)
        b = instance_solid("b", "prop", entry, [(0.3, -0.1, -0.1), (0.5, 0.1, 0.1)])
        self.assertTrue(np.allclose(b.center, (0.4, 0, 0)))
        self.assertTrue(np.allclose(b.half, (0.1, 0.1, 0.1)))

    def test_real_stage_integration(self):
        from porchlight.art.engine import Stage, tr

        stage = Stage()
        with geometry_group(stage, "actor") as actor:
            stage.box(tr(), 0, 0, 0, 1, 1, 1, "ffffff")
        with geometry_group(stage, "prop") as prop:
            stage.box(tr(), 0.9, 0, 0, 1, 1, 1, "ffffff")
        self.assertEqual(len(audit_frame(actor + prop, 0)), 1)

    def test_fail_empty_or_duplicate_geometry(self):
        with self.assertRaises(ValueError):
            audit_sequence(lambda frame: [], 1)
        with self.assertRaises(ValueError):
            audit_frame([box("a", "one"), box("a", "two")], 0)
