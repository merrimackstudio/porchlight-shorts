"""Original tactile clay-style room, rounded mesh, visual comedy staging."""

from functools import lru_cache
from math import cos, pi, sin

import numpy as np

from . import engine
from .engine import Stage, color, tr
from .motion import Gait, fit_camera, project_points, segment_matrix, smooth, solve_limb


@lru_cache(1)
def clay_mesh():
    """Tessellate faces, cylindrical edges, spherical corners with smooth normals."""
    data = []

    def tri(verts):
        for c, e in verts:
            data.append((*c, *e, *e))

    def quad(verts):
        tri([verts[0], verts[1], verts[2]])
        tri([verts[0], verts[2], verts[3]])

    axes = np.eye(3)
    subdivisions = 5
    for i in range(3):
        a, b, c = axes[i], axes[(i + 1) % 3], axes[(i + 2) % 3]
        for sign in (-1, 1):
            n = a * sign
            quad([(n + b * x + c * y, n) for x, y in [(-1, -1), (1, -1), (1, 1), (-1, 1)]])
            for sign2 in (-1, 1):
                m = b * sign2
                for j in range(subdivisions):
                    e0 = n * cos(j * pi / (2 * subdivisions)) + m * sin(j * pi / (2 * subdivisions))
                    e1 = n * cos((j + 1) * pi / (2 * subdivisions)) + m * sin(
                        (j + 1) * pi / (2 * subdivisions)
                    )
                    quad([(n + m - c, e0), (n + m - c, e1), (n + m + c, e1), (n + m + c, e0)])
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                corner = np.array([sx, sy, sz])

                def v(i, j):
                    e = corner * np.array([i, j, subdivisions - i - j]) / subdivisions
                    return corner, e / np.linalg.norm(e)

                for i in range(subdivisions):
                    for j in range(subdivisions - i):
                        tri([v(i, j), v(i + 1, j), v(i, j + 1)])
                        if j < subdivisions - i - 1:
                            tri([v(i + 1, j), v(i + 1, j + 1), v(i, j + 1)])
    return np.asarray(data, "f")


class ClayStage(Stage):
    def box(self, parent, x, y, z, w, h, d, paint, rx=0, ry=0, rz=0, glow=0, r=0.1):
        if min(w, h, d) < 0.0001:
            return
        m = parent @ tr(x, y, z, rx, ry, rz)
        self.objects.append((*m[:3].flat, w, h, d, min(r, min(w, h, d) * 0.49), *color(paint), glow))


def install_clay_renderer():
    engine.bevel = clay_mesh
    engine.PALETTES["clay"] = ("152047", "785169", "292543", "e6a65d")
    engine.FRAG = (
        engine.FRAG.replace(
            "vec3 fill=vec3(.59,.60,.78)+vec3(.11,.15,.17)*N.y+vec3(.12,.065,.03)*N.z;",
            "vec3 fill=vec3(.32,.37,.52)+vec3(.11,.12,.16)*N.y+vec3(.18,.12,.055)*N.z;",
        )
        .replace(
            "vec3 rgb=albedo*(fill+key*diff);",
            "float textureNoise=fract(sin(dot(floor(world*290.0),vec3(12.9898,78.233,35.637)))*43758.5453); vec3 rgb=albedo*(fill+key*diff)*(0.965+0.07*textureNoise);",
        )
        .replace("vec3(.16,.14,.23)+.09*pow", "vec3(.09,.12,.20)+.16*pow")
    )


def pill(s, p, x, y, z, w, h, d, c, **kw):
    s.box(p, x, y, z, w, h, d, c, r=min(w, h, d) * 0.49, **kw)


def link(s, p, a, b, w, c):
    m = p @ segment_matrix(a, b)
    pill(s, m, 0, 0, 0, w, float(np.linalg.norm(np.subtract(a, b))) + w * 0.35, w, c)


def chip(s, p):
    # Corrugated golden oval, rotated for the held chip close-up.
    pill(s, p, 0, 0, 0, 0.39, 0.30, 0.05, "edb741", rz=0.24)
    for i in range(-2, 3):
        pill(s, p, i * 0.046, 0, 0.025, 0.018, 0.20 - abs(i) * 0.024, 0.012, "ffda79", rz=0.24)


def bag_lip_edge(opening):
    """The same outer foil edge coordinates used by both mesh and wrist constraints."""
    o = max(0, min(1, opening))
    w = 0.66 + 0.12 * o
    if o < 0.14:
        return w / 2 + 0.02, 0.355
    return w * 0.25 + 0.025 * o + w * 0.245 * cos(0.70 * o), 0.348 + 0.04 * o + w * 0.245 * sin(
        0.70 * o
    )


