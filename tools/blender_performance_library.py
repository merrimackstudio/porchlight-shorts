"""Bake a mapped original block-character performance library into a NEW .blend.

Native pose assets and reusable, sequential NLA strips; preserve source actions.
No external add-ons, production rendering or automatic rig detection.
"""

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

SEMANTICS = ("left_arm", "right_arm", "left_leg", "right_leg")


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def action_signature(action):
    if action is None:
        return None
    data = [
        (f.data_path, f.array_index, [(tuple(k.co), k.interpolation) for k in f.keyframe_points])
        for f in action.fcurves
    ]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def copy_rig(scene, mapping):
    source = scene.objects[mapping["rig"]]
    if source.type != "ARMATURE" or source.parent or source.constraints:
        raise ValueError("Expected unparented, unconstrained source armature")
    if source.animation_data and (source.animation_data.drivers or source.animation_data.nla_tracks):
        raise ValueError("Source drivers/NLA require a dedicated simplified duplicate rig")
    if any(abs(s - 1) > 1e-6 for s in source.matrix_world.to_scale()):
        raise ValueError("Unit-scale armature required")
    if set(mapping["chains"]) != set(SEMANTICS):
        raise ValueError("Exact canonical four-chain mapping required")
    names = [mapping["root"]] + [mapping["chains"][s][k] for s in SEMANTICS for k in ("upper", "lower")]
    if len(set(names)) != 9 or set(names) != set(source.pose.bones.keys()):
        raise ValueError("Rig must have exactly nine distinct mapped bones; no guessed channels")
    root = source.pose.bones[mapping["root"]]
    if root.parent is not None:
        raise ValueError("Root pose bone must be unparented")
    for key in SEMANTICS:
        up, lo = (source.pose.bones[mapping["chains"][key][n]] for n in ("upper", "lower"))
        if up.parent != root or up.bone.use_connect or lo.parent != up or not lo.bone.use_connect:
            raise ValueError("Each chain must be a root child and connected lower bone")
    if any(p.constraints for p in source.pose.bones):
        raise ValueError(
            "Constraint-bearing source rig requires authored control mapping, not direct deform bake"
        )
    duplicate = source.copy()
    duplicate.data = source.data.copy()
    duplicate.name = source.name + " - Performance Library"
    scene.collection.objects.link(duplicate)
    duplicate.animation_data_clear()
    for pb in duplicate.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        pb.rotation_mode = "QUATERNION"
    skin = []
    for name in mapping.get("skin_meshes", []):
        original = scene.objects[name]
        if (
            original.type != "MESH"
            or original.parent
            or original.animation_data
            or original.constraints
        ):
            raise ValueError("Skin meshes must be clean unparented originals")
        if (
            len(original.modifiers) != 1
            or original.modifiers[0].type != "ARMATURE"
            or original.modifiers[0].object != source
        ):
            raise ValueError("Expected single armature modifier bound to exact source")
        if not set(g.name for g in original.vertex_groups) <= set(names):
            raise ValueError("Unknown skin vertex group")
        new = original.copy()
        new.data = original.data.copy()
        new.name = original.name + " - Performance Library"
        scene.collection.objects.link(new)
        new.modifiers[0].object = duplicate
        # Original source rig/action remains in output for editing; only
        # source mesh visibility in the NEW blend is disabled against overlap.
        original.hide_render = True
        original.hide_set(True)
        skin.append(new.name)
    if len(set(mapping.get("skin_meshes", []))) != len(mapping.get("skin_meshes", [])):
        raise ValueError("Duplicate skin mapping")
    return source, duplicate, skin


