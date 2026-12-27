"""Run on the saved editable Blender scene, independent of its generator.

blender -b Mystery-Button.blend -t 4 -P tools/audit_reveal_motion.py -- report.json
"""

import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from porchlight.art.prop_audit import MotionSpan, audit_motion

scene = bpy.context.scene
obj = bpy.data.objects
tracks = {name: [] for name in ("hand", "button", "lid", "mascot", "spring", "head", "pelvis")}
for frame in range(scene.frame_start, scene.frame_end + 1):
    scene.frame_set(frame)
    deps = bpy.context.evaluated_depsgraph_get()
    rig = obj["Locomotion rig"].evaluated_get(deps)
    tracks["hand"].append(tuple(rig.pose.bones["R_hand"].head))
    tracks["pelvis"].append(tuple(rig.pose.bones["root"].head))
    tracks["head"].append(tuple(rig.pose.bones["head"].tail))
    for label, name, point in (
        ("button", "Moving button", (0, 0, 0)),
        ("lid", "Box lid", (0, -0.19, 0)),
        ("mascot", "Spring mascot control", (0, 0, 0.16)),
        ("spring", "Expanding spring", (0, 0, 1)),
    ):
        tracks[label].append(tuple(obj[name].evaluated_get(deps).matrix_world @ Vector(point)))

spans = [
    MotionSpan("pelvis", 1, 70, 0.70, 0.10),
    MotionSpan("hand", 69, 83, 0.21, 0.14),
    MotionSpan("button", 82, 90, 0.054, 0.025),
    MotionSpan("button", 97, 103, 0.050, 0.025),
    MotionSpan("lid", 90, 103, 0.25, 0.13),
    MotionSpan("mascot", 103, 117, 0.45, 0.13),
    MotionSpan("spring", 103, 117, 0.40, 0.13),
    MotionSpan("head", 102, 113, 0.075, 0.08),
]
report = audit_motion(
    tracks,
    spans,
    scene.frame_end,
    required_names=("hand", "button", "lid", "mascot", "spring", "head", "pelvis"),
)
out = Path(sys.argv[sys.argv.index("--") + 1])
out.write_text(json.dumps(report, indent=2))
print("All declared actor and prop tracks passed:", report)
