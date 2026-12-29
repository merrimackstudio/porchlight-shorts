import unittest
from math import pi

import numpy as np

from porchlight.art.action_fx import Contact, ContactTimeline, EnergyCue, ballistic, walk_contacts
from porchlight.art.engine import Stage
from porchlight.art.locomotion import WalkCue


class ActionFXTests(unittest.TestCase):
    def test_walk_exact_touchdowns_and_axes(self):
        walk = WalkCue(start=0.25, step_seconds=0.65, steps=4)
        events = walk_contacts(walk, origin=(2, 3, 4), heading=pi / 2)
        self.assertEqual(len(events), 4)
        for i, e in enumerate(events):
            self.assertEqual(e.time, walk.start + (i + 1) * walk.step_seconds)
            self.assertAlmostEqual(e.point[0], 2 + min((i + 1) * walk.stride, walk.distance))
            self.assertEqual(e.point[1], 3)
            self.assertAlmostEqual(e.point[2], 4 + walk.width / 2 * (1 if i % 2 == 0 else -1))

    def test_no_early_or_late_geometry(self):
        event = Contact(2, (1, 3, 4), life=1)
        timeline = ContactTimeline((event,))
        for time in (1.999, 3, 4):
            stage = Stage()
            timeline.render(stage, time)
            self.assertFalse(stage.objects)
        stage = Stage()
        timeline.render(stage, 2)
        self.assertTrue(stage.objects)

    def test_late_frame_world_lock_and_determinism(self):
        timeline = ContactTimeline((Contact(1, (8, 2, 4), kind="paw"),))
        a, b, c = Stage(), Stage(), Stage()
        timeline.render(a, 1.8)
        timeline.render(b, 2.2)
        timeline.render(c, 1.8)
        np.testing.assert_allclose(a.objects, c.objects)
        np.testing.assert_allclose(np.array(a.objects)[:, :12], np.array(b.objects)[:, :12])
        self.assertGreater(a.vfx_lights[0].energy, b.vfx_lights[0].energy)

    def test_ballistic_landing_and_rest(self):
        p = (2, 7, 3)
        v = (2, 1, 3)
        landing = 2 / 9.81
        a = ballistic(p, v, 0.1, 1)
        b = ballistic(p, v, landing, 1)
        c = ballistic(p, v, 0.8, 1)
        self.assertGreater(a.point[1], 7)
        self.assertTrue(b.landed)
        self.assertEqual(c.velocity, (0, 0, 0))
        self.assertEqual(b.point, c.point)
        self.assertEqual(c.point[1], 7)
        self.assertIsNone(ballistic(p, v, 1, 1))

    def test_distinct_shapes_and_budget(self):
        rows = []
        for kind in ("sole", "paw", "wheel", "impact"):
            stage = Stage()
            ContactTimeline((Contact(0, (0, 0, 0), kind=kind),)).render(stage, 0.8)
            rows.append(len(stage.objects))
        self.assertEqual(len(set(rows)), 4)  # impact expires its geometry, others leave different marks
        events = tuple(Contact(0, (0, 0, 0), seed=i) for i in range(256))
        self.assertEqual(len(ContactTimeline(events).active(0.1)), 24)
        with self.assertRaises(ValueError):
            ContactTimeline(events + (events[0],))

    def test_energy_phases_and_ground_only(self):
        cue = EnergyCue(1, 2, 3, (0, 1, 0), (4, 0, 0))
        early, charge, flight, after = Stage(), Stage(), Stage(), Stage()
        for s, t in zip((early, charge, flight, after), (0.9, 1.5, 2.5, 3)):
            cue.render(s, t)
        self.assertFalse(early.objects)
        self.assertGreater(len(charge.objects), 0)
        self.assertEqual(flight.vfx_lights[0].position, (2, 0.5, 0))
        self.assertFalse(after.objects)
        self.assertEqual(cue.ground_arrival(0).time, 3)
        with self.assertRaises(ValueError):
            cue.ground_arrival(1)

    def test_invalid_values(self):
        for kw in (
            {"life": 0},
            {"scale": float("nan")},
            {"style": "bad"},
            {"seed": -1},
            {"strength": 3},
        ):
            with self.assertRaises(ValueError):
                Contact(0, (0, 0, 0), **kw)
        with self.assertRaises(ValueError):
            Contact(0, (0, float("inf"), 0))
        with self.assertRaises(ValueError):
            EnergyCue(1, 1, 3, (0, 0, 0), (1, 0, 0))

    def test_rendered_contact_lights_draw_and_expire(self):
        from porchlight.art.effects import VFXRenderer
        from porchlight.art.engine import tr

        timeline = ContactTimeline((Contact(1, (0, 0, 0), kind="impact"),))
        renderer = VFXRenderer(96, 170, "neon")
        frames = []
        try:
            for t in (0.9, 1.2, 4):
                stage = Stage()
                stage.cam((2, 2.2, 3), (0, 0.1, 0), 42)
                stage.box(tr(), 0, -0.1, 0, 6, 0.2, 6, "4e5667")
                timeline.render(stage, t)
                frames.append(np.array(renderer.render(stage)))
            self.assertGreater(float(np.abs(frames[0].astype(float) - frames[1]).mean()), 0.2)
            np.testing.assert_array_equal(frames[0], frames[2])
        finally:
            renderer.close()