def bag_grips(center=(0, 1.25, 0.60), opening=0):
    x, y, z = center
    edge_x, edge_y = bag_lip_edge(opening)
    return [(x - side * (edge_x + 0.09), y + edge_y, z + 0.075) for side in (1, -1)]


def bag(s, p, open_amount=0, empty=False):
    """Sealed foil tears across the middle. Two lips peel outward from the grip points."""
    b = s.box
    o = max(0, min(1, open_amount))
    w = 0.66 + 0.12 * o
    thickness = 0.105 if empty else 0.31
    b(p, 0, -0.04, 0, w, 0.76, thickness, "df7843", r=0.115)
    b(p, 0, -0.40, 0.014, w + 0.04, 0.065, thickness + 0.025, "e8c875", r=0.015)
    b(p, 0, 0.07, thickness / 2 + 0.005, 0.43, 0.36, 0.024, "762e40", r=0.06)
    pill(s, p, 0, 0.06, thickness / 2 + 0.026, 0.27, 0.20, 0.028, "f5c86d", rz=0.32)
    for dx in (-0.10, 0.04, 0.12):
        pill(s, p, dx, -0.18, thickness / 2 + 0.021, 0.055, 0.035, 0.022, "ffedd0")
    # The bag stays sealed until the actual tearing threshold.
    if o < 0.14:
        b(p, 0, 0.355, 0, w + 0.04, 0.075, thickness + 0.03, "f1c759", r=0.018)
        for j in range(9):
            b(
                p,
                -w * 0.44 + j * w * 0.11,
                0.36,
                thickness / 2 + 0.02,
                0.018,
                0.052,
                0.012,
                "bd6638",
                r=0.004,
            )
    else:
        # Dark open mouth with visibly separated, hinged side lips.
        b(p, 0, 0.335, 0, w * 0.84, 0.035, thickness * 0.84, "6a3b37", r=0.018)
        for side in (-1, 1):
            hinge = p @ tr(side * (w * 0.25 + 0.025 * o), 0.348 + 0.04 * o, 0, rz=side * 0.70 * o)
            b(hinge, 0, 0, 0, w * 0.49, 0.085, thickness + 0.035, "f1c759", r=0.016)
            b(hinge, 0, 0.047, 0, w * 0.44, 0.028, thickness * 0.86, "fff0c9", r=0.009)
        if not empty and o > 0.51:
            for j in range(3):
                chip(s, p @ tr((j - 1) * 0.13, 0.35 + j * 0.023, 0.015 * (j - 1), ry=0.3 * j, k=0.58))
    for j in range(7):
        b(p, -0.29 + j * 0.095, -0.385, thickness / 2 + 0.016, 0.025, 0.055, 0.008, "bd6638", r=0.006)


def track_volume(s, name, p, x, y, z, hx, hy, hz, kind):
    """Record exact world-aligned bounding envelope for broad-phase blocking checks."""
    pts = np.array(
        [
            (p @ np.array([x + dx, y + dy, z + dz, 1]))[:3]
            for dx in (-hx, hx)
            for dy in (-hy, hy)
            for dz in (-hz, hz)
        ]
    )
    if not hasattr(s, "clay_volumes"):
        s.clay_volumes = []
    s.clay_volumes.append((name, kind, pts.min(axis=0), pts.max(axis=0)))


def overlaps(s):
    bad = []
    vol = getattr(s, "clay_volumes", [])
    for i, (a, ka, lo, hi) in enumerate(vol):
        for b, kb, lo2, hi2 in vol[i + 1 :]:
            if (
                ka == kb == "furniture"
                or (ka == "seat" and b == "sofa")
                or (kb == "seat" and a == "sofa")
            ):
                continue
            # Only actor/actor and actor/furniture. Soft contact is allowed within 2cm.
            if np.all(np.minimum(hi, hi2) - np.maximum(lo, lo2) > 0.02):
                bad.append((a, b))
    return bad


