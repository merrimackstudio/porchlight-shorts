import copy
import unittest

from porchlight.art.animator_curves import AnimatorCurves


def fixture():
    return {
        "format": "face-curves/1",
        "qa": {"ok": True},
        "fps": 60,
        "frames": 4,
        "lead_in": 1 / 60,
        "duration": 2 / 60,
        "shape_curves": ["jawOpen"],
        "angle_curves": ["headYaw"],
        "curves": {"jawOpen": [0, 0.2, 0.6, 0], "headYaw": [0, -2, 4, 0]},
    }


class AnimatorCurvesTest(unittest.TestCase):
    def test_audio_origin(self):
        self.assertAlmostEqual(AnimatorCurves.from_record(fixture()).sample(0)["jawOpen"], 0.2)

    def test_interpolation(self):
        self.assertAlmostEqual(AnimatorCurves.from_record(fixture()).sample(0.5 / 60)["jawOpen"], 0.4)

    def test_neutral_outside(self):
        self.assertEqual(
            AnimatorCurves.from_record(fixture()).sample(3), {"jawOpen": 0.0, "headYaw": 0.0}
        )

    def test_bad_qa(self):
        x = fixture()
        x["qa"]["ok"] = False
        with self.assertRaises(ValueError):
            AnimatorCurves.from_record(x)

    def test_invalid_values(self):
        for val in (float("nan"), -1, 2):
            x = copy.deepcopy(fixture())
            x["curves"]["jawOpen"][0] = val
            with self.assertRaises(ValueError):
                AnimatorCurves.from_record(x)

    def test_bad_lengths(self):
        x = fixture()
        x["curves"]["headYaw"].pop()
        with self.assertRaises(ValueError):
            AnimatorCurves.from_record(x)
