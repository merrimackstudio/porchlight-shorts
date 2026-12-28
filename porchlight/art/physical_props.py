"""Reusable sculpted props and resolved flexible handles, in metres."""

from functools import lru_cache
from math import cos, pi, sin

import numpy as np

from .clay_night import link, pill
from .engine import tr


@lru_cache(maxsize=8)
def sphere_mesh(rings=14, sides=24):
    """Smooth sphere with native renderer vertex format; skip degenerate pole faces."""
    if rings < 3 or sides < 3:
        raise ValueError("Sphere resolution too low")

    def vertex(i, j):
        a, b = i * pi / rings, j * 2 * pi / sides
        p = (sin(a) * cos(b), cos(a), sin(a) * sin(b))
        return (*p, 0.0, 0.0, 0.0, *p)

    data = []
    for i in range(rings):
        for j in range(sides):
            a, b, c, d = vertex(i, j), vertex(i + 1, j), vertex(i + 1, j + 1), vertex(i, j + 1)
            if i != rings - 1:
                data.extend((a, c, b))
            if i != 0:
                data.extend((a, d, c))
    out = np.asarray(data, dtype="f")
    out.flags.writeable = False
    return out


def round_fruit(stage, pose, radius=0.135, paint="dc934d"):
    """Sculpted sphere with an attached stem and leaf."""
    if not np.isfinite(radius) or radius <= 0:
        raise ValueError("Invalid fruit radius")
    stage.mesh("native-sphere", sphere_mesh(), pose @ tr(k=radius), paint)
    stage.box(
        pose,
        0,
        radius * 1.02,
        0,
        radius * 0.12,
        radius * 0.21,
        radius * 0.11,
        "6d7853",
        r=radius * 0.04,
    )
    pill(
        stage,
        pose,
        radius * 0.20,
        radius * 1.06,
        0,
        radius * 0.37,
        radius * 0.065,
        radius * 0.18,
        "82965a",
        rz=0.3,
    )


def handle_path(pose, rim, hand, outward=0.04, rise=0.04):
    """Continuous world-space strap path, with endpoints locked to bag and hand."""
    matrix = np.asarray(pose, dtype=float)
    rim, hand = np.asarray(rim, dtype=float), np.asarray(hand, dtype=float)
    if (
        matrix.shape != (4, 4)
        or rim.shape != (3,)
        or hand.shape != (3,)
        or not np.isfinite(matrix).all()
        or not np.isfinite(rim).all()
        or not np.isfinite(hand).all()
        or not np.isfinite([outward, rise]).all()
    ):
        raise ValueError("Invalid handle path")
    anchor = (matrix @ np.r_[rim, 1])[:3]
    mid = (anchor + hand) / 2 + matrix[:3, :3] @ np.array([outward, rise, 0.0])
    return anchor, mid, hand.copy()


def handle(stage, pose, rim, hand, paint, width=0.025, outward=0.04, rise=0.04):
    """Build both sections of a flexible strap from the shared animated grip."""
    if not np.isfinite(width) or width <= 0:
        raise ValueError("Invalid strap width")
    a, m, b = handle_path(pose, rim, hand, outward, rise)
    for start, end in ((a, m), (m, b)):
        if np.linalg.norm(end - start) > 1e-6:
            link(stage, tr(), start, end, width, paint)
