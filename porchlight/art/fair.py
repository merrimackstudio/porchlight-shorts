"""Modular neighborhood fair, mailbox and ring actions used across stories."""

from math import cos, pi, sin

import numpy as np

from .cast import GOLD, MILK, NAVY, actor, ring
from .engine import Stage, tr
from .interaction import Grip
from .motion import Gait, act, fit_camera, planted_crouch, project_points, smooth
from .rigs import rig_profile
from .town import street, tree

FAIR_SHOTS = {
    "mailbox_open",
    "ring_reveal",
    "fair_arrival",
    "ring_roll",
    "ring_rescue",
    "ring_return",
    "proposal",
    "mailbox_empty",
}


def mail(s, p, opening):
    b = s.box
    b(p, 0, 0.68, 0, 0.19, 1.36, 0.19, "73494c")
    b(p, 0, 1.46, 0, 0.80, 0.31, 0.94, "2e6882")
    b(p, 0, 1.72, -0.43, 0.80, 0.45, 0.09, "33778a")
    b(p, 0, 1.72, 0, 0.80, 0.10, 0.94, "33778a")
    for x in (-0.35, 0.35):
        b(p, x, 1.64, 0, 0.09, 0.41, 0.94, "33778a")
    b(p, 0, 1.93, 0, 0.83, 0.11, 0.96, "7bb9bb")
    hinge = p @ tr(0, 1.35, 0.48, rx=1.4 * opening)
    b(hinge, 0, 0.28, 0, 0.79, 0.56, 0.095, "447d94", r=0.05)
    b(hinge, 0, 0.47, 0.074, 0.22, 0.08, 0.080, MILK)
    b(p, 0.44, 1.81, 0, 0.07, 0.39, 0.06, GOLD, rz=-0.5)
    b(p, 0.51, 1.94, 0, 0.21, 0.13, 0.06, "e65d3c")


def jewel(s, p):
    ring(s, p, 0, 0, 0, 0.22, 0.073, 0.11, "ffce58", 20)
    s.box(p, 0, 0.25, 0, 0.16, 0.15, 0.15, "bbf9ff", rz=pi / 4, glow=0.4)
    # Identifying darker stripe on one band edge, stable during all shots.
    s.box(p, 0.17, -0.12, 0.064, 0.025, 0.079, 0.017, "8d552a", rz=-0.4)


def stall(s, p, accent="e45b52"):
    b = s.box
    b(p, 0, 1.05, 0, 2.8, 2.1, 0.85, "f1c46d", r=0.07)
    b(p, 0, 2.12, 0, 3.1, 0.19, 1.08, "fff2c4")
    for x in (-1.39, 1.39):
        b(p, x, 3.20, -0.27, 0.17, 2.25, 0.17, "b08050")
    for j in range(8):
        b(p, -1.47 + j * 0.42, 4.08, 0, 0.42, 0.14, 1.14, accent if j % 2 else MILK, rx=0.16)
        b(p, -1.47 + j * 0.42, 3.94, 0.62, 0.42, 0.22, 0.08, accent if j % 2 else MILK, r=0.04)
    for j in range(4):
        b(p, -0.95 + j * 0.52, 2.30, 0.02, 0.24, 0.22, 0.24, "f4d95a", r=0.07)
        b(p, -0.95 + j * 0.52, 2.41, 0.02, 0.14, 0.04, 0.14, "fff4a9")
    b(p, 0, 1.12, 0.46, 1.65, 0.60, 0.05, "fff5d4", r=0.05)
    for x in (-0.37, 0.10, 0.55):
        b(p, x, 1.12, 0.50, 0.20, 0.20, 0.045, "df9d32", r=0.055)


