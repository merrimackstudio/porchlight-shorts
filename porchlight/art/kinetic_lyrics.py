"""Reusable beat-timed original 3D lyric motion template."""

from functools import lru_cache
from math import cos, pi, sin

import numpy as np
from PIL import ImageDraw, ImageFont

from ..models import ROOT
from .cast import actor
from .engine import PALETTES, Stage, tr
from .motion import Gait, act, fit_camera, planted_crouch, project_points, smooth

PALETTES["lyric"] = ("292462", "e9cfff", "e0bbef", "c6b5db")
BEATS = [
    ("MAKE YOUR", "OWN WAY", "#6c43e0", "#c6f76e"),
    ("LET THE", "CITY TALK", "#bc4d83", "#ffdd83"),
    ("KEEP MOVING", "THROUGH THE NOISE", "#1b79bc", "#eeff6e"),
    ("LIGHT UP", "YOUR OWN LANE", "#e6a82f", "#37246f"),
]


@lru_cache(1024)
def font(size, face=0):
    return ImageFont.truetype(
        str(
            ROOT
            / "fonts"
            / ("BarlowCondensed_700Bold.ttf" if face == 0 else "SpaceGrotesk_700Bold.ttf")
        ),
        max(1, int(size)),
    )


def kick(t):
    return max(0.0, 1 - (t % 0.5) / 0.18) ** 2


