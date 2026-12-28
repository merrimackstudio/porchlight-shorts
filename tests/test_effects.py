import unittest

import numpy as np

from porchlight.art.effects import energy_orb, footprint, light, portal, ring, shockwave, sparks
from porchlight.art.engine import Stage


class EffectsTests(unittest.TestCase):
    def test_footprint_lifetime(self):
        for age in [-1, 3.0]:
            q = Stage()
            footprint(q, (0, 0, 0), age)
            self.assertEqual(len(q.objects), 0)

    def test_footprint_world_lock(self):
        a, b = Stage(), Stage()
        footprint(a, (2, 0, 4), 0.5)
        footprint(b, (2, 0, 4), 1.5)
        self.assertEqual(len(a.objects), len(b.objects))
        np.testing.assert_allclose(np.array(a.objects)[:, :16], np.array(b.objects)[:, :16])
        self.assertGreater(a.vfx_lights[0].energy, b.vfx_lights[0].energy)

    def test_particle_determinism(self):
        a, b = Stage(), Stage()
        sparks(a, (0, 0, 0), 0.25, 22)
        sparks(b, (0, 0, 0), 0.25, 22)
        np.testing.assert_allclose(a.objects, b.objects)

    def test_no_after_lifetime(self):
        a = Stage()
        sparks(a, (0, 0, 0), 10)
        shockwave(a, (0, 0, 0), 10)
        self.assertEqual(len(a.objects), 0)

    def test_portal_progress(self):
        a, b = Stage(), Stage()
        portal(a, (0, 1.5, 0), 0, 0)
        portal(b, (0, 1.5, 0), 1, 1)
        self.assertFalse(a.objects)
        self.assertGreater(len(b.objects), 100)

    def test_orb_and_reactive_light(self):
        a = Stage()
        energy_orb(a, (1, 2, 3), 0.8, 0.7)
        self.assertGreater(len(a.objects), 40)
        self.assertEqual(a.vfx_lights[0].position, (1, 2, 3))
        self.assertGreater(a.vfx_lights[0].energy, 0)

    def test_invalid_light_ignored(self):
        a = Stage()
        light(a, (0, 0, 0), "ffffff", 0, 2)
        self.assertFalse(hasattr(a, "vfx_lights"))

    def test_ring_geometry(self):
        a = Stage()
        ring(a, (0, 0, 0), 1, 0.04, "ffffff", segments=20)
        self.assertEqual(len(a.objects), 20)


if __name__ == "__main__":
    unittest.main()


class RendererIsolationTests(unittest.TestCase):
    def test_lighting_is_opt_in_and_resets(self):
        from porchlight.art import engine
        from porchlight.art.effects import VFXRenderer, shader_sources

        original = (engine.FRAG, engine.GRADE)
        frag, grade = shader_sources()
        self.assertIn("fxPosition", frag)
        self.assertNotEqual(frag, original[0])
        self.assertEqual((engine.FRAG, engine.GRADE), original)
        baseline = Stage()
        baseline.box(engine.tr(), 0, 0.5, 0, 1, 1, 1, "879aaa")
        baseline.cam((2, 2, 4), (0, 0.5, 0), 45)
        lit = Stage()
        lit.objects = list(baseline.objects)
        lit.camera = baseline.camera
        light(lit, (0.4, 1, 0.55), "ff7a60", 4, 3)
        normal = engine.Renderer(96, 170)
        fx = VFXRenderer(96, 170)
        try:
            first = np.asarray(fx.render(baseline))
            second = np.asarray(fx.render(lit))
            third = np.asarray(fx.render(baseline))
            self.assertGreater(float(np.abs(first.astype(float) - second).mean()), 0.05)
            np.testing.assert_array_equal(first, third)
            self.assertEqual(normal.render(baseline).size, (96, 170))
            self.assertEqual((engine.FRAG, engine.GRADE), original)
        finally:
            fx.close()
            normal.close()