def human(
    s,
    p,
    t,
    kind="hero",
    mood="neutral",
    hands=None,
    step=0,
    look=0,
    lean=0,
    seat=False,
    crouch=0,
    gait=None,
):
    """Four distinct original clay puppets; rounded limbs, independent facial poses."""
    profiles = {
        "hero": ("a87554", "2d8078", "284957", "382824", 1.0),
        "traveler": ("99644b", "b6a98a", "34394c", "382d36", 1.06),
        "mom": ("bb825f", "ad6d88", "514768", "352628", 1.08),
        "dad": ("946249", "e2a34b", "4a505e", "332b2e", 1.15),
        "kid": ("a87554", "6a85bc", "524a73", "3f2926", 0.71),
    }
    skin, shirt, pants, hair, k = profiles[kind]
    p = p @ tr(k=k)
    crouch = min(0.34, max(0, crouch))
    if gait is not None:
        p = p @ tr(gait.lateral, 0, gait.travel)
        crouch = max(0, -gait.pelvis_drop)
    sway = 0.035 * sin(t * 3)
    # The shoulder frame is identical to the torso frame. Lean is head-only
    # so a pose cannot pull the torso away from its arms.
    torso = p @ tr(0, -crouch, 0)
    track_volume(s, kind, torso, 0, 1.42, 0, 0.57, 1.30, 0.39, "seat" if seat else "actor")
    # short legs and feet, stepping with alternating heel lift; seated pose distinct.
    for i, side in enumerate((-1, 1)):
        heel = 0.08 * max(0, sin(step + side * pi / 2)) if step else 0
        ankle = (side * 0.21, 0.15 + heel, 0.42 if seat else 0.05 * sin(step + side * pi / 2))
        if gait is not None:
            ankle = gait.feet[i].local
        hip = (side * 0.20, 0.96 - crouch, 0)
        leg = solve_limb(hip, ankle, 0.465, 0.465, (side * 0.08, 0, 1))
        knee, end = leg.joint, leg.end
        if not hasattr(s, "clay_foot_audit"):
            s.clay_foot_audit = []
        if gait is None or gait.feet[i].planted:
            s.clay_foot_audit.append(leg.error)
        link(s, p, hip, knee, 0.31, pants)
        link(s, p, knee, end, 0.27, pants)
        pill(
            s,
            p,
            end[0],
            end[1] - 0.043,
            end[2] + 0.11,
            0.40,
            0.22,
            0.59,
            "d7a76f" if kind == "hero" else "37303c",
        )
    pill(s, torso, 0, 1.29, 0, 0.86, 0.89, 0.62, shirt)
    pill(s, torso, 0, 0.92, 0, 0.79, 0.22, 0.62, shirt)
    for j in range(2):
        pill(s, torso, 0, 1.26 + j * 0.20, 0.321, 0.075, 0.072, 0.024, "e9cd9e")
    pill(s, torso, 0, 1.76, 0, 0.41, 0.28, 0.39, skin)
    # Expressive head, independent turn and squash; broad sculpted cheeks.
    shock = mood in ("shock", "panic")
    head = torso @ tr(
        0, 2.24 + sway, 0, ry=look, rz=lean + 0.07 * sin(t * 2) + (-0.11 if mood == "suspicious" else 0)
    )
    pill(s, head, 0, 0, 0, 1.17 * (0.96 if shock else 1), 1.21 * (1.05 if shock else 1), 1.01, skin)
    for side in (-1, 1):
        pill(s, head, side * 0.57, -0.05, 0, 0.25, 0.33, 0.27, skin)
        pill(s, head, side * 0.58, -0.06, 0.11, 0.12, 0.19, 0.08, "9b5e4b")
    # sculpted hair cap and individually rounded curls.
    pill(s, head, 0, 0.39, -0.06, 1.18, 0.51, 1.02, hair)
    if kind == "mom":
        pill(s, head, 0, 0.72, -0.21, 0.48, 0.45, 0.48, hair)
    else:
        for j in range(6):
            pill(
                s,
                head,
                -0.43 + j * 0.17,
                0.45 + 0.065 * sin(j * 2),
                0.22,
                0.31,
                0.30,
                0.54,
                hair,
                rz=0.2 * sin(j),
            )
    blink = max(0, 1 - abs((t + 0.37) % 3.1 - 1.54) / 0.09)
    eye_height = (0.30 if shock else 0.23) * (1 - 0.85 * blink)
    if mood == "tired":
        eye_height *= 0.62
    if mood == "suspicious":
        eye_height *= 0.7
    for side in (-1, 1):
        x = side * 0.25
        pill(s, head, x, 0.11, 0.47, 0.29, eye_height, 0.13, "fff4db")
        pill(s, head, x + 0.042 * look, 0.09, 0.555, 0.12, eye_height * 0.67, 0.065, "372c32")
        pill(s, head, x + 0.042 * look - 0.023, 0.13, 0.598, 0.041, 0.042, 0.022, "ffffff", glow=0.08)
        brow = 0.31 + (0.07 if shock else 0)
        pill(
            s,
            head,
            x,
            brow,
            0.48,
            0.29,
            0.073,
            0.075,
            hair,
            rz=side * (0.22 if shock else -0.22 if mood == "suspicious" else 0.05),
        )
        pill(
            s,
            head,
            side * 0.37,
            -0.12,
            0.455,
            0.21,
            0.105,
            0.07,
            "b67158" if kind != "mom" else "ca7d74",
        )
    pill(s, head, 0, -0.045, 0.54, 0.22, 0.20, 0.25, skin)
    if shock:
        pill(s, head, 0, -0.25, 0.47, 0.31, 0.31, 0.10, "462734")
    elif mood == "happy":
        pill(s, head, 0, -0.24, 0.47, 0.37, 0.13, 0.09, "4f2b37")
        pill(s, head, 0, -0.20, 0.519, 0.25, 0.06, 0.025, "fff4db")
    elif mood == "chew":
        pill(s, head, 0, -0.25, 0.49, 0.23, 0.12 + 0.08 * abs(sin(t * 21)), 0.09, "61343b")
    else:
        pill(
            s,
            head,
            0,
            -0.26,
            0.48,
            0.29,
            0.063,
            0.073,
            "61343b",
            rz=-0.12 if mood == "suspicious" else 0,
        )
    default = [(-0.57, 1.03, 0.14), (0.57, 1.03, 0.14)]
    for i, side in enumerate((-1, 1)):
        # Fixed two-link IK. Embedded shoulder cap and elbow overlap remove visible seams.
        shoulder = (side * 0.365, 1.57, 0.015)
        target = (hands or default)[i]
        solved = solve_limb(shoulder, target, 0.43, 0.43, (side, 0, -0.14))
        elbow, end = solved.joint, solved.end
        if not hasattr(s, "clay_arm_audit"):
            s.clay_arm_audit = []
        s.clay_arm_audit.append(
            (
                float(np.linalg.norm(np.subtract(shoulder, elbow))),
                float(np.linalg.norm(np.subtract(elbow, end))),
                solved.error,
            )
        )
        pill(s, torso, *shoulder, 0.35, 0.35, 0.35, shirt)
        link(s, torso, shoulder, elbow, 0.31, shirt)
        pill(s, torso, *elbow, 0.27, 0.27, 0.27, shirt)
        link(s, torso, elbow, end, 0.245, skin)
        pill(s, torso, *end, 0.26, 0.29, 0.26, skin)
        pill(s, torso, end[0] - side * 0.10, end[1] + 0.035, end[2] + 0.06, 0.10, 0.145, 0.115, skin)
    return torso


