"""Original cinematic coastal-city lyric art. Authenticated audio is supplied separately."""

from math import cos, pi, sin
from random import Random

import numpy as np

from .clay_night import ClayStage, human, pill, track_volume
from .engine import tr
from .motion import Gait, fit_camera, project_points, smooth

STYLES = [
    ("161c37", "283958", "b198d9", "deae78", "665e8f"),  # violet dusk
    ("213443", "345963", "93d9d6", "ffb96f", "3c7d8a"),  # teal alley
    ("2c2345", "533460", "bda5f4", "e8a3ba", "615180"),  # rooftop
    ("1e2939", "405779", "a9c6e9", "e9b06b", "3f5871"),  # studio
    ("3e233b", "8f5660", "f0bd89", "fff1d7", "9e6a68"),  # sunrise
]


def scenery(s, idx, t, energy):
    a = tr()
    b = s.box
    dark, mid, pale, gold, edge = STYLES[idx % len(STYLES)]
    # floor and backdrop with solid physical clear space around the actor
    b(a, 0, -0.16, 0, 26, 0.32, 28, dark, r=0.02)
    b(a, 0, 5, -8.0, 28, 10, 0.28, mid, r=0.04)
    rng = Random(21 + idx)
    if idx in (0, 4):
        # Shoreline promenade and skyline; all background geometry beyond actor path.
        b(a, 0, 0.04, -3.8, 26, 0.10, 2.35, edge, r=0.025)
        b(a, 0, -0.04, -6.1, 26, 0.09, 4.2, "36546c" if idx != 4 else "957184", r=0.03)
        for j in range(21):
            xx = -10 + j * 1.0
            z = -6.6 + rng.uniform(-0.35, 0.35)
            h = rng.uniform(0.9, 4.5)
            b(a, xx, h * 0.5, z, 0.85, h, 0.8, dark if j % 2 else mid, r=0.06)
            for k in range(int(h / 0.63)):
                if rng.random() < 0.66:
                    b(a, xx, 0.33 + k * 0.62, z + 0.42, 0.26, 0.18, 0.025, gold, glow=0.26)
        for j in range(20):
            xx = -9.5 + j * 0.98
            b(a, xx, 0.48, -2.85, 0.085, 0.96, 0.085, pale, r=0.025)
        b(a, 0, 0.93, -2.85, 20, 0.12, 0.10, pale, r=0.04)
        track_volume(s, "shore rail", a, 0, 0.48, -2.85, 10, 0.50, 0.08, "furniture")
        b(a, 0, 0.40, -2.85, 20, 0.075, 0.075, pale, r=0.023)
        for x in (-2.5, 2.5):
            track_volume(s, f"street lamp {x}", a, x, 1.85, -1.65, 0.25, 1.98, 0.25, "furniture")
            b(a, x, 1.85, -1.65, 0.105, 3.7, 0.105, edge, r=0.05)
            pill(s, a, x, 3.66, -1.65, 0.5, 0.46, 0.5, gold, glow=0.45 + 0.3 * energy)
        # Animated water reflections behind rail.
        for j in range(18):
            xx = -8.5 + j * 0.98 + 0.10 * sin(t * 1.7 + j)
            b(
                a,
                xx,
                0.033,
                -5.7 + 0.32 * sin(t * 0.7 + j),
                0.51,
                0.015,
                0.055,
                gold if j % 3 == 0 else pale,
                glow=0.22,
            )
        if idx == 4:
            pill(s, a, -2.9, 4.7, -7.4, 1.8, 1.8, 0.06, "f2b879", glow=0.8)
    elif idx == 1:
        # Urban passage, lit doors and neon geometry, no brand names or copied imagery.
        for x in (-3.15, 3.15):
            track_volume(s, f"alley wall {x}", a, x, 2.30, -1.45, 1.0, 2.3, 3.1, "furniture")
            b(a, x, 2.3, -1.45, 2.0, 4.6, 6.2, mid, r=0.12)
            for z in (-3, -1.5, 0.1):
                b(a, x, 1.85, z, 0.07, 2.2, 1.10, dark, r=0.04)
                b(a, x + (0.038 if x < 0 else -0.038), 2.28, z, 0.05, 0.7, 0.62, pale, glow=0.4)
            b(a, x * 0.72, 0.23, -2.6, 0.4, 0.46, 0.4, edge, r=0.08)
        for j in range(8):
            b(a, 0, 0.012, -j * 0.85, 1.45, 0.02, 0.07, pale, glow=0.3)
        for j in range(6):
            b(
                a,
                -1.23 if j % 2 else 1.23,
                0.022,
                -j * 0.71,
                0.11,
                0.02,
                0.55,
                gold,
                glow=0.24 + 0.15 * energy,
            )
    elif idx == 2:
        # Sculptural passage: separate illuminated frames and a distant descending stair.
        for j in range(6):
            z = -2.4 - j * 0.72
            x = 2.05 + 0.06 * j
            for side in (-1, 1):
                b(
                    a,
                    side * x,
                    1.72,
                    z,
                    0.16,
                    3.44,
                    0.18,
                    pale if j % 2 == 0 else edge,
                    r=0.035,
                    glow=0.15,
                )
            b(a, 0, 3.44, z, 2 * x + 0.18, 0.17, 0.18, gold if j % 2 == 0 else pale, r=0.04, glow=0.24)
            b(a, 0, 0.014, z, 3.9, 0.025, 0.08, pale, glow=0.13)
        for j in range(8):
            b(a, 0, 0.12 * j, -6.9 - j * 0.25, 3.7, 0.10, 0.27, edge, r=0.025)
        for j in range(11):
            b(a, -3.45 + j * 0.65, 2.6, -7.7, 0.28, 2.4, 0.16, mid, r=0.05)
    elif idx == 3:
        # Original recording-room set, acoustic panels and a distant microphone.
        for j in range(8):
            x = -3.8 + j * 1.10
            b(a, x, 2.6, -4.0, 0.8, 3.10, 0.21, edge if j % 2 else dark, r=0.07)
            for n in range(6):
                b(a, x - 0.31 + n * 0.13, 2.6, -3.87, 0.057, 2.95, 0.06, pale, r=0.016)
        for x in (-2.27, 2.27):
            track_volume(s, f"studio stand {x}", a, x, 1.16, -1.9, 0.40, 1.16, 0.32, "furniture")
            pill(s, a, x, 0.12, -1.9, 0.75, 0.24, 0.55, edge)
            b(a, x, 1.13, -1.9, 0.09, 2, 0.09, pale, r=0.025)
            pill(s, a, x, 2.14, -1.9, 0.31, 0.47, 0.31, gold, glow=0.15)
        b(a, 0, 0.72, -3.4, 2.50, 1.44, 0.7, dark, r=0.1)
        for j in range(12):
            x = -1.08 + 0.196 * j
            h = 0.16 + 0.45 * abs(sin(t * 2.1 + j * 0.62)) * energy
            b(a, x, 1.5 + h * 0.5, -3.0, 0.11, h, 0.07, pale, glow=0.55)
    return dark, mid, pale, gold, edge