def pose(scene, rig, mapping, row, unit, previous):
    root = rig.pose.bones[mapping["root"]]
    root_rest = root.bone.matrix_local.to_quaternion().to_matrix().to_4x4()
    # Root clip is translation only in world coordinates; use original root
    # rotation basis to preserve attached rest orientation.
    root.matrix = (
        Matrix.Translation(rig.matrix_world.inverted() @ (Vector(row["root_m"]) / unit)) @ root_rest
    )
    bpy.context.view_layer.update()
    for name in SEMANTICS:
        state = row["chains"][name]
        for which, position, rotation in (
            ("upper", "root_m", "upper_rotation_wxyz"),
            ("lower", "joint_m", "lower_rotation_wxyz"),
        ):
            pb = rig.pose.bones[mapping["chains"][name][which]]
            rot = Quaternion(state[rotation])
            if not all(math.isfinite(q) for q in rot) or abs(rot.magnitude - 1) > 1e-5:
                raise ValueError("Invalid authored quaternion")
            pb.matrix = (
                rig.matrix_world.inverted()
                @ Matrix.Translation(Vector(state[position]) / unit)
                @ rot.to_matrix().to_4x4()
            )
            bpy.context.view_layer.update()
    for pb in rig.pose.bones:
        if any(abs(s - 1) > 1e-4 for s in pb.scale):
            raise ValueError("Authored pose stretches rig")
        q = pb.rotation_quaternion.copy()
        if pb.name in previous and previous[pb.name].dot(q) < 0:
            q.negate()
            pb.rotation_quaternion = q
        previous[pb.name] = q.copy()
        for channel in ("location", "rotation_quaternion", "scale"):
            pb.keyframe_insert(data_path=channel, frame=row["frame"], group=pb.name)


def pose_asset(action, source_frame, name):
    # Blender 4.0 Pose Library: a single-frame Action asset. Copy the
    # actual authored native pose key rather than reassigning the source.
    asset = action.copy()
    asset.name = name
    for fc in asset.fcurves:
        points = fc.keyframe_points
        match = [k for k in points if abs(k.co.x - source_frame) < 1e-5]
        if len(match) != 1:
            raise ValueError("Pose frame missing from native action")
        value = match[0].co.y
        points.clear()
        points.insert(1, value).interpolation = "CONSTANT"
        fc.update()
    asset.use_fake_user = True
    asset.asset_mark()
    return asset.name


def validate_clip(clip, rig, mapping, unit):
    if clip.get("schema") != "plotroar-performance-retarget-v1" or clip.get("status") != "PASS":
        raise ValueError("Only successfully retargeted authored clips can be baked")
    frames = clip["frames"]
    if not 2 <= len(frames) <= 1801 or [r["frame"] for r in frames] != list(range(1, len(frames) + 1)):
        raise ValueError("Invalid full frame coverage")
    rest_root = rig.pose.bones[mapping["root"]].bone.head_local
    if (rig.matrix_world @ rest_root * unit - Vector(clip["target_root_origin_m"])).length > 1e-5:
        raise ValueError("Target root rest origin mismatch")
    for key in SEMANTICS:
        names = mapping["chains"][key]
        offset = (
            rig.matrix_world.to_3x3()
            @ (rig.pose.bones[names["upper"]].bone.head_local - rest_root)
            * unit
        )
        if (offset - Vector(clip["target_chain_offsets_m"][key])).length > 1e-5:
            raise ValueError("Target shoulder/hip rest attachment offset mismatch")
        for which, expected in zip(("upper", "lower"), clip["target_chain_lengths"][key]):
            if abs(rig.pose.bones[names[which]].bone.length * unit - expected) > 1e-5:
                raise ValueError("Target bone proportion mismatch")
    for row in frames:
        if set(row["chains"]) != set(SEMANTICS) or any(
            s["status"] != "PASS" for s in row["chains"].values()
        ):
            raise ValueError("Incomplete or failed chain plan")


def contact_gap(scene, graph, name, world_point, unit):
    source = scene.objects[name].evaluated_get(graph)
    if source.type != "MESH":
        raise ValueError("Mapped contact surface must be a mesh")
    mesh = source.to_mesh()
    try:
        mesh.calc_loop_triangles()
        bvh = BVHTree.FromPolygons(
            [source.matrix_world @ v.co for v in mesh.vertices],
            [tuple(t.vertices) for t in mesh.loop_triangles],
            all_triangles=True,
        )
        hit, _, _, distance = bvh.find_nearest(world_point / unit)
        if hit is None:
            raise ValueError("Could not measure mapped contact surface")
        return distance * unit
    finally:
        source.to_mesh_clear()


