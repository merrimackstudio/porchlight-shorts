import unittest
from unittest.mock import patch

import numpy as np
from pydantic import ValidationError

from porchlight.art.cast import actor as real_actor
from porchlight.art.director import stage
from porchlight.art.face import SHAPES, sample, shape
from porchlight.models import Beat, Scene

CUES = [
    {"phone": "M", "start": 0.2, "end": 0.35},
    {"phone": "AA1", "start": 0.35, "end": 0.55},
    {"phone": "F", "start": 0.65, "end": 0.8},
]


class FaceTests(unittest.TestCase):
    def test_phonetic_targets(self):
        self.assertEqual(shape("M"), SHAPES["closed"])
        self.assertEqual(shape("AA1"), SHAPES["open"])
        self.assertEqual(shape("UW"), SHAPES["round"])
        self.assertEqual(shape("F"), SHAPES["bite"])
        self.assertEqual(shape("TH"), SHAPES["tongue"])
        self.assertEqual(shape("IY"), SHAPES["wide"])

    def test_pause_and_bilabial(self):
        for t in (0, 0.1, 0.6, 0.9, 10):
            self.assertEqual(sample(CUES, t), SHAPES["rest"])
        self.assertEqual(sample(CUES, 0.27), SHAPES["closed"])
        self.assertEqual(sample(CUES, 0.45), SHAPES["open"])
        self.assertEqual(sample(CUES, 0.73), SHAPES["bite"])

    def test_continuous_stateless_boundaries(self):
        for t in (0.2, 0.35, 0.55, 0.65, 0.8):
            a = sample(CUES, t - 1e-7)
            b = sample(CUES, t + 1e-7)
            for axis in ("width", "opening", "teeth", "tongue"):
                self.assertAlmostEqual(getattr(a, axis), getattr(b, axis), places=6)
        for fps in (24, 30, 60):
            poses = [sample(CUES, i / fps) for i in range(fps)]
            self.assertTrue(all(p.width > 0 and p.opening > 0 for p in poses))
            self.assertEqual(
                poses, list(reversed([sample(CUES, i / fps) for i in reversed(range(fps))]))
            )

    def test_scene_contract(self):
        with self.assertRaises(ValidationError):
            Beat(shot="town", line="Hello there", speaker="mira")
        base = dict(shot="exchange", line="Hello there", start=0, end=1, words=[], direction="Exchange")
        with self.assertRaises(ValidationError):
            Scene(**base, speaker="pip")
        with self.assertRaises(ValidationError):
            Scene(**base, phones=CUES)
        with self.assertRaises(ValidationError):
            Scene(**base, speaker="mira", phones=list(reversed(CUES)))
        self.assertEqual(Scene(**base, speaker="pip", phones=CUES).speaker, "pip")

    def test_only_named_actor_receives_speech(self):
        for speaker in ("mira", "pip", "narrator"):
            observed = []

            def capture(s, p, t, **kw):
                observed.append(("pip" if kw.get("pip") else "mira", kw.get("speech")))
                return real_actor(s, p, t, **kw)

            with patch("porchlight.art.director.actor", capture):
                shot = stage(
                    "exchange",
                    0.45,
                    0.45,
                    1,
                    "motion_v2",
                    speaker=speaker,
                    speech=sample(CUES, 0.45) if speaker != "narrator" else None,
                )
            self.assertEqual(len(observed), 2)
            self.assertEqual(
                [a for a, pose in observed if pose is not None],
                [] if speaker == "narrator" else [speaker],
            )
            self.assertLess(max(shot.grip_contacts), 0.011)

    def test_visible_geometry_changes(self):
        a = stage("exchange", 0.45, 0.45, 1, "motion_v2", speaker="pip", speech=SHAPES["closed"])
        b = stage("exchange", 0.45, 0.45, 1, "motion_v2", speaker="pip", speech=SHAPES["open"])
        self.assertFalse(np.array_equal(np.asarray(a.objects), np.asarray(b.objects)))
