"""Original reusable whole-character pose/performance recipes and retargeting.

Renderer-independent authored samples, Z-up XYZ metres. Uses the existing
Motion Rig Lab's two-link IK, avoiding duplicate skeletal math. No downloaded
motion or models, rendering, or claims of measured geometry.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from .motion_rig_lab import add, length, mix, mul, smooth, solve

SCHEMA = "plotroar-performance-v1"
OUTPUT_SCHEMA = "plotroar-performance-retarget-v1"
CHAINS = ("left_arm", "right_arm", "left_leg", "right_leg")
ACTIONS = ("offer_parcel", "double_take", "accuse")
POSES = {
    "neutral": ((-0.18, 0.12, -0.75), (0.18, 0.12, -0.75)),
    "open": ((-0.32, 0.40, -0.28), (0.32, 0.40, -0.28)),
    "braced": ((-0.32, 0.12, -0.63), (0.32, 0.12, -0.63)),
    "recoil": ((-0.42, -0.20, 0.25), (0.42, -0.20, 0.25)),
    "accuse": ((-0.18, 0.12, -0.75), (0.08, 0.92, 0.12)),
}


def number(v, low, high, label):
    if type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high:
        raise ValueError(f"Invalid {label}")
    return float(v)


def vector(v, limit=10):
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise ValueError("Expected finite 3-vector")
    return tuple(number(x, -limit, limit, "vector coordinate") for x in v)


def standard_rig(scale=1.0):
    """Example original block character proportions, not a Roblox asset."""
    scale = number(scale, 0.5, 2, "rig scale")
    return {
        "root_origin_m": [0, 0, 0.78 * scale],
        "root_scale_m": scale,
        "chains": {
            "left_arm": {
                "offset_m": [-0.25 * scale, 0, 0.5 * scale],
                "upper_m": 0.35 * scale,
                "lower_m": 0.35 * scale,
                "pole": [-1, 0.1, 0],
            },
            "right_arm": {
                "offset_m": [0.25 * scale, 0, 0.5 * scale],
                "upper_m": 0.35 * scale,
                "lower_m": 0.35 * scale,
                "pole": [1, 0.1, 0],
            },
            "left_leg": {
                "offset_m": [-0.13 * scale, 0, 0],
                "upper_m": 0.4 * scale,
                "lower_m": 0.4 * scale,
                "pole": [0, 1, 0],
            },
            "right_leg": {
                "offset_m": [0.13 * scale, 0, 0],
                "upper_m": 0.4 * scale,
                "lower_m": 0.4 * scale,
                "pole": [0, 1, 0],
            },
        },
        "anchors": {
            "foot_L": [-0.13 * scale, 0, 0.04 * scale],
            "foot_R": [0.13 * scale, 0, 0.04 * scale],
            "grip_L": [-0.21 * scale, 0.52 * scale, 1.1 * scale],
            "grip_R": [0.21 * scale, 0.52 * scale, 1.1 * scale],
        },
    }


def _sample(action, t):
    # Anticipation, hold, reaction, independently detailed exits. Each pose
    # returns to the same neutral target and root at both clip boundaries.
    if action == "offer_parcel":
        w = smooth(t / 0.28) * smooth((1 - t) / 0.28)
        arm = tuple(mix(a, b, w) for a, b in zip(POSES["neutral"], POSES["open"]))
        root = (0, 0.025 * w, -0.025 * w)
        grip = 1.0 if 0.28 <= t <= 0.72 else w
    elif action == "double_take":
        if t < 0.22:
            w = smooth(t / 0.22)
            arm = tuple(mix(a, b, w) for a, b in zip(POSES["neutral"], POSES["braced"]))
            root = (0, -0.035 * w, -0.045 * w)
        elif t < 0.47:
            w = smooth((t - 0.22) / 0.25)
            arm = tuple(mix(a, b, w) for a, b in zip(POSES["braced"], POSES["recoil"]))
            root = (0.04 * w, -0.035 - 0.015 * w, -0.045 + 0.04 * w)
        else:
            w = smooth((t - 0.47) / 0.53)
            arm = tuple(mix(a, b, w) for a, b in zip(POSES["recoil"], POSES["neutral"]))
            root = (0.04 * (1 - w), -0.05 * (1 - w), -0.005 * (1 - w))
        grip = 0.0
    else:
        w = smooth(t / 0.25) * smooth((1 - t) / 0.35)
        arm = tuple(mix(a, b, w) for a, b in zip(POSES["neutral"], POSES["accuse"]))
        root = (0, 0.05 * w, -0.035 * w)
        grip = 0.0
    return {
        "root_offset": root,
        "chains": {
            "left_arm": {"target": arm[0], "anchor": "grip_L" if grip else None, "anchor_weight": grip},
            "right_arm": {
                "target": arm[1],
                "anchor": "grip_R" if grip else None,
                "anchor_weight": grip,
            },
            "left_leg": {"target": [0, 0, -0.9], "anchor": "foot_L", "anchor_weight": 1.0},
            "right_leg": {"target": [0, 0, -0.9], "anchor": "foot_R", "anchor_weight": 1.0},
        },
    }


def authored_clip(action, duration=1.5, fps=24):
    if action not in ACTIONS or type(fps) is not int or not 12 <= fps <= 60:
        raise ValueError("Unsupported action/FPS")
    duration = number(duration, 0.5, 30, "duration")
    samples = round(duration * fps) + 1
    return {
        "schema": SCHEMA,
        "action": action,
        "source": "original procedural performance recipe",
        "fps": fps,
        "reference_proportions": {name: 0.5 for name in CHAINS},
        "frames": [{"frame": i + 1, **_sample(action, i / (samples - 1))} for i in range(samples)],
    }


def retarget(clip, rig, *, ratio_tolerance=0.12, max_contact_error_m=0.002):
    """Retarget normalized chain goals to actual target proportions and anchors.

    Source motion uses the same explicit semantic contract, suitable for
    reviewed user-supplied motion only. No ambiguous name inference, rig
    auto-detection or axis conversion guessing.
    """
    if clip.get("schema") != SCHEMA:
        raise ValueError("Unsupported motion schema")
    fps = clip["fps"]
    frames = clip["frames"]
    if type(fps) is not int or not 12 <= fps <= 60 or not 2 <= len(frames) <= 1801:
        raise ValueError("Invalid motion coverage")
    if set(rig["chains"]) != set(CHAINS) or set(clip["reference_proportions"]) != set(CHAINS):
        raise ValueError("Exact canonical semantic mapping required")
    ratio_tolerance = number(ratio_tolerance, 0, 0.25, "proportion tolerance")
    max_contact_error_m = number(max_contact_error_m, 0, 0.05, "contact tolerance")
    origin = vector(rig["root_origin_m"], 1000)
    root_scale = number(rig["root_scale_m"], 0.1, 10, "root scale")
    anchors = {name: vector(p, 1000) for name, p in rig["anchors"].items()}
    for name in CHAINS:
        c = rig["chains"][name]
        upper = number(c["upper_m"], 0.05, 2, "upper length")
        lower = number(c["lower_m"], 0.05, 2, "lower length")
        if (
            abs(
                upper / (upper + lower)
                - number(clip["reference_proportions"][name], 0.05, 0.95, "reference ratio")
            )
            > ratio_tolerance
        ):
            raise ValueError(f"Incompatible proportions for {name}")
        vector(c["offset_m"])
        vector(c["pole"])
        if length(c["pole"]) < 1e-6:
            raise ValueError("Degenerate pole")
    previous = {}
    rows = []
    failures = []
    for n, frame in enumerate(frames, 1):
        if (
            type(frame["frame"]) is not int
            or frame["frame"] != n
            or set(frame["chains"]) != set(CHAINS)
        ):
            raise ValueError("Incomplete or ambiguous frame channels")
        root = add(origin, mul(vector(frame["root_offset"], 1), root_scale))
        row = {"frame": n, "time_s": (n - 1) / fps, "root_m": root, "chains": {}}
        for name in CHAINS:
            c = rig["chains"][name]
            sample = frame["chains"][name]
            shoulder = add(root, vector(c["offset_m"]))
            reach = c["upper_m"] + c["lower_m"]
            neutral = add(shoulder, mul(vector(sample["target"], 1.5), reach))
            w = number(sample.get("anchor_weight", 0), 0, 1, "anchor weight")
            anchor = sample.get("anchor")
            if (w > 0 and anchor not in anchors) or (
                w == 0 and anchor is not None and anchor not in anchors
            ):
                raise ValueError("Unmapped contact anchor")
            target = anchors[anchor] if anchor is not None else neutral
            pole = add(shoulder, mul(vector(c["pole"]), reach))
            p = solve(
                shoulder,
                target,
                c["upper_m"],
                c["lower_m"],
                pole,
                previous=previous.get(name),
                weight=w,
                neutral=neutral,
            )
            prior = previous.get(name)
            error = math.dist(p.end, target) if w == 1 else None
            speed = math.dist(prior.end, p.end) * fps if prior else None
            state = "PASS"
            if (
                p.clamp_error_m > max_contact_error_m
                or error is not None
                and error > max_contact_error_m
            ):
                state = "FAIL"
                failures.append(
                    {
                        "frame": n,
                        "chain": name,
                        "reason": "Unreachable target/contact",
                        "error_m": max(p.clamp_error_m, error or 0.0),
                    }
                )
            if speed is not None and speed > number(
                rig.get("max_end_speed_mps", 10), 0.1, 50, "endpoint speed cap"
            ):
                state = "FAIL"
                failures.append(
                    {"frame": n, "chain": name, "reason": "Endpoint discontinuity", "speed_mps": speed}
                )
            row["chains"][name] = {
                "root_m": p.root,
                "joint_m": p.joint,
                "end_m": p.end,
                "upper_rotation_wxyz": p.upper_rotation,
                "lower_rotation_wxyz": p.lower_rotation,
                "anchor": anchor,
                "anchor_weight": w,
                "planned_contact_point_m": target if w == 1 else None,
                "planned_contact_error_m": error,
                "target_clamp_m": p.clamp_error_m,
                "end_speed_mps": speed,
                "status": state,
            }
            previous[name] = p
        rows.append(row)
    # Pose assets can be mixed at independently authored phase boundaries.
    return {
        "schema": OUTPUT_SCHEMA,
        "action": str(clip.get("action", "user_motion")),
        "fps": fps,
        "status": "FAIL" if failures else "PASS",
        "frames": rows,
        "failures": failures,
        "target_chain_lengths": {
            k: [rig["chains"][k]["upper_m"], rig["chains"][k]["lower_m"]] for k in CHAINS
        },
        "target_root_origin_m": origin,
        "target_chain_offsets_m": {k: rig["chains"][k]["offset_m"] for k in CHAINS},
        "evidence_kind": "authored_pose_plan",
        "artistic_approval": False,
        "release_authorized": False,
        "limitations": [
            "Anchor contact is planned world-point alignment, not evaluated surface or ownership.",
            "No full-body balance, mesh collision, skin deformation or production approval.",
        ],
    }


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--action", choices=ACTIONS)
    p.add_argument("--input", type=Path)
    p.add_argument("--rig", type=Path)
    p.add_argument("--scale", type=float, default=1.0)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--duration", type=float, default=1.5)
    p.add_argument("--fps", type=int, default=24)
    a = p.parse_args()
    if (a.action is None) == (a.input is None):
        p.error("Select exactly one original action or standardized input clip")
    if a.output.resolve() in {x.resolve() for x in (a.input, a.rig) if x is not None}:
        p.error("Output may not overwrite input")
    clip = authored_clip(a.action, a.duration, a.fps) if a.action else json.loads(a.input.read_text())
    rig = json.loads(a.rig.read_text()) if a.rig else standard_rig(a.scale)
    result = retarget(clip, rig)
    a.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    if result["status"] == "FAIL":
        raise SystemExit(1)


if __name__ == "__main__":
    cli()
