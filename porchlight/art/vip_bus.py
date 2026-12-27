"""Original town comedy sequence: a tiny entrepreneurial bus-stop hustle."""

from math import pi

import numpy as np

from .cast import GOLD, NAVY, actor
from .engine import Stage, tr
from .fair import actor_bounds
from .motion import Gait, act, fit_camera, planted_crouch, project_points, smooth
from .neighborhood import bus_shelter, park
from .rigs import rig_profile
from .town import shop, street

VIP_SHOTS = tuple(
    "vip_" + s
    for s in (
        "hook",
        "price",
        "objection",
        "pitch",
        "pizza",
        "water",
        "queue",
        "arrival",
        "departure",
        "stranded",
        "phone",
        "payoff",
    )
)
GLYPHS = {
    "V": ("10001", "10001", "10001", "10001", "01010", "01010", "00100"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "$": ("00100", "01111", "10100", "01110", "00101", "11110", "00100"),
    "5": ("11111", "10000", "10000", "11110", "00001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
}


def sign(s, p, text, scale=0.065):
    width = (len(text) * 6 - 1) * scale
    s.box(p, 0, 0, 0, width + 0.22, 7 * scale + 0.20, 0.12, NAVY, r=0.04)
    for k, char in enumerate(text):
        for j, row in enumerate(GLYPHS[char]):
            for i, value in enumerate(row):
                if value == "1":
                    s.box(
                        p,
                        (k * 6 + i) * scale - width / 2 + scale / 2,
                        (3 - j) * scale,
                        0.085,
                        scale * 0.95,
                        scale * 0.95,
                        0.035,
                        GOLD,
                        glow=0.4,
                        r=0.008,
                    )


def desk(s, p, price):
    s.box(p, 0, 0.68, 0, 1.40, 1.32, 0.68, "259b90", r=0.12)
    s.box(p, 0, 1.34, 0, 1.56, 0.15, 0.84, "edb34e", r=0.06)
    s.box(p, 0, 0.86, 0.37, 1.18, 0.68, 0.04, "173b50", r=0.04)
    sign(s, p @ tr(0, 0.86, 0.44), price, 0.08)
    # Receipt stack, little cash register and bill bundles.
    s.box(p, 0.45, 1.51, -0.08, 0.42, 0.23, 0.39, "24354d", r=0.05)
    s.box(p, 0.45, 1.64, -0.03, 0.37, 0.035, 0.31, "90eee3", glow=0.35)
    for i in range(4):
        s.box(p, -0.44, 1.44 + i * 0.025, 0.10, 0.62, 0.021, 0.32, "e1eacb", r=0.011)


def bus(s, p, wheel_phase=0, opening=0):
    b = s.box
    b(p, 0, 1.45, 0, 5.0, 2.2, 1.73, "e6b735", r=0.25)
    b(p, 0, 2.29, 0, 4.95, 0.42, 1.69, "cf7729", r=0.1)
    b(p, 0, 0.66, 0, 5.14, 0.24, 1.82, "253552", r=0.08)
    for i in range(5):
        b(p, -1.9 + i * 0.82, 1.88, 0.88, 0.69, 0.67, 0.045, "497991", r=0.055)
        b(p, -1.9 + i * 0.82, 2.13, 0.91, 0.56, 0.09, 0.02, "b4dfe1", glow=0.12)
    b(p, 2.50, 1.9, 0, 0.06, 0.92, 1.49, "284f77", r=0.10)
    b(p, 2.53, 0.94, 0.58, 0.06, 0.22, 0.29, "fff6bc", glow=0.9)
    b(p, 2.53, 0.94, -0.58, 0.06, 0.22, 0.29, "fff6bc", glow=0.9)
    b(p, -2.53, 1.0, 0.59, 0.06, 0.16, 0.24, "ed5553", glow=0.7)
    b(p, -2.53, 1.0, -0.59, 0.06, 0.16, 0.24, "ed5553", glow=0.7)
    for x in (-1.53, 1.53):
        for z in (-0.83, 0.83):
            q = p @ tr(x, 0.48, z, rz=wheel_phase)
            for j in range(10):
                b(q, 0, 0, 0, 0.88, 0.26, 0.38, "222d3a", rz=pi * j / 10, r=0.06)
            b(q, 0, 0, 0.20 if z > 0 else -0.20, 0.38, 0.38, 0.065, "8193a2", r=0.1)
    # Driver portrait behind the forward side window, with cap and eyes.
    b(p, 1.28, 1.83, 0.918, 0.41, 0.50, 0.065, "714a3a", r=0.065)
    b(p, 1.28, 2.08, 0.96, 0.47, 0.14, 0.10, "254b75", r=0.035)
    for offset in (-0.10, 0.10):
        b(p, 1.28 + offset, 1.88, 0.965, 0.052, 0.066, 0.02, "201c26", r=0.015)
    b(p, 1.28, 1.72, 0.966, 0.15, 0.035, 0.022, "3e2831")
    b(p, 1.83, 1.24, 0.907, 0.52, 1.51, 0.05, "172936", r=0.025)
    for side in (-1, 1):
        x = 1.83 + side * (0.126 + opening * 0.23)
        b(p, x, 1.24, 0.963, 0.25, 1.49, 0.055, "344f66", r=0.025)
        b(p, x, 1.65, 1.0, 0.17, 0.53, 0.025, "8fc1ce", r=0.025)


def vip_stage(
    shot, u, t, duration, speaker="narrator", speech=None, motion_action=None, motion_intensity=1.0
):
    if shot not in VIP_SHOTS:
        raise ValueError(shot)
    idx = VIP_SHOTS.index(shot)
    v = smooth(u)
    s = Stage()
    street(s, t)
    focus = []
    if idx == 5:
        park(s, tr(-1.8, 0, -1.55), t)
    else:
        bus_shelter(s, tr(0, 0, -2.05))
        if idx == 4:
            shop(s, tr(0, 0, -5.9))
    # Consistent business desk and shelter dressing, with a price change.
    price = "$5" if idx in (0, 2, 3, 11) else "$10" if idx in (1, 4, 6) else "$20"
    if idx == 1 and u < 0.56:
        price = "$5"
    if idx not in (5, 7, 8, 9, 10):
        desk(s, tr(0.94, 0, 0.60), price)
        sign(s, tr(0, 2.71, -1.16), "VIP", 0.11)
    if idx == 5:
        desk(s, tr(0.95, 0, 0.35), "$20")
        for j in range(3):
            s.box(tr(0.95, 0, 0.35), -0.47 + j * 0.28, 1.58, 0.1, 0.17, 0.36, 0.18, "82c7d1", r=0.05)
            s.box(tr(0.95, 0, 0.35), -0.47 + j * 0.28, 1.78, 0.1, 0.11, 0.065, 0.12, "f2f7df", r=0.025)

    def person(who, x, z, action, mood, turn=0, walk=0, rotation=0, phase=0, carry=False):
        p = tr(x, 0, z, ry=rotation)
        profile = rig_profile(who)
        g = Gait(walk, duration).sample(u * duration) if walk else planted_crouch(0)
        if walk:
            p = p @ tr(g.lateral * profile.scale, 0, g.travel * profile.scale)
        a = act(action, u, t, phase)
        actor(
            s,
            p,
            t,
            rig=who,
            mood=mood,
            acting=a,
            gait=g,
            turn=turn,
            gesture=action if action in {"point", "search", "worry", "relief", "listen"} else None,
            contact_motion=True,
            carry=carry,
        )
        focus.extend(actor_bounds(p, profile, g.pelvis_drop))
        for dx in (-1.35, 1.35):
            focus.append((p @ np.array([dx * profile.scale, 1.8 * profile.scale, 0.43, 1]))[:3])

    # Every cut changes the blocking or lens, rather than repeating a static pose.
    if idx == 0:
        person("pip", 0.94, -0.45, "point", "joy", turn=0.12)
        person("nova", -1.25, 0.24, "worry", "huh", walk=0.8, rotation=0.2)
        eye = (0.45 - 0.8 * v, 2.84, 9.5 - 0.45 * v)
        look = (0, 1.58, 0.03)
    elif idx == 1:
        person("pip", 0.94, -0.45, "point", "smile", turn=-0.12)
        eye = (1.6 - 0.5 * v, 2.55, 6.8 - 0.16 * v)
        look = (0.94, 1.48, 0.2)
    elif idx == 2:
        person("nova", -0.85, -0.02, "worry", "worried", rotation=0.23)
        person("pip", 0.94, -0.45, "listen", "huh", turn=-0.21)
        eye = (-1.5 + 1.1 * v, 2.38, 10.2 - 0.6 * v)
        look = (0, 1.6, 0.0)
    elif idx == 3:
        person("pip", 0.94, -0.45, "point", "joy", turn=0.21)
        person("nova", -1.02, 0.0, "listen", "huh", turn=0.30, rotation=0.27)
        eye = (1.4 - 0.7 * v, 2.3, 9.8 - 0.6 * v)
        look = (0, 1.56, 0.2)
    elif idx == 4:
        person("mira", -1.08, -0.75, "listen", "huh", rotation=0.24, walk=0.85, carry=True)
        person("pip", 0.94, -0.45, "point", "smile", turn=-0.21)
        eye = (-1.1 + 1.2 * v, 2.62, 10.8 - 0.4 * v)
        look = (0, 1.72, 0.2)
    elif idx == 5:
        person("pip", 0.94, -0.42, "point", "joy", turn=0.1)
        eye = (2.5 - 1.6 * v, 2.63, 7.1 - 0.45 * v)
        look = (0.45, 1.49, 0.12)
    elif idx == 6:
        person("pip", 0.94, -0.44, "point", "joy")
        person("nova", -1.03, 0.12, "worry", "huh", rotation=0.24)
        person("father", -2.05, -1.25, "listen", "huh", rotation=0.33, walk=0.48)
        person("mother", -3.03, -2.05, "search", "smile", rotation=0.32, walk=0.4, phase=0.4)
        eye = (-0.6 + 1.4 * v, 3.35, 15.0 - 0.4 * v)
        look = (-0.55, 1.7, -0.3)
    elif idx == 7:
        travel = smooth(min(1, u / 0.73))
        bus(
            s,
            tr(-5.0 + 5.2 * travel, 0, -1.65),
            wheel_phase=8 * travel,
            opening=smooth(max(0, (u - 0.73) / 0.27)),
        )
        person("pip", 0.67, 0.25, "point", "joy", rotation=0.25)
        person("nova", -0.98, 0.3, "search", "huh", rotation=0.12)
        eye = (0.90 - 0.65 * v, 2.62, 11.5)
        look = (0, 1.65, 0.0)
    elif idx == 8:
        travel = smooth(max(0, (u - 0.23) / 0.77))
        bus(
            s,
            tr(0.20 + 8.5 * travel, 0, -1.65),
            wheel_phase=10 * travel,
            opening=1 - smooth(min(1, u / 0.23)),
        )
        person("pip", 0.68, 0.25, "worry", "worried", rotation=-0.12)
        person("nova", -0.95, 0.35, "search", "worried", rotation=0.22)
        eye = (-0.45 + 0.4 * v, 2.62, 10.2)
        look = (0, 1.65, 0.0)
    elif idx == 9:
        person("pip", 0.75, 0.1, "worry", "huh", rotation=-0.12)
        person("nova", -0.90, 0.23, "worry", "worried", rotation=0.22, phase=0.4)
        eye = (0.55 - 0.9 * v, 2.45, 9.4 - 0.7 * v)
        look = (0, 1.55, 0.0)
    elif idx == 10:
        # Phone on desk, close enough to read as a familiar silhouette.
        desk(s, tr(1.18, 0, 0.7), "$20")
        s.box(tr(1.18, 0, 0.7), -0.30, 1.47, 0.15, 0.26, 0.045, 0.48, "232a45", r=0.045)
        s.box(tr(1.18, 0, 0.7), -0.30, 1.505, 0.15, 0.21, 0.018, 0.39, "5bcebd", glow=0.35, r=0.02)
        person("pip", 1.12, -0.45, "point", "joy", turn=-0.17)
        person("nova", -0.72, 0.04, "listen", "huh", rotation=0.22)
        eye = (1.05 - 0.9 * v, 2.57, 9.8 - 0.3 * v)
        look = (0.2, 1.62, 0.2)
    else:
        person("nova", -1.02, 0.24, "point", "worried", rotation=0.22, walk=0.55)
        person("pip", 0.94, -0.45, "worry", "huh", turn=-0.15)
        eye = (-1.1 + 0.7 * v, 2.60, 9.7 - 0.7 * v)
        look = (0, 1.60, 0.2)
    s.cam(eye, look, 49)
    eye, factor = fit_camera(eye, look, 49, focus)
    s.cam(eye, look, 49)
    s.motion_audit = {"fit": factor, "projected": project_points(eye, look, 49, focus).tolist()}
    return s
