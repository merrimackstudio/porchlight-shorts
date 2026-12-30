"""Synthetic explicit director-evidence tests; no rendering or remote calls."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.animation_director import audit, audit_file, file_hash


def fixture():
    """Two consecutive shots of the same action: plant, hold, handoff."""

    def shot(sid, lo, hi, holder, cut):
        return {
            "id": sid,
            "start": lo,
            "end": hi,
            "scene": "market",
            "axis_id": "counter-axis",
            "camera_side": 1,
            "camera_id": sid + "-cam",
            "intent": "Introduce the held parcel" if cut == "open" else "Show its transfer",
            "cut_intent": cut,
            "cut_reason": "Geography" if cut == "open" else "Reveal who gets the parcel",
            "collision_scope": "Synthetic rig and parcel surfaces; test fixture only",
            "rigs": {
                "hero": {
                    "bones": [
                        {"parent": "shoulder", "child": "elbow", "length_m": 0.3, "tolerance_m": 0.01}
                    ],
                    "feet": ["left"],
                    "plant_windows": [{"foot": "left", "support": "floor", "start": lo, "end": hi}],
                    "foot_slip_m": 0.025,
                    "root_speed_mps": 2.0,
                }
            },
            "collision_allowances": [
                {"a": "parcel", "b": holder, "max_depth_m": 0.005, "reason": "intended grip"}
            ],
            "required_contacts": [{"a": "parcel", "b": holder, "max_gap_m": 0.02}],
            "subjects": [
                {
                    "id": "hero",
                    "safe_zone": [0.08, 0.1, 0.82, 0.78],
                    "min_visible_fraction": 0.9,
                    "min_in_zone_fraction": 0.85,
                    "min_screen_area": 0.05,
                    "max_screen_area": 0.5,
                }
            ],
            "ownership_plan": [
                {"prop": "parcel", "holder": holder, "contact_endpoint": holder, "max_gap_m": 0.02}
            ],
        }

    a = shot("establish", 1, 3, "hero.hand", "open")
    b = shot("handoff", 4, 6, "other.hand", "insert")
    b["transfers"] = [
        {
            "prop": "parcel",
            "from": "hero.hand",
            "to": "other.hand",
            "start": 4,
            "end": 4,
            "reason": "Hand-to-hand transfer",
        }
    ]
    rows = []
    for n in range(1, 7):
        sid = "establish" if n <= 3 else "handoff"
        owner = "hero.hand" if n <= 3 else "other.hand"
        x = n * 0.01
        rows.append(
            {
                "frame": n,
                "shot_id": sid,
                "collision_evaluated": True,
                "contacts_evaluated": True,
                "camera": {"id": sid + "-cam", "axis_id": "counter-axis", "side": 1},
                "collisions": [{"a": owner, "b": "parcel", "depth_m": 0.001}],
                "contacts": [{"a": owner, "b": "parcel", "gap_m": 0.002}],
                "rigs": {
                    "hero": {
                        "root_m": [x, 0, 0.85],
                        "joints_m": {"shoulder": [x, 0, 1.3], "elbow": [x + 0.3, 0, 1.3]},
                        "feet": {
                            "left": {
                                "planted": True,
                                "support": "floor",
                                "support_local_m": [0, 0, 0],
                                "support_gap_m": 0.001,
                            }
                        },
                    }
                },
                "subject_boxes": {"hero": {"bbox": [0.3, 0.2, 0.6, 0.7], "visible_fraction": 0.98}},
                "prop_owners": {"parcel": owner},
            }
        )
    return {
        "schema": "plotroar-animation-evidence-v1",
        "exporter": "synthetic-fixture/1",
        "source_sha256": "a" * 64,
        "fps": 24,
        "first_frame": 1,
        "last_frame": 6,
        "shots": [a, b],
        "frames": rows,
    }


class TestAnimationDirector(unittest.TestCase):
    def check(self, result, shot, name, state):
        self.assertEqual(result["shot_reports"][shot]["checks"][name]["status"], state, result)

    def test_valid_full_shot_plan(self):
        result = audit(fixture())
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["frame_coverage_fraction"], 1)
        self.assertEqual(len(result["shot_reports"]), 2)
        self.assertEqual(result["shot_reports"][0]["measurement_coverage_fraction"], 1)
        self.assertFalse(result["artistic_approval"])
        self.assertFalse(result["release_authorized"])

    def test_unexpected_and_excessive_collision(self):
        doc = fixture()
        doc["frames"][1]["collisions"].append({"a": "hero.torso", "b": "wall", "depth_m": 0.2})
        doc["frames"][4]["collisions"][0]["depth_m"] = 0.1
        result = audit(doc)
        self.check(result, 0, "collision", "FAIL")
        self.check(result, 1, "collision", "FAIL")

    def test_allowance_only_per_window(self):
        doc = fixture()
        doc["shots"][0]["collision_allowances"][0]["start"] = 2
        result = audit(doc)
        self.check(result, 0, "collision", "FAIL")
        problems = result["shot_reports"][0]["checks"]["collision"]["examples"]
        self.assertEqual(problems[0]["frame"], 1)

    def test_gap_and_missing_contact_are_distinct_failures(self):
        doc = fixture()
        doc["frames"][0]["contacts"][0]["gap_m"] = 0.3
        doc["frames"][3]["contacts"] = []
        result = audit(doc)
        self.check(result, 0, "contact", "FAIL")
        self.check(result, 1, "contact", "FAIL")
        self.check(result, 0, "prop_ownership", "FAIL")
        self.check(result, 1, "prop_ownership", "FAIL")

    def test_foot_sliding_cross_cut_and_gap(self):
        doc = fixture()
        for i, row in enumerate(doc["frames"]):
            row["rigs"]["hero"]["feet"]["left"]["support_local_m"] = [i * 0.01, 0, 0]
        doc["frames"][1]["rigs"]["hero"]["feet"]["left"]["support_gap_m"] = 0.11
        result = audit(doc)
        self.check(result, 0, "foot_plant", "FAIL")
        self.check(result, 1, "foot_plant", "FAIL")
        self.assertTrue(
            any(
                e["message"] == "Cumulative planted-foot slip" and e["frame"] == 4
                for e in result["shot_reports"][1]["checks"]["foot_plant"]["examples"]
            )
        )

    def test_planted_window_mismatch_and_missing_plant(self):
        doc = fixture()
        doc["frames"][0]["rigs"]["hero"]["feet"]["left"] = {"planted": False}
        result = audit(doc)
        self.check(result, 0, "foot_plant", "FAIL")
        doc = fixture()
        doc["shots"][0]["rigs"]["hero"]["plant_windows"] = []
        self.check(audit(doc), 0, "foot_plant", "WARN")

    def test_limb_length_and_root_jump(self):
        doc = fixture()
        doc["frames"][1]["rigs"]["hero"]["joints_m"]["elbow"] = [3, 0, 1.3]
        doc["frames"][3]["rigs"]["hero"]["root_m"] = [9, 0, 0.85]
        result = audit(doc)
        self.check(result, 0, "limb_integrity", "FAIL")
        self.check(result, 1, "limb_integrity", "FAIL")
        self.check(result, 1, "continuity", "FAIL")

    def test_crop_visibility_and_overzoom(self):
        doc = fixture()
        doc["frames"][1]["subject_boxes"]["hero"] = {
            "bbox": [0.7, 0.3, 1.05, 0.6],
            "visible_fraction": 0.5,
        }
        doc["frames"][4]["subject_boxes"]["hero"] = {
            "bbox": [0.06, 0.12, 0.81, 0.86],
            "visible_fraction": 1.0,
        }
        result = audit(doc)
        self.check(result, 0, "framing", "FAIL")
        self.check(result, 1, "framing", "FAIL")

    def test_camera_mismatch_or_coverage_gap(self):
        doc = fixture()
        doc["frames"][2]["camera"]["id"] = "wrong-camera"
        self.check(audit(doc), 0, "framing", "FAIL")
        doc = fixture()
        del doc["frames"][2]["camera"]
        self.check(audit(doc), 0, "framing", "FAIL")
        doc = fixture()
        del doc["shots"][0]["camera_id"]
        self.check(audit(doc), 0, "framing", "WARN")

    def test_missing_frames_and_claimed_coverage(self):
        doc = fixture()
        del doc["frames"][0]
        doc["frames"][0]["shot_id"] = "handoff"
        result = audit(doc)
        self.check(result, 0, "coverage", "FAIL")
        self.assertAlmostEqual(result["frame_coverage_fraction"], 4 / 6)
        doc = fixture()
        doc["frames"][2]["collision_evaluated"] = False
        self.check(audit(doc), 0, "collision", "FAIL")

    def test_bad_cut_and_undeclared_transfer(self):
        doc = fixture()
        doc["shots"][1]["camera_side"] = -1
        doc["shots"][1]["transfers"] = []
        result = audit(doc)
        self.check(result, 1, "continuity", "FAIL")
        self.check(result, 1, "prop_ownership", "FAIL")
        doc = fixture()
        doc["shots"][1]["cut_intent"] = "axis_reestablish"
        doc["shots"][1]["camera_side"] = -1
        for row in doc["frames"][3:]:
            row["camera"]["side"] = -1
        self.check(audit(doc), 1, "continuity", "PASS")

    def test_declared_handoff_not_observed(self):
        doc = fixture()
        doc["shots"][1]["transfers"][0]["start"] = 5
        doc["shots"][1]["transfers"][0]["end"] = 5
        self.check(audit(doc), 1, "prop_ownership", "FAIL")
        doc = fixture()
        doc["shots"][1]["ownership_plan"][0]["contact_endpoint"] = "unrelated.hand"
        self.assertEqual(audit(doc)["status"], "FAIL")

    def test_malformed_and_rig_coverage(self):
        doc = fixture()
        del doc["frames"][0]["rigs"]["hero"]["joints_m"]["elbow"]
        self.check(audit(doc), 0, "limb_integrity", "FAIL")
        doc = fixture()
        doc["shots"][1]["start"] = 5
        self.assertEqual(audit(doc)["status"], "FAIL")
        doc = fixture()
        doc["frames"].append(copy.deepcopy(doc["frames"][0]))
        self.assertEqual(audit(doc)["status"], "FAIL")
        doc = fixture()
        doc["frames"][0]["collisions"][0]["depth_m"] = float("nan")
        self.assertEqual(audit(doc)["status"], "FAIL")

    def test_source_integrity_and_cli(self):
        with tempfile.TemporaryDirectory(prefix="plotroar-director-") as tmp:
            root = Path(tmp)
            src = root / "fixture-source.txt"
            src.write_text("fixture source")
            doc = fixture()
            doc["source_sha256"] = file_hash(src)
            evidence = root / "evidence.json"
            evidence.write_text(json.dumps(doc))
            self.assertEqual(audit_file(evidence)["status"], "WARN")
            self.assertEqual(audit_file(evidence, source_path=src)["status"], "PASS")
            output = root / "report.json"
            command = [
                sys.executable,
                "-m",
                "porchlight.ops.animation_director",
                str(evidence),
                "--source",
                str(src),
                "--output",
                str(output),
                "--fail-on-warn",
            ]
            proc = subprocess.run(command, text=True, capture_output=True, timeout=20)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), json.loads(output.read_text()))
            src.write_text("changed")
            proc = subprocess.run(command, text=True, capture_output=True, timeout=20)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(json.loads(proc.stdout)["status"], "FAIL")
            self.assertEqual(audit_file(root / "missing.json")["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