def stage(t, index, local, span, energy):
    s = ClayStage()
    env = (index * 3 + index // 5) % 5
    _, _, pale, gold, _ = scenery(s, env, t, energy)
    u = min(1, max(0, local / span))
    v = smooth(u)
    focus = []
    # Alternating camera angles and deliberate gesture, planted locomotion.
    side = -1 if index % 2 else 1
    if index % 5 == 4:
        # Symbolic architectural cutaway, not another puppet standing in the same pose.
        focus = [(-1.75, 1.0, -2.7), (1.75, 1.0, -2.7), (-1.4, 3.4, -4.2), (1.4, 3.4, -4.2)]
        eye = (-2.3 + 4.1 * v, 3.28, 6.85 - 0.40 * v)
        look = (0, 2.05, -2.9)
        eye, factor = fit_camera(eye, look, 45, focus, safe=(0.08, 0.28, 0.84, 0.90))
        s.cam(eye, look, 45)
        return s, project_points(eye, look, 45, focus), factor
    if index % 3 == 0:
        root = tr(-0.40 * side, 0, 0.25, ry=0.32 * side)
        g = Gait(0.65, span).sample(local)
        q = human(
            s,
            root,
            t,
            "traveler",
            "neutral",
            hands=[
                (-0.56, 1.1 + 0.11 * sin(t * 3), 0.17 + 0.13 * cos(t * 3)),
                (0.56, 1.1 - 0.11 * sin(t * 3), 0.17 - 0.13 * cos(t * 3)),
            ],
            look=-0.22 * side,
            gait=g,
        )
        eye = (2.1 * side * (1 - v) - 0.60 * side, 2.72, 7.6 - 0.68 * v)
        look = (0.06, 1.61, 0.47)
        bounds = (0.73, 1.38, 0.54, 1.48)
    elif index % 3 == 1:
        root = tr(0, 0, 0.44, ry=0.25 * side)
        wave = 0.5 + 0.5 * sin(t * 2.8)
        q = human(
            s,
            root,
            t,
            "traveler",
            "neutral",
            hands=[(-0.54, 1.17 + 0.11 * energy, 0.30), (0.64, 1.25 + 0.40 * wave, 0.39 + 0.12 * wave)],
            look=0.17 * sin(t * 1.3),
        )
        eye = (1.08 * side - 0.85 * side * v, 2.66, 5.05 - 0.24 * v)
        look = (0, 1.93, 0.43)
        bounds = (0.82, 1.05, 0.59, 1.90)
    else:
        root = tr(0.10 * side, 0, 0.28, ry=-0.27 * side)
        r = 0.5 + 0.5 * sin(t * 1.8)
        q = human(
            s,
            root,
            t,
            "traveler",
            "suspicious",
            hands=[(-0.61, 1.10 + 0.22 * r, 0.25), (0.55, 1.23 + 0.50 * r, 0.42)],
            look=-0.26 * side,
            lean=0.06 * sin(t * 1.4),
        )
        eye = (-0.63 * side + 0.52 * side * v, 2.57, 3.90 - 0.20 * v)
        look = (0.1 * side, 2.34, 0.29)
        bounds = (0.72, 0.71, 0.55, 2.25)
    hx, hy, hz, y = bounds
    for x in (-hx, hx):
        for yy in (-hy, hy):
            for z in (-hz, hz):
                focus.append((q @ np.array([x, y + yy, z, 1]))[:3])
    # Floating light fragments in back plane only; never pass through performer.
    for j in range(9):
        angle = j * 2 * pi / 9 + t * 0.13
        x = 2.02 * cos(angle)
        y = 2.4 + 0.92 * sin(angle)
        s.box(
            tr(),
            x,
            y,
            -1.05,
            0.035 + 0.045 * energy,
            0.075 + 0.06 * energy,
            0.048,
            gold if j % 2 else pale,
            glow=0.23 + 0.3 * energy,
            r=0.015,
        )
    eye, factor = fit_camera(eye, look, 45, focus, safe=(0.08, 0.28, 0.84, 0.90))
    s.cam(eye, look, 45)
    return s, project_points(eye, look, 45, focus), factor
