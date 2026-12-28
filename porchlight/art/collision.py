"""World-space conservative collision QA for evaluated renderer instances.

Adapted from production shot audits: use oriented geometry bounds, not camera
proximity or story-specific blanket exceptions. Bounds are conservative and
therefore contact findings still need editorial review.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from itertools import combinations

import numpy as np


@dataclass(frozen=True)
class Solid:
    name: str
    group: str
    center: np.ndarray
    axes: np.ndarray
    half: np.ndarray


@dataclass(frozen=True)
class ContactAllowance:
    """Allow only this precise pair, during a specified interval and depth."""

    first: str
    second: str
    start: int
    end: int
    max_depth: float

    def __post_init__(self):
        if not self.first or not self.second or self.first == self.second:
            raise ValueError("Contact allowance requires two distinct names")
        if self.start < 0 or self.end < self.start:
            raise ValueError("Invalid contact interval")
        if not np.isfinite(self.max_depth) or self.max_depth < 0:
            raise ValueError("Invalid contact depth")

    def permits(self, a, b, frame, depth):
        return (
            {self.first, self.second} == {a.name, b.name}
            and self.start <= frame <= self.end
            and depth <= self.max_depth
        )


def instance_solid(name, group, instance, native_vertices=None, *, skin=0.0):
    """Use the exact renderer transform and box dimensions or native mesh bounds."""
    x = np.asarray(instance, dtype=float)
    if x.shape != (20,) or not np.isfinite(x).all() or not np.isfinite(skin) or skin < 0:
        raise ValueError("Invalid instance or skin")
    m = x[:12].reshape(3, 4)
    scale = np.linalg.norm(m[:, :3], axis=0)
    if np.any(scale <= 0):
        raise ValueError("Degenerate collision transform")
    axes = m[:, :3] / scale
    if not np.allclose(axes.T @ axes, np.eye(3), atol=1e-5):
        raise ValueError("Sheared collision transform")
    if native_vertices is None:
        center = m[:, 3]
        half = x[12:15] * scale / 2
    else:
        vertices = np.asarray(native_vertices, dtype=float)
        if vertices.ndim != 2 or vertices.shape[1] < 3 or len(vertices) == 0:
            raise ValueError("Missing native mesh vertices")
        points = vertices[:, :3]
        if not np.isfinite(points).all():
            raise ValueError("Nonfinite native mesh vertices")
        # Match shader corner * (dim/2 - bevel); native mesh bevel is zero.
        points = points * (x[12:15] / 2)
        lo, hi = points.min(axis=0), points.max(axis=0)
        center = m[:, :3] @ ((lo + hi) / 2) + m[:, 3]
        half = (hi - lo) * scale / 2
    if np.any(half < 0):
        raise ValueError("Negative bounds")
    return Solid(name, group, center, axes, np.maximum(half - skin, 1e-8))


def penetration(a, b):
    """Minimum separating-axis overlap in metres (zero for separated OBBs)."""
    d = b.center - a.center
    radius = np.linalg.norm(a.half) + np.linalg.norm(b.half)
    if np.dot(d, d) > radius * radius:
        return 0.0
    axes = [*a.axes.T, *b.axes.T]
    axes.extend(np.cross(x, y) for x in a.axes.T for y in b.axes.T)
    overlaps = []
    for axis in axes:
        n = np.linalg.norm(axis)
        if n < 1e-7:
            continue
        axis = axis / n
        ov = a.half @ np.abs(a.axes.T @ axis) + b.half @ np.abs(b.axes.T @ axis) - abs(d @ axis)
        if ov <= 1e-8:
            return 0.0
        overlaps.append(ov)
    return float(min(overlaps))


@contextmanager
def geometry_group(stage, name):
    """Capture only the instances produced by one authored object."""
    first = len(stage.objects)
    counts = {key: len(value[1]) for key, value in stage.meshes.items()}
    captured = []
    yield captured
    captured.extend(
        instance_solid(f"{name}:box:{i}", name, entry) for i, entry in enumerate(stage.objects[first:])
    )
    for key, (vertices, instances) in stage.meshes.items():
        captured.extend(
            instance_solid(f"{name}:mesh:{key}:{i}", name, entry, vertices)
            for i, entry in enumerate(instances[counts.get(key, 0) :])
        )


def audit_frame(solids, frame, *, margin=0.0, allowances=(), include_same_group=False):
    """Return unintended pairs, with broad-phase culling and exact OBB SAT.

    Internal parts of a rig are ignored by default; use distinct groups or
    include_same_group=True to audit separately moving parts of one prop.
    """
    if frame < 0 or not np.isfinite(margin) or margin < 0:
        raise ValueError("Invalid audit frame or margin")
    entries = tuple(solids)
    allowances = tuple(allowances)
    if len({entry.name for entry in entries}) != len(entries):
        raise ValueError("Collision names must be unique per frame")
    result = []
    extents = [np.abs(entry.axes) @ entry.half for entry in entries]
    for i, j in combinations(range(len(entries)), 2):
        a, b = entries[i], entries[j]
        if not include_same_group and a.group == b.group:
            continue
        if np.any(np.abs(a.center - b.center) > extents[i] + extents[j]):
            continue
        depth = penetration(a, b)
        if depth <= margin or any(rule.permits(a, b, frame, depth) for rule in allowances):
            continue
        result.append((a.name, b.name, depth))
    return result


def audit_sequence(frame_geometry, frame_count, *, margin=0.0, allowances=()):
    """Evaluate every output frame; do not skip a bad instant between keyframes."""
    if frame_count < 1:
        raise ValueError("Expected at least one rendered frame")
    allowances = tuple(allowances)
    reports = []
    for frame in range(frame_count):
        solids = tuple(frame_geometry(frame))
        if not solids:
            raise ValueError(f"No evaluated collision geometry at frame {frame}")
        for a, b, depth in audit_frame(solids, frame, margin=margin, allowances=allowances):
            reports.append({"frame": frame, "first": a, "second": b, "depth_m": depth})
    return reports