def fair(s, t):
    a = tr()
    b = s.box
    b(a, 0, -0.21, 0, 44, 0.40, 40, "4d977c")
    b(a, 0, -0.015, 1, 7, 0.08, 19, "d3ad85")
    stall(s, tr(2.30, 0, -1.0))
    stall(s, tr(-4.8, 0, -5.2), "3a93ad")
    for x, z, k, tone in ((-5, -2, 1, 1), (5, -5, 1.25, 0), (1, -10, 1.4, 1), (-4, -11, 1.1, 0)):
        tree(s, tr(x, 0, z, k=k), tone)
    for x in (-5.8, 5.8):
        b(a, x, 2.2, -3, 0.14, 4.4, 0.14, NAVY)
    for j in range(21):
        x = -5.6 + j * 0.55
        y = 4.36 - 0.5 * (1 - (x / 5.6) ** 2)
        b(a, x, y, -3, 0.59, 0.026, 0.03, "fff4c4", rz=0.08 * x)
        b(
            a,
            x,
            y - 0.22,
            -3,
            0.26,
            0.31,
            0.044,
            ["e45b52", "f1bd42", "60b9a8"][j % 3],
            rz=0.20 * sin(t * 1.35 + j),
        )
    for i in (-1, 1):
        for j in range(4):
            x = i * (5.0 + j * 0.19)
            z = -1.5 + j * 0.5
            y = 2.7 + j * 0.34 + 0.09 * sin(t * 1.7 + j)
            b(a, x, y, z, 0.43, 0.50, 0.43, ["ff8d90", "f6c763", "7fdcca"][j % 3], r=0.15)
            b(a, x, y - 0.51, z, 0.013, 0.75, 0.015, MILK, rz=0.10)


def actor_bounds(p, profile, drop=0.0):
    return [
        (p @ np.array([x * profile.scale, y * profile.scale, z * profile.scale, 1]))[:3]
        for x in (-0.78, 0.78)
        for y in (0.10, 3.50 + drop)
        for z in (-0.30, 0.30)
    ]


