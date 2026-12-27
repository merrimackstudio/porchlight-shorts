"""Bake a Porchlight portable gait/acting clip to any mapped articulated Blender object rig.

Use Blender background mode; pass arguments after --. The input .blend remains
unchanged, a new output file is written. Only named object pivots in a supplied
rig map are changed. It deliberately does not execute arbitrary action scripts.
"""

import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Vector


def parse():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clip", type=Path, required=True)
    ap.add_argument("--rig-map", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    return ap.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def main():
    a = parse()
    data = json.loads(a.clip.read_text())
    mapping = json.loads(a.rig_map.read_text())
    if (
        data.get("schema") != "porchlight.motion.v1"
        or not 12 <= data.get("fps", 0) <= 60
        or not 1 <= len(data.get("frames", [])) <= 3600
    ):
        raise ValueError("Unsupported clip schema or size")
    if a.output.resolve() == Path(bpy.data.filepath).resolve():
        raise ValueError("Output must not overwrite input blend")
    rig = {key: bpy.data.objects[name] for key, name in mapping["objects"].items()}
    required = {
        "root",
        "torso",
        "head",
        "left_hip",
        "left_knee",
        "left_ankle",
        "right_hip",
        "right_knee",
        "right_ankle",
    }
    if not required <= rig.keys():
        raise ValueError("Rig mapping missing bone pivots")
    yaw = float(mapping.get("yaw", 0))
    scale = float(mapping.get("scale", 0.78))
    if not math.isfinite(yaw) or not 0.1 <= scale <= 4:
        raise ValueError("Invalid rig transform")
    origin = Vector(mapping.get("origin", [0, 0, 0]))
    floor = float(mapping.get("floor_z", 0.255))
    rot = Euler((0, 0, yaw)).to_quaternion()
    # Clear only the explicit mapped pivots' motion channels. Keep all unmapped
    # prop and background animations and materials intact.
    for o in rig.values():
        if o.animation_data and o.animation_data.action:
            for fc in list(o.animation_data.action.fcurves):
                if fc.data_path in {"location", "rotation_euler", "rotation_quaternion"}:
                    o.animation_data.action.fcurves.remove(fc)
    base = {key: o.location.copy() for key, o in rig.items()}
    s = bpy.context.scene

    def insert(o, f, field, value):
        setattr(o, field, value)
        o.keyframe_insert(data_path=field, frame=f)

    def translate(v):
        return origin + rot @ Vector((v[0] * scale, -v[2] * scale, 0))

    def solve(f, h, k, ankle, target):
        bpy.context.view_layer.update()
        p = h.matrix_world.translation.copy()
        delta = target - p
        upper = k.location.length
        lower = ankle.location.length
        if min(upper, lower) < 0.02:
            raise ValueError("Zero-length mapped limb")
        distance = delta.length
        u = delta.normalized() if distance > 0.00001 else Vector((0, 0, -1))
        d = max(abs(upper - lower) + 1e-6, min(upper + lower - 1e-6, distance))
        pole = rot @ Vector((0, -1, 0))
        pole -= u * pole.dot(u)
        if pole.length < 1e-6:
            pole = Vector((1, 0, 0))
        pole.normalize()
        along = (upper**2 - lower**2 + d**2) / (2 * d)
        height = math.sqrt(max(0, upper**2 - along**2))
        joint = p + u * along + pole * height
        end = p + u * d
        for ob, des in (
            (h, (joint - p).to_track_quat("-Z", "Y")),
            (k, (end - joint).to_track_quat("-Z", "Y")),
            (ankle, rot),
        ):
            ob.rotation_mode = "QUATERNION"
            insert(
                ob, f, "rotation_quaternion", ob.parent.matrix_world.to_quaternion().inverted() @ des
            )
            bpy.context.view_layer.update()
        return float((ankle.matrix_world.translation - target).length)

    expected = []
    for i, row in enumerate(data["frames"], 1):
        if row["frame"] != i:
            raise ValueError("Nonconsecutive clip frames")
        g = row["gait"]
        act = row["acting"]
        s.frame_set(i)
        p = translate((g["lateral"], 0, g["travel"]))
        # derive pelvis lowering from actual rig dimensions, not a named avatar
        p.z = origin.z + (g["pelvis_drop"] + 0.12) * scale + float(mapping.get("root_offset_z", -0.08))
        insert(rig["root"], i, "location", p)
        insert(rig["root"], i, "rotation_euler", (0, 0, yaw))
        torso = rig["torso"]
        insert(torso, i, "location", base["torso"] + Vector((0, 0, act["breath"] * scale)))
        insert(torso, i, "rotation_euler", (act["chest"], g["chest_roll"], 0))
        insert(
            rig["head"], i, "rotation_euler", (act["head_nod"], 0, act["head_turn"] + g["head_roll"])
        )
        for j, side in enumerate(("left", "right")):
            foot = g["feet"][j]
            w = foot["world"]
            target = translate(w)
            target.z = origin.z + floor + (w[1] - 0.16) * scale
            solve(i, rig[side + "_hip"], rig[side + "_knee"], rig[side + "_ankle"], target)
            if foot["planted"]:
                expected.append((i, side, target.copy()))
    s.render.fps = int(data["fps"])
    s.frame_start = 1
    s.frame_end = len(data["frames"])
    errors = []
    for f, side, target in expected:
        s.frame_set(f)
        bpy.context.view_layer.update()
        errors.append(float((rig[side + "_ankle"].matrix_world.translation - target).length))
    s.frame_set(1)
    report = {
        "frames": len(data["frames"]),
        "stance_samples": len(errors),
        "max_contact_error_m": max(errors, default=0),
    }
    a.output.with_suffix(".motion-qa.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
    if report["max_contact_error_m"] > 0.011:
        raise RuntimeError("Mapped rig has unreachable contact targets; adjust map scale or floor")
    bpy.ops.wm.save_as_mainfile(filepath=str(a.output.resolve()))


main()
