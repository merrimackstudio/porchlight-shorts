import unittest
from collections import Counter

import numpy as np

from porchlight.art.precision_props import banana_parts, center, radius, ring_mesh


class PrecisionProps(unittest.TestCase):
    def check_closed(self, mesh):
        triangles = np.round(mesh[:, :3], 6).reshape(-1, 3, 3)
        cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        self.assertTrue((np.linalg.norm(cross, axis=1) > 1e-9).all())
        edges = Counter()
        for tri in triangles:
            pts = [tuple(v) for v in tri]
            edges.update(tuple(sorted((a, b))) for a, b in zip(pts, pts[1:] + pts[:1]))
        self.assertEqual(set(edges.values()), {2})
        self.assertTrue(np.isfinite(mesh).all())
        np.testing.assert_allclose(np.linalg.norm(mesh[:, 6:9], axis=1), 1, atol=1e-6)

    def test_banana_continuous_watertight(self):
        self.check_closed(np.concatenate(banana_parts()))

    def test_banana_signature_crescent_and_taper(self):
        self.assertGreater(center(0)[1] - center(0.5)[1], 0.12)
        self.assertGreater(center(1)[1] - center(0.5)[1], 0.17)
        self.assertGreater(radius(0.5), radius(0.95) * 3)
        self.assertLess(radius(0), radius(0.5) / 5)
        self.assertEqual(len(banana_parts()), 4)

    def test_keyring_closed(self):
        self.check_closed(ring_mesh())
        self.assertGreater(np.min(np.linalg.norm(ring_mesh()[:, :2], axis=1)), 0.06)

    def test_native_mesh_instances_render(self):
        from porchlight.art import engine
        from porchlight.art.engine import tr
        from porchlight.art.precision_props import banana

        engine.PALETTES["prop-test"] = ("193a54", "37778c", "d2bcb0", "fff0bc")
        scene = engine.Stage()
        banana(scene, tr())
        banana(scene, tr(0.10, 0.22, -0.12, rz=0.18))
        scene.cam((0.05, 0.22, 1.3), (0, 0.12, 0), 42)
        self.assertEqual(len(scene.meshes), 4)
        self.assertTrue(all(len(instances) == 2 for _, instances in scene.meshes.values()))
        renderer = engine.Renderer(180, 320, "prop-test")
        try:
            image = np.asarray(renderer.render(scene))
            yellow = (image[:, :, 0] > 180) & (image[:, :, 1] > 135) & (image[:, :, 2] < 150)
            self.assertGreater(int(yellow.sum()), 200)
        finally:
            renderer.close()