def scene(t):
    bar = min(3, int(t // 4))
    u = (t - bar * 4) / 4
    s = Stage()
    b = s.box
    a = tr()
    _, _, bg, accent = BEATS[bar]
    c = bg[1:]
    ac = accent[1:]
    b(a, 0, -0.22, 0, 15, 0.42, 15, c, r=0.05)
    b(a, 0, 4.5, -4.5, 18, 9, 0.32, c, r=0.04)
    v = smooth(u)
    pop = kick(t)
    # Original graphic stages: arches, city, pathways, light columns.
    if bar == 0:
        for j in range(4):
            z = -2.8 + j * 0.61
            scale = 1 - 0.09 * j
            for x in (-2.1 * scale, 2.1 * scale):
                b(a, x, 1.82, z, 0.22, 3.7, 0.25, ac if j % 2 == 0 else "aa92f4", r=0.06)
            b(a, 0, 3.65 * scale, z, 4.2 * scale, 0.22, 0.25, ac if j % 2 == 0 else "aa92f4", r=0.06)
        g = Gait(1.25, 4).sample(u * 4)
        p = tr(-0.65, 0, -0.2, ry=0.55) @ tr(0.79 * g.lateral, 0, 0.79 * g.travel)
        actor(
            s,
            p,
            t,
            rig="nova",
            gait=g,
            acting=act("point", u, t),
            gesture="point",
            contact_motion=True,
            mood="joy",
        )
        eye = (0.65 - 0.7 * v, 2.6, 7.7 - 0.55 * v)
        look = (0, 1.65, 0.3)
    elif bar == 1:
        for j in range(9):
            x = -3.9 + j * 0.98
            h = 1.05 + (j * 7 % 5) * 0.62
            b(a, x, h / 2, -2.7, h * 0.24 + 0.52, h, 0.84, "6f3a6d" if j % 2 else "e69fbc", r=0.08)
            for n in range(int(h / 0.46)):
                b(a, x, 0.22 + n * 0.45, -2.25, 0.22, 0.16, 0.055, ac, glow=0.3)
        p = tr(0, 0, 0.38, ry=-0.2)
        actor(
            s,
            p,
            t,
            rig="nova",
            gait=planted_crouch(0.16 * pop),
            acting=act("wave", u, t),
            wave=0.85,
            contact_motion=True,
            mood="joy",
        )
        eye = (-0.9 + 1.4 * v, 2.48, 7.65 - 0.5 * v)
        look = (0, 1.65, 0.05)
    elif bar == 2:
        for j in range(9):
            z = -j * 0.6 + 0.2
            yy = -0.085
            b(a, 0, yy, z, 1.55, 0.12, 0.5, ac if j % 2 == 0 else "9fe3ff", r=0.05)
            b(a, -1.7, yy + 0.38, z, 0.16, 0.76, 0.16, "9fe3ff", r=0.025)
            b(a, 1.7, yy + 0.38, z, 0.16, 0.76, 0.16, "9fe3ff", r=0.025)
        g = Gait(0.65, 4).sample(u * 4)
        p = tr(0, 0, 0.42, ry=0.1) @ tr(0.79 * g.lateral, 0, 0.79 * g.travel)
        actor(
            s,
            p,
            t,
            rig="nova",
            gait=g,
            acting=act("search", u, t),
            gesture="search",
            contact_motion=True,
            mood="smile",
        )
        eye = (1.6 - 2.5 * v, 2.5, 7.8 - 0.6 * v)
        look = (0, 1.6, 0.3)
    else:
        for j in range(8):
            angle = j * pi / 4 + t * 0.23
            x, z = 2.65 * cos(angle), -2.4 + 0.85 * sin(angle)
            h = 1.1 + 0.9 * (1 + sin(j + t * 3)) + 0.40 * pop
            b(a, x, h / 2, z, 0.36, h, 0.36, ac if j % 2 else "fff1b0", glow=0.14, r=0.07)
        p = tr(0, 0, 0.52, ry=0.1)
        actor(
            s,
            p,
            t,
            rig="nova",
            gait=planted_crouch(0.12 * pop),
            acting=act("relief", u, t),
            gesture="relief",
            contact_motion=True,
            mood="joy",
        )
        eye = (0.22 - 0.55 * v, 2.48, 7.25 - 0.75 * v)
        look = (0, 1.57, 0.2)
    # Geometric pulses and star bursts are original visual cues, not a source clip.
    for j in range(9):
        theta = j * pi * 2 / 9 + t * 0.3
        radius = 1.15 + 0.32 * (1 - pop)
        b(
            a,
            radius * cos(theta),
            2.80 + 0.5 * sin(theta),
            -0.24,
            0.065 + 0.1 * pop,
            0.19 + 0.18 * pop,
            0.13,
            ac,
            rz=theta,
            glow=0.3,
        )
    focus = [
        (p @ np.array([x, y, z, 1]))[:3]
        for x in (-1.12, 1.12)
        for y in (0.1, 2.9)
        for z in (-0.28, 0.28)
    ]
    eye, factor = fit_camera(eye, look, 46, focus, safe=(0.08, 0.29, 0.86, 0.80))
    s.cam(eye, look, 46)
    return s, bar, u, project_points(eye, look, 46, focus)


def typography(frame, t, bar, u):
    d = ImageDraw.Draw(frame)
    w, h = frame.size
    scale = w / 1080
    a, b, bg, accent = BEATS[bar]
    white = "#fff9eb"
    dark = "#1d1534"

    def draw_text(txt, x, y, size, fill, stroke=0, fontface=0, maxwidth=850):
        f = font(round(size * scale), fontface)
        if f.getlength(txt) > maxwidth * scale:
            f = font(int(size * scale * (maxwidth * scale / f.getlength(txt))), fontface)
        pos = (round(x * scale), round(y * scale))
        d.text(
            pos,
            txt,
            font=f,
            fill=fill,
            anchor="mm",
            stroke_width=round(stroke * scale),
            stroke_fill=dark,
        )

    def roundbox(box, r, fill):
        d.rounded_rectangle(tuple(round(v * scale) for v in box), radius=round(r * scale), fill=fill)

    # A compact edition marker and timed upper lyric. Bottom line lands two beats later.
    roundbox((87, 186, 315, 244), 24, dark)
    draw_text(f"VERSE  /  0{bar + 1}", 201, 215, 37, white, fontface=1, maxwidth=200)
    local = t - bar * 4

    def spring(k):
        return 1 + 0.13 * np.exp(-6 * k) * sin(k * 16) if k >= 0 else 0.12

    enter = smooth(min(1, local / 0.25))
    draw_text(a, 486, 410 - 70 * (1 - enter), 136 * spring(local), white, 7, maxwidth=850)
    if local >= 1.5:
        e = smooth(min(1, (local - 1.5) / 0.28))
        y = 1270 + 85 * (1 - e)
        draw_text(b, 488, y, 148 * spring(local - 1.5), accent, 9, maxwidth=820)
    # radial particle sparks on the backbeat, intentionally contrasted with the 3D stage.
    q = (t % 0.5) / 0.5
    for j in range(6):
        th = 2 * pi * j / 6 + bar
        rr = 65 + 48 * q
        x = (865 + rr * cos(th)) * scale
        y = (310 + rr * sin(th)) * scale
        size = (12 * (1 - q) ** 2 + 1) * scale
        d.ellipse((x - size, y - size, x + size, y + size), fill=accent)
    # Geometric iris transition: avoid full black frames while preserving the scene rhythm.
    if bar > 0 and local < 0.22:
        r = (1 - local / 0.22) ** 2 * 160
        roundbox((0, 0, 1080, r), 0, accent)
        roundbox((0, 1920 - r, 1080, 1920), 0, accent)
    return frame
