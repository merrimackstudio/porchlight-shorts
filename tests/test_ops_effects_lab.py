import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops import effects_lab as m

ROOT = Path(__file__).resolve().parents[1]
BLENDER = shutil.which("blender")


def ground(key, frame=1):
    return {
        "measurement": "evaluated_surface",
        "event_id": key,
        "frame": frame,
        "source_sha256": "a" * 64,
        "support": "floor",
        "point_m": [0, 0, 0],
        "normal": [0, 0, 1],
        "gap_m": 0.001,
    }


def drop():
    return {
        "id": "box",
        "kind": "drop",
        "frame": 1,
        "life_s": 1,
        "center_m": [0, 0, 1],
        "half_extents_m": [0.1, 0.1, 0.2],
        "velocity_mps": [0.1, 0, 0],
    }


class EffectsTests(unittest.TestCase):
    def test_ground_source_binding_and_falloff(self):
        cfg = {
            "fps": 24,
            "frame_count": 25,
            "events": [{"id": "sole", "kind": "footprint", "frame": 1, "life_s": 1}],
            "surface_evidence": [ground("sole")],
        }
        result = m.build_plan(cfg)
        first = result["frames"][0]
        self.assertAlmostEqual(first["effects"][0]["center_m"][2], 0.003)
        power = [r["lights"][0]["power_w"] for r in result["frames"] if r["lights"]]
        self.assertEqual(power, sorted(power, reverse=True))
        self.assertGreater(m.inverse_square(10, 1), m.inverse_square(10, 2))
        cfg["surface_evidence"][0]["source_sha256"] = "missing"
        rejected = m.build_plan(cfg)
        self.assertEqual(len(rejected["unknown_events"]), 1)
        self.assertFalse(rejected["frames"][0]["effects"])

    def test_particle_continuous_occlusion_proxy(self):
        self.assertTrue(
            m.trajectory_hits_box(
                (0, 0, 0), (1, 0, 1), (0, 0, -2), 1, ((0.4, -0.1, 0.2), (0.6, 0.1, 0.3))
            )
        )
        self.assertFalse(
            m.trajectory_hits_box((0, 0, 0), (1, 0, 1), (0, 0, -2), 1, ((0.4, 1, 0.2), (0.6, 2, 0.3)))
        )
        cfg = {
            "fps": 24,
            "frame_count": 18,
            "camera_m": [0, -1, 1],
            "events": [{"id": "dust", "kind": "dust", "frame": 1, "life_s": 0.7}],
            "surface_evidence": [ground("dust")],
            "obstacles": [{"min_m": [-2, -2, -0.1], "max_m": [2, 2, 2]}],
        }
        plan = m.build_plan(cfg)
        self.assertTrue(all(p["suppressed"] for f in plan["frames"] for p in f["particles"]))
        self.assertEqual(plan, m.build_plan(cfg))

    def test_drop_bounce_volume_ground_and_rest_persistence(self):
        e = drop()
        samples = [m.drop_sample(e, n / 240) for n in range(480)]
        self.assertTrue(all(v["bounds_m"][0][2] >= -1e-9 for v in samples))
        self.assertTrue(all(abs(math.prod(v["scale_xyz"]) - 1) < 1e-8 for v in samples))
        self.assertTrue(samples[-1]["resting"])
        self.assertTrue(any(v["scale_xyz"][2] < 0.99 for v in samples))
        r = m.build_plan({"fps": 24, "frame_count": 48, "events": [e]})
        self.assertTrue(r["frames"][-1]["props"][0]["resting"])
        self.assertEqual(r["collision_status"], "UNKNOWN")

    def test_hinge_pivot_and_end_pose(self):
        e = {
            "pivot_m": [1, 2, 3],
            "center_offset_m": [0.5, 0, 0],
            "axis": [0, 0, 1],
            "angle_rad": math.pi / 2,
            "life_s": 1,
            "overshoot_rad": 0.1,
        }
        for n in range(50):
            v = m.hinge_sample(e, n / 50)
            self.assertAlmostEqual(math.dist(v["pivot_m"], v["center_m"]), 0.5)
        self.assertLess(math.dist(m.hinge_sample(e, 2)["center_m"], (1, 2.5, 3)), 1e-7)

    def test_energy_budgets_and_no_false_approval(self):
        cfg = {
            "fps": 24,
            "frame_count": 10,
            "max_active": 1,
            "events": [
                {
                    "id": "low",
                    "kind": "energy",
                    "frame": 1,
                    "life_s": 1,
                    "origin_m": [0, 0, 0],
                    "target_m": [1, 0, 0],
                },
                {
                    "id": "hi",
                    "kind": "energy",
                    "frame": 1,
                    "life_s": 1,
                    "priority": 10,
                    "origin_m": [0, 0, 0],
                    "target_m": [1, 0, 0],
                },
            ],
        }
        r = m.build_plan(cfg)
        self.assertEqual(r["frames"][0]["budget_omissions"], ["low"])
        self.assertEqual(r["frames"][0]["effects"][0]["phase"], "charge")
        self.assertFalse(r["release_authorized"])
        self.assertFalse(r["artistic_approval"])

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "cfg.json"
            out = Path(d) / "out.json"
            cfg.write_text(json.dumps({"fps": 24, "frame_count": 1, "events": []}))
            p = subprocess.run(
                [sys.executable, "-m", "porchlight.ops.effects_lab", str(cfg), "--output", str(out)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(out.read_text())["schema"], m.SCHEMA)


BUILD = """
import bpy,sys
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
s.frame_start=1;s.frame_end=48;s.render.fps=24
def cube(name,loc,dims):
    bpy.ops.mesh.primitive_cube_add(size=1,location=loc)
    ob=bpy.context.object;ob.name=name;ob.dimensions=dims
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
cube("Floor",(0,0,-.05),(8,8,.1))
cube("DropBox",(1,1,1),(.2,.2,.4))
bpy.ops.object.empty_add(location=(0,0,.001))
bpy.context.object.name="Sole"
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


@unittest.skipUnless(BLENDER, "Optional Blender absent")
class BlenderTest(unittest.TestCase):
    def test_evaluated_ground_and_box(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            source = d / "source.blend"
            output = d / "baked.blend"
            report = d / "report.json"
            cfg = d / "cfg.json"
            build = d / "build.py"
            build.write_text(BUILD)
            e = drop()
            e["center_m"] = [1, 1, 1]
            cfg.write_text(
                json.dumps(
                    {
                        "fps": 24,
                        "frame_count": 48,
                        "events": [e, {"id": "step", "kind": "footprint", "frame": 1, "life_s": 0.5}],
                        "surface_map": {"step": {"contact_object": "Sole", "support_object": "Floor"}},
                        "drop_object_map": {"box": "DropBox"},
                        "drop_support_map": {"box": "Floor"},
                    }
                )
            )

            def run(*a):
                p = subprocess.run(
                    [
                        BLENDER,
                        "-b",
                        "--disable-autoexec",
                        "--python-exit-code",
                        "1",
                        "-t",
                        "2",
                        *map(str, a),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

            run("-P", build, "--", source)
            sha = hashlib.sha256(source.read_bytes()).hexdigest()
            run(
                source,
                "-P",
                ROOT / "tools/blender_effects_lab.py",
                "--",
                "--config",
                cfg,
                "--output",
                output,
                "--report",
                report,
            )
            r = json.loads(report.read_text())
            self.assertEqual(r["source_sha256"], sha)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), sha)
            self.assertEqual(r["surface_evidence"][0]["support"], "Floor")
            self.assertAlmostEqual(r["surface_evidence"][0]["gap_m"], 0.001, places=5)
            self.assertEqual(len(r["footprints"]), 12)
            self.assertEqual(len(r["drop_checks"]), 48)
            self.assertTrue(all(x["status"] == "PASS" for x in r["footprints"]))
            self.assertTrue(all(x["status"] == "PASS" for x in r["drop_checks"]))
            self.assertTrue(all(x["named_support_under_corners"] for x in r["drop_checks"]))
            self.assertGreater(
                r["footprints"][0]["evaluated_light_w"], r["footprints"][-1]["evaluated_light_w"]
            )
            self.assertEqual(r["collision_status"], "UNKNOWN")
            self.assertFalse(r["release_authorized"])


if __name__ == "__main__":
    unittest.main()
