import unittest

import numpy as np

from porchlight.art.collision import geometry_group
from porchlight.art.engine import Stage, tr
from porchlight.art.physical_props import handle, handle_path, round_fruit, sphere_mesh


class PhysicalProps(unittest.TestCase):
    def test_sphere_native_vertices(self):
        mesh = sphere_mesh()
        self.assertEqual(mesh.shape, ((14 * 24 * 2 - 48) * 3, 9))
        self.assertTrue(np.allclose(np.linalg.norm(mesh[:, :3], axis=1), 1))
        self.assertTrue(np.allclose(mesh[:, :3], mesh[:, 6:9]))
        self.assertFalse(mesh.flags.writeable)
        tris = mesh[:, :3].reshape(-1, 3, 3)
        normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        self.assertTrue(np.all(np.sum(normals * tris.mean(axis=1), axis=1) > 0))

    def test_locked_endpoints(self):
        pose = tr(0.3, 0.4, -0.25, ry=0.8, k=0.9)
        grip = np.array([0.55, 0.9, 0.8])
        rim = [0.1, 0.2, -0.3]
        start, mid, end = handle_path(pose, rim, grip)
        self.assertTrue(np.allclose(start, (pose @ np.r_[rim, 1])[:3]))
        self.assertTrue(np.allclose(end, grip))
        self.assertFalse(np.allclose(mid, (start + end) / 2))

    def test_renderable_props_are_collision_auditable(self):
        stage = Stage()
        with geometry_group(stage, "fruit") as fruit:
            round_fruit(stage, tr(), 0.2)
        native = next(s for s in fruit if "mesh:" in s.name)
        self.assertTrue(np.allclose(native.half, [0.2, 0.2, 0.2], atol=0.001))
        with geometry_group(stage, "strap") as strap:
            handle(stage, tr(), (0.1, 0.3, 0.1), (0.1, 0.7, 0.2), "aabbcc")
        self.assertEqual(len(strap), 2)
