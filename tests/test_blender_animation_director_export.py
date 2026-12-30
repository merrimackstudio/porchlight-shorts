"""Integration tests run real Blender when installed; never use production scenes."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from porchlight.ops import animation_director

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/blender_animation_director_export.py"
BLENDER = shutil.which("blender")

BUILD = """
import bpy, sys
from mathutils import Vector
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
s.frame_start=1
s.frame_end=3
s.render.fps=24
s.render.resolution_x=1080
s.render.resolution_y=1920

def cube(name, pos, dims):
    bpy.ops.mesh.primitive_cube_add(size=1,location=pos)
    ob=bpy.context.object
    ob.name=name
    ob.dimensions=dims
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    return ob

hero=cube('HeroMesh',(0,0,.5),(.7,.5,1))
floor=cube('Floor',(0,0,-.1),(8,8,.2))
far=cube('Far',(3,0,.5),(.4,.4,.4))
bpy.ops.object.empty_add(location=(.35,0,.5))
hand=bpy.context.object
hand.name='Hand'
prop=cube('Prop',(.45,0,.5),(.2,.1,.1))
prop.parent=hand
prop.location=(.1,0,0)
bpy.ops.object.empty_add(location=(0,0,0))
foot=bpy.context.object
foot.name='Foot'
foot['planted']=1
bpy.ops.object.armature_add(location=(0,0,0))
rig=bpy.context.object
rig.name='Rig'
bpy.ops.object.empty_add(location=(-1,0,0))
bpy.context.object.name='AxisA'
bpy.ops.object.empty_add(location=(1,0,0))
bpy.context.object.name='AxisB'
bpy.ops.object.camera_add(location=(0,-5,1.2))
cam=bpy.context.object
cam.name='Cam'
cam.rotation_euler=(Vector((0,0,.5))-cam.location).to_track_quat('-Z','Y').to_euler()
cam.data.type='ORTHO'
cam.data.ortho_scale=4
s.camera=cam
# Actual evaluated transform changes: collision probe enters hero frame 3.
far.location=(3,0,.5); far.keyframe_insert(data_path='location',frame=1)
far.location=(3,0,.5); far.keyframe_insert(data_path='location',frame=2)
far.location=(0,0,.5); far.keyframe_insert(data_path='location',frame=3)
# Actual foot slips across ground by 10 cm.
foot.location=(0,0,0); foot.keyframe_insert(data_path='location',frame=1)
foot.location=(0,0,0); foot.keyframe_insert(data_path='location',frame=2)
foot.location=(.1,0,0); foot.keyframe_insert(data_path='location',frame=3)
s.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


def contract():
    return {
        "scene": "Scene",
        "axes": {"stage": {"a": {"object": "AxisA"}, "b": {"object": "AxisB"}}},
        "subjects": {"hero": ["HeroMesh"]},
        "collision_pairs": {"open": [{"a": "hero", "b": "far", "mesh_a": "HeroMesh", "mesh_b": "Far"}]},
        "contact_pairs": {
            "open": [{"a": "parcel", "b": "hero.hand", "point": {"object": "Hand"}, "mesh": "Prop"}]
        },
        "rigs": {
            "hero": {
                "root": {"object": "Rig"},
                "joints": {
                    "hip": {"object": "Rig", "bone": "Bone", "endpoint": "head"},
                    "head": {"object": "Rig", "bone": "Bone", "endpoint": "tail"},
                },
                "feet": {
                    "left": {
                        "point": {"object": "Foot"},
                        "support": "Floor",
                        "support_id": "floor",
                        "state_object": "Foot",
                        "planted_property": "planted",
                    }
                },
            }
        },
        "prop_owners": {
            "parcel": {"object": "Prop", "method": "parent", "parent_map": {"Hand": "hero.hand"}}
        },
        "shots": [
            {
                "id": "open",
                "start": 1,
                "end": 3,
                "scene": "stage",
                "camera_id": "Cam",
                "axis_id": "stage",
                "camera_side": -1,
                "intent": "Fixture camera establishes hero",
                "cut_intent": "open",
                "cut_reason": "Opening scene",
                "collision_scope": "Evaluated HeroMesh and Far bounds; overlap unresolved",
                "rigs": {
                    "hero": {
                        "bones": [
                            {"parent": "hip", "child": "head", "length_m": 1, "tolerance_m": 0.01}
                        ],
                        "feet": ["left"],
                        "plant_windows": [{"foot": "left", "support": "floor"}],
                        "foot_slip_m": 0.025,
                        "foot_support_gap_m": 0.015,
                    }
                },
                "required_contacts": [{"a": "parcel", "b": "hero.hand", "max_gap_m": 0.01}],
                "subjects": [
                    {
                        "id": "hero",
                        "safe_zone": [0, 0, 1, 1],
                        "min_visible_fraction": 0.8,
                        "min_screen_area": 0.01,
                        "max_screen_area": 0.5,
                    }
                ],
                "ownership_plan": [
                    {
                        "prop": "parcel",
                        "holder": "hero.hand",
                        "contact_endpoint": "hero.hand",
                        "max_gap_m": 0.01,
                    }
                ],
                "collision_allowances": [],
                "transfers": [],
            }
        ],
    }


