"""A real native Blender Child Of handoff fixture (no production files)."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from porchlight.ops import animation_director

ROOT = Path(__file__).resolve().parents[1]
BLENDER = shutil.which("blender")

BUILD = """
import bpy,sys
from mathutils import Matrix, Vector
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
s.frame_start=1
s.frame_end=6
s.render.fps=24
mode=sys.argv[-2]
def cube(name,loc,dims):
    bpy.ops.mesh.primitive_cube_add(size=1,location=loc)
    o=bpy.context.object
    o.name=name
    o.dimensions=dims
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    return o
def empty(name,loc):
    bpy.ops.object.empty_add(location=loc)
    o=bpy.context.object
    o.name=name
    return o
ha=empty("HandA",(0,0,-.15))
hb=empty("HandB",(.4 if mode=="jump" else .02,0,-.15))
table=cube("Table",(.04,0,-.15),(1,1,.1))
prop=cube("Parcel",(0,0,.15),(.2,.2,.2))
for name,target in (("GripA",ha),("GripB",hb),("SetDown",table)):
    c=prop.constraints.new("CHILD_OF")
    c.name=name
    c.target=target
    c.inverse_matrix=Matrix.Identity(4)
    c.set_inverse_pending=False
for n in range(1,7):
    choice="GripA" if n<=2 else "GripB" if n<=4 else "SetDown"
    for c in prop.constraints:
        c.influence=1 if c.name==choice else 0
        if mode=="ambiguous" and n==3 and c.name in ("GripA","GripB"):
            c.influence=.5
        c.keyframe_insert(data_path="influence",frame=n)
for fc in prop.animation_data.action.fcurves:
    for k in fc.keyframe_points:
        k.interpolation="CONSTANT"
empty("AxisA",(-1,0,0));empty("AxisB",(1,0,0))
bpy.ops.object.camera_add(location=(0,-5,1))
cam=bpy.context.object
cam.rotation_euler=(Vector((0,0,0))-cam.location).to_track_quat('-Z','Y').to_euler()
cam.name="Camera"
s.camera=cam
s.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


def mapping(name, holder, endpoint, offset):
    return {
        "target": name,
        "holder": holder,
        "contact_endpoint": endpoint,
        "point": {"object": name, "offset": offset},
    }


def contract():
    stages = [(1, 2, "a.hand", "a.hand"), (3, 4, "b.hand", "b.hand"), (5, 6, None, "table")]
    return {
        "scene": "Scene",
        "axes": {"axis": {"a": {"object": "AxisA"}, "b": {"object": "AxisB"}}},
        "subjects": {},
        "collision_pairs": {
            "shot": [
                {
                    "a": "parcel",
                    "b": "table",
                    "mesh_a": "Parcel",
                    "mesh_b": "Table",
                    "method": "exact_axis_aligned_cuboids",
                }
            ]
        },
        "prop_owners": {
            "parcel": {
                "method": "child_of",
                "object": "Parcel",
                "mesh": "Parcel",
                "max_transition_m": 0.05,
                "max_transition_rad": 0.1,
                "max_transition_scale": 0.01,
                "constraint_map": {
                    "GripA": mapping("HandA", "a.hand", "a.hand", [0.1, 0, 0.15]),
                    "GripB": mapping("HandB", "b.hand", "b.hand", [0.1, 0, 0.15]),
                    "SetDown": mapping("Table", None, "table", [0, 0, 0.05]),
                },
            }
        },
        "shots": [
            {
                "id": "shot",
                "start": 1,
                "end": 6,
                "scene": "set",
                "camera_id": "Camera",
                "axis_id": "axis",
                "camera_side": -1,
                "intent": "Handoff parcel to other hand then set down",
                "cut_intent": "open",
                "cut_reason": "One uninterrupted shot",
                "collision_scope": "Validated parcel/table cuboids; hand target empties are not hand meshes",
                "ownership_plan": [
                    {
                        "prop": "parcel",
                        "start": a,
                        "end": b,
                        "holder": owner,
                        "contact_endpoint": endpoint,
                        "max_gap_m": 0.001,
                    }
                    for a, b, owner, endpoint in stages
                ],
                "required_contacts": [
                    {"a": "parcel", "b": endpoint, "start": a, "end": b, "max_gap_m": 0.001}
                    for a, b, _, endpoint in stages
                ],
                "transfers": [
                    {
                        "prop": "parcel",
                        "start": 3,
                        "end": 3,
                        "from": "a.hand",
                        "to": "b.hand",
                        "reason": "Hand to hand transfer",
                    },
                    {
                        "prop": "parcel",
                        "start": 5,
                        "end": 5,
                        "from": "b.hand",
                        "to": None,
                        "reason": "Set on table",
                    },
                ],
            }
        ],
    }


