import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops import performance_library as p

ROOT = Path(__file__).resolve().parents[1]
BLENDER = shutil.which("blender")


class PerformanceTests(unittest.TestCase):
    def test_all_actions_retarget_two_proportions(self):
        for action in p.ACTIONS:
            clip = p.authored_clip(action)
            for scale in (1, 1.2):
                rig = p.standard_rig(scale)
                report = p.retarget(clip, rig)
                self.assertEqual(report["status"], "PASS")
                self.assertEqual(len(report["frames"]), 37)
                self.assertFalse(report["release_authorized"])
                for f in report["frames"]:
                    for name, s in f["chains"].items():
                        self.assertAlmostEqual(
                            math.dist(s["root_m"], s["joint_m"]), rig["chains"][name]["upper_m"]
                        )
                        self.assertAlmostEqual(
                            math.dist(s["joint_m"], s["end_m"]), rig["chains"][name]["lower_m"]
                        )
                        if s["planned_contact_point_m"] is not None:
                            self.assertLess(s["planned_contact_error_m"], 1e-6)

    def test_neutral_exits_and_anchored_feet(self):
        a, b = (
            p.retarget(p.authored_clip(k), p.standard_rig()) for k in ("offer_parcel", "double_take")
        )
        for k in p.CHAINS:
            self.assertLess(
                math.dist(a["frames"][-1]["chains"][k]["end_m"], b["frames"][0]["chains"][k]["end_m"]),
                1e-8,
            )
        for report in (a, b):
            for name in ("left_leg", "right_leg"):
                anchor = report["frames"][0]["chains"][name]["end_m"]
                self.assertTrue(
                    all(math.dist(anchor, r["chains"][name]["end_m"]) < 1e-7 for r in report["frames"])
                )

    def test_reject_ambiguous_incompatible_unreachable(self):
        clip = p.authored_clip("offer_parcel")
        rig = p.standard_rig()
        del rig["chains"]["right_leg"]
        with self.assertRaises(ValueError):
            p.retarget(clip, rig)
        rig = p.standard_rig()
        rig["chains"]["right_arm"]["upper_m"] = 0.9
        with self.assertRaises(ValueError):
            p.retarget(clip, rig)
        rig = p.standard_rig()
        rig["anchors"]["grip_R"] = [10, 0, 0]
        report = p.retarget(clip, rig)
        self.assertEqual(report["status"], "FAIL")
        self.assertTrue(report["failures"])

    def test_user_motion_schema_and_cli(self):
        clip = p.authored_clip("accuse")
        clip["action"] = "user supplied normalized motion"
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            i = d / "input.json"
            o = d / "output.json"
            i.write_text(json.dumps(clip))
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "porchlight.ops.performance_library",
                    "--input",
                    str(i),
                    "--scale",
                    "1.1",
                    "--output",
                    str(o),
                ],
                capture_output=True,
                text=True,
                env=os.environ,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(o.read_text())["status"], "PASS")