def dog(s, p, t, mood="watch", chew=False, lift=0):
    track_volume(s, "dog", p, 0, 0.52, 0.04, 0.40, 0.52, 0.66, "actor")
    pill(s, p, 0, 0.40, -0.18, 0.70, 0.68, 1.12, "b78a5c")
    for side in (-1, 1):
        for z in (-0.49, 0.19):
            pill(s, p, side * 0.24, 0.17, z, 0.26, 0.39, 0.31, "eac590")
    head = p @ tr(0, 0.88 + lift, 0.31, rx=-0.09 * lift, rz=0.14 * sin(t * 2))
    pill(s, head, 0, 0, 0, 0.77, 0.73, 0.72, "c49a69")
    for side in (-1, 1):
        pill(s, head, side * 0.37, -0.025, -0.07, 0.26, 0.62, 0.29, "7e5142", rz=-side * 0.23)
        pill(s, head, side * 0.19, 0.105, 0.31, 0.20, 0.21, 0.095, "fff4db")
        pill(s, head, side * 0.19 + 0.025, 0.10, 0.37, 0.10, 0.12, 0.047, "2e292d")
    pill(s, head, 0, -0.17, 0.32, 0.52, 0.33, 0.37, "e8cba1")
    pill(s, head, 0, -0.09, 0.55, 0.24, 0.16, 0.14, "46323a")
    pill(
        s,
        head,
        0,
        -0.27,
        0.49,
        0.24,
        0.07 + 0.10 * abs(sin(20 * t)) if chew else 0.055,
        0.063,
        "523238",
    )
    if chew:
        chip(s, head @ tr(0.05, -0.25, 0.58, k=0.67))
    tail = p @ tr(0, 0.52, -0.66, ry=0.6 * sin(7 * t), rx=-0.55)
    pill(s, tail, 0, 0.09, -0.26, 0.19, 0.22, 0.67, "966d52")