def measured_frame(scene, rig, mapping, row, unit, graph, global_frame):
    ob = rig.evaluated_get(graph)
    root = ob.pose.bones[mapping["root"]]
    root_error = (ob.matrix_world @ root.head * unit - Vector(row["root_m"])).length
    chains = {}
    for key in SEMANTICS:
        up, lo = (ob.pose.bones[mapping["chains"][key][n]] for n in ("upper", "lower"))
        target = row["chains"][key]
        values = [ob.matrix_world @ v * unit for v in (up.head, up.tail, lo.tail)]
        error = max(
            (a - Vector(target[n])).length for a, n in zip(values, ("root_m", "joint_m", "end_m"))
        )
        seam = (up.tail - lo.head).length * unit
        contact = target.get("planned_contact_point_m")
        gap = (values[2] - Vector(contact)).length if contact is not None else None
        anchor = target["anchor"] if contact is not None else None
        surface = mapping.get("contact_surfaces", {}).get(anchor) if anchor else None
        surface_gap = contact_gap(scene, graph, surface, values[2], unit) if surface else None
        chains[key] = {
            "root_m": list(values[0]),
            "joint_m": list(values[1]),
            "end_m": list(values[2]),
            "pose_error_m": error,
            "joint_seam_m": seam,
            "mapped_contact_gap_m": gap,
            "contact_anchor": anchor,
            "actual_surface": surface,
            "actual_surface_gap_m": surface_gap,
            "actual_surface_status": (
                "UNKNOWN"
                if surface_gap is None
                else "PASS"
                if surface_gap <= mapping.get("max_surface_gap_m", 0.002)
                else "FAIL"
            )
            if anchor
            else "NOT_APPLICABLE",
        }
    return {"frame": global_frame, "root_error_m": root_error, "chains": chains}