def fair_stage(shot, u, t, duration, speaker="narrator", speech=None):
    if shot not in FAIR_SHOTS:
        raise ValueError("Unknown fair shot")
    s = Stage()
    v = smooth(u)
    focus = []
    casts = {"nova": "nova", "father": "father", "mother": "mother"}

    def person(who, p, action="idle", mood="smile", crouch=0.0, grips=None, turn=0, gait=None):
        profile = rig_profile(casts[who])
        g = gait if gait is not None else planted_crouch(crouch)
        if gait is not None:
            p = p @ tr(g.lateral * profile.scale, 0, g.travel * profile.scale)
        actor(
            s,
            p,
            t,
            rig=who,
            mood=mood,
            gait=g,
            acting=act(action, u, t, phase=0.43 if who == "father" else 0.9 if who == "mother" else 0),
            grips=grips,
            contact_motion=True,
            turn=turn,
            speech=speech if speaker == who else None,
        )
        if speaker == who:
            s.speaking_actor = who
        focus.extend(actor_bounds(p, profile, g.pelvis_drop))

    if shot.startswith("mailbox") or shot == "ring_reveal":
        street(s, t)
        mail(s, tr(0.73, 0, 0), smooth((u - 0.10) / 0.37) if shot == "mailbox_open" else 1)
        if shot == "mailbox_open":
            person("nova", tr(-0.90, 0, 0.27, ry=0.20), action="react", mood="wow", turn=0.35)
            rp = tr(0.73, 1.58, 0.40)
            jewel(s, rp)
            focus.append(rp[:3, 3])
            s.cam((0.7 - 0.6 * v, 2.48, 7.25 - 0.3 * v), (0, 1.58, 0), 49)
        elif shot == "ring_reveal":
            # Read the silhouette and distinctive stripe in its own insert.
            rp = tr(0.73, 1.61, 0.52, ry=0.26 * sin(pi * u), rz=0.10 * cos(pi * u))
            jewel(s, rp)
            focus.extend(
                [(rp @ np.array([x, y, 0, 1]))[:3] for x in (-0.32, 0.32) for y in (-0.32, 0.36)]
            )
            s.cam((1.14 - 0.24 * v, 2.14, 2.95), (0.73, 1.67, 0.35), 42)
        else:
            focus.extend([(x, y, 0) for x in (0.3, 1.15) for y in (0.2, 2.0)])
            s.cam((0.84 - 0.24 * v, 2.38, 3.8), (0.73, 1.3, 0), 42)
    else:
        fair(s, t)
        if shot == "fair_arrival":
            person(
                "nova",
                tr(-0.85, 0, -0.90),
                action="react",
                mood="smile",
                turn=0.25,
                gait=Gait(2.08, duration).sample(u * duration),
            )
            person(
                "father",
                tr(0.85, 0, -1.36),
                action="idle",
                mood="smile",
                turn=-0.24,
                gait=Gait(1.47, duration).sample(u * duration),
            )
            s.cam((0.52 - 0.7 * v, 2.58, 8.4), (0.0, 1.74, 0.32), 49)
        elif shot == "ring_roll":
            # Ground path and wheel rotation share the nominal band arc length; the raised gem is stylized.
            distance = 1.65 * smooth(u)
            rp = tr(-1.05 + distance, 0.26, 0.44, rz=-distance / 0.26)
            jewel(s, rp)
            focus.extend(
                [(rp @ np.array([x, y, 0, 1]))[:3] for x in (-0.29, 0.29) for y in (-0.29, 0.34)]
            )
            s.cam((-1.05 + distance, 0.91, 3.49), (-1.05 + distance, 0.32, 0.44), 40)
        elif shot == "ring_rescue":
            # A crouch with two planted shoes and a world-locked ring grip.
            down = smooth(u / 0.25) * (1 - smooth((u - 0.52) / 0.36))
            pick = smooth((u - 0.46) / 0.34)
            rp = tr(0.60, 0.26 + 1.00 * pick, 0.44, ry=0.12)
            person(
                "nova",
                tr(-0.05, 0, 0),
                action="crouch",
                mood="huh" if u < 0.48 else "joy",
                crouch=down,
                grips={1: (rp, Grip((-0.16, -0.10, -0.11), smooth((u - 0.12) / 0.32)))},
                turn=0.15,
            )
            jewel(s, rp)
            focus.append(rp[:3, 3])
            s.cam((0.68 - 0.72 * v, 2.11, 5.9), (0.29, 1.42, 0), 48)
        elif shot == "ring_return":
            # Shared custody through a hold at mid-trajectory.
            from .interaction import transfer_progress

            travel, donor, receiver = transfer_progress(u)
            rp = tr(-0.11 + 0.20 * travel, 1.62, 0.44)
            person(
                "nova",
                tr(-0.76, 0, 0),
                action="reach",
                grips={1: (rp, Grip((-0.15, -0.16, -0.11), donor))},
                turn=0.23,
            )
            person(
                "father",
                tr(0.76, 0, 0),
                action="reach",
                grips={-1: (rp, Grip((0.15, -0.16, -0.11), receiver))},
                turn=-0.24,
            )
            jewel(s, rp)
            focus.append(rp[:3, 3])
            s.cam((0.55 - 0.7 * v, 2.25, 7.35), (0.0, 1.65, 0), 50)
        elif shot == "proposal":
            down = smooth(u / 0.35)
            rp = tr(-0.06, 1.58 - 0.20 * down, 0.48, ry=0.16)
            person(
                "father",
                tr(-0.73, 0, 0),
                action="reach",
                mood="smile",
                crouch=0.70 * down,
                grips={1: (rp, Grip((-0.11, -0.19, -0.12), 1))},
                turn=0.40,
            )
            person(
                "mother", tr(0.84, 0, 0), action="react", mood="wow" if u < 0.52 else "joy", turn=-0.32
            )
            jewel(s, rp)
            focus.append(rp[:3, 3])
            s.cam((0.60 - 0.7 * v, 2.50, 8.1), (0.0, 1.7, 0), 50)
    eye, look, fov = s.camera
    eye, factor = fit_camera(eye, look, fov, focus)
    s.cam(eye, look, fov)
    s.motion_audit = {"fit": factor, "projected": project_points(eye, look, fov, focus).tolist()}
    return s
