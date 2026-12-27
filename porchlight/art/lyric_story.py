"""Semantic, phrase-timed original miniature film scenes; audio is external.
Each shot is a deliberate visual interpretation, not a copy of a music video.
"""

from math import cos, pi, sin

import numpy as np

from .clay_night import ClayStage, human, link, pill, track_volume
from .engine import tr
from .motion import Gait, fit_camera, project_points, smooth

# timings are supplied by the private render plan, not protected text in this module.
THEMES = (
    "path",
    "work",
    "ambition",
    "birds",
    "chapel",
    "clothes",
    "spotlight",
    "music",
    "competition",
    "fountain",
    "home",
    "vault",
    "reflection",
    "prejudice",
    "divide",
    "stop",
    "warning",
    "basket",
    "crossroads",
    "knock",
    "bench",
    "family",
)
COLORS = [
    ("192638", "435568", "efb66b"),
    ("24362f", "587268", "e8bf72"),
    ("242b43", "515076", "e9c36f"),
    ("1b3442", "447c86", "e6c28b"),
    ("3c283b", "775461", "f2c38d"),
    ("30263f", "745670", "efa76d"),
    ("292342", "544b85", "f7d58a"),
    ("172945", "435a7e", "91dfd6"),
    ("322a43", "6d567c", "f8b781"),
    ("233e48", "467b82", "f1d29b"),
    ("513b36", "947261", "f9cc8b"),
    ("202a3a", "47556b", "d1b9a0"),
    ("3d2d47", "67567a", "e7b8a7"),
    ("222e3e", "5c6879", "f2bd8b"),
    ("342b40", "695677", "efb59b"),
    ("372c40", "705965", "ecaa6e"),
    ("34273c", "674759", "faac87"),
    ("253c48", "487982", "ed9f61"),
    ("253147", "546483", "f1bc79"),
    ("283344", "505c70", "f2b486"),
    ("26384a", "596e80", "e4b980"),
    ("483735", "826961", "ffe0a0"),
]


