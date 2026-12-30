import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.lighting_compositing import (
    LightingError,
    compare_png,
    demo_plan,
    digest,
    exr_channel_metrics,
    exr_header,
    srgb_to_linear,
    validate_plan,
)


class LightingPlanTests(unittest.TestCase):
    def test_color_conversion_scene_linear(self):
        self.assertEqual(srgb_to_linear("#000000"), [0, 0, 0])
        self.assertEqual(srgb_to_linear("#FFFFFF"), [1, 1, 1])
        self.assertAlmostEqual(srgb_to_linear("#808080")[0], 0.2158605)
        data = validate_plan(demo_plan())
        self.assertEqual(data["color_contract"]["view_transform"], "AgX")
        self.assertFalse(data["grain"])
        self.assertEqual(data["warnings"], [])
        self.assertTrue(data["review_only"])

    def test_fail_closed_color_and_grain(self):
        p = demo_plan()
        p["color_contract"]["view_transform"] = "Standard"
        with self.assertRaisesRegex(LightingError, "OCIO"):
            validate_plan(p)
        p = demo_plan()
        p["grain"] = True
        with self.assertRaisesRegex(LightingError, "grain"):
            validate_plan(p)

    def test_continuity_key_direction_power_palette_exposure(self):
        p = copy.deepcopy(demo_plan())
        p["shots"][1] = copy.deepcopy(p["shots"][1])
        s = p["shots"][1]
        s["exposure"] = 1.2
        s["lights"]["key"]["position"] = [3, 4, 5]
        s["lights"]["key"]["power_w"] = 30
        s["lights"]["key"]["palette_color"] = "fill"
        codes = {w["code"] for w in validate_plan(p)["warnings"]}
        self.assertTrue(
            {
                "key_direction_continuity",
                "key_energy_continuity",
                "palette_continuity",
                "exposure_continuity",
            }
            <= codes
        )

    def test_budget_passes_and_glare_limits(self):
        p = demo_plan()
        p["render"].update(width=1280, height=1280, samples=96)
        with self.assertRaisesRegex(LightingError, "budget"):
            validate_plan(p)
        p = demo_plan()
        p["render"]["passes"] = ["depth"]
        with self.assertRaisesRegex(LightingError, "beauty"):
            validate_plan(p)
        p = demo_plan()
        p["shots"][0]["glare"]["mix"] = 0.5
        with self.assertRaisesRegex(LightingError, "glare mix"):
            validate_plan(p)

    def test_safe_ids_duplicate_and_motivated_lights(self):
        p = demo_plan()
        p["shots"][0]["shot_id"] = "../x"
        with self.assertRaisesRegex(LightingError, "safe identifier"):
            validate_plan(p)
        p = demo_plan()
        p["shots"][1]["shot_id"] = p["shots"][0]["shot_id"]
        with self.assertRaisesRegex(LightingError, "duplicate"):
            validate_plan(p)
        p = demo_plan()
        p["shots"][0]["lights"]["rim"]["motivation"] = ""
        with self.assertRaisesRegex(LightingError, "motivation"):
            validate_plan(p)

    @unittest.skipUnless(shutil.which("blender"), "native Blender integration unavailable")
    def test_native_two_shots_and_source_preservation(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            script = p / "exercise.py"
            out = p / "demo"
            copyout = p / "copy"
            script.write_text(
                f"""import sys,json\nsys.path.insert(0,{str(root / "tools")!r})\nsys.path.insert(0,{str(root)!r})\nfrom blender_lighting_compositing import run\nfrom porchlight.ops.lighting_compositing import demo_plan\nplan=demo_plan();plan['render'].update(width=96,height=128,samples=8)\nr=run(plan,{str(out)!r})\nplan['shots']=plan['shots'][:1];plan['shots'][0]['shot_id']='source_copy';plan['render'].update(multilayer_exr=False,samples=4)\nr2=run(plan,{str(copyout)!r},{str(out / "wide/review.blend")!r},True,True)\nassert r2['source_unchanged']\nprint('NATIVE_LIGHTING_QA_OK')\n"""
            )
            run = subprocess.run(
                [
                    "blender",
                    "-b",
                    "--factory-startup",
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(script),
                ],
                capture_output=True,
                text=True,
                timeout=180,
            )
            self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-2500:])
            self.assertIn("NATIVE_LIGHTING_QA_OK", run.stdout)
            report = json.loads((out / "report.json").read_text())
            self.assertEqual(len(report["shots"]), 2)
            self.assertEqual(report["warnings"], [])
            for shot in report["shots"]:
                self.assertEqual(shot["native"]["view_transform"], "AgX")
                self.assertEqual(shot["native"]["grain_nodes"], 0)
                self.assertGreater(shot["grade_mean_abs_rgb_delta"], 0.001)
                exr = out / shot["shot_id"] / shot["multilayer_exr"]["file"]
                hdr = exr_header(exr)
                self.assertEqual((hdr["width"], hdr["height"]), (96, 128))
                self.assertEqual(len(hdr["channels"]), 24)
                metrics = exr_channel_metrics(exr, ["beauty.R", "diffuse_direct.R", "emission.R"])
                self.assertEqual(metrics["beauty.R"]["finite_fraction"], 1)
                self.assertGreater(metrics["diffuse_direct.R"]["nonzero_fraction"], 0.5)
                self.assertGreater(metrics["emission.R"]["max"], 1)
                self.assertNotEqual(metrics["diffuse_direct.R"]["mean"], metrics["beauty.R"]["mean"])
                self.assertGreater(
                    compare_png(
                        out / shot["shot_id"] / "graded.png",
                        out / shot["shot_id"] / "raw-control-0001.png",
                    ),
                    0.001,
                )
            src = json.loads((copyout / "report.json").read_text())
            self.assertTrue(src["source_unchanged"])
            self.assertEqual(src["source_sha256_before"], digest(out / "wide/review.blend"))
            self.assertEqual(src["shots"][0]["multilayer_exr"], [])


if __name__ == "__main__":
    unittest.main()
