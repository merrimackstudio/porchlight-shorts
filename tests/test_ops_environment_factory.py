import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.environment_factory import ASSETS, PALETTE, _box, digest, make_plan, verify_plan


class EnvironmentFactoryTest(unittest.TestCase):
    def test_determinism_and_different_seed_geometry(self):
        a = make_plan(10, 4)
        b = make_plan(10, 4)
        c = make_plan(11, 4)
        self.assertEqual(a, b)
        self.assertNotEqual(a["plan_sha256"], c["plan_sha256"])
        self.assertNotEqual(a["buildings"], c["buildings"])
        self.assertEqual(verify_plan(a), a)

    def test_artist_pin_changes_exact_asset_revision(self):
        a = make_plan(3, 4, {"lamp": "v1"})
        b = make_plan(3, 4, {"lamp": "v2"})
        self.assertEqual(a["buildings"], b["buildings"])
        self.assertNotEqual(a["registry"]["lamp"]["spec_sha256"], b["registry"]["lamp"]["spec_sha256"])
        self.assertTrue(
            all(
                c["version"] == "v2" and c["spec_sha256"] == digest(ASSETS["lamp"]["v2"])
                for c in b["casts"]
                if c["asset_id"] == "lamp"
            )
        )
        edited = copy.deepcopy(b)
        edited["casts"][0]["position"][0] += 1
        with self.assertRaisesRegex(ValueError, "changed"):
            verify_plan(edited)
        with self.assertRaisesRegex(ValueError, "unknown asset"):
            make_plan(3, 4, {"lamp": "latest"})

    def test_asset_metric_envelopes_and_materials(self):
        for kinds in ASSETS.values():
            for spec in kinds.values():
                for position, dimensions, material in spec["parts"]:
                    self.assertIn(material, PALETTE)
                    b = _box(position, dimensions)
                    self.assertTrue(
                        all(
                            spec["bounds"][i] - 1e-5 <= b[i]
                            and b[i + 3] <= spec["bounds"][i + 3] + 1e-5
                            for i in range(3)
                        )
                    )

    def test_multiple_seeds_clear_and_unique(self):
        for seed in range(10):
            for count in (2, 4, 8):
                p = make_plan(seed, count, {k: "v2" for k in ASSETS})
                self.assertFalse(p["audit"]["reserved_zone_conflicts"])
                self.assertFalse(p["audit"]["cast_pair_conflicts"])
                self.assertFalse(p["audit"]["cast_structure_conflicts"])
                all_ids = [x["id"] for group in ("blocks", "casts") for x in p[group]]
                self.assertEqual(len(all_ids), len(set(all_ids)))
                self.assertEqual(len(p["doors"]), 2 * count)
                self.assertGreaterEqual(p["street_length_m"], 8.8 * count)

    def test_stairs_connect_actual_landing_and_clearance(self):
        p = make_plan(3, 4)
        s = p["stairs"][0]
        self.assertAlmostEqual(s["riser_m"] * s["steps"], s["top"][2] - s["bottom"][2])
        self.assertAlmostEqual(s["tread_m"] * s["steps"], s["top"][1] - s["bottom"][1])
        self.assertAlmostEqual(s["landing_box"][1], s["top"][1])
        self.assertAlmostEqual(s["landing_box"][5], s["top"][2])
        self.assertGreaterEqual(s["headroom_to_open_ceiling_m"], 2.0)
        self.assertFalse(p["audit"]["reserved_zone_conflicts"])
        stairs = [b for b in p["blocks"] if b["id"].startswith(s["allowed_structure_prefix"])]
        self.assertEqual(len(stairs), 16)
        self.assertAlmostEqual(stairs[-1]["box"][5], s["top"][2])
        self.assertAlmostEqual(stairs[-1]["box"][4], s["landing_box"][1])

    def test_bounded_budget_and_cli(self):
        with self.assertRaisesRegex(ValueError, "budget"):
            make_plan(1, 8, max_parts=100)
        with self.assertRaisesRegex(ValueError, "budget"):
            make_plan(1, 8, max_casts=1)
        out = subprocess.run(
            [
                sys.executable,
                "-m",
                "porchlight.ops.environment_factory",
                "--seed",
                "11",
                "--shops",
                "2",
            ],
            check=True,
            capture_output=True,
        )
        self.assertEqual(json.loads(out.stdout), make_plan(11, 2))

    @unittest.skipUnless(shutil.which("blender"), "Blender 4.x not available")
    def test_native_blender_actual_geometry_and_saved_nodes(self):
        # This is a new generic scene only; no user files or paid services.
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            plan = make_plan(
                1,
                4,
                {
                    "lamp": "v2",
                    "shelf": "v2",
                    "bookcase": "v2",
                    "cafe_table": "v2",
                    "desk": "v2",
                    "silhouette": "v2",
                },
            )
            src = d / "plan.json"
            src.write_text(json.dumps(plan))
            script = (
                Path(__file__).resolve().parents[1]
                / "porchlight"
                / "ops"
                / "blender_environment_factory.py"
            )
            built = d / "native.blend"
            report = d / "report.json"
            cmd = [
                "blender",
                "--background",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python",
                str(script),
                "--",
                "--plan",
                str(src),
                "--output",
                str(built),
                "--report",
                str(report),
            ]
            r = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(report.read_text())
            self.assertEqual(
                data["native_expanded_vertices"], plan["audit"]["estimated_expanded_vertices"]
            )
            self.assertEqual(data["native_expanded_faces"], plan["audit"]["estimated_expanded_faces"])
            self.assertEqual(data["cast_points"], len(plan["casts"]))
            self.assertGreater(data["retained_geometry_nodes_groups"], 4)
            self.assertTrue(built.exists())
            # Confirm saved .blend data really reopens with live (not realized) groups.
            check = """import bpy; hosts=[o for o in bpy.context.scene.objects if o.name.startswith('PR_CAST_')]; assert len(hosts)>4; assert all(any(n.bl_idname=='GeometryNodeInstanceOnPoints' for n in o.modifiers[0].node_group.nodes) and all(n.bl_idname!='GeometryNodeRealizeInstances' for n in o.modifiers[0].node_group.nodes) for o in hosts); assert all(c.asset_data is not None for c in bpy.data.collections if c.name.startswith('PR_ASSET_'))"""
            r = subprocess.run(
                [
                    "blender",
                    "--background",
                    str(built),
                    "--python-exit-code",
                    "1",
                    "--python-expr",
                    check,
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