def pillow(s, p):
    pill(s, p, 0, 0, 0, 1.15, 0.34, 0.88, "9b6b8b", rz=0.03)
    for x in (-0.49, 0.49):
        pill(s, p, x, 0, 0, 0.10, 0.29, 0.79, "ba86a2")


def room(s, t, light=0.25, tv=False):
    a = tr()
    b = s.box
    b(a, 0, -0.18, 0, 16, 0.35, 16, "6e4a47", r=0.05)
    for j in range(13):
        b(a, -6 + j, 0.004, 0, 0.975, 0.018, 12, "805955", r=0.008)
    b(a, 0, 5.0, -3.7, 20, 10.0, 0.24, "514754" if light < 0.6 else "bba38d", r=0.035)
    b(a, -7.5, 5.0, 0, 0.22, 10.0, 12.0, "403849", r=0.04)
    # Night window: dark indigo glass, moon, sparse stars, warm wooden frame.
    b(a, -2.6, 3.55, -3.51, 3, 0.18, 0.17, "87665a")
    b(a, -2.6, 1.97, -3.51, 3, 0.18, 0.17, "87665a")
    b(a, -2.6, 2.76, -3.51, 2.78, 1.52, 0.11, "172846")
    for x in (-4.06, -2.6, -1.14):
        b(a, x, 2.76, -3.4, 0.12, 1.72, 0.13, "ae8a76")
    pill(s, a, -3.34, 3.13, -3.33, 0.38, 0.40, 0.05, "edf1cc", glow=0.9)
    for x, y in [(-3.7, 2.93), (-2.15, 3.18), (-2.22, 2.44), (-3.3, 2.33)]:
        pill(s, a, x, y, -3.32, 0.043, 0.048, 0.025, "b5d5e5", glow=0.8)
    # cozy rounded velvet couch
    couch = tr(-0.12, 0, -1.66)
    track_volume(s, "sofa", couch, 0, 0.76, -0.02, 2.45, 0.75, 0.70, "furniture")
    pill(s, couch, 0, 0.47, 0, 4.85, 0.64, 1.40, "aa7045")
    pill(s, couch, 0, 1.19, -0.46, 4.56, 1.27, 0.63, "b88150")
    for x in (-2.17, 2.17):
        pill(s, couch, x, 0.95, 0, 0.48, 0.92, 1.30, "bc8657")
    for x in (-1.47, 0, 1.47):
        pill(s, couch, x, 0.72, 0.10, 1.46, 0.25, 0.93, "c5955c")
    pillow(s, couch @ tr(-2.0, 1.10, -0.26, rx=-0.4, rz=0.15, k=0.45))
    pillow(s, couch @ tr(2.0, 1.10, -0.26, rx=-0.4, rz=-0.12, k=0.45))
    # floor rug / table / lamp
    pill(s, a, -0.25, 0.02, 0.56, 4.7, 0.085, 3.30, "a17789")
    for i in range(7):
        b(a, -2.14 + i * 0.62, 0.067, 0.56, 0.05, 0.018, 2.9, "d1a79b", r=0.005)
    table = tr(-4.25, 0, 0.65)
    track_volume(s, "side table", table, 0, 0.42, 0, 0.94, 0.42, 0.54, "furniture")
    for x in (-0.72, 0.72):
        for z in (-0.37, 0.37):
            pill(s, table, x, 0.33, z, 0.17, 0.67, 0.17, "805c51")
    pill(s, table, 0, 0.72, 0, 1.85, 0.18, 1.04, "bd9580")
    pill(s, a, 3.0, 0.09, -2.35, 0.66, 0.17, 0.66, "d6a465")
    pill(s, a, 3.0, 1.32, -2.35, 0.10, 2.45, 0.10, "c6a579")
    pill(s, a, 3.0, 2.63, -2.35, 0.91, 0.65, 0.91, "e3bb7f", glow=0.28 + light * 0.25)
    # doorway and visible light strip
    b(a, 4.0, 1.50, -3.51, 1.85, 3.0, 0.16, "40333f" if light < 0.6 else "e6b879")
    for x in (3.08, 4.92):
        b(a, x, 1.55, -3.33, 0.16, 3.10, 0.16, "8e6959")
    b(a, 4.0, 3.09, -3.33, 1.99, 0.17, 0.16, "8e6959")
    if light > 0.5:
        b(a, 4.0, 0.013, -1.5, 1.50, 0.025, 3.4, "e6b879", glow=0.2)
    # wall clock: 3 a.m. three-dimensional clock hands
    pill(s, a, 0.15, 3.54, -3.39, 0.75, 0.75, 0.11, "a8806c")
    pill(s, a, 0.15, 3.54, -3.32, 0.61, 0.61, 0.04, "f2dac2")
    b(a, 0.15, 3.69, -3.27, 0.032, 0.24, 0.025, "5f4a53")
    b(a, 0.26, 3.54, -3.27, 0.22, 0.035, 0.025, "5f4a53")
    # TV opposite the couch. For group scenes an oblique screen is shown next to them.
    if tv:
        pill(s, a, 2.48, 0.40, 1.48, 1.3, 0.80, 0.54, "6b4b47")
        pill(s, a, 2.48, 0.93, 1.48, 0.43, 0.27, 0.24, "292c48")
        b(a, 2.48, 1.49, 1.47, 1.56, 0.94, 0.19, "292c48", r=0.095, ry=-0.24)
        b(a, 2.48, 1.49, 1.59, 1.37, 0.77, 0.035, "5f83b1", r=0.07, ry=-0.24, glow=0.65)
        for j in range(3):
            pill(
                s,
                a,
                2.08 + 0.36 * j,
                1.48 + 0.17 * sin(t * 1.5 + j),
                1.64,
                0.30,
                0.19,
                0.025,
                ("e8b274", "c6d7bd", "8caccf")[j],
                glow=0.40,
            )


