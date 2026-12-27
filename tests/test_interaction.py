import unittest

import numpy as np

from porchlight.art.director import stage
from porchlight.art.engine import tr
from porchlight.art.interaction import KNOCKS, ContactWindow, Grip, contact_cues, point, world_grip
from porchlight.art.motion import Gait


class InteractionTests(unittest.TestCase):
    def test_window_holds_and_settles(self):
        window = ContactWindow(0.1, 0.3, 0.5, 0.8)
        self.assertEqual(
            [window.weight(t) for t in [0, 0.1, 0.3, 0.4, 0.5, 0.8, 1]], [0, 0, 1, 1, 1, 0, 0]
        )
        self.assertAlmostEqual(window.weight(0.2), 0.5)
        self.assertAlmostEqual(window.weight(0.65), 0.5)
        self.assertLess(window.weight(0.10001), 1e-7)
        self.assertRaises(ValueError, ContactWindow, 0.5, 0.2, 0.6, 0.8)

    def test_grips_track_transformed_object_in_two_actor_scales(self):
        for actor_scale in (0.82, 1, 1.2):
            for t in np.linspace(0, 1, 40):
                actor = tr(3 * t, 1, -2 * t, ry=t, k=actor_scale)
                prop = actor @ tr(0.61, 1.47, 0.58, ry=t * 0.2)
                grip = Grip((0.02, -0.08, 0.01))
                limb, error = world_grip(actor, prop, grip, (0.78, 0.89, 0), (0.70, 1.73, 0), 1)
                self.assertLess(error, 1e-6)
                self.assertTrue(np.allclose(point(actor, limb.end), point(prop, grip.anchor)))

    def test_unreachable_grip_audits_world_error(self):
        limb, error = world_grip(
            tr(k=0.82), tr(0, 10, 0), Grip((0, 0, 0)), (0, 0, 0), (0.7, 1.73, 0), 1
        )
        self.assertGreater(error, 5)
        self.assertGreater(limb.error, 5)

    def test_two_actors_can_share_a_prop(self):
        prop = tr(0.0, 1.52, 0.18, ry=0.25)
        left = tr(-0.65, 0, -0.35)
        right = tr(0.65, 0, 0.71, ry=np.pi)
        for actor, anchor in [(left, (-0.12, 0, 0)), (right, (0.12, 0, 0))]:
            limb, error = world_grip(actor, prop, Grip(anchor), (0.78, 0.89, 0), (0.7, 1.73, 0), 1)
            self.assertLess(error, 1e-6)
            self.assertTrue(np.allclose(point(actor, limb.end), point(prop, anchor)))

    def test_motion_events_independent_of_fps(self):
        for duration in (0.9, 2, 4):
            footsteps = contact_cues("run", 4, duration)
            self.assertEqual(
                [cue.time - 4 for cue in footsteps],
                [4 + step.end - 4 for step in Gait(3.95, duration).steps()],
            )
            taps = contact_cues("knock", 2, duration)
            for cue, window in zip(taps, KNOCKS, strict=True):
                self.assertAlmostEqual(cue.time, 2 + duration * window.contact)
                self.assertAlmostEqual(window.weight((cue.time - 2) / duration), 1)
            for cue in (*footsteps, *taps):
                self.assertGreater(cue.level, 0)

    def test_contact_staging_at_multiple_rates(self):
        for shot in ("tip", "run", "lot", "receipt", "knock"):
            for fps in (24, 30, 60):
                errors = []
                for index in range(2 * fps):
                    t = index / fps
                    scene = stage(shot, t / 2, t, 2, "motion_v2")
                    errors.extend(getattr(scene, "grip_contacts", []))
                self.assertGreater(len(errors), 0, shot)
                self.assertLess(max(errors), 0.011, shot)

    def test_classic_does_not_enable_grip_tracking(self):
        self.assertFalse(hasattr(stage("tip", 0.5, 1, 2, "classic"), "grip_contacts"))
        self.assertFalse(hasattr(stage("tip", 0.5, 1, 2, "motion_v1"), "grip_contacts"))

    def test_no_handoff_ownership_gap_and_both_actors_held(self):
        from porchlight.art.interaction import transfer_progress

        for u in np.linspace(0, 1, 201):
            travel, donor, receiver = transfer_progress(float(u))
            self.assertGreaterEqual(max(donor, receiver), 1 - 1e-10)
            self.assertTrue(0 <= travel <= 1)
        both = stage("exchange", 0.5, 1.5, 3, "motion_v2")
        self.assertEqual(len(both.grip_contacts), 2)
        self.assertLess(max(both.grip_contacts), 0.011)
        for i in range(121):
            t = i / 120
            scene = stage("exchange", t, t * 3, 3, "motion_v2")
            self.assertGreater(len(scene.grip_contacts), 0)
            self.assertLess(max(scene.grip_contacts), 0.011)