@unittest.skipUnless(BLENDER, "Blender unavailable; optional native handoff fixture")
class HandoffTest(unittest.TestCase):
    def test_actual_exclusive_transfer_and_rejections(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            builder = d / "build.py"
            builder.write_text(BUILD)
            cfg = d / "contract.json"
            cfg.write_text(json.dumps(contract()))

            def run(*args):
                p = subprocess.run(
                    [
                        BLENDER,
                        "-b",
                        "--disable-autoexec",
                        "--python-exit-code",
                        "1",
                        "-t",
                        "2",
                        *map(str, args),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

            evidence = {}
            for mode in ("valid", "ambiguous", "jump"):
                source = d / (mode + ".blend")
                output = d / (mode + ".json")
                run("-P", builder, "--", mode, source)
                sha = hashlib.sha256(source.read_bytes()).hexdigest()
                run(
                    source,
                    "-P",
                    ROOT / "tools/blender_animation_director_export.py",
                    "--",
                    "--contract",
                    cfg,
                    "--output",
                    output,
                )
                e = json.loads(output.read_text())
                self.assertEqual(e["source_sha256"], sha)
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), sha)
                evidence[mode] = e
            valid = evidence["valid"]
            self.assertEqual(
                [f["prop_owners"]["parcel"] for f in valid["frames"]],
                ["a.hand", "a.hand", "b.hand", "b.hand", None, None],
            )
            for f in valid["frames"]:
                self.assertTrue(f["contacts_evaluated"])
                self.assertTrue(f["collision_evaluated"])
                self.assertFalse(f["collisions"])
                self.assertLess(f["contacts"][0]["gap_m"], 1e-5)
                self.assertEqual(f["prop_handoffs"]["parcel"]["status"], "PASS")
            self.assertAlmostEqual(
                valid["frames"][2]["prop_handoffs"]["parcel"]["transition"]["translation_m"],
                0.02,
                places=6,
            )
            self.assertAlmostEqual(
                valid["frames"][4]["prop_handoffs"]["parcel"]["transition"]["translation_m"],
                0.02,
                places=6,
            )
            audit = animation_director.audit(valid)
            self.assertNotEqual(audit["status"], "FAIL", audit)
            self.assertEqual(audit["shot_reports"][0]["checks"]["prop_ownership"]["status"], "PASS")
            ambiguous = evidence["ambiguous"]["frames"][2]
            self.assertNotIn("parcel", ambiguous["prop_owners"])
            self.assertEqual(ambiguous["prop_handoffs"]["parcel"]["status"], "UNKNOWN")
            self.assertTrue(any("Ambiguous" in x["reason"] for x in ambiguous["unknown_measurements"]))
            self.assertEqual(animation_director.audit(evidence["ambiguous"])["status"], "FAIL")
            jump = evidence["jump"]["frames"][2]
            self.assertNotIn("parcel", jump["prop_owners"])
            self.assertEqual(jump["prop_handoffs"]["parcel"]["status"], "FAIL")
            self.assertAlmostEqual(
                jump["prop_handoffs"]["parcel"]["transition"]["translation_m"], 0.4, places=6
            )
            self.assertEqual(animation_director.audit(evidence["jump"])["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