def stress(s, p, u, kind="burst"):
    # original graphic clay impact crescents / angular shock strokes.
    q = smooth(min(1, u * 5))
    for k in range(11):
        angle = 2 * pi * k / 11
        dist = 0.55 + 1.06 * q
        if kind == "burst":
            s.box(
                p,
                dist * cos(angle),
                dist * sin(angle),
                0.02,
                0.095,
                0.38 - 0.20 * q,
                0.06,
                "f5ca77",
                rz=angle - pi / 2,
                r=0.025,
                glow=0.25 * (1 - q),
            )
        else:
            pill(
                s, p, dist * cos(angle), dist * sin(angle), 0.03, 0.12, 0.13, 0.07, "f6dbab", glow=0.15
            )


def clay_stage(i, u, t, span):
    # Continuous puppet and camera motion; the preview exports at 30fps.
    pose_time = t
    v = smooth(u)
    s = ClayStage()
    room(
        s,
        t,
        light=(0.25 + 0.65 * smooth(min(1, u * 3)) if i == 10 else 0.9 if i > 10 else 0.25),
        tv=i >= 13,
    )
    eye = (0, 2.58, 6.8)
    look = (0, 1.64, 0.0)
    fov = 47
    points = []

    def hero(
        x=0,
        z=0.20,
        mood="neutral",
        hands=None,
        step=0,
        look_dir=0,
        lean=0,
        crouch=0,
        gait=None,
        rotation=0,
    ):
        return human(
            s,
            tr(x, 0, z, ry=rotation),
            pose_time,
            "hero",
            mood,
            hands,
            step,
            look_dir,
            lean,
            crouch=crouch,
            gait=gait,
        )

    def subject(p, x, y, z, w, h, d):
        for dx in (-w, w):
            for dy in (-h, h):
                for dz in (-d, d):
                    points.append((p @ np.array([x + dx, y + dy, z + dz, 1]))[:3])

    # The bag stays with the hero once picked up. Props and hand targets
    # use a single transform per shot, preserving contact through the action.
    held = bag_grips((0, 1.25, 0.60), 1)
    if i == 0:
        root = hero(
            -1.15,
            -0.08,
            "tired",
            look_dir=-0.25,
            lean=-0.08,
            gait=Gait(0.62, span).sample(u * span),
            rotation=0.85,
        )
        bag(s, tr(0.50, 1.24, -1.45))
        subject(root, 0, 1.45, 0.05, 0.68, 1.34, 0.52)
        eye = (-1.0 + 0.8 * v, 2.84, 7.4)
        look = (-0.4, 1.55, -0.1)
    elif i == 1:
        root = hero(-0.9, 0.0, "happy", look_dir=0.25)
        bag(s, tr(0.50, 1.24, -1.45))
        subject(root, 0, 2.24, 0.16, 0.70, 0.69, 0.50)
        subject(tr(0.5, 1.24, -1.45), 0, 0, 0, 0.35, 0.43, 0.2)
        eye = (1.50 - 0.8 * v, 2.62, 6.2)
        look = (-0.12, 1.66, -0.45)
    elif i in (2, 3):
        opening = (
            0.12 * smooth(min(1, u * 1.3)) if i == 2 else 0.12 + 0.88 * smooth(min(1, max(0, u * 5)))
        )
        center = (0, 1.25, 0.60)
        root = hero(
            0,
            0.2,
            "suspicious" if i == 2 else "shock",
            bag_grips(center, opening),
            lean=0.03 * sin(pose_time * 10) if i == 3 else 0,
        )
        p = root @ tr(*center)
        bag(s, p, open_amount=opening)
        if i == 3:
            stress(s, root @ tr(0, 1.53, 0.84), u)
        if i == 2:
            subject(p, 0, 0.05, 0, 0.68, 0.55, 0.24)
            eye = (0.66 - 0.30 * v, 2.15, 2.72 - 0.17 * v)
            look = (0, 1.40, 0.82)
        else:
            subject(root, 0, 1.66, 0.23, 0.72, 0.95, 0.53)
            eye = (0.64 - 0.9 * v, 2.30, 4.6 - 0.22 * v)
            look = (0, 1.71, 0.42)
    elif i == 4:
        root = hero(0, 0.15, "shock", held, look_dir=0.19 * sin(pose_time * 2))
        bag(s, root @ tr(0, 1.25, 0.60), 1)
        subject(root, 0, 2.24, 0.20, 0.68, 0.75, 0.51)
        eye = (0.1 - 0.25 * v, 2.37, 3.95 - 0.15 * v)
        look = (0, 2.23, 0.25)
    elif i in (5, 6):
        root = hero(
            0, 0.2, "suspicious" if i == 5 else "panic", [(-0.56, 1.47, 0.63), (0.56, 1.47, 0.63)]
        )
        bag(s, root @ tr(0, 1.005, 0.60), 0)
        p = root @ tr(0, 1.56, 0.69, rz=0.0)
        pillow(s, p)
        if i == 6:
            stress(s, root @ tr(0, 1.57, 0.96), u)
        subject(root, 0, 1.67, 0.26, 0.75, 0.99, 0.55)
        eye = (0.50 - 0.85 * v, 2.51, 5.5)
        look = (0, 1.72, 0.36)
    elif i == 7:
        dog(s, tr(0, 0, 2.0, k=1.4), pose_time)
        subject(tr(0, 0, 2.0, k=1.4), 0, 0.62, 0, 0.60, 0.72, 0.8)
        eye = (-0.72 + 0.9 * v, 1.55, 5.65 - 0.12 * v)
        look = (0, 0.95, 2.05)
    elif i == 8:
        # Transfer from a reachable fixed-length arm to the dog's raised muzzle.
        reach = smooth(min(1, u * 1.45))
        hand = (0.55, 1.17 - 0.17 * reach, 0.55 + 0.06 * reach)
        root = hero(
            -0.45, 0.12, "suspicious", [bag_grips((0, 1.25, 0.60), 1)[0], hand], crouch=0.25 * reach
        )
        bag(s, root @ tr(0, 1.25, 0.60), 1)
        if u < 0.86:
            chip(s, root @ tr(hand[0], hand[1], hand[2] + 0.075, k=0.65))
        dogroot = tr(1.01, 0, 0.78, ry=-pi / 2)
        dog(s, dogroot, pose_time, chew=u >= 0.86, lift=0.13 * reach)
        subject(root, 0, 1.40, 0, 0.72, 1.30, 0.55)
        subject(dogroot, 0, 0.58, 0.25, 0.50, 0.67, 0.55)
        eye = (0.90 - 0.65 * v, 2.42, 7.6 - 0.38 * v)
        look = (0.20, 1.28, 0.40)
    elif i == 9:
        dog(s, tr(0, 0, 2.0, k=1.45), pose_time, chew=True)
        stress(s, tr(0, 1.17, 2.72), (u * 3) % 1, "dots")
        subject(tr(0, 0, 2.0, k=1.45), 0, 0.86, 0.30, 0.45, 0.40, 0.38)
        eye = (0.22 - 0.22 * v, 1.55, 5.35 - 0.55 * v)
        look = (0, 1.27, 2.29)
    elif i == 10:
        root = hero(-0.70, 0.0, "panic", held, look_dir=0.42)
        bag(s, root @ tr(0, 1.25, 0.60), 1)
        human(s, tr(3.35, 0, -1.22), pose_time, "mom", "suspicious", look=-0.8)
        subject(root, 0, 1.45, 0, 0.65, 1.31, 0.50)
        subject(tr(3.35, 0, -1.22, k=1.08), 0, 1.48, 0, 0.65, 1.30, 0.52)
        eye = (0.7 + 0.3 * v, 2.8, 9)
        look = (0.95, 1.55, -0.45)
    elif i == 11:
        root = hero(
            -0.90,
            0.20,
            "suspicious",
            [bag_grips((0, 1.25, 0.60), 1)[0], (0.84, 1.39, 0.45)],
            look_dir=0.29,
        )
        bag(s, root @ tr(0, 1.25, 0.60), 1)
        dog(s, tr(0.29, 0, 0.68), pose_time)
        mom = human(s, tr(1.35, 0, -0.48), pose_time, "mom", "suspicious", look=-0.20)
        subject(root, 0, 1.42, 0, 0.8, 1.31, 0.52)
        subject(mom, 0, 1.45, 0, 0.68, 1.30, 0.52)
        eye = (0.40 - 0.4 * v, 2.70, 8)
        look = (0.16, 1.55, 0.2)
    elif i == 12:
        mom = human(s, tr(0.77, 0, 0.08), pose_time, "mom", "happy", hands=held, look=-0.12)
        bag(s, mom @ tr(0, 1.25, 0.60), 1)
        dad = human(s, tr(-1.12, 0, -0.15), pose_time, "dad", "happy", look=0.24)
        subject(mom, 0, 1.45, 0, 0.68, 1.32, 0.55)
        subject(dad, 0, 1.45, 0, 0.68, 1.32, 0.55)
        eye = (0.72 - 0.7 * v, 2.67, 8.5)
        look = (0.10, 1.61, 0.08)
    elif i == 13:
        dad = human(
            s,
            tr(1.12, 0, -0.10),
            pose_time,
            "dad",
            "happy",
            hands=[(-0.6, 1.05, 0.26), (0.7, 1.48, 0.6)],
        )
        pill(s, dad, 0.72, 1.48, 0.62, 0.13, 0.29, 0.09, "3d394b", rz=-0.42)
        kid = human(
            s,
            tr(-1.48, 0, -0.2, ry=0.55),
            pose_time,
            "kid",
            "happy",
            gait=Gait(0.58, span).sample(u * span),
        )
        subject(dad, 0, 1.45, 0, 0.68, 1.31, 0.52)
        subject(kid, 0, 1.45, 0, 0.68, 1.31, 0.52)
        eye = (-0.6 + 0.7 * v, 2.5, 8)
        look = (0, 1.48, 0.0)
    elif i == 14:
        for x, k in [(-1.65, "dad"), (-0.10, "mom"), (1.42, "kid")]:
            eat = 0.5 + 0.5 * sin(2 * pi * t / 1.60 + (x * 0.7))
            snack_hand = (0.29, 1.43 + 0.55 * smooth(eat), 0.55 + 0.05 * smooth(eat))
            q = human(
                s,
                tr(x, 0, -0.88),
                pose_time,
                k,
                "chew",
                hands=[held[0], snack_hand] if k == "mom" else [(-0.47, 0.99, 0.25), snack_hand],
                seat=True,
            )
            if k == "mom":
                bag(s, q @ tr(0, 1.25, 0.60), 1)
            chip(s, q @ tr(snack_hand[0], snack_hand[1], snack_hand[2] + 0.075, k=0.53))
            subject(q, 0, 1.24, 0, 0.68, 1.25, 0.54)
        dog(s, tr(1.1, 0, 0.62), pose_time, chew=True)
        eye = (0.70 - 0.55 * v, 2.90, 9.80)
        look = (-0.16, 1.64, -0.30)
    elif i == 15:
        root = hero(0, 0.12, "shock", held, look_dir=0.09)
        bag(s, root @ tr(0, 1.25, 0.60), 1, True)
        subject(root, 0, 1.68, 0.28, 0.72, 1.0, 0.64)
        eye = (0.2 - 0.2 * v, 3.05, 4.55)
        look = (0, 1.82, 0.55)
    else:
        root = hero(-0.75, 0.75, "tired", held)
        bag(s, root @ tr(0, 1.25, 0.60), 1, True)
        for x, k in [(-1.65, "dad"), (-0.10, "mom"), (1.42, "kid")]:
            q = human(s, tr(x, 0, -0.88), pose_time, k, "happy", seat=True)
            subject(q, 0, 1.23, 0, 0.68, 1.25, 0.50)
        dog(s, tr(0.85, 0, 0.90), pose_time)
        subject(root, 0, 1.45, 0, 0.66, 1.30, 0.52)
        eye = (0.78 - 0.33 * v, 3.10, 10.25 + 0.45 * v)
        look = (0, 1.64, -0.1)
    if not points:
        raise ValueError(i)
    eye, factor = fit_camera(eye, look, fov, points)
    s.cam(eye, look, fov)
    return s, project_points(eye, look, fov, points), factor