@unittest.skipUnless(BLENDER, "Blender not installed; real geometry integration unavailable")
class ExporterTest(unittest.TestCase):
    def test_evaluated_frames_and_director_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            source, cfg, dest, builder = (
                d / n for n in ("fixture.blend", "contract.json", "evidence.json", "build.py")
            )
            builder.write_text(BUILD)
            cfg.write_text(json.dumps(contract()))

            def run(*args):
                proc = subprocess.run(
                    [BLENDER, "-b", "--disable-autoexec", "--python-exit-code", "1", *map(str, args)],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            run("-t", "2", "-P", builder, "--", source)
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            run("-t", "2", source, "-P", TOOL, "--", "--contract", cfg, "--output", dest)
            e = json.loads(dest.read_text())
            self.assertEqual(before, e["source_sha256"])
            self.assertEqual(before, hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertEqual([x["frame"] for x in e["frames"]], [1, 2, 3])
            a, b, c = e["frames"]
            self.assertEqual(a["camera"], {"id": "Cam", "axis_id": "stage", "side": -1})
            self.assertTrue(a["collision_evaluated"])
            self.assertTrue(b["collision_evaluated"])
            self.assertFalse(c["collision_evaluated"])
            self.assertTrue(any("penetration" in u["reason"] for u in c["unknown_measurements"]))
            self.assertEqual(a["prop_owners"]["parcel"], "hero.hand")
            self.assertLess(a["contacts"][0]["gap_m"], 1e-6)
            self.assertGreater(a["subject_boxes"]["hero"]["visibility_sample_count"], 0)
            self.assertGreaterEqual(a["subject_boxes"]["hero"]["visible_fraction"], 0.8)
            self.assertAlmostEqual(
                c["rigs"]["hero"]["feet"]["left"]["support_local_m"][0], 0.1, places=5
            )
            self.assertAlmostEqual(a["rigs"]["hero"]["joints_m"]["head"][2], 1, places=5)
            report = animation_director.audit(e)
            self.assertEqual(report["status"], "FAIL")
            # Unknown collision and actual slipping are separate observed failure conditions.
            checks = report["shot_reports"][0]["checks"]
            self.assertEqual(checks["collision"]["status"], "FAIL")
            self.assertEqual(checks["foot_plant"]["status"], "FAIL")
            self.assertTrue(any("slip" in x["message"] for x in checks["foot_plant"]["examples"]))
            # A second real extraction enables exact cuboid mode; containment
            # has an observed minimum separation of .45 m on the Y axis.
            config = contract()
            config["collision_pairs"]["open"][0]["method"] = "exact_axis_aligned_cuboids"
            cfg.write_text(json.dumps(config))
            run("-t", "2", source, "-P", TOOL, "--", "--contract", cfg, "--output", dest)
            exact = json.loads(dest.read_text())
            self.assertTrue(exact["frames"][2]["collision_evaluated"])
            self.assertAlmostEqual(exact["frames"][2]["collisions"][0]["depth_m"], 0.45, places=5)
            exact_report = animation_director.audit(exact)
            self.assertEqual(exact_report["shot_reports"][0]["checks"]["collision"]["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
