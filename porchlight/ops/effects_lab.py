"""Bounded, deterministic action-timed VFX and prop dynamics planning.

All coordinates are metres, Blender XYZ (+Z up). A plan is not a simulation
of arbitrary mesh collisions, a measured render, or release approval.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from pathlib import Path

SCHEMA = "plotroar-effects-lab-v1"
MAX_EVENTS = 128
MAX_FRAMES = 3601
EPS = 1e-8


def number(x, lo, hi):
    if type(x) not in (int, float) or not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError(f"Expected finite number in [{lo},{hi}]")
    return float(x)


def vector(x):
    if not isinstance(x, (tuple, list)) or len(x) != 3:
        raise ValueError("Expected three-component vector")
    return tuple(number(v, -10000, 10000) for v in x)


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def scale(a, k):
    return tuple(x * k for x in a)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    return math.sqrt(dot(a, a))


def unit(a):
    n = norm(a)
    if n < EPS:
        raise ValueError("Degenerate direction")
    return scale(a, 1 / n)


def mix(a, b, t):
    return add(scale(a, 1 - t), scale(b, t))


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * t * (10 + t * (-15 + 6 * t))


def rotate(v, axis, theta):
    axis = unit(axis)
    return add(
        add(scale(v, math.cos(theta)), scale(cross(axis, v), math.sin(theta))),
        scale(axis, dot(axis, v) * (1 - math.cos(theta))),
    )


def stable_seed(key, seed):
    return int.from_bytes(hashlib.sha256(f"{seed}:{key}".encode()).digest()[:8], "big")


def aabb(value):
    lo, hi = vector(value["min_m"]), vector(value["max_m"])
    if any(a >= b for a, b in zip(lo, hi)):
        raise ValueError("Degenerate obstacle")
    return lo, hi


def segment_hits_box(start, end, box, pad=0):
    """Analytic segment-vs-expanded AABB, including containment."""
    lo, hi = box
    enter, leave = 0.0, 1.0
    for p, d, a, b in zip(start, sub(end, start), lo, hi):
        a -= pad
        b += pad
        if abs(d) < EPS:
            if p < a or p > b:
                return False
            continue
        t1, t2 = sorted(((a - p) / d, (b - p) / d))
        enter = max(enter, t1)
        leave = min(leave, t2)
        if enter > leave:
            return False
    return True


def trajectory_hits_box(origin, velocity, acceleration, t_end, box, pad=0):
    """Exact continuous quadratic point-path against expanded AABB."""
    lo, hi = box
    roots = {0.0, t_end}
    for i in range(3):
        a = 0.5 * acceleration[i]
        b = velocity[i]
        for edge in (lo[i] - pad, hi[i] + pad):
            c = origin[i] - edge
            if abs(a) < EPS:
                candidates = () if abs(b) < EPS else (-c / b,)
            else:
                d = b * b - 4 * a * c
                candidates = (
                    () if d < 0 else ((-b - math.sqrt(d)) / (2 * a), (-b + math.sqrt(d)) / (2 * a))
                )
            roots.update(t for t in candidates if 0 <= t <= t_end)
    times = sorted(roots)
    probes = times + [(a + b) / 2 for a, b in zip(times, times[1:])]
    for t in probes:
        pt = add(origin, add(scale(velocity, t), scale(acceleration, 0.5 * t * t)))
        if all(a - pad - EPS <= v <= b + pad + EPS for a, v, b in zip(lo, pt, hi)):
            return True
    return False


def inverse_square(power, distance, soft_radius=0.1):
    """Finite relative irradiance model (not photometric rendered lux)."""
    power = number(power, 0, 1e6)
    distance = number(distance, 0, 1e5)
    r = number(soft_radius, 0.001, 100)
    return power / (4 * math.pi * (distance * distance + r * r))


def contact_geometry(event, evidence):
    """A cue must bind an actual producer-declared measurement, not a guess."""
    if not evidence or evidence.get("measurement") != "evaluated_surface":
        return None, "No evaluated support measurement"
    if evidence.get("event_id") != event["id"] or evidence.get("frame") != event["frame"]:
        return None, "Ground measurement event/frame mismatch"
    if not isinstance(evidence.get("support"), str) or not evidence["support"]:
        return None, "Support identity missing"
    digest = evidence.get("source_sha256")
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(c not in "0123456789abcdef" for c in digest)
    ):
        return None, "Source provenance missing"
    point = vector(evidence["point_m"])
    normal = unit(vector(evidence["normal"]))
    gap = number(evidence["gap_m"], 0, 100)
    if abs(norm(vector(evidence["normal"])) - 1) > 1e-4 or normal[2] < 0.25:
        return None, "Contact normal is invalid or not a walkable support"
    if gap > number(event.get("max_gap_m", 0.02), 0, 0.2):
        return None, "Contact lies outside authored support tolerance"
    heading = vector(event.get("heading", (0, 1, 0)))
    along = sub(heading, scale(normal, dot(heading, normal)))
    if norm(along) < EPS:
        return None, "Heading is parallel to support normal"
    return {
        "point_m": point,
        "normal": normal,
        "forward": unit(along),
        "support": evidence["support"],
        "source_sha256": digest,
        "gap_m": gap,
    }, None


def drop_sample(event, age):
    """Exact multi-flight vertical bounce on one horizontal support plane.

    Dimensions are axis-aligned half extents; squash is volume-preserving
    with its lower face anchored to support. No arbitrary rigid body contacts.
    """
    p = vector(event["center_m"])
    half = vector(event["half_extents_m"])
    if min(half) <= 0:
        raise ValueError("Drop requires positive half extents")
    floor = number(event.get("floor_z_m", 0), -1000, 1000)
    g = number(event.get("gravity", 9.81), 0.1, 50)
    e = number(event.get("restitution", 0.45), 0, 0.9)
    vy = number(event.get("vertical_velocity_mps", 0), -30, 30)
    horizontal = vector(event.get("velocity_mps", (0, 0, 0)))
    if abs(horizontal[2]) > EPS:
        raise ValueError("Use vertical_velocity_mps for vertical release")
    h = p[2] - half[2] - floor
    if h < 0:
        raise ValueError("Drop begins inside ground support")
    t_hit = (vy + math.sqrt(vy * vy + 2 * g * h)) / g
    impact_speed = math.sqrt(vy * vy + 2 * g * h)
    t_hit = max(0.0, t_hit)
    age = max(0.0, age)
    t = age
    bounce = 0
    landed = False
    last_hit = None
    travel = 0.0
    speed_factor = 1.0
    if t < t_hit:
        z = h + vy * t - 0.5 * g * t * t
        travel = t
    else:
        travel = t_hit
        t -= t_hit
        last_hit = t_hit
        amplitude = impact_speed * e
        while amplitude > 0.05 and bounce < 24:
            duration = 2 * amplitude / g
            speed_factor *= 0.72
            if t < duration:
                z = amplitude * t - 0.5 * g * t * t
                travel += speed_factor * t
                break
            travel += speed_factor * duration
            t -= duration
            last_hit += duration
            amplitude *= e
            bounce += 1
        else:
            z = 0.0
            landed = True
    # Ground anchored secondary squash only at actual analytic impacts.
    # Compress then recover with C2 envelope, never let the box enter the floor.
    # Squash is only when sufficiently close to plane.
    squash = 0.0
    if last_hit is not None and age - last_hit < 0.14:
        phase = (age - last_hit) / 0.14
        squash = 0.16 * math.sin(math.pi * ease(phase)) ** 2
    sz = 1 - squash
    lateral = 1 / math.sqrt(sz)
    center = (
        p[0] + horizontal[0] * travel,
        p[1] + horizontal[1] * travel,
        floor + half[2] * sz + max(0.0, z),
    )
    bounds = (
        tuple(center[i] - half[i] * ([lateral, lateral, sz][i]) for i in range(3)),
        tuple(center[i] + half[i] * ([lateral, lateral, sz][i]) for i in range(3)),
    )
    return {
        "center_m": center,
        "scale_xyz": [lateral, lateral, sz],
        "ground_gap_m": max(0.0, z),
        "bounce_index": bounce,
        "resting": landed,
        "bounds_m": bounds,
        "last_impact_s": last_hit,
        "geometry_state": "analytic horizontal-plane proxy; actual mesh containment UNKNOWN",
    }


def hinge_sample(event, age):
    """Fixed pivot and axis with C2 open/overshoot/settle easing."""
    axis = unit(vector(event["axis"]))
    pivot = vector(event["pivot_m"])
    arm = vector(event["center_offset_m"])
    angle = number(event["angle_rad"], -math.pi, math.pi)
    life = number(event["life_s"], 0.05, 30)
    t = max(0.0, min(1.0, age / life))
    overshoot = number(event.get("overshoot_rad", 0), 0, 0.3)
    if t < 0.8:
        theta = (angle + math.copysign(overshoot, angle)) * ease(t / 0.8)
    else:
        theta = (angle + math.copysign(overshoot, angle)) + (
            angle - (angle + math.copysign(overshoot, angle))
        ) * ease((t - 0.8) / 0.2)
    return {
        "pivot_m": pivot,
        "axis": axis,
        "angle_rad": theta,
        "center_m": add(pivot, rotate(arm, axis, theta)),
        "pivot_distance_m": norm(arm),
        "geometry_state": "fixed pivot; swept mesh containment UNKNOWN",
    }


def particle(event, index, age, origin, normal, obstacles, camera):
    life = number(event.get("life_s", 0.7), 0.05, 12)
    if age < 0 or age >= life:
        return None
    rng = random.Random(stable_seed(event["id"], event.get("seed", 0)) + index)
    heading = rng.uniform(0, 2 * math.pi)
    tangent1 = unit(cross(normal, (1, 0, 0) if abs(normal[0]) < 0.8 else (0, 1, 0)))
    tangent2 = cross(normal, tangent1)
    sparks = event["kind"] == "sparks"
    velocity = add(
        scale(
            add(scale(tangent1, math.cos(heading)), scale(tangent2, math.sin(heading))),
            rng.uniform(0.7, 2.4) if sparks else rng.uniform(0.2, 0.8),
        ),
        scale(normal, rng.uniform(0.7, 2.2) if sparks else rng.uniform(0.25, 1.1)),
    )
    gravity = number(event.get("gravity", 9.81), 0.1, 50)
    td = 2 * dot(velocity, normal) / gravity
    t = min(age, td)
    radius = number(event.get("radius_m", 0.01 if sparks else 0.025), 0.001, 0.25)
    origin = add(origin, scale(normal, radius))
    acceleration = scale(normal, -gravity)
    location = add(origin, add(scale(velocity, t), scale(acceleration, 0.5 * t * t)))
    # Full continuous flight history: once an authored obstacle intersects
    # the sphere's expanded box proxy, it remains suppressed, never reappears.
    blocked = any(
        trajectory_hits_box(origin, velocity, acceleration, t, box, radius) for box in obstacles
    )
    occluded = (
        any(segment_hits_box(camera, location, box, radius) for box in obstacles) if camera else None
    )
    if blocked or occluded:
        return {
            "id": f"{event['id']}:{index}",
            "suppressed": True,
            "reason": "scoped obstacle sweep" if blocked else "scoped camera ray obstruction",
        }
    tail_t = max(0.0, t - 0.035)
    tail = add(origin, add(scale(velocity, tail_t), scale(acceleration, 0.5 * tail_t * tail_t)))
    return {
        "id": f"{event['id']}:{index}",
        "kind": event["kind"],
        "center_m": location,
        "radius_m": radius,
        "trail_tail_m": tail if sparks else None,
        "style": "emissive ember streak" if sparks else "soft dust mote",
        "opacity": (1 - age / life) ** 2,
        "occlusion": "clear within declared AABBs" if camera else "UNKNOWN",
        "suppressed": False,
    }


def build_plan(config):
    fps = config["fps"]
    count = config["frame_count"]
    if (
        type(fps) is not int
        or not 12 <= fps <= 60
        or type(count) is not int
        or not 1 <= count <= MAX_FRAMES
    ):
        raise ValueError("Invalid bounded FPS/frame count")
    events = config["events"]
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise ValueError("Too many events")
    obstacles = [aabb(x) for x in config.get("obstacles", [])]
    if len(obstacles) > 128:
        raise ValueError("Too many scoped obstacles")
    camera = vector(config["camera_m"]) if "camera_m" in config else None
    max_active = config.get("max_active", 16)
    max_particles = config.get("max_particles", 96)
    max_lights = config.get("max_lights", 8)
    max_props = config.get("max_props", 8)
    if any(
        type(v) is not int or not 1 <= v <= limit
        for v, limit in ((max_active, 32), (max_particles, 256), (max_lights, 16), (max_props, 16))
    ):
        raise ValueError("Invalid effect budgets")
    evidence = {}
    for item in config.get("surface_evidence", []):
        if item["event_id"] in evidence:
            raise ValueError("Duplicate surface evidence")
        evidence[item["event_id"]] = item
    ids = set()
    prepared = []
    unknown = []
    for raw in events:
        event = dict(raw, fps=fps)
        identifier = event["id"]
        if not isinstance(identifier, str) or not identifier or identifier in ids:
            raise ValueError("Duplicate/invalid event ID")
        ids.add(identifier)
        frame = event["frame"]
        if type(frame) is not int or not 1 <= frame <= count:
            raise ValueError("Event frame out of bounds")
        kind = event["kind"]
        if kind not in ("footprint", "dust", "sparks", "energy", "drop", "hinge"):
            raise ValueError("Unknown effect kind")
        life = number(event.get("life_s", 1), 0.05, 30)
        event["life_s"] = life
        priority = event.get("priority", 0)
        if type(priority) is not int or not 0 <= priority <= 100:
            raise ValueError("Invalid effect priority")
        event["priority"] = priority
        if type(event.get("seed", 0)) is not int:
            raise ValueError("Seed must be integer")
        if kind in ("footprint", "dust", "sparks"):
            hit, reason = contact_geometry(event, evidence.get(identifier))
            if not hit:
                unknown.append({"event_id": identifier, "reason": reason})
                continue
            event["contact"] = hit
        if kind == "energy":
            vector(event["origin_m"])
            vector(event["target_m"])
            number(event.get("charge_fraction", 0.35), 0.05, 0.95)
        if kind == "drop":
            drop_sample(event, 0)
        if kind == "hinge":
            hinge_sample(event, 0)
        prepared.append(event)
    if sum(e["kind"] in ("drop", "hinge") for e in prepared) > max_props:
        raise ValueError("Persistent prop budget exceeded; cannot silently omit geometry")
    rows = []
    for frame in range(1, count + 1):
        # Props persist in settled state rather than vanishing with visual FX.
        props = [e for e in prepared if e["kind"] in ("drop", "hinge") and e["frame"] <= frame]
        active = [
            e
            for e in prepared
            if e["kind"] not in ("drop", "hinge")
            and e["frame"] <= frame
            and (frame - e["frame"]) / fps < e["life_s"]
        ]
        active.sort(key=lambda e: (-e["priority"], e["frame"], e["id"]))
        omitted = [e["id"] for e in active[max_active:]]
        row = {
            "frame": frame,
            "effects": [],
            "particles": [],
            "lights": [],
            "props": [],
            "budget_omissions": omitted,
        }
        for e in props + active[:max_active]:
            age = (frame - e["frame"]) / fps
            u = age / e["life_s"]
            kind = e["kind"]
            if kind in ("footprint", "dust", "sparks"):
                hit = e["contact"]
                normal = hit["normal"]
                origin = add(hit["point_m"], scale(normal, 0.003))
                if kind == "footprint":
                    row["effects"].append(
                        {
                            "id": e["id"],
                            "kind": kind,
                            "center_m": origin,
                            "normal": normal,
                            "forward": hit["forward"],
                            "opacity": (1 - u) ** 2,
                            "support_evidence": hit,
                        }
                    )
                    pwr = number(e.get("power_w", 30), 0, 1000) * (1 - u) ** 2
                    if len(row["lights"]) < max_lights:
                        row["lights"].append(
                            {
                                "id": e["id"],
                                "position_m": add(origin, scale(normal, 0.06)),
                                "power_w": pwr,
                                "relative_probe_1m": inverse_square(pwr, 1.0),
                            }
                        )
                    else:
                        omitted.append(e["id"] + ":light")
                else:
                    num = e.get("count", 12)
                    if type(num) is not int or not 1 <= num <= 64:
                        raise ValueError("Invalid burst count")
                    for i in range(num):
                        if len(row["particles"]) >= max_particles:
                            omitted.append(f"{e['id']}:{i}")
                            continue
                        p = particle(e, i, age, origin, normal, obstacles, camera)
                        if p:
                            row["particles"].append(p)
            elif kind == "energy":
                release = number(e.get("charge_fraction", 0.35), 0.05, 0.95)
                origin, target = vector(e["origin_m"]), vector(e["target_m"])
                if u < release:
                    head = tail = origin
                    charge = ease(u / release)
                    phase = "charge"
                else:
                    f = ease((u - release) / (1 - release))
                    head = mix(origin, target, f)
                    tail = mix(origin, head, max(0.0, 1 - 0.18 / max(f, 0.18)))
                    charge = 1.0
                    phase = "travel"
                blocked = any(segment_hits_box(tail, head, b, 0.02) for b in obstacles)
                row["effects"].append(
                    {
                        "id": e["id"],
                        "kind": "energy",
                        "phase": phase,
                        "head_m": head,
                        "tail_m": tail,
                        "charge": charge,
                        "suppressed": blocked,
                        "obstruction_scope": "declared AABBs",
                    }
                )
            elif kind == "drop":
                row["props"].append({"id": e["id"], "kind": kind, **drop_sample(e, age)})
            else:
                row["props"].append({"id": e["id"], "kind": kind, **hinge_sample(e, age)})
        rows.append(row)
    return {
        "schema": SCHEMA,
        "fps": fps,
        "frame_count": count,
        "frames": rows,
        "unknown_events": unknown,
        "evidence_kind": "authored_vfx_plan",
        "collision_status": "UNKNOWN",
        "artistic_approval": False,
        "release_authorized": False,
        "limitations": [
            "Producer-supplied surface measurements must be independently bound to actual geometry.",
            "Scoped AABB suppressions and plane/hinge proxy calculations do not prove actual scene mesh collision freedom.",
        ],
    }


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    a = parser.parse_args()
    if a.config.resolve() == a.output.resolve():
        raise ValueError("Refusing to overwrite input")
    plan = build_plan(json.loads(a.config.read_text()))
    a.output.write_text(json.dumps(plan, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    cli()
