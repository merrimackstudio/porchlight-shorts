"""Reusable analytic articulated motion recipes and continuous two-bone poses.

Coordinates: right-handed Blender world metres, +Z up, +Y forward.
This is authored motion data, NOT evaluated geometry or release approval.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path

EPS = 1e-8
SCHEMA = "plotroar-motion-rig-v1"
ACTIONS = ("reach", "carry", "point", "react", "footstep")
Vec = tuple[float, float, float]
Quat = tuple[float, float, float, float]


def vec(value):
    if len(value) != 3 or not all(math.isfinite(x) for x in value):
        raise ValueError("Expected finite three-component position")
    return tuple(float(x) for x in value)


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def mul(a, k):
    return tuple(x * k for x in a)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def length(a):
    return math.sqrt(dot(a, a))


def unit(a):
    n = length(a)
    if n < EPS:
        raise ValueError("Zero direction")
    return mul(a, 1 / n)


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def mix(a, b, w):
    return add(mul(a, 1 - w), mul(b, w))


def smooth(x):
    """C2 (zero velocity AND acceleration at endpoints)."""
    x = max(0.0, min(1.0, x))
    return x * x * x * (10 + x * (-15 + 6 * x))


def project(v, n):
    return sub(v, mul(n, dot(v, n)))


def quat_basis(x, y, z):
    """Convert proper orthonormal matrix (columns x,y,z) to WXYZ quaternion."""
    m = tuple(zip(x, y, z))
    trace = sum(m[i][i] for i in range(3))
    if trace > 0:
        s = math.sqrt(trace + 1) * 2
        q = (s / 4, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s)
    else:
        i = max(range(3), key=lambda j: m[j][j])
        j = (i + 1) % 3
        k = (i + 2) % 3
        s = math.sqrt(max(0.0, 1 + m[i][i] - m[j][j] - m[k][k])) * 2
        v = [0.0, 0.0, 0.0]
        v[i] = s / 4
        v[j] = (m[j][i] + m[i][j]) / s
        v[k] = (m[k][i] + m[i][k]) / s
        q = ((m[k][j] - m[j][k]) / s, *v)
    return unit(q)


def rotation(direction, normal, previous=None):
    y = unit(direction)
    z = unit(project(normal, y))
    x = unit(cross(y, z))
    q = quat_basis(x, y, z)
    # Same physical orientation, same quaternion hemisphere: no 360° flip.
    return mul(q, -1) if previous is not None and dot(q, previous) < 0 else q


def quaternion_angle(a, b):
    return 2 * math.acos(min(1, max(0, abs(dot(a, b)))))


@dataclass(frozen=True)
class Pose:
    root: Vec
    joint: Vec
    end: Vec
    target: Vec
    requested_target: Vec
    direction: Vec
    bend: Vec
    upper_rotation: Quat
    lower_rotation: Quat
    weight: float
    clamp_error_m: float
    pole_fallback: bool
    hemisphere_adjusted: bool


def solve(root, target, upper, lower, pole, *, previous=None, weight=1.0, neutral=None):
    """Solve actual links, preserving requested reach and reporting any clamp.

    Pole is a WORLD POINT (not a local direction). Optional blending takes place
    in target space; output positions are always re-solved at fixed lengths.
    Previous pose transports the bend plane through degenerate pole/target cases.
    """
    root, target, pole = vec(root), vec(target), vec(pole)
    if not all(math.isfinite(x) and x > EPS for x in (upper, lower)):
        raise ValueError("Lengths must be positive finite metres")
    if not math.isfinite(weight) or not 0 <= weight <= 1:
        raise ValueError("IK weight must lie in [0,1]")
    if weight < 1 and neutral is None:
        raise ValueError("Partial weight requires an explicit neutral target")
    weighted = mix(vec(neutral), target, weight) if neutral is not None else target
    delta = sub(weighted, root)
    distance = length(delta)
    axis = unit(delta) if distance >= EPS else (previous.direction if previous else (0.0, 1.0, 0.0))
    margin = min(upper, lower) * 1e-6
    d = max(abs(upper - lower) + margin, min(upper + lower - margin, distance))
    desired = project(sub(pole, root), axis)
    transport = project(previous.bend, axis) if previous else (0.0, 0.0, 0.0)
    fallback = length(desired) < 1e-6
    if fallback:
        desired = transport
        if length(desired) < 1e-6:
            basis = min(
                ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), key=lambda x: abs(dot(x, axis))
            )
            desired = project(basis, axis)
    bend = unit(desired)
    hemisphere_adjusted = False
    if previous and length(transport) >= 1e-6 and dot(bend, transport) < 0:
        # Explicitly retain continuity instead of letting an unstable pole
        # reflection cause a frame-to-frame elbow reversal. Flag it for review.
        bend = mul(bend, -1)
        hemisphere_adjusted = True
    along = (upper * upper - lower * lower + d * d) / (2 * d)
    height = math.sqrt(max(0.0, upper * upper - along * along))
    joint = add(root, add(mul(axis, along), mul(bend, height)))
    end = add(root, mul(axis, d))
    normal = unit(cross(axis, bend))
    return Pose(
        root,
        joint,
        end,
        weighted,
        target,
        axis,
        bend,
        rotation(sub(joint, root), normal, previous.upper_rotation if previous else None),
        rotation(sub(end, joint), normal, previous.lower_rotation if previous else None),
        weight,
        length(sub(end, weighted)),
        fallback,
        hemisphere_adjusted,
    )


def recipe(action, u, upper, lower):
    """Original illustrative single-chain choreography in length-scaled metres.

    Each intentional contact is a planned exact world point. It is not claimed
    to be actual prop ownership or measured skin/sole contact.
    """
    reach = upper + lower
    u = max(0.0, min(1.0, u))
    root = (0.0, 0.0, 0.0)
    neutral = (0.12 * reach, 0.22 * reach, -0.66 * reach)
    pole = (0.65 * reach, -0.3 * reach, -0.15 * reach)
    contact = None
    weight = 1.0
    if action == "reach":
        goal = (0.05 * reach, 0.78 * reach, 0.24 * reach)
        w = smooth(u / 0.35) * smooth((1 - u) / 0.25)
        target = mix(neutral, goal, w)
        if 0.35 <= u <= 0.75:
            contact = {"id": "grip", "target_m": goal}
    elif action == "carry":
        # Chest-level carry with root travel; held point follows the root.
        root = (0.0, 0.18 * reach * smooth(u), 0.0)
        goal = add(root, (0.1 * reach, 0.55 * reach, -0.18 * reach))
        target = goal
        neutral = add(root, neutral)
        pole = add(root, pole)
        contact = {"id": "carry", "target_m": goal}
    elif action == "point":
        extend = smooth(u / 0.27) * smooth((1 - u) / 0.30)
        target = mix(neutral, (0.10 * reach, 0.89 * reach, 0.18 * reach), extend)
        weight = extend
    elif action == "react":
        # Anticipatory dip, then open elbow, then settle, avoiding snap.
        if u < 0.2:
            target = mix(neutral, (-0.08 * reach, 0.12 * reach, -0.78 * reach), smooth(u / 0.2))
        elif u < 0.52:
            target = mix(
                (-0.08 * reach, 0.12 * reach, -0.78 * reach),
                (0.48 * reach, 0.50 * reach, 0.43 * reach),
                smooth((u - 0.2) / 0.32),
            )
        else:
            target = mix((0.48 * reach, 0.50 * reach, 0.43 * reach), neutral, smooth((u - 0.52) / 0.48))
    elif action == "footstep":
        # Hip follows travel only during swing. Sole endpoints stay exactly
        # world-locked in authored plant phases.
        root = (0.0, 0.45 * reach * smooth((u - 0.2) / 0.65), 0.82 * reach)
        pole = add(root, (0.0, 1.0, 0.0))
        if u <= 0.2:
            target = (0.0, 0.0, 0.0)
            contact = {"id": "foot_plant_before", "target_m": target}
        elif u >= 0.85:
            target = (0.0, 0.45 * reach, 0.0)
            contact = {"id": "foot_plant_after", "target_m": target}
        else:
            t = (u - 0.2) / 0.65
            target = (0.0, 0.45 * reach * smooth(t), 0.18 * reach * math.sin(math.pi * smooth(t)) ** 2)
        neutral = target
    else:
        raise ValueError("Unknown motion recipe")
    return root, target, pole, weight, neutral, contact


def build_clip(action, duration=1.5, fps=24, upper=0.4, lower=0.4):
    """Sample deterministic frame-aligned recipe including exact end frame."""
    if action not in ACTIONS or type(fps) is not int or not 12 <= fps <= 60:
        raise ValueError("Unknown recipe or unsupported FPS")
    if not math.isfinite(duration) or not 0.25 <= duration <= 30:
        raise ValueError("Duration must be .25–30 seconds")
    if not all(math.isfinite(x) and 0.05 <= x <= 2 for x in (upper, lower)):
        raise ValueError("Recipe links must be .05–2 metres")
    intervals = max(1, round(duration * fps))
    frames = []
    previous = None
    for n in range(intervals + 1):
        root, target, pole, weight, neutral, contact = recipe(action, n / intervals, upper, lower)
        p = solve(root, target, upper, lower, pole, previous=previous, weight=weight, neutral=neutral)
        angular = (
            None
            if previous is None
            else max(
                quaternion_angle(p.upper_rotation, previous.upper_rotation),
                quaternion_angle(p.lower_rotation, previous.lower_rotation),
            )
            * fps
        )
        frames.append(
            {
                "frame": n + 1,
                "time_s": n / fps,
                "root_m": p.root,
                "joint_m": p.joint,
                "end_m": p.end,
                "target_m": p.target,
                "requested_target_m": p.requested_target,
                "upper_rotation_wxyz": p.upper_rotation,
                "lower_rotation_wxyz": p.lower_rotation,
                "ik_weight": p.weight,
                "clamp_error_m": p.clamp_error_m,
                "pole_fallback": p.pole_fallback,
                "pole_hemisphere_adjusted": p.hemisphere_adjusted,
                "max_angular_speed_rad_s": angular,
                "planned_contact": contact,
                "planned_contact_error_m": length(sub(p.end, contact["target_m"])) if contact else None,
            }
        )
        previous = p
    contacts = []
    for row in frames:
        c = row["planned_contact"]
        if c is not None:
            if (
                contacts
                and contacts[-1]["id"] == c["id"]
                and contacts[-1]["end_frame"] == row["frame"] - 1
            ):
                contacts[-1]["end_frame"] = row["frame"]
            else:
                contacts.append({"id": c["id"], "start_frame": row["frame"], "end_frame": row["frame"]})
    return {
        "schema": SCHEMA,
        "action": action,
        "coordinates": "right-handed XYZ metres; +Z up; +Y forward",
        "fps": fps,
        "duration_s": intervals / fps,
        "upper_length_m": upper,
        "lower_length_m": lower,
        "frames": frames,
        "planned_contacts": contacts,
        "evidence_kind": "authored_pose_plan",
        "artistic_approval": False,
        "release_authorized": False,
        "limitations": [
            "No evaluated mesh intersections, skin weights or visual proof.",
            "Contact target is a planned point; use evaluated Blender/director evidence for actual contact.",
        ],
    }


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--action", choices=ACTIONS, required=True)
    p.add_argument("--duration", type=float, default=1.5)
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--upper", type=float, default=0.4)
    p.add_argument("--lower", type=float, default=0.4)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    clip = build_clip(a.action, a.duration, a.fps, a.upper, a.lower)
    a.output.write_text(json.dumps(clip, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    cli()
