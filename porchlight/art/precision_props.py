"""Reusable watertight swept prop meshes in metre coordinates (+Y up).
The rendered banana has a continuous peel, asymmetric stem, dark blossom
tip and five longitudinal ridges, rather than overlapping primitive beads.
"""

from functools import lru_cache
from math import cos, pi, sin

import numpy as np

# Fraction along fruit / cross-section radius (metres).
PROFILE = (
    (0.0, 0.006),
    (0.04, 0.025),
    (0.12, 0.043),
    (0.28, 0.052),
    (0.52, 0.054),
    (0.70, 0.049),
    (0.82, 0.033),
    (0.88, 0.018),
    (0.92, 0.013),
    (0.97, 0.012),
    (1.0, 0.010),
)


def radius(t):
    for (a, ra), (b, rb) in zip(PROFILE, PROFILE[1:]):
        if t <= b:
            u = (t - a) / (b - a)
            return ra + (rb - ra) * (u * u * (3 - 2 * u))
    return PROFILE[-1][1]


def center(t):
    v = 2 * t - 1
    return np.array((0.235 * v, 0.168 * v * v + 0.024 * v - 0.038, 0.0))


def point(t, angle):
    v = 2 * t - 1
    tangent = np.array((0.47, 0.672 * v + 0.048, 0.0))
    tangent /= np.linalg.norm(tangent)
    n = np.array((-tangent[1], tangent[0], 0.0))
    ridge = 1 + 0.065 * cos(5 * angle + 0.15)
    r = radius(t) * ridge
    return center(t) + r * (cos(angle) * n + sin(angle) * np.array((0.0, 0.0, 0.92)))


def vertex(t, angle):
    p = point(t, angle)
    a = point(min(1.0, t + 0.0001), angle) - point(max(0.0, t - 0.0001), angle)
    b = point(t, angle + 0.0001) - point(t, angle - 0.0001)
    n = np.cross(b, a)
    n /= np.linalg.norm(n)
    return (*p, 0.0, 0.0, 0.0, *n)


@lru_cache(1)
def banana_parts():
    """Shared indexed-ring topology, material bands, and closed end caps."""
    rows = sorted(set([i / 64 for i in range(65)] + [0.04, 0.88, 0.93, 0.98]))
    sides = 24
    parts = [[] for _ in range(4)]
    for a, b in zip(rows, rows[1:]):
        mat = 0 if b <= 0.04 else 1 if b <= 0.88 else 2 if b <= 0.98 else 3
        for j in range(sides):
            q, r = 2 * pi * j / sides, 2 * pi * (j + 1) / sides
            corners = (vertex(a, q), vertex(a, r), vertex(b, r), vertex(b, q))
            parts[mat].extend(corners[k] for k in (0, 1, 2, 0, 2, 3))
    for t, mat in ((0.0, 0), (1.0, 3)):
        v = 2 * t - 1
        tangent = np.array((0.47, 0.672 * v + 0.048, 0.0))
        normal = tangent / np.linalg.norm(tangent) * (1 if t else -1)

        def cap(p):
            return (*p, 0.0, 0.0, 0.0, *normal)

        for j in range(sides):
            a, b = 2 * pi * j / sides, 2 * pi * (j + 1) / sides
            tri = (cap(center(t)), cap(point(t, a)), cap(point(t, b)))
            parts[mat].extend(tri if t else tri[::-1])
    return tuple(np.asarray(p, dtype="f") for p in parts)


def banana(stage, pose):
    for i, (mesh, paint) in enumerate(zip(banana_parts(), ("755130", "f9d23c", "9f9f3f", "654d2f"))):
        stage.mesh(f"banana-{i}", mesh, pose, paint)


@lru_cache(1)
def ring_mesh():
    """Closed metal keyring torus; a genuine circular opening."""
    data = []

    def v(a, b):
        n = (cos(a) * cos(b), sin(a) * cos(b), sin(b))
        p = ((0.083 + 0.014 * cos(b)) * cos(a), (0.083 + 0.014 * cos(b)) * sin(a), 0.014 * sin(b))
        return (*p, 0.0, 0.0, 0.0, *n)

    for i in range(40):
        a, b = 2 * pi * i / 40, 2 * pi * (i + 1) / 40
        for j in range(12):
            q, r = 2 * pi * j / 12, 2 * pi * (j + 1) / 12
            c = (v(a, q), v(b, q), v(b, r), v(a, r))
            data.extend(c[k] for k in (0, 1, 2, 0, 2, 3))
    return np.asarray(data, dtype="f")
