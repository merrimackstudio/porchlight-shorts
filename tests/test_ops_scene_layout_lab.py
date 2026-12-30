from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.scene_layout_lab import (
    TEMPLATES,
    audit,
    clearance_hits,
    make_template,
    projected_rect,
    union_area,
)


class SceneLayoutTest(unittest.TestCase):
    def codes(self, plan):
        return {r["code"] for r in audit(plan)["issues"]}

    def test_original_starter_templates_pass_static_layout_checks(self):
        for kind in TEMPLATES:
            plan = make_template(kind)
            result = audit(plan)
            self.assertEqual(result["status"], "PASS", (kind, result["issues"]))
            ms = result["measurements"]
            self.assertTrue(ms["doors"]["passage"]["clear"])
            self.assertTrue(ms["paths"]["walk-through"]["clear"])
            self.assertTrue(all(a["clear"] for a in ms["aisles"].values()))
            self.assertGreaterEqual(ms["shots"]["establish"]["projected_box_union_fraction"], 0.12)
            self.assertTrue(ms["shots"]["establish"]["occlusion_unmeasured"])

    def test_door_narrow_blocked_and_path_wrong_wall(self):
        p = make_template("supermarket")
        p["doors"][0]["span"] = [3.4, 3.8]
        self.assertIn("DOOR_TOO_NARROW", self.codes(p))
        self.assertIn("PATH_ROOM_TRANSITION_INVALID", self.codes(p))
        p = make_template("office")
        p["props"].append(
            {
                "id": "misplaced",
                "room": "main",
                "category": "table",
                "box": [8.4, 3.2, 0, 8.9, 4, 1],
                "obstacle": True,
                "support": "floor",
                "asset_id": "block",
                "expected_dimensions_m": [0.5, 0.8, 1],
            }
        )
        codes = self.codes(p)
        self.assertIn("DOOR_APPROACH_BLOCKED", codes)
        self.assertIn("PATH_CLEARANCE_COLLISION", codes)
        self.assertIn("AISLE_BLOCKED", codes)

    def test_aisle_width_and_wall_crossing(self):
        p = make_template("office")
        p["aisles"][0]["rect"] = [0, 3.5, 9, 4.0]
        p["paths"][0]["points"][2]["xyz"][1] = 5.8
        self.assertIn("AISLE_TOO_NARROW", self.codes(p))
        self.assertIn("PATH_ROOM_TRANSITION_INVALID", self.codes(p))

    def test_continuous_segment_detects_tunneling(self):
        self.assertTrue(clearance_hits([0, 1], [10, 1], [4, 1.15, 4.1, 1.2], 0.2))
        self.assertFalse(clearance_hits([0, 1], [10, 1], [4, 1.35, 4.1, 1.4], 0.2))
        p = make_template("supermarket")
        p["props"].append(
            {
                "id": "tiny",
                "room": "main",
                "category": "display",
                "box": [5, 3.5, 0, 5.1, 3.7, 1],
                "obstacle": True,
                "support": "floor",
                "asset_id": "tiny",
                "expected_dimensions_m": [0.1, 0.2, 1],
            }
        )
        self.assertIn("PATH_CLEARANCE_COLLISION", self.codes(p))

    def test_prop_support_size_anchor_and_intersection(self):
        p = make_template("apartment")
        tv = next(x for x in p["props"] if x["id"] == "tv")
        tv["box"][2] = 0.5
        tv["anchors"] = {"plug": [99, 99, 99]}
        self.assertTrue(
            {
                "PROP_VOLUME_OVERLAP",
                "PROP_SUPPORT_MISMATCH",
                "PROP_DIMENSION_MISMATCH",
                "ANCHOR_OUTSIDE_PROP",
            }
            <= self.codes(p)
        )
        p = make_template("office")
        p["anchor_bindings"] = [
            {"a": ["desk-1", "work-surface"], "b": ["desk-2", "work-surface"], "tolerance_m": 0.01}
        ]
        self.assertIn("ANCHOR_BINDING_GAP", self.codes(p))

    def stair_plan(self):
        return {
            "units": "m",
            "rooms": [
                {"id": "lower", "box": [0, 0, 0, 8, 5, 3]},
                {"id": "upper", "box": [0, 0, 3, 8, 5, 6]},
            ],
            "props": [],
            "stairs": [
                {
                    "id": "flight",
                    "rooms": ["lower", "upper"],
                    "bottom": [1, 2.5, 0],
                    "top": [5.5, 2.5, 3],
                    "width_m": 1.1,
                    "steps": 17,
                    "headroom_m": 2.1,
                }
            ],
            "paths": [
                {
                    "id": "up",
                    "radius_m": 0.4,
                    "height_m": 1.8,
                    "points": [
                        {"room": "lower", "xyz": [1, 2.5, 0]},
                        {"room": "upper", "xyz": [5.5, 2.5, 3]},
                    ],
                }
            ],
        }

    def test_stair_genuine_destination_and_step_geometry(self):
        p = self.stair_plan()
        r = audit(p)
        self.assertTrue(r["measurements"]["stairs"]["flight"]["clear"])
        self.assertTrue(r["measurements"]["paths"]["up"]["clear"])
        self.assertNotEqual(r["status"], "FAIL")
        p["stairs"][0]["top"] = [9, 2.5, 3]
        codes = self.codes(p)
        self.assertIn("STAIR_NOT_CONNECTED_TO_FLOORS", codes)
        self.assertIn("STAIR_FOOTPRINT_UNSUPPORTED", codes)
        self.assertIn("PATH_ROOM_TRANSITION_INVALID", codes)
        p = self.stair_plan()
        p["stairs"][0]["steps"] = 4
        self.assertIn("STAIR_GEOMETRY_IMPLAUSIBLE", self.codes(p))

    def test_projection_depth_and_occupancy(self):
        camera = {"position": [0, 0, 1], "target": [0, 5, 1], "vertical_fov_deg": 90, "aspect": 1}
        r, d0, d1 = projected_rect([-1, 4, 0, 1, 6, 2], camera)
        self.assertAlmostEqual(r[0], 0.375)
        self.assertAlmostEqual(r[2], 0.625)
        self.assertEqual((d0, d1), (4, 6))
        self.assertEqual(projected_rect([-1, -4, 0, 1, -2, 2], camera), (None, None, None))
        self.assertAlmostEqual(union_area([(0, 0, 0.5, 0.5), (0.25, 0.25, 0.75, 0.75)]), 0.4375)
        p = make_template("supermarket")
        p["shots"][0]["camera"]["position"] = [-100, -100, 1]
        self.assertIn("SHOT_CAMERA_OUTSIDE_DECLARED_ROOM", self.codes(p))

    def test_missing_and_invalid_metadata_not_silent_pass(self):
        p = make_template("office")
        del p["props"][0]["asset_id"]
        del p["props"][1]["expected_dimensions_m"]
        self.assertTrue({"PROP_ASSET_UNKNOWN", "PROP_DIMENSIONS_UNVERIFIED"} <= self.codes(p))
        p = make_template("office")
        p["props"][0]["box"][1] = float("nan")
        with self.assertRaises(ValueError):
            audit(p)
        p = make_template("office")
        p["props"].append(p["props"][0])
        with self.assertRaisesRegex(ValueError, "duplicate identifier"):
            audit(p)

    def test_cli_actual_json_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "plan.json"
            base = [sys.executable, "-m", "porchlight.ops.scene_layout_lab"]
            result = subprocess.run(base + ["template", "supermarket"], check=True, capture_output=True)
            dest.write_bytes(result.stdout)
            a = subprocess.run(base + ["audit", str(dest)], check=True, capture_output=True)
            report = json.loads(a.stdout)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["input_sha256"], hashlib.sha256(dest.read_bytes()).hexdigest())
            p = json.loads(dest.read_text())
            p["doors"][0]["span"] = [3.2, 3.3]
            dest.write_text(json.dumps(p))
            failure = subprocess.run(base + ["audit", str(dest)], capture_output=True)
            self.assertEqual(failure.returncode, 2)
            self.assertEqual(json.loads(failure.stdout)["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
