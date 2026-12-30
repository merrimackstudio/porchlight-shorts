"""Bake an authored motion-rig clip onto a clean mapped two-bone Blender rig.

Run in background on a trusted saved scene. Source is reloaded, never saved.
Writes a new .blend and independent evaluated bone endpoints, not a collision
or visual approval report.
"""

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--clip", type=Path, required=True)
    p.add_argument("--rig", required=True)
    p.add_argument("--upper", required=True)
    p.add_argument("--lower", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    return p.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def bake(a):
    source = Path(bpy.data.filepath)
    if not bpy.app.background or not source.is_file():
        raise ValueError("Use dedicated background Blender with saved source")
    paths = [source.resolve(), a.clip.resolve(), a.output.resolve(), a.report.resolve()]
    if len(set(paths)) != 4 or a.output.exists() or a.report.exists():
        raise ValueError("Use distinct new output paths; do not overwrite")
    sha = digest(source)
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    clip = json.loads(a.clip.read_text())
    if (
        clip.get("schema") != "plotroar-motion-rig-v1"
        or clip.get("evidence_kind") != "authored_pose_plan"
    ):
        raise ValueError("Unsupported clip")
    fps = clip["fps"]
    frames = clip["frames"]
    if not isinstance(fps, int) or not 12 <= fps <= 60 or not 2 <= len(frames) <= 1801:
        raise ValueError("Unsupported sample count/FPS")
    if [r["frame"] for r in frames] != list(range(1, len(frames) + 1)):
        raise ValueError("Frames must be sequential")
    rig = scene.objects[a.rig]
    if (
        rig.type != "ARMATURE"
        or rig.animation_data
        and (rig.animation_data.action or rig.animation_data.nla_tracks or rig.animation_data.drivers)
    ):
        raise ValueError(
            "Requires a clean armature with no prior action/NLA/drivers; use a dedicated duplicate rig"
        )
    upper, lower = (rig.pose.bones[n] for n in (a.upper, a.lower))
    if (
        upper.parent
        or lower.parent != upper
        or not lower.bone.use_connect
        or upper.constraints
        or lower.constraints
        or rig.constraints
    ):
        raise ValueError("Need unconstrained root + connected child bone pair")
    if any(abs(x - 1) > 1e-6 for x in rig.matrix_world.to_scale()):
        raise ValueError("Armature world scale must be unit")
    unit = scene.unit_settings.scale_length
    if not unit > 0:
        raise ValueError("Scene metre scale invalid")
    for pb, key in ((upper, "upper_length_m"), (lower, "lower_length_m")):
        if abs(pb.bone.length * unit - clip[key]) > 1e-5:
            raise ValueError(f"Rest length mismatch: {pb.name}")
        pb.rotation_mode = "QUATERNION"
    scene.render.fps = fps
    scene.render.fps_base = 1.0
    scene.frame_start = 1
    scene.frame_end = len(frames)

    def point(row, name):
        x = Vector(row[name])
        if len(x) != 3 or not all(math.isfinite(v) for v in x):
            raise ValueError("Invalid clip vector")
        return x / unit

    def transform(row, p, q):
        rot = Quaternion(row[q])
        if len(rot) != 4 or not all(math.isfinite(v) for v in rot) or abs(rot.magnitude - 1) > 1e-5:
            raise ValueError("Invalid rotation")
        return (
            rig.matrix_world.inverted() @ Matrix.Translation(point(row, p)) @ rot.to_matrix().to_4x4()
        )

    previous_local = {}
    for row in frames:
        scene.frame_set(row["frame"])
        upper.matrix = transform(row, "root_m", "upper_rotation_wxyz")
        bpy.context.view_layer.update()
        lower.matrix = transform(row, "joint_m", "lower_rotation_wxyz")
        bpy.context.view_layer.update()
        for pb in (upper, lower):
            # Preserve physical fixed-length bone transforms; never add scale
            # to meet target. Store native pose channels in a new editable action.
            if any(abs(v - 1) > 1e-4 for v in pb.scale):
                raise ValueError("Unexpected bone scaling")
            q = pb.rotation_quaternion.copy()
            old = previous_local.get(pb.name)
            if old is not None and old.dot(q) < 0:
                q.negate()
                pb.rotation_quaternion = q
            previous_local[pb.name] = q.copy()
            for prop in ("location", "rotation_quaternion", "scale"):
                pb.keyframe_insert(data_path=prop, frame=row["frame"], group=pb.name)
    action = rig.animation_data.action
    action.name = "Motion Rig Lab - " + str(clip["action"])
    # Dense frame samples are exactly checked; use linear F-curves rather
    # than auto-Bezier overshoot between authored frames.
    for fc in action.fcurves:
        for key in fc.keyframe_points:
            key.interpolation = "LINEAR"
    measured = []
    for row in frames:
        n = row["frame"]
        scene.frame_set(n)
        graph = bpy.context.evaluated_depsgraph_get()
        ob = rig.evaluated_get(graph)
        up, lo = (ob.pose.bones[x] for x in (a.upper, a.lower))
        positions = [ob.matrix_world @ up.head, ob.matrix_world @ up.tail, ob.matrix_world @ lo.tail]
        actual = [v * unit for v in positions]
        error = max(
            (v - Vector(row[key])).length for v, key in zip(actual, ("root_m", "joint_m", "end_m"))
        )
        connection = (up.tail - lo.head).length * unit
        contact = row.get("planned_contact")
        measured.append(
            {
                "frame": n,
                "root_m": list(actual[0]),
                "joint_m": list(actual[1]),
                "end_m": list(actual[2]),
                "pose_error_m": error,
                "joint_seam_error_m": connection,
                "upper_length_m": (actual[1] - actual[0]).length,
                "lower_length_m": (actual[2] - actual[1]).length,
                "mapped_contact_point_error_m": (actual[2] - Vector(contact["target_m"])).length
                if contact
                else None,
            }
        )
    worst = max(x["pose_error_m"] for x in measured)
    if worst > 1e-4 or max(x["joint_seam_error_m"] for x in measured) > 1e-5:
        raise ValueError(f"Evaluated native pose differs from plan: {worst} m")
    if digest(source) != sha:
        raise ValueError("Source bytes changed")
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(a.output))
    report = {
        "schema": "plotroar-native-motion-bake-v1",
        "source_sha256": sha,
        "clip_sha256": digest(a.clip),
        "output_sha256": digest(a.output),
        "blender": bpy.app.version_string,
        "action_name": action.name,
        "fps": fps,
        "frames": measured,
        "max_pose_error_m": worst,
        "status": "PASS",
        "release_authorized": False,
        "artistic_approval": False,
        "limitations": [
            "Evaluated two-bone endpoints only; no mesh penetration, skin/seam, camera or final media checks.",
            "Mapped end-point contact error is not actual prop/sole surface distance.",
        ],
    }
    a.report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    bake(args())
