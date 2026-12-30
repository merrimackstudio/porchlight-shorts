"""Evidence-based metric camera planning; no actual rendered camera proof."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path

STYLE = {
    "establish": ("wide", (20, 24, 28, 35), (0.25, 0.62)),
    "transition": ("wide", (20, 24, 28, 35), (0.25, 0.67)),
    "dialogue": ("medium", (28, 35, 50, 65), (0.40, 0.78)),
    "action": ("medium-wide", (24, 28, 35, 50), (0.30, 0.72)),
    "reveal": ("insert", (50, 65, 85, 100), (0.40, 0.78)),
    "reaction": ("close", (50, 65, 85, 100), (0.55, 0.80)),
    "cliffhanger": ("close", (35, 50, 65, 85), (0.45, 0.79)),
}
EPS = 1e-8


def number(value, lo=None, hi=None):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or lo is not None
        and value < lo
        or hi is not None
        and value > hi
    ):
        raise ValueError("expected finite numeric value within bounds")
    return float(value)


def vector(value, length):
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise ValueError(f"expected {length}-component vector")
    return tuple(number(v) for v in value)


def positive_box(value):
    b = vector(value, 6)
    if any(b[i + 3] <= b[i] for i in range(3)):
        raise ValueError("box dimensions must be positive")
    return b


def required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value.strip()


def index(items):
    if not isinstance(items, list):
        raise ValueError("expected array of records")
    result = {}
    for x in items:
        if not isinstance(x, dict):
            raise ValueError("expected object")
        k = required_text(x.get("id"), "id")
        if k in result:
            raise ValueError(f"duplicate ID: {k}")
        result[k] = x
    return result


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def mul(a, x):
    return tuple(t * x for t in a)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    m = math.sqrt(dot(a, a))
    if m < EPS:
        raise ValueError("zero-length camera/direction vector")
    return mul(a, 1 / m)


def center(b):
    return tuple((b[i] + b[i + 3]) / 2 for i in range(3))


def union_box(boxes):
    return tuple(min(b[i] for b in boxes) for i in range(3)) + tuple(
        max(b[i + 3] for b in boxes) for i in range(3)
    )


def inside(p, b, margin=0):
    return all(b[i] + margin <= p[i] <= b[i + 3] - margin for i in range(3))


def segment_hits(a, b, box, limit=1.0):
    """Center ray segment vs static modeled solid box (not actual mesh)."""
    start, end = 0.0, limit
    for i in range(3):
        d = b[i] - a[i]
        if abs(d) < EPS:
            if a[i] <= box[i] or a[i] >= box[i + 3]:
                return False
        else:
            lo, hi = sorted(((box[i] - a[i]) / d, (box[i + 3] - a[i]) / d))
            start, end = max(start, lo), min(end, hi)
            if end - start <= EPS:
                return False
    return end - start > EPS


def basis(pos, target):
    f = norm(sub(target, pos))
    r = norm(cross(f, (0, 0, 1)))
    return r, norm(cross(r, f)), f


def projection(p, pos, axes, lens, sensor_height, aspect):
    x, y, z = (dot(sub(p, pos), a) for a in axes)
    if z <= 0.05:
        return None
    tangent = sensor_height / (2 * lens)
    return (0.5 + x / (2 * z * tangent * aspect), 0.5 - y / (2 * z * tangent), z)


def projection_box(box, pos, axes, lens, sensor_height, aspect):
    projected = [
        projection(point, pos, axes, lens, sensor_height, aspect)
        for point in itertools.product(*[(box[i], box[i + 3]) for i in range(3)])
    ]
    # Reject, not clip, targets crossing camera near plane. Target safe-zone
    # claims are only possible with all corners projectable.
    if any(p is None for p in projected):
        return None
    return (
        min(p[0] for p in projected),
        min(p[1] for p in projected),
        max(p[0] for p in projected),
        max(p[1] for p in projected),
    )


def fraction(rect, safe):
    x0, y0, x1, y1 = rect
    overlap = max(0, min(x1, safe[2]) - max(x0, safe[0])) * max(0, min(y1, safe[3]) - max(y0, safe[1]))
    area = (x1 - x0) * (y1 - y0)
    return overlap / area if area > EPS else 0


def axis_side(point, axis):
    if axis is None:
        return None
    a, b = axis
    z = (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])
    if abs(z) < 0.01:
        return 0
    return 1 if z > 0 else -1


def roundv(v, n=5):
    return [round(x, n) for x in v]


def choose_camera(
    room, targets, boxes, blockers, kind, profile, movement=None, side=None, previous=None
):
    label, lenses, occupancy_range = STYLE[kind]
    b = union_box([boxes[x] for x in targets])
    target = center(b)
    rbox, axis = room["box"], room["axis"]
    sensor_h, aspect, safe = profile
    width = b[3] - b[0]
    depth = b[4] - b[1]
    height = b[5] - b[2]
    max_occupancy = occupancy_range[1]
    reference = (axis[1][0] - axis[0][0], axis[1][1] - axis[0][1]) if axis else (1.0, 0.0)
    axis_angle = math.atan2(reference[1], reference[0])
    candidates = []
    rejected = {"outside_room": 0, "axis": 0, "obstacle": 0, "framing": 0, "screen_motion": 0}
    # Angle is relative to room's established interaction line when supplied.
    # Include broader azimuths, using an existing side only if locked.
    sides = (side,) if side in (-1, 1) else (1, -1)
    for camera_side, offset, lens, scale, eye_offset in itertools.product(
        sides, (-65, -45, -25, 0, 25, 45, 65), lenses, (0.8, 1.0, 1.25, 1.5, 1.9), (-0.25, 0.0, 0.35)
    ):
        angle = axis_angle + camera_side * math.pi / 2 + math.radians(offset)
        distance = max(
            0.5,
            max(
                height / sensor_h,
                min(math.hypot(width, depth), max(width, depth)) / (sensor_h * aspect),
            )
            * lens
            / max_occupancy
            * scale,
        )
        position = (
            target[0] + math.cos(angle) * distance,
            target[1] + math.sin(angle) * distance,
            max(rbox[2] + 0.25, target[2] + eye_offset),
        )
        if not inside(position, rbox, 0.12):
            rejected["outside_room"] += 1
            continue
        actual_side = axis_side(position, axis)
        if axis is not None and (actual_side == 0 or side is not None and actual_side != side):
            rejected["axis"] += 1
            continue
        if any(
            inside(position, bb, 0.0)
            or any(segment_hits(position, center(boxes[k]), bb, limit=0.99) for k in targets)
            for key, bb in blockers.items()
            if key not in targets
        ):
            rejected["obstacle"] += 1
            continue
        axes = basis(position, target)
        projected = {
            k: projection_box(boxes[k], position, axes, lens, sensor_h, aspect) for k in targets
        }
        if any(value is None for value in projected.values()):
            rejected["framing"] += 1
            continue
        safe_fractions = {k: fraction(rect, safe) for k, rect in projected.items()}
        if min(safe_fractions.values()) < 0.92:
            rejected["framing"] += 1
            continue
        scene = (
            min(v[0] for v in projected.values()),
            min(v[1] for v in projected.values()),
            max(v[2] for v in projected.values()),
            max(v[3] for v in projected.values()),
        )
        occupancy = max(scene[2] - scene[0], scene[3] - scene[1])
        if occupancy < occupancy_range[0] * 0.75 or occupancy > occupancy_range[1] * 1.12:
            rejected["framing"] += 1
            continue
        motion = None
        if movement:
            p0 = projection(movement["start"], position, axes, lens, sensor_h, aspect)
            p1 = projection(movement["end"], position, axes, lens, sensor_h, aspect)
            if p0 is None or p1 is None:
                rejected["screen_motion"] += 1
                continue
            dx = p1[0] - p0[0]
            direction = "right" if dx > 0.02 else "left" if dx < -0.02 else "neutral"
            if movement["screen_direction"] != "any" and direction != movement["screen_direction"]:
                rejected["screen_motion"] += 1
                continue
            motion = {"screen_direction": direction, "delta_x_fraction": round(dx, 4)}
        midpoint = sum(occupancy_range) / 2
        score = abs(occupancy - midpoint) * 2 + (1 - min(safe_fractions.values()))
        if previous:
            # Penalize visually redundant near-identical angle between shot
            # sizes, but do not force unrelated/disorienting axis changes.
            prev_pos = previous["position"]
            u = norm(sub(prev_pos, previous["target"]))
            v = norm(sub(position, target))
            angle_delta = math.degrees(math.acos(max(-1, min(1, dot(u, v)))))
            if angle_delta < 20:
                score += 0.12
        candidates.append(
            (score, lens, position, actual_side, projected, safe_fractions, occupancy, motion)
        )
    if not candidates:
        return None, rejected
    best = min(candidates, key=lambda c: (c[0], c[1], c[2]))
    _, lens, position, actual_side, projected, safety, occupancy, motion = best
    return {
        "shot_size": label,
        "position": roundv(position),
        "target": roundv(target),
        "focal_length_mm": lens,
        "sensor_height_mm": sensor_h,
        "vertical_fov_deg": round(math.degrees(2 * math.atan(sensor_h / (2 * lens))), 4),
        "distance_to_target_m": round(math.dist(position, target), 4),
        "axis_side": actual_side,
        "projected_boxes": {k: roundv(v) for k, v in projected.items()},
        "target_safe_fractions": {k: round(v, 4) for k, v in safety.items()},
        "combined_max_frame_dimension_fraction": round(occupancy, 4),
        "center_ray_blockers_found": 0,
        "planned_screen_motion": motion,
    }, rejected


def plan_cinematography(plan):
    if not isinstance(plan, dict) or plan.get("units") != "m":
        raise ValueError("plan requires explicit meter units")
    fps = plan["fps"]
    if type(fps) is not int or not 12 <= fps <= 120:
        raise ValueError("fps must be integer between 12 and 120")
    aspect = number(plan.get("aspect", 9 / 16), 0.1, 10)
    sensor = float(number(plan.get("sensor_height_mm", 36 if aspect < 1 else 24), 8, 70))
    safe = vector(
        plan.get("safe_zone", [0.08, 0.10, 0.82, 0.78] if aspect < 1 else [0.05, 0.06, 0.95, 0.92]), 4
    )
    if not 0 <= safe[0] < safe[2] <= 1 or not 0 <= safe[1] < safe[3] <= 1:
        raise ValueError("invalid normalized safe zone")
    rooms_raw = index(plan.get("rooms", []))
    props_raw = index(plan.get("objects", []))
    beats = index(plan.get("beats", []))
    if not rooms_raw or not beats:
        raise ValueError("rooms and story beats are required")
    rooms = {}
    for key, room in rooms_raw.items():
        axis = room.get("axis")
        if axis is not None:
            if not isinstance(axis, list) or len(axis) != 2:
                raise ValueError("axis requires two XY points")
            axis = (vector(axis[0], 2), vector(axis[1], 2))
            if math.dist(*axis) < 0.1:
                raise ValueError("axis line too short")
        initial = room.get("initial_axis_side")
        if initial is not None and (type(initial) is not int or initial not in (-1, 1)):
            raise ValueError("initial_axis_side must be ±1")
        rooms[key] = {"box": positive_box(room["box"]), "axis": axis, "initial": initial}
    for key, obj in props_raw.items():
        if obj.get("room") not in rooms:
            raise ValueError(f"unknown object room: {key}")
        b = positive_box(obj["box"])
        if not inside(b[:3], rooms[obj["room"]]["box"]) or not inside(b[3:], rooms[obj["room"]]["box"]):
            raise ValueError(f"object lies outside room: {key}")
        if obj.get("camera_blocker") is not None and type(obj["camera_blocker"]) is not bool:
            raise ValueError("camera_blocker must be boolean or omitted")
    shot_rows = []
    issues = []
    sides = {r: v["initial"] for r, v in rooms.items()}
    frame = 1
    previous = None
    previous_room = None
    last_wide = {}
    tight_run = 0
    min_shot = max(6, math.ceil(fps * 0.4))
    max_shot = math.ceil(fps * 7)

    def issue(code, beat=None, **detail):
        issues.append({"code": code, "beat_id": beat, **detail})

    for beat_id, beat in beats.items():
        room_id = beat.get("room")
        if room_id not in rooms:
            raise ValueError(f"unknown beat room: {beat_id}")
        room = rooms[room_id]
        kind = beat.get("kind")
        if kind not in STYLE:
            raise ValueError(f"unknown beat kind: {beat_id}")
        intent = required_text(beat.get("intent"), "cut intent")
        n = beat.get("duration_frames")
        if type(n) is not int or n < min_shot:
            raise ValueError(f"beat duration under minimum {min_shot} frames")
        focus = beat.get("focus")
        if not isinstance(focus, list) or not focus or len(set(focus)) != len(focus):
            raise ValueError(f"beat focus needs distinct explicit object IDs: {beat_id}")
        evidence = beat.get("evidence", [])
        if not isinstance(evidence, list) or len(set(evidence)) != len(evidence):
            raise ValueError("evidence must be unique IDs")
        reaction = beat.get("reaction_target")
        refs = set(focus + evidence + ([reaction] if reaction is not None else []))
        if any(x not in props_raw or props_raw[x]["room"] != room_id for x in refs):
            raise ValueError(f"beat focus/evidence object absent from room: {beat_id}")
        if previous_room != room_id and kind not in ("establish", "transition"):
            issue("ROOM_ENTRY_NEEDS_ESTABLISHING_SHOT", beat_id)
        if room["axis"] is None:
            issue("AXIS_UNMEASURED", beat_id)
        if any(x.get("camera_blocker") is None for x in props_raw.values() if x["room"] == room_id):
            issue("CAMERA_BLOCKER_STATUS_UNKNOWN", beat_id)
        if beat.get("reset_axis"):
            if kind not in ("establish", "transition"):
                issue("AXIS_RESET_REQUIRES_ESTABLISH_OR_TRANSITION", beat_id)
            else:
                sides[room_id] = None
        if kind == "reveal" and not evidence:
            issue("REVEAL_EVIDENCE_NOT_EXPLICIT", beat_id)
        eyeline = None
        if "eyeline" in beat:
            raw = beat["eyeline"]
            if (
                not isinstance(raw, list)
                or len(raw) != 2
                or any(x not in props_raw or props_raw[x]["room"] != room_id for x in raw)
            ):
                raise ValueError("eyeline must identify two known same-room objects")
            direction = norm(
                sub(
                    center(positive_box(props_raw[raw[1]]["box"])),
                    center(positive_box(props_raw[raw[0]]["box"])),
                )
            )
            eyeline = {
                "from": raw[0],
                "to": raw[1],
                "planned_center_direction": roundv(direction),
                "actual_eye_orientation_unmeasured": True,
            }
        elif kind == "dialogue":
            issue("DIALOGUE_EYELINE_UNDECLARED", beat_id)
        movement = None
        if "movement" in beat:
            movement_raw = beat["movement"]
            direction = movement_raw.get("screen_direction")
            if direction not in ("left", "right", "any"):
                raise ValueError("invalid screen direction")
            movement = {
                "start": vector(movement_raw["start"], 3),
                "end": vector(movement_raw["end"], 3),
                "screen_direction": direction,
            }
            if not inside(movement["start"], room["box"]) or not inside(movement["end"], room["box"]):
                raise ValueError("movement endpoints outside room")
        if kind == "action" and movement is None:
            issue("ACTION_MOTION_UNMEASURED", beat_id)
        primary_ids = list(
            dict.fromkeys((evidence + focus) if kind != "reveal" else (evidence or focus))
        )
        # Only use a reaction when explicitly specified by the writer and
        # duration affords meaningful motivated coverage. No invented cuts.
        parts = [(kind, primary_ids, n, intent, movement, eyeline)]
        if reaction is not None:
            if n < 2 * min_shot:
                issue("REACTION_TIME_BUDGET_INSUFFICIENT", beat_id)
            else:
                react_n = max(min_shot, round(n * 0.33))
                react_n = min(react_n, n - min_shot)
                parts = [
                    (kind, primary_ids, n - react_n, intent, movement, eyeline),
                    (
                        "reaction",
                        [reaction],
                        react_n,
                        "Reveal consequence on the explicitly designated reaction target",
                        None,
                        None,
                    ),
                ]
        for part_kind, ids, duration, purpose, move, eyes in parts:
            b = {k: positive_box(v["box"]) for k, v in props_raw.items() if v["room"] == room_id}
            obs = {k: bb for k, bb in b.items() if props_raw[k].get("camera_blocker") is not False}
            camera, rejected = choose_camera(
                room,
                ids,
                b,
                obs,
                part_kind,
                (sensor, aspect, safe),
                move,
                sides[room_id],
                previous if previous_room == room_id else None,
            )
            if camera is None:
                issue("NO_FEASIBLE_CAMERA", beat_id, targets=ids, rejected_candidates=rejected)
            else:
                if sides[room_id] is None and camera["axis_side"] is not None:
                    sides[room_id] = camera["axis_side"]
                size = camera["shot_size"]
                if size in ("wide", "medium-wide"):
                    tight_run = 0
                    last_wide[room_id] = frame
                elif size in ("close", "insert"):
                    tight_run += 1
                    if tight_run > 2:
                        issue("TIGHT_SHOTS_CONSECUTIVE", beat_id)
                else:
                    tight_run = 0
                previous = camera
            if duration > max_shot:
                issue("SHOT_LONGER_THAN_SEVEN_SECONDS", beat_id, frames=duration)
            if frame - last_wide.get(room_id, frame) > fps * 15:
                issue("WIDE_CONTEXT_STALE", beat_id)
            shot_rows.append(
                {
                    "id": f"shot-{len(shot_rows) + 1:03d}",
                    "beat_id": beat_id,
                    "room": room_id,
                    "kind": part_kind,
                    "intent": purpose,
                    "start_frame": frame,
                    "end_frame": frame + duration - 1,
                    "duration_frames": duration,
                    "focus": ids,
                    "evidence_present_in_target_geometry": [x for x in evidence if x in ids],
                    "eyeline": eyes,
                    "camera": camera,
                    "status": "PLANNED" if camera else "UNPLANNED",
                }
            )
            frame += duration
            previous_room = room_id
    return {
        "schema_version": 1,
        "status": "FAIL"
        if any(x["status"] == "UNPLANNED" for x in shot_rows)
        else "WARN"
        if issues
        else "PASS",
        "fps": fps,
        "total_frames": frame - 1,
        "duration_s": round((frame - 1) / fps, 4),
        "shot_count": len(shot_rows),
        "planned_shots": sum(x["status"] == "PLANNED" for x in shot_rows),
        "safe_zone_normalized": list(safe),
        "shots": shot_rows,
        "issues": issues,
        "scope": "Static pinhole/AABB candidate blocking and central-ray estimates; no rendered visibility, real occlusion, lens distortion, focus/eye animation, motion collision or release proof.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    args = parser.parse_args(argv)
    try:
        raw = args.plan.read_bytes()
        report = plan_cinematography(json.loads(raw))
        report["input_sha256"] = hashlib.sha256(raw).hexdigest()
        print(json.dumps(report, indent=2, allow_nan=False))
        return 2 if report["status"] == "FAIL" else 0
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(
            2,
            f"invalid cinematography plan: {exc if isinstance(exc, ValueError) else 'missing or invalid input'}\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