def stage(t, index, local, span, energy):
    s = ClayStage()
    a = tr()
    b = s.box
    theme = THEMES[index]
    dark, mid, gold = COLORS[index]
    u = max(0, min(1, local / span))
    v = smooth(u)
    b(a, 0, -0.18, 0, 20, 0.36, 20, dark, r=0.025)
    b(a, 0, 5, -7, 22, 10, 0.35, mid, r=0.04)

    # A compact portrait-safe subject zone: action in the middle, background further back.
    def box(x, y, z, w, h, d, c, **kw):
        b(a, x, y, z, w, h, d, c, **kw)

    def ball(x, y, z, d, c, **kw):
        pill(s, a, x, y, z, d, d, d, c, **kw)

    def rod(x1, y1, z1, x2, y2, z2, w, c):
        link(s, a, (x1, y1, z1), (x2, y2, z2), w, c)

    def house(x, z, col, scale=1):
        box(x, 1.05 * scale, z, 1.95 * scale, 2.1 * scale, 1.35 * scale, col, r=0.08)
        for sign in (-1, 1):
            box(
                x + sign * 0.50 * scale,
                2.10 * scale,
                z,
                1.32 * scale,
                0.18 * scale,
                1.65 * scale,
                dark,
                rz=sign * 0.42,
                r=0.025,
            )
        box(x, 0.58 * scale, z + 0.70 * scale, 0.47 * scale, 1.16 * scale, 0.08 * scale, dark, r=0.035)
        for sign in (-1, 1):
            box(
                x + sign * 0.62 * scale,
                1.44 * scale,
                z + 0.70 * scale,
                0.43 * scale,
                0.48 * scale,
                0.04 * scale,
                gold,
                glow=0.25,
            )

    def bill(x, y, z, rot=0):
        box(x, y, z, 0.67, 0.34, 0.052, "7eb293", rz=rot, r=0.025)
        b(a, x, y, z + 0.035, 0.46, 0.20, 0.022, "c0d5a3", rz=rot, r=0.012)

    def coin(x, y, z, rot=0):
        pill(s, a, x, y, z, 0.36, 0.36, 0.07, "f1c65c", ry=rot, glow=0.1)
        pill(s, a, x, y, z + 0.04, 0.25, 0.25, 0.028, "ba8c39", ry=rot)

    def actor(x=0, z=0.12, kind="traveler", mood="neutral", pose="idle", facing=0):
        move = smooth(min(1, u * 2)) * (1 - 0.5 * smooth(max(0, u * 2 - 1)))
        hands = {
            "idle": [(-0.57, 1.03, 0.14), (0.57, 1.03, 0.14)],
            "gesture": [
                (-0.54 - 0.10 * move, 1.11 + 0.30 * move, 0.21 + 0.14 * move),
                (0.48 + 0.13 * move, 1.31 + 0.37 * move, 0.29 + 0.15 * move),
            ],
            "think": [
                (-0.54, 1.10, 0.19),
                (0.57 - 0.23 * move, 1.19 + 0.71 * move, 0.19 + 0.33 * move),
            ],
            "work": [(-0.40, 1.24 + 0.17 * sin(t * 5), 0.46), (0.44, 1.25 - 0.14 * sin(t * 5), 0.46)],
            "reach": [
                (-0.55, 1.08 + 0.18 * move, 0.15 + 0.13 * move),
                (0.53, 1.24 + 0.76 * move, 0.25 + 0.14 * move),
            ],
            "stop": [(-0.56, 1.14, 0.26), (0.55, 1.25 + 0.50 * move, 0.25 + 0.24 * move)],
        }[pose]
        root = tr(x, 0, z, ry=facing)
        gait = Gait(0.55, span).sample(local) if pose == "idle" and theme == "path" else None
        return human(s, root, t, kind, mood, hands=hands, look=0.12 * sin(t * 1.9), gait=gait)

    focus = []
    eye = (0.5 * cos(pi * u), 2.55, 6.35 - 0.34 * v)
    look = (0, 1.65, 0.0)

    def region(x, y, z, hx, hy, hz):
        for dx in (-hx, hx):
            for dy in (-hy, hy):
                for dz in (-hz, hz):
                    focus.append((x + dx, y + dy, z + dz))

    def character(x=0, z=0.12, kind="traveler", mood="neutral", pose="idle", facing=0):
        q = actor(x, z, kind, mood, pose, facing)
        k = {"kid": 0.71, "traveler": 1.06, "mom": 1.08, "dad": 1.15, "hero": 1.0}[kind]
        region(float(q[0, 3]), 1.45 * k, float(q[2, 3]), 0.75 * k, 1.4 * k, 0.56 * k)

    def street():
        for i in range(10):
            xx = -6.2 + i * 1.4
            h = 2.1 + 0.55 * (i % 4)
            box(xx, h / 2, -5.6, 1.2, h, 1.0, dark, r=0.05)
            for n in range(int(h / 0.57)):
                box(xx, 0.35 + n * 0.57, -5.06, 0.25, 0.17, 0.04, gold, glow=0.15)

    if theme == "path":
        street()
        for i in range(9):
            box(0, 0.018, 1.3 - i * 0.81, 0.10, 0.026, 0.42, gold, r=0.012)
        for side in (-1, 1):
            box(side * 1.45, 0.06, -2.1, 0.12, 0.12, 8.8, "a3afb4", r=0.03)
            for j in range(3):
                house(side * (3.2 + j * 2.25), -3.2, mid, 0.73)
        character(0, -0.25, kind="kid")
    elif theme == "work":
        box(0, 1.08, -1.65, 3.3, 2.15, 0.55, "b69373", r=0.08)
        for x in (-1.05, 0, 1.05):
            box(x, 1.89, -1.27, 0.78, 0.13, 0.43, dark)
            for j in range(3):
                box(
                    x - 0.23 + j * 0.23,
                    2.09,
                    -1.28,
                    0.17,
                    0.29,
                    0.20,
                    ["d59c62", "93bbb5", "9d769d"][j],
                )
        character(-0.76, 0.25, kind="kid", pose="work", facing=0.4)
        box(0.75, 0.77, 0.0, 0.82, 1.52, 0.60, mid)
        track_volume(s, "register", a, 0.75, 0.77, 0, 0.41, 0.77, 0.30, "furniture")
        box(0.75, 1.60, 0.0, 0.70, 0.19, 0.62, "c7b49b")
        box(0.75, 1.86, 0.0, 0.47, 0.34, 0.17, dark, rx=-0.18)
        box(0.75, 1.89, 0.10, 0.34, 0.20, 0.02, "7ce6c5", glow=0.55)
        bill(0.75, 2.07 + 0.22 * sin(pi * u), 0.02, 0.10 * sin(t * 5))
        region(0.75, 1.50, 0.0, 0.46, 0.8, 0.38)
    elif theme == "ambition":
        character(-0.75, 0.12, mood="happy", pose="reach", facing=0.4)
        for j in range(5):
            x = 0.56 + (j % 2) * 0.56
            y = 0.65 + (j // 2) * 0.62 + 0.14 * sin(t * 3 + j)
            coin(x, y, 0.25, rot=0.20 * sin(t * 3 + j))
            region(x, y, 0.25, 0.20, 0.20, 0.20)
        for i in range(5):
            box(1.0, 0.10 + i * 0.18, -0.65, 0.93, 0.12, 0.65, "c29b54", r=0.025)
    elif theme == "birds":
        character(0, 0.25, pose="think")
        for j in range(5):
            x = -1.35 + 0.62 * j + 0.14 * sin(t * 1.3 + j)
            y = 3.00 + 0.20 * sin(t * 2 + j)
            z = -1.15
            ball(x, y, z, 0.25, "e8d9bd")
            ball(x + 0.15, y + 0.06, z + 0.04, 0.18, "ddbd88")
            for side in (-1, 1):
                b(
                    a,
                    x + side * 0.22,
                    y + 0.04,
                    z,
                    0.40,
                    0.075,
                    0.20,
                    "a5b5c2",
                    rz=side * (0.43 + 0.55 * sin(t * 10 + j)),
                    r=0.025,
                )
        region(0, 3.0, -1.15, 1.55, 0.45, 0.27)
        eye = (0.36, 2.90, 6.7 - 0.2 * v)
        look = (0, 1.8, -0.1)
    elif theme == "chapel":
        house(0, -3.5, "b6a389", 1.43)
        box(0, 3.8, -3.6, 0.86, 1.5, 0.72, mid)
        box(0, 4.70, -3.6, 0.15, 1.15, 0.18, gold)
        box(0, 4.91, -3.6, 0.64, 0.15, 0.18, gold)
        character(-0.45, 0.16, kind="kid", pose="think", facing=0.25)
        for i in range(3):
            box(1.1, 0.08 + i * 0.08, -0.7 - i * 0.28, 0.86, 0.16, 0.25, "bbb09d", r=0.03)
    elif theme == "clothes":
        for x, col in [(-0.91, "dc9f79"), (0.0, "8cb4bb"), (0.91, "c3a2d7")]:
            rod(x, 3, -0.75, x, 2.66, -0.75, 0.045, gold)
            box(x, 2.09, -0.75, 0.65, 1.1, 0.20, col, r=0.09, rz=0.06 * sin(t * 3 + x))
            for side in (-1, 1):
                box(x + side * 0.41, 2.35, -0.75, 0.43, 0.35, 0.24, col, rz=-side * 0.4, r=0.08)
        rod(-1.65, 3.04, -0.8, 1.65, 3.04, -0.8, 0.075, gold)
        for x in (-1.7, 1.7):
            rod(x, 0.1, -0.8, x, 3, -0.8, 0.09, gold)
        character(0, 0.68, pose="gesture")
    elif theme == "spotlight":
        box(0, 0.10, 0.25, 2.60, 0.20, 2.1, "e3bd84", r=0.08)
        character(0, 0.25, pose="reach", mood="happy")
        for j in range(9):
            angle = pi * 2 * j / 9 + t * 0.25
            x = 1.45 * cos(angle)
            y = 1.9 + 0.85 * sin(angle)
            box(x, y, -0.95, 0.12, 0.32, 0.08, gold, rz=-angle, glow=0.35 + 0.30 * energy)
        eye = (0.60 - 1.2 * v, 2.5, 6.1 - 0.5 * v)
    elif theme == "music":
        character(-0.63, 0.15, pose="gesture", facing=0.28)
        rod(0.83, 0.13, -0.04, 0.83, 1.91, -0.04, 0.085, "b6ac9a")
        track_volume(s, "microphone", a, 0.83, 1.1, -0.04, 0.18, 1.1, 0.18, "furniture")
        pill(s, a, 0.83, 2.05, -0.04, 0.35, 0.54, 0.34, dark)
        for j in range(5):
            box(0.83, 1.95 + j * 0.055, 0.14, 0.24, 0.024, 0.03, "ccd5cb")
        for j in range(11):
            y = 0.23 + 0.9 * abs(sin(t * 4 + j * 0.48)) * energy
            box(-1.8 + j * 0.36, 0.8 + y / 2, -1.75, 0.21, y, 0.18, gold, glow=0.48)
        region(0.71, 1.1, -0.04, 0.24, 1.1, 0.25)
    elif theme == "competition":
        character(-0.91, 0.0, pose="gesture", facing=0.35)
        character(0.91, -0.1, kind="hero", pose="idle", mood="suspicious", facing=-0.35)
        box(0, 1.82, -1.5, 0.12, 3.24, 0.10, gold, glow=0.45)
        eye = (0.40 - 0.8 * v, 2.7, 7.6 - 0.25 * v)
    elif theme == "fountain":
        street()
        box(0, 0.25, -1.45, 2.8, 0.50, 1.8, "c1b49b", r=0.15)
        box(0, 0.52, -1.45, 2.45, 0.10, 1.45, "6ab8c8", r=0.12)
        pill(s, a, 0, 1.16, -1.45, 0.30, 1.10, 0.30, "e7d8b8")
        for j in range(14):
            phase = (t * 1.45 + j / 14) % 1
            ang = j * 2 * pi / 14
            ball(
                0.83 * phase * cos(ang),
                1.65 + 1.1 * sin(pi * phase) - 1.12 * phase,
                -1.45 + 0.57 * phase * sin(ang),
                0.09,
                "b2e4e6",
                glow=0.25,
            )
        character(-0.65, 0.65, mood="happy", pose="gesture")
    elif theme == "home":
        for x, c in [(-2.0, "b47d5e"), (0, "9eada3"), (2.0, "8a7eac")]:
            house(x, -3.3, c, 0.98)
        box(0, 0.035, -0.80, 2.2, 0.07, 3.1, "b18b73")
        character(0, 0.35, pose="think", facing=-0.13)
    elif theme == "vault":
        box(0, 1.48, -1.25, 2.14, 2.96, 0.63, "828c96", r=0.10)
        track_volume(s, "vault", a, 0, 1.48, -1.25, 1.07, 1.48, 0.315, "furniture")
        door = tr(-1.07, 1.49, -0.875, ry=0.65 * smooth(min(1, 2 * u)))
        b(door, 1.06, 0, 0, 2.03, 2.83, 0.18, dark, r=0.10)
        pill(s, door, 1.45, 0, 0.13, 0.52, 0.52, 0.12, gold)
        for j in range(4):
            ang = j * pi * 0.5 + t * 0.3
            b(door, 1.45 + 0.17 * cos(ang), 0.17 * sin(ang), 0.18, 0.08, 0.08, 0.07, "b8c3c7")
        character(-0.52, 0.68, pose="think", mood="suspicious")
    elif theme == "reflection":
        house(0, -3.7, "a59484", 1.18)
        character(-0.80, 0.10, pose="think", facing=0.3)
        # The past appears as a separate miniature, not a body crossing a mirror plane.
        character(0.68, -0.23, kind="kid", pose="idle", facing=-0.3)
        box(0, 1.5, -1.0, 0.05, 3.1, 0.07, gold, glow=0.4)
    elif theme == "prejudice":
        character(0, 0.35, pose="think", mood="tired")
        for i in range(4):
            x = (-1 if i % 2 else 1) * (1.6 + 0.16 * i)
            y = 2.1 + 0.28 * (i % 3)
            box(x, y, -0.9, 0.75, 0.37, 0.11, mid, r=0.10, rz=(-1) ** i * 0.10, glow=0.1)
            for j in range(3):
                ball(x - 0.20 + j * 0.20, y, -0.82, 0.07, "d4a8a6")
    elif theme == "divide":
        character(-0.91, 0.12, pose="think", mood="suspicious", facing=0.2)
        character(0.91, -0.10, kind="hero", pose="idle", mood="suspicious", facing=-0.2 - 0.6 * v)
        for j in range(8):
            box(0.04 * sin(j * 2), 0.025, 1 - j * 0.42, 0.055, 0.035, 0.35, "e9a390", rz=0.0, glow=0.25)
        eye = (0.3 - 0.6 * v, 2.70, 7.2 - 0.20 * v)
    elif theme == "stop":
        character(0, 0.35, pose="stop", mood="shock")
        for x in (-1.53, 1.53):
            box(x, 1.45, -0.9, 0.12, 2.9, 0.12, "a85865", glow=0.20)
            box(x, 2.82, -0.9, 0.52, 0.12, 0.52, "efab86", glow=0.40)
    elif theme == "warning":
        character(-0.90, 0.22, pose="stop", mood="suspicious", facing=0.2)
        character(0.90, -0.10, kind="hero", pose="idle", facing=-0.25)
        # Nonliteral red warning beacon; no weapon depicted.
        ball(0, 3.25, -0.7, 0.48, "e7716b", glow=0.35 + 0.35 * abs(sin(t * 5)))
        region(0, 3.25, -0.7, 0.3, 0.3, 0.3)
    elif theme == "basket":
        box(0, 0.025, -0.1, 3.7, 0.05, 5.4, "b7865b", r=0.025)
        box(0, 0.054, -0.2, 0.045, 0.018, 4.6, "f3dfc3")
        rod(0.95, 0.1, -1.12, 0.95, 3.13, -1.12, 0.12, dark)
        box(0.95, 3.0, -1.05, 1.18, 0.68, 0.13, "d8dad4", r=0.035)
        cx, cy, cz = 0.95, 2.75, -0.66
        radius = 0.30
        for j in range(18):
            aa = j * 2 * pi / 18
            bb = (j + 1) * 2 * pi / 18
            rod(
                cx + radius * cos(aa),
                cy,
                cz + radius * sin(aa),
                cx + radius * cos(bb),
                cy,
                cz + radius * sin(bb),
                0.052,
                "d78a4b",
            )
        for j in range(9):
            ang = j * 2 * pi / 9
            rod(
                cx + 0.27 * cos(ang),
                cy - 0.03,
                cz + 0.27 * sin(ang),
                cx + 0.20 * cos(ang + 0.16),
                cy - 0.48,
                cz + 0.20 * sin(ang + 0.16),
                0.020,
                "e6ded0",
            )
        root = tr(-0.83, 0, 0.30, ry=0.46)
        release = 0.26
        # The ball is held in the right palm until the release cue, then follows
        # a single continuous trajectory through the open ring, not the board.
        prep = smooth(min(1, u / release))
        settle = smooth(max(0, min(1, (u - release) / 0.61)))
        hx = 0.48 + 0.05 * prep
        hy = 1.28 + 0.66 * prep - 0.45 * settle
        hz = 0.36 + 0.12 * prep - 0.16 * settle
        q = human(s, root, t, "hero", "happy", hands=[(-0.53, 1.28 + 0.16 * prep, 0.40), (hx, hy, hz)])
        region(-0.83, 1.45, 0.30, 0.76, 1.4, 0.56)
        held = (q @ np.array([hx, hy + 0.17, hz + 0.06, 1]))[:3]
        launch = (q @ np.array([0.53, 2.11, 0.54, 1]))[:3]
        rim = np.array([cx, cy, cz])
        if u <= release:
            pos = held
        elif u < 0.70:
            k = (u - release) / (0.70 - release)
            ctrl = (launch + rim) / 2
            ctrl[1] = 4.25
            pos = (1 - k) ** 2 * launch + 2 * k * (1 - k) * ctrl + k * k * rim
        else:
            k = (u - 0.70) / 0.30
            pos = rim + np.array([0, -2.60 * k, 0])
            pos[1] = max(0.15, pos[1])
        x, y, z = pos
        ball(x, y, z, 0.30, "e99546")
        pill(s, a, x, y, z + 0.15, 0.22, 0.045, 0.035, "683b2d")
        region(x, y, z, 0.16, 0.16, 0.16)
        region(cx, 2.65, cz, 0.73, 0.75, 0.53)
    elif theme == "crossroads":
        street()
        character(0, 0.20, pose="think", mood="suspicious")
        for side in (-1, 1):
            box(
                side * 0.90, 0.04, -0.2, 1.4, 0.065, 3.2, gold if side < 0 else "6c9ea5", ry=side * 0.44
            )
        for x in (-1.20, 1.20):
            box(x, 1.05, -1.20, 0.12, 2.1, 0.12, "d6cab0")
            box(x, 1.90, -1.20, 0.76, 0.36, 0.14, dark, rz=0.1 * sign(x), r=0.05)
    elif theme == "knock":
        box(0.45, 1.56, -0.80, 1.82, 3.12, 0.23, "876c59", r=0.05)
        track_volume(s, "door", a, 0.45, 1.56, -0.80, 0.91, 1.56, 0.12, "furniture")
        for y in (0.80, 2.04):
            box(0.45, y, -0.66, 1.38, 1.10, 0.07, "b18a6b", r=0.05)
        ball(1.13, 1.47, -0.62, 0.19, gold)
        character(-0.72, 0.33, pose="stop", mood="shock")
        # Sound rings grow around door, independent geometry (no hand/door clipping).
        for i in range(4):
            phase = (u * 2 + i * 0.25) % 1
            for j in range(6):
                ang = j * 2 * pi / 6
                rad = 0.23 + 0.45 * phase
                ball(0.46 + rad * cos(ang), 2.32 + rad * sin(ang), -0.50, 0.065, "f5ce91", glow=0.35)
    elif theme == "bench":
        box(0.65, 0.59, -0.78, 1.80, 0.16, 0.58, "b9a393", r=0.07)
        track_volume(s, "bench", a, 0.65, 0.60, -0.78, 0.90, 0.68, 0.32, "furniture")
        for x in (-0.12, 1.42):
            box(x, 0.27, -0.78, 0.18, 0.52, 0.30, dark)
        box(0.65, 1.10, -1.04, 1.80, 0.72, 0.12, "8f7f72")
        character(-0.64, 0.55, pose="think", mood="tired")
        for j in range(5):
            box(-1.4 + j * 0.70, 1.9, -2.2, 0.085, 3.8, 0.085, "8194a3")
    elif theme == "family":
        house(0, -3.9, "a58a77", 1.1)
        character(-0.83, 0.15, kind="mom", pose="idle", mood="tired", facing=0.18)
        character(0.68, 0.43, kind="kid", pose="think", facing=-0.2)
        eye = (0.27, 2.5, 7.2 - 0.42 * v)
    else:
        raise ValueError(theme)
    eye, _ = fit_camera(eye, look, 45, focus, safe=(0.07, 0.22, 0.86, 0.91))
    s.cam(eye, look, 45)
    return s, project_points(eye, look, 45, focus)


def sign(x):
    return -1 if x < 0 else 1
