import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.cinematography_lab import basis, plan_cinematography, projection_box, segment_hits


def fixture():
    return {
        "units": "m",
        "fps": 24,
        "aspect": 9 / 16,
        "rooms": [
            {
                "id": "cafe",
                "box": [0, 0, 0, 14, 12, 3.5],
                "axis": [[5, 6], [8, 6]],
                "initial_axis_side": 1,
            }
        ],
        "objects": [
            {
                "id": "speaker",
                "room": "cafe",
                "box": [4.7, 5.7, 0, 5.4, 6.3, 1.8],
                "camera_blocker": False,
            },
            {
                "id": "listener",
                "room": "cafe",
                "box": [7.7, 5.7, 0, 8.4, 6.3, 1.7],
                "camera_blocker": False,
            },
            {
                "id": "receipt",
                "room": "cafe",
                "box": [6.26, 5.88, 0.9, 6.44, 6.12, 0.91],
                "camera_blocker": False,
            },
        ],
        "beats": [
            {
                "id": "wide",
                "room": "cafe",
                "kind": "establish",
                "duration_frames": 72,
                "focus": ["speaker", "listener"],
                "intent": "Establish the opposing actors in the cafe.",
            },
            {
                "id": "ask",
                "room": "cafe",
                "kind": "dialogue",
                "duration_frames": 48,
                "focus": ["speaker"],
                "eyeline": ["speaker", "listener"],
                "intent": "The speaker asks about the charge.",
            },
            {
                "id": "proof",
                "room": "cafe",
                "kind": "reveal",
                "duration_frames": 60,
                "focus": ["speaker"],
                "evidence": ["receipt"],
                "reaction_target": "listener",
                "intent": "Isolate the receipt as evidence, then catch the reaction.",
            },
            {
                "id": "move",
                "room": "cafe",
                "kind": "action",
                "duration_frames": 48,
                "focus": ["speaker", "listener"],
                "intent": "Track the walk toward the listener.",
                "movement": {"start": [5, 6, 1], "end": [8, 6, 1], "screen_direction": "left"},
            },
        ],
    }


class TestCinematography(unittest.TestCase):
    def test_exact_frame_budget_and_motivated_coverage(self):
        r = plan_cinematography(fixture())
        self.assertEqual(r["status"], "PASS", r["issues"])
        self.assertEqual(r["total_frames"], 228)
        self.assertEqual(r["shot_count"], 5)
        self.assertEqual(
            [s["kind"] for s in r["shots"]], ["establish", "dialogue", "reveal", "reaction", "action"]
        )
        self.assertEqual(r["shots"][2]["focus"], ["receipt"])
        self.assertEqual(r["shots"][2]["evidence_present_in_target_geometry"], ["receipt"])
        self.assertEqual(r["shots"][3]["focus"], ["listener"])
        self.assertEqual(r["shots"][4]["camera"]["planned_screen_motion"]["screen_direction"], "left")
        self.assertTrue(r["shots"][1]["eyeline"]["actual_eye_orientation_unmeasured"])
        for i, s in enumerate(r["shots"]):
            self.assertEqual(s["camera"]["axis_side"], 1)
            self.assertGreaterEqual(min(s["camera"]["target_safe_fractions"].values()), 0.92)
            self.assertEqual(s["end_frame"] - s["start_frame"] + 1, s["duration_frames"])
            if i:
                self.assertEqual(s["start_frame"], r["shots"][i - 1]["end_frame"] + 1)

    def test_opposite_screen_direction_is_not_silently_flipped(self):
        p = fixture()
        p["beats"][-1]["movement"]["screen_direction"] = "right"
        r = plan_cinematography(p)
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["shots"][-1]["status"], "UNPLANNED")
        self.assertTrue(any(x["code"] == "NO_FEASIBLE_CAMERA" for x in r["issues"]))

    def test_impossible_camera_with_blocker_is_unplanned(self):
        p = fixture()
        # Occupies the full permitted side of actor axis; no safe placement.
        p["objects"].append(
            {
                "id": "solid-wall",
                "room": "cafe",
                "box": [0, 6.5, 0, 14, 12, 3.5],
                "camera_blocker": True,
            }
        )
        r = plan_cinematography(p)
        self.assertEqual(r["status"], "FAIL")

    def test_missing_data_explicit_warnings(self):
        p = fixture()
        del p["rooms"][0]["axis"]
        del p["beats"][1]["eyeline"]
        del p["beats"][-1]["movement"]
        del p["objects"][0]["camera_blocker"]
        r = plan_cinematography(p)
        codes = {i["code"] for i in r["issues"]}
        self.assertTrue(
            {
                "AXIS_UNMEASURED",
                "CAMERA_BLOCKER_STATUS_UNKNOWN",
                "DIALOGUE_EYELINE_UNDECLARED",
                "ACTION_MOTION_UNMEASURED",
            }
            <= codes
        )
        self.assertNotEqual(r["status"], "PASS")

    def test_lens_projection_and_ray(self):
        pos = (0, 0, 1)
        axes = basis(pos, (0, 5, 1))
        r = projection_box((-1, 4, 0, 1, 6, 2), pos, axes, 12, 24, 1)
        self.assertAlmostEqual(r[0], 0.375)
        self.assertAlmostEqual(r[2], 0.625)
        self.assertIsNone(projection_box((-1, -1, 0, 1, 1, 2), pos, axes, 12, 24, 1))
        self.assertTrue(segment_hits((0, 0, 0), (4, 0, 0), (1, -1, -1, 2, 1, 1)))
        self.assertFalse(segment_hits((0, 0, 0), (4, 0, 0), (1, 1, -1, 2, 2, 1)))

    def test_cli_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "plan.json"
            src.write_text(json.dumps(fixture()))
            r = subprocess.run(
                [sys.executable, "-m", "porchlight.ops.cinematography_lab", str(src)],
                check=True,
                capture_output=True,
            )
            data = json.loads(r.stdout)
            self.assertEqual(data["input_sha256"], hashlib.sha256(src.read_bytes()).hexdigest())
            self.assertEqual(data["planned_shots"], 5)

    def test_invalid_ref_duplicate_and_axis_reset(self):
        p = fixture()
        p["beats"][0]["focus"] = ["speaker", "missing"]
        with self.assertRaises(ValueError):
            plan_cinematography(p)
        p = fixture()
        p["beats"][1]["reset_axis"] = True
        self.assertIn(
            "AXIS_RESET_REQUIRES_ESTABLISH_OR_TRANSITION",
            {i["code"] for i in plan_cinematography(p)["issues"]},
        )
        p = fixture()
        p["beats"][1]["duration_frames"] = 1
        with self.assertRaises(ValueError):
            plan_cinematography(p)


if __name__ == "__main__":
    unittest.main()
