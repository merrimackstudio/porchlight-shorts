"""Measure actor framing on the actual portrait camera, independently of editorial tags.

This is a diagnostic, not an aesthetic score. A deliberately cropped prop insert may
be excellent, and an unobstructed projected box is not proof of visual visibility.
Use a rendered contact sheet and physical staging review alongside these measures.
"""

from __future__ import annotations

import itertools

import numpy as np

CORNERS = np.array(list(itertools.product((-0.5, 0.5), repeat=3)))


def project(camera, points, aspect=9 / 16):
    eye, look, fov = camera
    eye = np.asarray(eye, float)
    look = np.asarray(look, float)
    points = np.asarray(points, float)
    if (
        eye.shape != (3,)
        or look.shape != (3,)
        or points.ndim != 2
        or points.shape[1] != 3
        or not np.isfinite([*eye, *look, fov, aspect]).all()
        or not np.isfinite(points).all()
        or not (0 < fov < 180 and aspect > 0)
        or len(points) == 0
    ):
        return None
    forward = look - eye
    norm = np.linalg.norm(forward)
    if norm < 1e-8:
        return None
    forward /= norm
    right = np.cross(forward, [0, 1, 0])
    norm = np.linalg.norm(right)
    if norm < 1e-8:
        right = np.cross(forward, [0, 0, 1])
        norm = np.linalg.norm(right)
    right /= norm
    up = np.cross(right, forward)
    delta = points - eye
    depth = delta @ forward
    if np.any(depth <= 0.05):
        return None
    h = 2 * depth * np.tan(np.radians(fov) / 2)
    return np.column_stack((0.5 + (delta @ right) / (h * aspect), 0.5 + (delta @ up) / h, depth))


def actor_box(camera, instances):
    points = []
    for o in instances:
        m = np.asarray(o[:12], float).reshape(3, 4)
        dim = np.asarray(o[12:15], float)
        if min(dim) <= 0.005:
            continue
        points.extend((CORNERS * dim) @ m[:, :3].T + m[:, 3])
    if not points:
        return None
    xy = project(camera, np.asarray(points))
    if xy is None:
        return None
    lo = xy[:, :2].min(0)
    hi = xy[:, :2].max(0)
    size = hi - lo
    visible = np.maximum(0, np.minimum(hi, 1) - np.maximum(lo, 0))
    if not np.all(visible > 0.01):
        return None
    return {
        "height": float(size[1]),
        "width": float(size[0]),
        "coverage": float(np.prod(visible) / max(np.prod(size), 1e-8)),
        "full": bool(np.all(lo >= 0.02) and np.all(hi <= 0.98)),
        "depth": float(np.median(xy[:, 2])),
    }


def sample_stage(stage):
    headframes = getattr(stage, "headframes", {})
    grouped = {}
    for name, objs in getattr(stage, "audit_groups", []):
        if name in headframes:
            grouped.setdefault(name, []).extend(objs)
    rows = {
        name: box
        for name, objs in grouped.items()
        if (box := actor_box(stage.camera, objs)) is not None
    }
    significant = [b for b in rows.values() if b["height"] >= 0.16]
    full = [b for b in significant if b["full"] and b["height"] <= 0.76]
    largest = max((b["height"] for b in significant), default=0)
    if not significant:
        label = "insert_or_empty"
    elif len(full) >= 2 and largest <= 0.76:
        label = "ensemble_wide"
    elif len(full) >= 1 and largest <= 0.76:
        label = "full_body"
    elif any(b["height"] > 0.95 or b["coverage"] < 0.63 for b in significant):
        label = "tight"
    else:
        label = "medium"
    return {
        "label": label,
        "actors": rows,
        "full_body_count": len(full),
        "largest_actor_height": largest,
    }


def summarize(rows):
    rows = list(rows)
    if any(not np.isfinite(float(r.get("weight", 1))) or float(r.get("weight", 1)) < 0 for r in rows):
        raise ValueError("Invalid sample weight")
    total = sum(float(r.get("weight", 1)) for r in rows)
    labels = ("ensemble_wide", "full_body", "medium", "tight", "insert_or_empty")
    return {
        label: round(
            sum(float(r.get("weight", 1)) for r in rows if r["label"] == label) / max(total, 1e-8), 3
        )
        for label in labels
    }