def bake(a):
    source_path = Path(bpy.data.filepath)
    paths = [source_path, a.mapping, a.output, a.report, *a.clips]
    if (
        not bpy.app.background
        or not source_path.is_file()
        or len(set(p.resolve() for p in paths)) != len(paths)
    ):
        raise ValueError("Dedicated background Blender, distinct saved paths required")
    if a.output.exists() or a.report.exists():
        raise ValueError("Refuse overwrite")
    source_sha = sha(source_path)
    bpy.ops.wm.open_mainfile(filepath=str(source_path), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    mapping = json.loads(a.mapping.read_text())
    clips = [json.loads(p.read_text()) for p in a.clips]
    if not 1 <= len(clips) <= 12 or len({c["fps"] for c in clips}) != 1:
        raise ValueError("Expected 1–12 clips with uniform fps")
    unit = scene.unit_settings.scale_length
    if unit <= 0:
        raise ValueError("Invalid scene unit scale")
    source, rig, skin = copy_rig(scene, mapping)
    old_action = source.animation_data.action if source.animation_data else None
    old_sig = action_signature(old_action)
    fps = clips[0]["fps"]
    scene.render.fps = fps
    scene.render.fps_base = 1.0
    entries = []
    last = None
    timeline = 1
    for idx, clip in enumerate(clips):
        validate_clip(clip, rig, mapping, unit)
        frames = clip["frames"]
        if last is not None:
            # Reusable neutral exits may touch at one sample. User-supplied
            # motion with a mismatching exit must first author a transition.
            delta = max(
                (Vector(last["chains"][k][channel]) - Vector(frames[0]["chains"][k][channel])).length
                for k in SEMANTICS
                for channel in ("root_m", "joint_m", "end_m")
            )
            root_delta = (Vector(last["root_m"]) - Vector(frames[0]["root_m"])).length
            angular = max(
                2
                * math.acos(
                    min(
                        1.0,
                        abs(
                            Quaternion(last["chains"][k][channel]).dot(
                                Quaternion(frames[0]["chains"][k][channel])
                            )
                        ),
                    )
                )
                for k in SEMANTICS
                for channel in ("upper_rotation_wxyz", "lower_rotation_wxyz")
            )
            if max(delta, root_delta) > 0.002 or angular > 0.03:
                raise ValueError("Clip exit/entry discontinuity; author a compatible transition")
        last = frames[-1]
        scene.frame_start = 1
        scene.frame_end = len(frames)
        rig.animation_data_create()
        action = bpy.data.actions.new(f"Performance {idx + 1}: {clip['action']}")
        rig.animation_data.action = action
        prior = {}
        for row in frames:
            scene.frame_set(row["frame"])
            pose(scene, rig, mapping, row, unit, prior)
        for fc in action.fcurves:
            for k in fc.keyframe_points:
                k.interpolation = "LINEAR"
        action.use_fake_user = True
        # Original reusable neutral and peak poses (native one-frame assets).
        neutral = pose_asset(action, 1, f"Pose {idx + 1}: {clip['action']} neutral")
        peak = pose_asset(action, (len(frames) + 1) // 2, f"Pose {idx + 1}: {clip['action']} middle")
        entries.append((action, timeline, clip, neutral, peak))
        rig.animation_data.action = None
        timeline += len(frames) - 1
    # Attach non-overlapping native NLA with shared, neutral boundary sample.
    track = rig.animation_data.nla_tracks.new()
    track.name = "Performance library sequence"
    for action, start, clip, _, _ in entries:
        strip = track.strips.new(action.name, start, action)
        strip.blend_type = "REPLACE"
        strip.extrapolation = "NOTHING"
        strip.influence = 1.0
    scene.frame_start = 1
    scene.frame_end = timeline
    measured = []
    for action, start, clip, neutral, peak in entries:
        observed = []
        for row in clip["frames"]:
            n = start + row["frame"] - 1
            scene.frame_set(n)
            graph = bpy.context.evaluated_depsgraph_get()
            observed.append(measured_frame(scene, rig, mapping, row, unit, graph, n))
        measured.append(
            {
                "action": action.name,
                "native_pose_assets": [neutral, peak],
                "first_frame": start,
                "last_frame": start + len(clip["frames"]) - 1,
                "frames": observed,
            }
        )
    all_frames = [row for e in measured for row in e["frames"]]
    errors = [f["root_error_m"] for f in all_frames]
    errors += [
        max(s["pose_error_m"], s["joint_seam_m"], s["mapped_contact_gap_m"] or 0)
        for f in all_frames
        for s in f["chains"].values()
    ]
    worst = max(errors)
    if worst > 1e-4:
        raise ValueError(f"Evaluated NLA/pose mismatch: {worst} m")
    if any(s["actual_surface_status"] == "FAIL" for f in all_frames for s in f["chains"].values()):
        raise ValueError("Measured required contact surface gap exceeds configured tolerance")
    if old_sig != action_signature(old_action) or sha(source_path) != source_sha:
        raise ValueError("Original action/source changed")
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(a.output))
    report = {
        "schema": "plotroar-native-performance-library-v1",
        "source_sha256": source_sha,
        "output_sha256": sha(a.output),
        "blender": bpy.app.version_string,
        "clip_sha256": [sha(p) for p in a.clips],
        "original_action": old_action.name if old_action else None,
        "original_action_signature": old_sig,
        "original_action_preserved": True,
        "duplicate_rig": rig.name,
        "duplicate_skin_meshes": skin,
        "max_pose_error_m": worst,
        "actions": measured,
        "status": "PASS",
        "surface_contact_status": "UNKNOWN"
        if any(
            s["actual_surface_status"] == "UNKNOWN" for f in all_frames for s in f["chains"].values()
        )
        else "PASS",
        "artistic_approval": False,
        "release_authorized": False,
        "limitations": [
            "Evaluated pose endpoints and mapped anchor points only; configured surface gap is evaluated only when mapped; actual skin geometry collision, contact pressure, ownership and final artwork remain unknown."
        ],
    }
    a.report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mapping", required=True, type=Path)
    p.add_argument("--clips", nargs="+", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--report", required=True, type=Path)
    bake(p.parse_args(sys.argv[sys.argv.index("--") + 1 :]))
