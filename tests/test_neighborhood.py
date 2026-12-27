import unittest

import numpy as np

from porchlight.art.director import stage
from porchlight.art.face import SHAPES
from porchlight.art.motion import STORY_GESTURES, act, gesture_target, solve_limb
from porchlight.art.neighborhood import NEIGHBORHOOD_SHOTS
from porchlight.models import Beat


class NeighborhoodTests(unittest.TestCase):
    def test_footfall_foley_uses_pose_schedule(self):
        from porchlight.art.interaction import contact_cues
        from porchlight.art.motion import STORY_WALKS, Gait

        for shot, dist in STORY_WALKS.items():
            self.assertEqual(
                [cue.time for cue in contact_cues(shot, 1.0, 3.0)],
                [1.0 + step.end for step in Gait(dist, 3.0).steps()],
            )

    def test_gestures_respect_arm_reach(self):
        for name in STORY_GESTURES:
            for side in (-1, 1):
                neutral = (0.78 * side, 0.89, 0)
                self.assertEqual(gesture_target(name, side, 0, neutral), neutral)
                for u in np.linspace(0, 1, 41):
                    hand = gesture_target(name, side, float(u), neutral)
                    limb = solve_limb((0.7 * side, 1.73, 0), hand, 0.43, 0.43, (side, 0, -0.1))
                    self.assertLess(limb.error, 0.011, (name, side, u))

    def test_anticipation_and_settle(self):
        for name in STORY_GESTURES:
            self.assertEqual(act(name, 0, 0).hand, 0)
            self.assertEqual(act(name, 1, 3).hand, 0)
            self.assertTrue(np.isfinite(list(vars(act(name, 0.5, 1.5)).values())).all())
        self.assertGreater(act("search", 0.11, 1).gaze, -1)
        self.assertNotEqual(act("worry", 0.55, 1).brow_slant, act("relief", 0.55, 1).brow_slant)

    def test_new_stages_are_safe_and_planted(self):
        for name in NEIGHBORHOOD_SHOTS:
            for u in np.linspace(0, 1, 25):
                s = stage(name, u, u * 3, 3, "motion_v2")
                a = np.asarray(s.motion_audit["projected"])
                self.assertTrue(
                    (
                        (a[:, 0] >= 0.08) & (a[:, 0] <= 0.84) & (a[:, 1] >= 0.24) & (a[:, 1] <= 0.92)
                    ).all(),
                    name,
                )
                self.assertLess(max(s.motion_contacts, default=0), 0.011, name)
                self.assertGreater(len(s.objects), 100)

    def test_conversation_visible_speaker(self):
        for who in ("nova", "mira"):
            self.assertEqual(Beat(shot="town_ask", line="Did you see it?", speaker=who).speaker, who)
            s = stage("town_ask", 0.5, 1.5, 3, "motion_v2", speaker=who, speech=SHAPES["open"])
            self.assertEqual(s.speaking_actor, who)
        with self.assertRaises(ValueError):
            Beat(shot="town_ask", line="Hello there", speaker="father")

    def test_controls_are_optional(self):
        a = stage("town_search", 0.5, 1.5, 3, "motion_v2", motion_action="search", motion_intensity=0)
        b = stage("town_search", 0.5, 1.5, 3, "motion_v2", motion_action="search", motion_intensity=1)
        self.assertFalse(np.array_equal(a.objects, b.objects))