BUILD = """
import bpy,sys
from mathutils import Vector
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
scale=1.2
a=bpy.data.armatures.new("Original Block Character")
rig=bpy.data.objects.new("Actor",a)
s.collection.objects.link(rig)
bpy.context.view_layer.objects.active=rig
rig.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
r=a.edit_bones.new("Root")
r.head=(0,0,.78*scale);r.tail=(0,0,1.0*scale)
for name,x,z,L in (("left_arm",-.25,1.28,.35),("right_arm",.25,1.28,.35),("left_leg",-.13,.78,.4),("right_leg",.13,.78,.4)):
    up=a.edit_bones.new(name+"_up");lo=a.edit_bones.new(name+"_lo")
    up.head=(x*scale,0,z*scale);up.tail=(x*scale,0,(z-L)*scale);up.parent=r
    lo.head=up.tail;lo.tail=(x*scale,0,(z-2*L)*scale);lo.parent=up;lo.use_connect=True
bpy.ops.object.mode_set(mode="OBJECT")
r=rig.pose.bones["Root"]
r.location=(0,0,0);r.keyframe_insert(data_path="location",frame=1)
r.location=(.01,0,0);r.keyframe_insert(data_path="location",frame=7)
rig.animation_data.action.name="Original untouched action"
def cube(name,loc,dims):
    bpy.ops.mesh.primitive_cube_add(size=1,location=loc)
    o=bpy.context.object;o.name=name;o.dimensions=dims
    bpy.ops.object.transform_apply(location=True,rotation=False,scale=True)
    return o
torso=cube("BlockTorso",(0,0,1.03*scale),(.4*scale,.22*scale,.5*scale))
vg=torso.vertex_groups.new(name="Root");vg.add(range(len(torso.data.vertices)),1,"REPLACE")
mod=torso.modifiers.new("Original skin","ARMATURE");mod.object=rig
for name,x,z,L in (("left_arm",-.25,1.28,.35),("right_arm",.25,1.28,.35),("left_leg",-.13,.78,.4),("right_leg",.13,.78,.4)):
    for part,center in (("up",z-L*.5),("lo",z-L*1.5)):
        name_b=name+"_"+part
        o=cube("Block_"+name_b,(x*scale,0,center*scale),(.10*scale,.10*scale,L*scale))
        vg=o.vertex_groups.new(name=name_b);vg.add(range(len(o.data.vertices)),1,"REPLACE")
        mod=o.modifiers.new("Original skin","ARMATURE");mod.object=rig
cube("Floor",(0,0,.04*scale-.05),(8,8,.1))
cube("Parcel",(0,.52*scale,1.1*scale),(.42*scale,.14,.14))
s.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


@unittest.skipUnless(BLENDER, "Optional Blender unavailable")
class BlenderIntegration(unittest.TestCase):
    def test_two_native_actions_pose_assets_and_contacts(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            source = d / "source.blend"
            dest = d / "library.blend"
            report = d / "report.json"
            mapping = d / "map.json"
            builder = d / "build.py"
            builder.write_text(BUILD)
            mapping.write_text(
                json.dumps(
                    {
                        "rig": "Actor",
                        "root": "Root",
                        "chains": {n: {"upper": n + "_up", "lower": n + "_lo"} for n in p.CHAINS},
                        "skin_meshes": ["BlockTorso"]
                        + ["Block_" + n + "_" + part for n in p.CHAINS for part in ("up", "lo")],
                        "contact_surfaces": {
                            "foot_L": "Floor",
                            "foot_R": "Floor",
                            "grip_L": "Parcel",
                            "grip_R": "Parcel",
                        },
                    }
                )
            )
            clips = []
            for action in ("offer_parcel", "double_take"):
                path = d / (action + ".json")
                path.write_text(
                    json.dumps(p.retarget(p.authored_clip(action, 0.75, 24), p.standard_rig(1.2)))
                )
                clips.append(path)

            def run(*a):
                r = subprocess.run(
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
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            run("-P", builder, "--", source)
            sha = hashlib.sha256(source.read_bytes()).hexdigest()
            run(
                source,
                "-P",
                ROOT / "tools/blender_performance_library.py",
                "--",
                "--mapping",
                mapping,
                "--clips",
                *clips,
                "--output",
                dest,
                "--report",
                report,
            )
            actual = json.loads(report.read_text())
            self.assertEqual(actual["source_sha256"], sha)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), sha)
            self.assertEqual(actual["original_action"], "Original untouched action")
            self.assertTrue(actual["original_action_preserved"])
            self.assertEqual(len(actual["duplicate_skin_meshes"]), 9)
            self.assertEqual(len(actual["actions"]), 2)
            self.assertEqual(sum(len(x["native_pose_assets"]) for x in actual["actions"]), 4)
            self.assertLess(actual["max_pose_error_m"], 1e-4)
            actual_contacts = [
                c
                for a in actual["actions"]
                for f in a["frames"]
                for c in f["chains"].values()
                if c["contact_anchor"] is not None
            ]
            self.assertTrue(actual_contacts)
            self.assertTrue(all(c["actual_surface_status"] == "PASS" for c in actual_contacts))
            self.assertTrue(any(c["contact_anchor"] == "grip_L" for c in actual_contacts))
            self.assertFalse(actual["release_authorized"])


if __name__ == "__main__":
    unittest.main()
