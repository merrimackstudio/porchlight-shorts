"""Metric scene blocking and camera coverage audit for original layout plans.

AABB-only static planning, not mesh collision, fire-code or visual certification.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import re
from pathlib import Path

EPS = 1e-6
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
TEMPLATES = ("supermarket", "apartment", "office")


def num(x, low=None, high=None):
    if (
        type(x) not in (int, float)
        or not math.isfinite(x)
        or (low is not None and x < low)
        or (high is not None and x > high)
    ):
        raise ValueError("expected finite number in specified bounds")
    return float(x)


def vec(x, n):
    if not isinstance(x, (tuple, list)) or len(x) != n:
        raise ValueError(f"expected {n}-component vector")
    return tuple(num(v) for v in x)


def ident(x):
    if not isinstance(x, str) or not ID.fullmatch(x):
        raise ValueError("invalid identifier")
    return x


def obj(x):
    if not isinstance(x, dict):
        raise ValueError("expected object")
    return x


def arr(x):
    if not isinstance(x, list):
        raise ValueError("expected array")
    return x


def records(items):
    out = {}
    for item in arr(items):
        item = obj(item)
        key = ident(item["id"])
        if key in out:
            raise ValueError(f"duplicate identifier: {key}")
        out[key] = item
    return out


def box(x):
    b = vec(x, 6)
    if any(b[i + 3] <= b[i] for i in range(3)):
        raise ValueError("box must have positive dimensions")
    return b


def rect(x):
    b = vec(x, 4)
    if b[2] <= b[0] or b[3] <= b[1]:
        raise ValueError("rectangle must have positive dimensions")
    return b


def contains(a, b, tol=EPS):
    n = len(a) // 2
    return all(a[i] - tol <= b[i] and b[n + i] <= a[n + i] + tol for i in range(n))


def intersects(a, b, tol=EPS):
    n = len(a) // 2
    return all(min(a[n + i], b[n + i]) - max(a[i], b[i]) > tol for i in range(n))


def xy(b):
    return (b[0], b[1], b[3], b[4])


def point_inside(point, b, r=0.0):
    n = len(point)
    return all(b[i] + r - EPS <= point[i] <= b[n + i] - r + EPS for i in range(n))


def union_area(rects):
    """Area of union of axis-aligned rectangles, no double-counting."""
    if not rects:
        return 0.0
    xs = sorted(set(itertools.chain.from_iterable((r[0], r[2]) for r in rects)))
    area = 0.0
    for a, b in zip(xs, xs[1:]):
        bands = sorted((r[1], r[3]) for r in rects if r[0] < b and r[2] > a)
        if not bands:
            continue
        low, high = bands[0]
        total = 0
        for y, z in bands[1:]:
            if y > high:
                total += high - low
                low, high = y, z
            else:
                high = max(high, z)
        area += (b - a) * (total + high - low)
    return area


def clearance_hits(a, b, obstacle, radius):
    """Continuous 2D segment vs expanded AABB; conservative square avatar."""
    bounds = (obstacle[0] - radius, obstacle[1] - radius, obstacle[2] + radius, obstacle[3] + radius)
    t0, t1 = 0.0, 1.0
    for i in range(2):
        delta = b[i] - a[i]
        if abs(delta) < EPS:
            if not bounds[i] + EPS < a[i] < bounds[i + 2] - EPS:
                return False
        else:
            lo, hi = sorted(((bounds[i] - a[i]) / delta, (bounds[i + 2] - a[i]) / delta))
            t0 = max(t0, lo)
            t1 = min(t1, hi)
            if t1 - t0 <= EPS:
                return False
    return t1 - t0 > EPS


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    norm = math.sqrt(dot(a, a))
    if norm < EPS:
        raise ValueError("camera vectors must be nonzero and nonparallel")
    return tuple(x / norm for x in a)


def projected_rect(bounds, camera):
    """Project box corners + near-plane edge intersections; clamp to screen."""
    pos = vec(camera["position"], 3)
    target = vec(camera["target"], 3)
    forward = unit(sub(target, pos))
    right = unit(cross(forward, vec(camera.get("up", [0, 0, 1]), 3)))
    up = unit(cross(right, forward))
    aspect = num(camera["aspect"], 0.1, 10)
    vfov = num(camera["vertical_fov_deg"], 1, 175)
    near = num(camera.get("near_m", 0.05), 0.0001)
    t = math.tan(math.radians(vfov) / 2)
    corners = list(itertools.product(*[(bounds[i], bounds[i + 3]) for i in range(3)]))
    local = [tuple(dot(sub(c, pos), axis) for axis in (right, up, forward)) for c in corners]
    points = [c for c in local if c[2] >= near]
    for i, a in enumerate(local):
        for j, b in enumerate(local[i + 1 :], i + 1):
            if (i ^ j) not in (1, 2, 4):
                continue
            if (a[2] < near) != (b[2] < near):
                t0 = (near - a[2]) / (b[2] - a[2])
                points.append(tuple(a[k] + t0 * (b[k] - a[k]) for k in range(3)))
    if not points:
        return None, None, None
    projected = [(0.5 + x / (2 * z * t * aspect), 0.5 - y / (2 * z * t)) for x, y, z in points]
    unclipped = (
        min(x for x, y in projected),
        min(y for x, y in projected),
        max(x for x, y in projected),
        max(y for x, y in projected),
    )
    r = (max(0, unclipped[0]), max(0, unclipped[1]), min(1, unclipped[2]), min(1, unclipped[3]))
    if r[2] <= r[0] or r[3] <= r[1]:
        return None, None, None
    return r, min(p[2] for p in points), max(p[2] for p in points)


def audit(plan):
    plan = obj(plan)
    if plan.get("units") != "m":
        raise ValueError("explicit meter units required")
    room_rows = records(plan.get("rooms", []))
    prop_rows = records(plan.get("props", []))
    door_rows = records(plan.get("doors", []))
    stair_rows = records(plan.get("stairs", []))
    path_rows = records(plan.get("paths", []))
    shot_rows = records(plan.get("shots", []))
    aisle_rows = records(plan.get("aisles", []))
    if not room_rows:
        raise ValueError("at least one explicit room required")
    rooms = {k: box(v["box"]) for k, v in room_rows.items()}
    props = {k: box(v["box"]) for k, v in prop_rows.items()}
    issues = []
    stats = {"rooms": {}, "doors": {}, "stairs": {}, "aisles": {}, "paths": {}, "shots": {}}

    def issue(code, *subjects, severity="FAIL", detail=None):
        issues.append(
            {"code": code, "severity": severity, "subjects": list(subjects), "detail": detail}
        )

    for (i, a), (j, b) in itertools.combinations(rooms.items(), 2):
        if intersects(a, b):
            issue("ROOM_VOLUME_OVERLAP", i, j)
    for k, v in prop_rows.items():
        rid = ident(v["room"])
        if rid not in rooms:
            issue("PROP_ROOM_UNKNOWN", k, rid)
            continue
        b = props[k]
        r = rooms[rid]
        if not contains(r, b):
            issue("PROP_OUTSIDE_ROOM", k, rid)
        typ = v.get("category")
        if not isinstance(typ, str) or not typ.strip():
            issue("PROP_CATEGORY_UNKNOWN", k, severity="WARN")
        if "obstacle" not in v or type(v["obstacle"]) is not bool:
            issue("PROP_OBSTACLE_UNKNOWN", k, severity="WARN")
        if "asset_id" not in v:
            issue("PROP_ASSET_UNKNOWN", k, severity="WARN")
        support = v.get("support")
        if support == "floor":
            if abs(b[2] - r[2]) > 0.015:
                issue("PROP_FLOAT_OR_SINK", k)
        elif support is None:
            issue("PROP_SUPPORT_UNKNOWN", k, severity="WARN")
        elif support not in props or support == k:
            issue("PROP_SUPPORT_INVALID", k, str(support))
        else:
            parent = props[support]
            if (
                abs(b[2] - parent[5]) > 0.015
                or not contains(xy(parent), xy(b), 0.005)
                or prop_rows[support]["room"] != rid
            ):
                issue("PROP_SUPPORT_MISMATCH", k, support)
        if "expected_dimensions_m" in v:
            dims = vec(v["expected_dimensions_m"], 3)
            if min(dims) <= 0:
                raise ValueError("expected dimensions must be positive")
            tol = num(v.get("dimension_tolerance_m", 0.02), 0)
            if any(abs((b[i + 3] - b[i]) - dims[i]) > tol for i in range(3)):
                issue("PROP_DIMENSION_MISMATCH", k)
        else:
            issue("PROP_DIMENSIONS_UNVERIFIED", k, severity="WARN")
        anchors = obj(v.get("anchors", {}))
        for name, pt in anchors.items():
            ident(name)
            pt = vec(pt, 3)
            if not point_inside(pt, b):
                issue("ANCHOR_OUTSIDE_PROP", k, name)
    for (i, a), (j, b) in itertools.combinations(props.items(), 2):
        if intersects(a, b):
            issue("PROP_VOLUME_OVERLAP", i, j)
    for binding in arr(plan.get("anchor_bindings", [])):
        binding = obj(binding)
        try:
            pa, aa = map(ident, binding["a"])
            pb, ab = map(ident, binding["b"])
            p = vec(prop_rows[pa]["anchors"][aa], 3)
            q = vec(prop_rows[pb]["anchors"][ab], 3)
        except (KeyError, TypeError, ValueError):
            issue("ANCHOR_BINDING_UNKNOWN", severity="WARN")
            continue
        error = math.dist(p, q)
        if error > num(binding.get("tolerance_m", 0.015), 0):
            issue("ANCHOR_BINDING_GAP", pa, aa, pb, ab, detail={"distance_m": round(error, 4)})
    # Doorways occupy a shared axis-aligned wall plane. Width and height
    # describe actual opening, not visual model or door-leaf swing.
    valid_doors = {}
    for k, v in door_rows.items():
        pair = arr(v["rooms"])
        axis = v["axis"]
        if (
            len(pair) != 2
            or pair[0] == pair[1]
            or any(r not in rooms for r in pair)
            or axis not in ("x", "y")
        ):
            issue("DOOR_CONNECTION_INVALID", k)
            continue
        a, b = (rooms[r] for r in pair)
        ax = 0 if axis == "x" else 1
        side = 1 - ax
        plane = num(v["plane"])
        span = vec(v["span"], 2)
        height = num(v["height_m"], 0.1)
        width = span[1] - span[0]
        shared = (abs(a[ax + 3] - plane) <= EPS and abs(b[ax] - plane) <= EPS) or (
            abs(b[ax + 3] - plane) <= EPS and abs(a[ax] - plane) <= EPS
        )
        ok = True

        def bad(code, detail=None):
            nonlocal ok
            ok = False
            issue(code, k, detail=detail)

        if (
            not shared
            or abs(a[2] - b[2]) > 0.015
            or span[0] < max(a[side], b[side]) - EPS
            or span[1] > min(a[side + 3], b[side + 3]) + EPS
        ):
            bad("DOOR_NOT_SHARED_WALL")
        if width < num(v.get("min_width_m", 0.9), 0.1):
            bad("DOOR_TOO_NARROW")
        if height < 1.95 or a[2] + height > min(a[5], b[5]) + EPS:
            bad("DOOR_HEIGHT_INVALID")
        approach = num(v.get("approach_depth_m", 0.7), 0.1)
        floor = a[2]
        approach_box = (
            (plane - approach, span[0], floor, plane + approach, span[1], floor + height)
            if ax == 0
            else (span[0], plane - approach, floor, span[1], plane + approach, floor + height)
        )
        blocked = [
            p
            for p, q in props.items()
            if prop_rows[p].get("obstacle") is not False and intersects(approach_box, q)
        ]
        if blocked:
            bad("DOOR_APPROACH_BLOCKED", {"props": blocked})
        if ok:
            valid_doors[k] = (pair, ax, plane, span, height)
        stats["doors"][k] = {"width_m": round(width, 3), "height_m": height, "clear": ok}
    valid_stairs = {}
    for k, v in stair_rows.items():
        pair = arr(v["rooms"])
        start = vec(v["bottom"], 3)
        end = vec(v["top"], 3)
        width = num(v["width_m"], 0.1)
        n = v["steps"]
        if type(n) is not int or n < 1:
            raise ValueError("stairs require positive integer step count")
        if len(pair) != 2 or pair[0] == pair[1] or any(r not in rooms for r in pair):
            issue("STAIR_CONNECTION_INVALID", k)
            continue
        a, b = (rooms[r] for r in pair)
        run = math.dist(start[:2], end[:2])
        rise = end[2] - start[2]
        ok = True

        def bad(code, detail=None):
            nonlocal ok
            ok = False
            issue(code, k, detail=detail)

        if (
            not point_inside(start[:2], xy(a), width / 2)
            or not point_inside(end[:2], xy(b), width / 2)
            or abs(start[2] - a[2]) > 0.015
            or abs(end[2] - b[2]) > 0.015
        ):
            bad("STAIR_NOT_CONNECTED_TO_FLOORS")
        if rise <= 0 or run <= 0 or width < 0.9 or not 0.12 <= rise / n <= 0.20 or run / n < 0.23:
            bad("STAIR_GEOMETRY_IMPLAUSIBLE")
        if abs(start[0] - end[0]) > EPS and abs(start[1] - end[1]) > EPS:
            bad("STAIR_AXIS_NOT_SUPPORTED")
        footprint = (
            (
                min(start[0], end[0]),
                min(start[1], end[1]) - width / 2,
                max(start[0], end[0]),
                max(start[1], end[1]) + width / 2,
            )
            if abs(start[1] - end[1]) <= EPS
            else (
                min(start[0], end[0]) - width / 2,
                min(start[1], end[1]),
                max(start[0], end[0]) + width / 2,
                max(start[1], end[1]),
            )
        )
        if not (contains(xy(a), footprint) or contains(xy(b), footprint)):
            bad("STAIR_FOOTPRINT_UNSUPPORTED")
        if "headroom_m" not in v:
            bad("STAIR_HEADROOM_UNKNOWN")
        elif num(v["headroom_m"], 0) < 2.0:
            bad("STAIR_HEADROOM_LOW")
        # Explicit staircase access points must be clear. Broad swept
        # corridor conservatively checks step run against modeled obstacles.
        blocked = [
            p
            for p, q in props.items()
            if prop_rows[p].get("obstacle") is not False
            and q[5] > start[2] + EPS
            and q[2] < end[2] + 2
            and clearance_hits(start[:2], end[:2], xy(q), width / 2)
        ]
        if blocked:
            bad("STAIR_RUN_BLOCKED", {"props": blocked})
        if ok:
            valid_stairs[k] = (pair, start, end, width)
        stats["stairs"][k] = {
            "rise_per_step_m": round(rise / n, 3),
            "run_per_step_m": round(run / n, 3),
            "clear": ok,
        }
    for k, v in aisle_rows.items():
        rid = ident(v["room"])
        bounds = rect(v["rect"])
        required = num(v.get("min_width_m", 0.9), 0.1)
        height = num(v.get("height_m", 1.8), 0.1)
        clear = True
        width = min(bounds[2] - bounds[0], bounds[3] - bounds[1])
        if rid not in rooms or not contains(xy(rooms[rid]), bounds):
            issue("AISLE_OUTSIDE_ROOM", k)
            clear = False
        if width < required:
            issue("AISLE_TOO_NARROW", k, detail={"width_m": round(width, 3), "minimum_m": required})
            clear = False
        if rid in rooms:
            floor = rooms[rid][2]
            blocked = [
                q
                for q, b in props.items()
                if prop_rows[q]["room"] == rid
                and prop_rows[q].get("obstacle") is not False
                and b[2] < floor + height
                and b[5] > floor + EPS
                and intersects(bounds, xy(b))
            ]
            if blocked:
                issue("AISLE_BLOCKED", k, detail={"props": blocked})
                clear = False
        stats["aisles"][k] = {"width_m": round(width, 3), "clear": clear}
    for k, v in path_rows.items():
        radius = num(v["radius_m"], 0.01)
        height = num(v["height_m"], 0.1)
        pts = arr(v["points"])
        if len(pts) < 2:
            raise ValueError("walk path requires at least two points")
        walked = 0
        failures_before = sum(i["severity"] == "FAIL" for i in issues)
        for idx, p in enumerate(pts):
            p = obj(p)
            rid = p["room"]
            point = vec(p["xyz"], 3)
            if rid not in rooms:
                issue("PATH_ROOM_UNKNOWN", k, str(idx))
                continue
            r = rooms[rid]
            if (
                not point_inside(point[:2], xy(r), radius)
                or abs(point[2] - r[2]) > 0.02
                or point[2] + height > r[5] + EPS
            ):
                issue("PATH_POINT_NOT_WALKABLE", k, str(idx))
        for idx, (p, q) in enumerate(zip(pts, pts[1:])):
            r1, r2 = p["room"], q["room"]
            a, b = vec(p["xyz"], 3), vec(q["xyz"], 3)
            walked += math.dist(a, b)
            if r1 not in rooms or r2 not in rooms:
                continue
            if r1 == r2:
                if abs(a[2] - b[2]) > 0.02:
                    issue("PATH_VERTICAL_JUMP", k, str(idx))
            else:
                match = False
                for pairs, ax, plane, span, door_h in valid_doors.values():
                    if set(pairs) != {r1, r2} or abs(b[ax] - a[ax]) < EPS:
                        continue
                    t = (plane - a[ax]) / (b[ax] - a[ax])
                    crossing = a[1 - ax] + t * (b[1 - ax] - a[1 - ax])
                    if (
                        -EPS <= t <= 1 + EPS
                        and span[0] + radius <= crossing <= span[1] - radius
                        and height <= door_h
                        and abs(a[2] - b[2]) < 0.02
                    ):
                        match = True
                        break
                for pairs, lo, hi, width in valid_stairs.values():
                    if (
                        pairs == [r1, r2]
                        and math.dist(a, lo) < 0.02
                        and math.dist(b, hi) < 0.02
                        or pairs == [r2, r1]
                        and math.dist(b, lo) < 0.02
                        and math.dist(a, hi) < 0.02
                    ) and 2 * radius <= width:
                        match = True
                        break
                if not match:
                    issue("PATH_ROOM_TRANSITION_INVALID", k, str(idx))
            z0, z1 = sorted((a[2], b[2]))
            blocked = [
                pp
                for pp, bb in props.items()
                if prop_rows[pp].get("room") in (r1, r2)
                and prop_rows[pp].get("obstacle") is not False
                and bb[2] < z1 + height
                and bb[5] > z0 + EPS
                and clearance_hits(a[:2], b[:2], xy(bb), radius)
            ]
            if blocked:
                issue("PATH_CLEARANCE_COLLISION", k, str(idx), detail={"props": blocked})
        stats["paths"][k] = {
            "length_m": round(walked, 3),
            "radius_m": radius,
            "clear": sum(i["severity"] == "FAIL" for i in issues) == failures_before,
        }
    for k, r in rooms.items():
        active = [p for p in prop_rows if prop_rows[p]["room"] == k]
        occupied = union_area([xy(props[p]) for p in active if contains(r, props[p])])
        area = (r[3] - r[0]) * (r[4] - r[1])
        cats = sorted(
            {prop_rows[p]["category"] for p in active if isinstance(prop_rows[p].get("category"), str)}
        )
        density = occupied / area
        stats["rooms"][k] = {
            "floor_area_m2": round(area, 3),
            "object_footprint_fraction": round(density, 4),
            "prop_count": len(active),
            "categories": cats,
        }
        if density < 0.05 or len(cats) < 2:
            issue("ROOM_DETAIL_SPARSE", k, severity="WARN")
        if density > 0.65:
            issue("ROOM_FLOOR_CROWDED", k, severity="WARN")
    for k, v in shot_rows.items():
        ids = arr(v.get("visible_props", []))
        cam = obj(v["camera"])
        # Validate the camera even without projected props.
        projected_rect(next(iter(rooms.values())), cam)
        camera_room = cam.get("room")
        if camera_room is None:
            issue("SHOT_CAMERA_ROOM_UNKNOWN", k, severity="WARN")
        elif camera_room not in rooms or not point_inside(vec(cam["position"], 3), rooms[camera_room]):
            issue("SHOT_CAMERA_OUTSIDE_DECLARED_ROOM", k)
        if len(set(ids)) != len(ids):
            raise ValueError("shot visible_props IDs must be unique")
        grouped = {}
        depths = []
        all_rects = []
        for prop in ids:
            if prop not in props:
                issue("SHOT_PROP_UNKNOWN", k, prop, severity="WARN")
                continue
            r, d0, d1 = projected_rect(props[prop], cam)
            if r:
                all_rects.append(r)
                depths.extend([d0, d1])
                group = prop_rows[prop].get("category")
                grouped.setdefault(group or "unknown", []).append(r)
        occupancy = union_area(all_rects)
        depth_span = max(depths) - min(depths) if depths else None
        stats["shots"][k] = {
            "projected_box_union_fraction": round(occupancy, 4),
            "visible_box_count": len(all_rects),
            "category_count": len(grouped),
            "depth_span_m": round(depth_span, 3) if depth_span is not None else None,
            "category_projected_fraction": {
                str(g): round(union_area(rs), 4) for g, rs in grouped.items()
            },
            "occlusion_unmeasured": True,
        }
        if not ids:
            issue("SHOT_GEOMETRY_UNDECLARED", k, severity="WARN")
        elif occupancy < 0.12 or len(grouped) < 2:
            issue("SHOT_BACKGROUND_SPARSE", k, severity="WARN")
    if not path_rows:
        issue("NO_WALK_PATHS", severity="WARN")
    if not shot_rows:
        issue("NO_SHOT_GEOMETRY", severity="WARN")
    return {
        "schema_version": 1,
        "status": "FAIL"
        if any(i["severity"] == "FAIL" for i in issues)
        else "WARN"
        if issues
        else "PASS",
        "issues": issues,
        "measurements": stats,
        "scope": "Static meter-scale axis-aligned planning; no rotated mesh collision, wall/door sweep, stair structural slab, rendered occlusion, code compliance or animation evidence.",
    }


def make_template(kind):
    if kind not in TEMPLATES:
        raise ValueError("unknown template")
    # All positions are meter-scale native blocks and authored original design.
    # Each layout has common-wall aperture with 1.2 m width at y=3.0..4.2.
    public_size = {"supermarket": (12, 8), "apartment": (7, 6), "office": (9, 7)}[kind]
    w, h = public_size
    second_w = 4.0
    rooms = [
        {"id": "main", "box": [0, 0, 0, w, h, 3.1]},
        {"id": "back", "box": [w, 0, 0, w + second_w, h, 3.1]},
    ]
    props = []

    def add(id, category, room, b, anchors=None, support="floor"):
        props.append(
            {
                "id": id,
                "asset_id": f"layout-block-{id}",
                "category": category,
                "room": room,
                "box": b,
                "expected_dimensions_m": [b[i + 3] - b[i] for i in range(3)],
                "support": support,
                "obstacle": True,
                "anchors": anchors or {},
            }
        )

    if kind == "supermarket":
        for i, x in enumerate((1, 4, 7)):
            add(f"aisle-{i + 1}", "shelf", "main", [x, 1, 0, x + 0.8, 2.7, 2.1])
        for i, x in enumerate((1, 4, 7)):
            add(f"cooler-{i + 1}", "refrigerator", "main", [x, 5.2, 0, x + 1.6, 6.6, 2.2])
        add("checkout", "counter", "main", [9.4, 1.0, 0, 11.2, 2.0, 1.0], {"scanner": [10.6, 1.6, 1]})
        add("back-counter", "storage", "back", [w + 1, 1, 0, w + 3, 2.1, 1.4])
    elif kind == "apartment":
        add("sofa", "seating", "main", [1, 0.8, 0, 3.5, 1.6, 0.9])
        add("coffee", "table", "main", [1.2, 2, 0, 2.5, 2.6, 0.5])
        add("tv-stand", "media", "main", [1, 4.6, 0, 2.8, 5.2, 0.6])
        add("tv", "screen", "main", [1.2, 4.7, 0.6, 2.6, 4.95, 1.45], support="tv-stand")
        add("side-cabinet", "storage", "main", [0.8, 0.2, 0, 2.3, 0.7, 1.2])
        add("bed", "furniture", "back", [w + 1, 0.8, 0, w + 3, 2.8, 0.7])
        add("dresser", "storage", "back", [w + 1, 4.7, 0, w + 2.8, 5.5, 1.1])
    else:
        for i, x in enumerate((1, 3.5, 6)):
            add(
                f"desk-{i + 1}",
                "workstation",
                "main",
                [x, 0.9, 0, x + 1.5, 1.6, 0.76],
                {"work-surface": [x + 0.7, 1.2, 0.76]},
            )
        add("meeting", "table", "main", [1, 4.8, 0, 3.6, 5.9, 0.76])
        add("archive", "cabinet", "back", [w + 1, 1, 0, w + 2.8, 2.5, 1.5])
        add("copy", "equipment", "back", [w + 1, 4.6, 0, w + 2.2, 5.6, 1.1])
    # Add a second category to the small back room without obstructing aisle.
    if kind == "supermarket":
        add("back-cabinet", "cabinet", "back", [w + 1, 5.2, 0, w + 3, 6.5, 1.8])
    path = [
        {"room": "main", "xyz": [0.6, 3.6, 0]},
        {"room": "main", "xyz": [w - 0.55, 3.6, 0]},
        {"room": "back", "xyz": [w + 0.55, 3.6, 0]},
        {"room": "back", "xyz": [w + 3.4, 3.6, 0]},
    ]
    shots = [
        {
            "id": "establish",
            "camera": {
                "room": "main",
                "position": [w - 0.4, 0.4, 1.8],
                "target": [2.2, 3.6, 1.1],
                "vertical_fov_deg": 68 if kind == "apartment" else 78,
                "aspect": 9 / 16,
            },
            "visible_props": [p["id"] for p in props if p["room"] == "main"],
        }
    ]
    return {
        "schema_version": 1,
        "id": f"original-{kind}-v1",
        "units": "m",
        "rooms": rooms,
        "props": props,
        "doors": [
            {
                "id": "passage",
                "rooms": ["main", "back"],
                "axis": "x",
                "plane": w,
                "span": [3.0, 4.2],
                "height_m": 2.1,
            }
        ],
        "stairs": [],
        "aisles": [
            {"id": "main-aisle", "room": "main", "rect": [0.1, 3.1, w, 4.1], "min_width_m": 0.9},
            {"id": "back-aisle", "room": "back", "rect": [w, 3.1, w + 3.9, 4.1], "min_width_m": 0.9},
        ],
        "paths": [{"id": "walk-through", "radius_m": 0.45, "height_m": 1.8, "points": path}],
        "shots": shots,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    t = sub.add_parser("template")
    t.add_argument("kind", choices=TEMPLATES)
    a = sub.add_parser("audit")
    a.add_argument("plan", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "template":
            result = make_template(args.kind)
        else:
            raw = args.plan.read_bytes()
            result = audit(json.loads(raw))
            result["input_sha256"] = hashlib.sha256(raw).hexdigest()
        print(json.dumps(result, indent=2, allow_nan=False))
        return 2 if result.get("status") == "FAIL" else 0
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(
            2,
            f"layout validation failed: {exc if isinstance(exc, ValueError) else 'invalid or missing data'}\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
