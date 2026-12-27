"""Continuous camera paths, stage blocking and performance beats."""

from dataclasses import replace
from math import exp, pi, sin
from random import Random

import numpy as np

from .cast import GOLD, MILK, MINT, actor, bike, key, pizza
from .engine import Stage, tr
from .fair import FAIR_SHOTS, fair_stage
from .interaction import Grip, knock_weight, transfer_progress
from .motion import Gait, act, fit_camera, project_points
from .neighborhood import NEIGHBORHOOD_SHOTS, neighborhood_stage
from .town import door, ease, house, pop, shop, street
from .vip_bus import VIP_SHOTS, vip_stage


def sparkle(s, p, u, n=31):
    rng = Random(717)
    for i in range(n):
        t = (u + rng.random()) % 1
        x = rng.uniform(-4, 4)
        y = rng.uniform(0.5, 3.4) + t * 2.96
        size = 0.203 * sin(t * pi) ** 2
        q = p @ tr(x, y, rng.uniform(0.1, 1.52), rz=sin(t * 9) * 0.31)
        for j in range(2):
            s.box(
                q,
                0,
                0,
                0,
                size * 0.218,
                size * (1 - j * 0.36),
                0.05,
                (GOLD, MILK, MINT)[i % 3],
                rz=pi * j / 2,
                glow=1,
            )


def stage(
    shot,
    u,
    t,
    duration,
    animation_engine="classic",
    motion_action=None,
    motion_intensity=1.0,
    speaker="narrator",
    speech=None,
):
    if animation_engine not in ("classic", "motion_v1", "motion_v2"):
        raise ValueError("Unknown animation engine")
    if shot in VIP_SHOTS:
        return vip_stage(shot, u, t, duration, speaker, speech, motion_action, motion_intensity)
    if shot in NEIGHBORHOOD_SHOTS:
        return neighborhood_stage(
            shot, u, t, duration, speaker, speech, motion_action, motion_intensity
        )
    if shot in FAIR_SHOTS:
        return fair_stage(shot, u, t, duration, speaker, speech)
    s = Stage()
    street(s, t)
    a = tr()
    v = ease(u)
    blink = max(0, 1 - abs((t + 0.31) % 2.54 - 1.27) / 0.084)
    motion = animation_engine in ("motion_v1", "motion_v2")
    contacts = animation_engine == "motion_v2"
    focus = []
    action = {
        "tip": "react",
        "portrait": "react",
        "lot": "react",
        "receipt": "reach",
        "knock": "reach",
        "welcome": "wave",
        "siblings": "react",
        "home": "wave",
        "key": "wave",
        "exchange": "react",
    }.get(shot, "idle")
    if motion_action is not None:
        action = motion_action

    def performance(phase=0.0):
        p = act(action, u, t, phase=phase)
        return replace(
            p,
            gaze=p.gaze * motion_intensity,
            head_turn=p.head_turn * motion_intensity,
            head_nod=p.head_nod * motion_intensity,
            eyebrow=p.eyebrow * motion_intensity,
            mouth=p.mouth * motion_intensity,
            chest=p.chest * motion_intensity,
            hand=min(1.0, p.hand * motion_intensity),
        )

    # Preserve deliberate macro shots; fit whole people for wide and medium shots.
    whole = shot in {"run", "lot", "welcome", "siblings", "home", "key", "bike", "exchange"} or (
        contacts and shot == "knock"
    )

    def targets(p, small=False):
        if whole:
            k = 0.82 if small else 1.0
            for x in (-0.82, 0.82):
                for y in (0.06, 3.48):
                    for z in (-0.4, 0.4):
                        focus.append((p @ np.array([k * x, k * y, k * z, 1.0]))[:3])
        elif shot in {"tip", "portrait"}:
            for x in (-0.78, 0.78):
                for y in (1.35, 3.48):
                    focus.append((p @ np.array([x, y, 0.0, 1.0]))[:3])

    def mira(p, **kw):
        if speaker == "mira":
            kw["speech"] = speech
            s.speaking_actor = "mira"
        if motion:
            kw["acting"] = performance()
            kw["contact_motion"] = contacts
            targets(p)
        actor(s, p, t, blink=blink, **kw)

    def pip(p, **kw):
        if speaker == "pip":
            kw["speech"] = speech
            s.speaking_actor = "pip"
        if motion:
            kw["acting"] = performance(0.8)
            kw["contact_motion"] = contacts
            targets(p, small=True)
        actor(s, p, t, pip=True, blink=max(0, 1 - abs((t + 0.96) % 2.55 - 1.27) / 0.078), **kw)

    if shot in ("tip", "run", "portrait", "shop", "town", "receipt"):
        shop(s, tr(0, 0, -1.7))
        if shot == "tip":
            # A quick settle followed by a slower dolly through the last word.
            z = 6.68 - 0.68 * pop(u * 2.8) - 0.196 * v
            mira(
                tr(0, 0, 1.26),
                carry=True,
                mood="wow" if u > 0.39 else "smile",
                turn=0.175 - 0.21 * v,
                nod=0.2 - 0.31 * ease((u - 0.22) * 4),
            )
            s.cam((0.68 - 0.8 * u, 2.84 - 0.63 * v, z), (0, 2.06, 1.26), 50)
            if u > 0.36:
                sparkle(s, tr(0, 1.68, 1.17, k=0.342), u - 0.36, 15)
        elif shot == "run":
            if motion:
                gait = Gait(3.95, duration).sample(u * duration)
                x = -2.15 + gait.travel
                mira(tr(x, 0.0, 5.25 - gait.lateral, ry=pi / 2), gait=gait, turn=-0.21, carry=True)
            else:
                x = -2.15 + 3.95 * u
                mira(tr(x, 0.068, 5.25, ry=1.0), walk=0.91, turn=-0.21, carry=True)
            s.cam((x + 2.74 - 1.84 * v, 1.48 + 0.55 * u, 11.3), (x + 0.19, 1.65, 5.26), 52)
        elif shot == "portrait":
            mira(tr(0, 0, 0.59), turn=-0.25 + 0.31 * u, mood="huh")
            s.cam((-1.6 + v, 2.58, 4.85), (0, 2.36, 0.59))
        elif shot == "receipt":
            mira(tr(0, 0, 1.04), carry=True, mood="huh", nod=0.25)
            s.cam((-0.12, 4.89 - 0.23 * u, 3.87), (0, 1.56, 1.53), 47)
        else:
            s.cam((-4 + u * 5, 4.14 + (4 if shot == "town" else 0), 15 - 3 * v), (0, 2.74, 0), 49)
    elif shot == "lot":
        mira(tr(-1.11, 0, 3.6, ry=pi - 0.18), turn=0.32 * sin(u * 5), carry=True, mood="huh")
        s.cam((-2.52 + 1.84 * v, 4.15 + 1.13 * u, 9.44 + 0.69 * u), (-0.1, 1.18, 0), 54)
    elif shot == "door":
        e = pop((u - 0.423) * 4.17)
        if e > 0.001:
            door(s, tr(y=0.017, k=e))
            sparkle(s, tr(k=0.75), u, 25)
        s.cam((1.698 - 1.59 * v, 2.486 - 0.923 * v, 8.92 - 1.12 * v), (0, 1.818, 0), 48)
    elif shot == "knock":
        door(s, a)
        taps = sum(exp(-(((u - i) * 24) ** 2)) for i in (0.472, 0.794))
        pizza(s, tr(0.73, 0.114, 1.341, ry=0.23))
        if contacts:
            q = knock_weight(u)
            # Hand centre stays one fist radius in front of the door panel;
            # align its forward surface to the wood. Face toward the door.
            mira(
                tr(-0.30, 0.018, 1.10, ry=pi - 0.22),
                turn=0.25,
                mood="huh",
                grips={1: (a, Grip((-0.85, 1.81, 0.46), q))},
            )
        else:
            mira(
                tr(-0.5, 0.018, 1.49 - 0.15 * taps, ry=pi - 1.077),
                turn=0.48,
                mood="huh",
                tap=0.24 + taps * 0.45,
            )
        # Camera looks past the door edge to her raised hand.
        if contacts:
            focus.append((-0.85, 1.81, 0.46))
            s.cam((-5.7 + 0.3 * v, 2.25, 3.4), (-0.55, 1.8, 0.72), 49)
        else:
            s.cam((4.89 - 0.15 * taps, 2.133, 2.52 - 0.29 * v), (-0.13, 2.04, 0.727), 49)
    elif shot == "build":
        house(s, a, u)
        pizza(s, tr(0.73, 0.288, 1.36, ry=0.23))
        sparkle(s, tr(k=1.12), u, 47)
        s.cam((4.95 - 7.4 * v, 2.21 + 2.87 * v, 12.64 + 4.4 * v), (0, 2.58 + 0.83 * v, 0), 55)
    elif shot == "welcome":
        q = ease((u - 0.156) / 0.387)
        house(s, a, angle=1.65 * q)
        pizza(s, tr(0.73, 0.288, 1.36, ry=0.23))
        pip(tr(0, 0.13, -1.05 + 1.426 * q), mood="joy", wave=ease((u - 0.497) * 6), turn=0.12)
        s.cam((0.687 + 0.564 * u, 2.17 - 0.44 * v, 7.746 - 3.48 * v), (0, 1.883 - 0.241 * v, 0), 46)
    elif shot == "bike":
        house(s, a, angle=1.52)
        bike(s, tr(1.84, 0.149, 1.224))
        pip(tr(0.034, 0.152, 0.38), turn=0.474, nod=0.29, mood="smile")
        s.cam(
            (3.92 - 3.41 * v, 1.07 + 0.26 * u, 6.67 + 0.925 * v),
            (1.924 - 0.22 * v, 0.98 + 0.173 * v, 1.268),
            51,
        )
    elif shot in ("siblings", "home"):
        house(s, a, angle=1.48)
        bike(s, tr(2.71, 0.023, 1.42, ry=-0.38))
        mira(
            tr(-0.717, 0.155, 1.0, rz=-0.026),
            turn=0.52 if shot == "siblings" else 0.18,
            mood="joy",
            wave=0,
        )
        pip(
            tr(0.708, 0.155, 1.11, rz=0.014),
            turn=-0.474 if shot == "siblings" else -0.1,
            mood="smile",
            wave=0 if shot == "siblings" else 1,
        )
        pizza(s, tr(-1.97, 0.275, 1.12, ry=-0.3))
        if shot == "siblings":
            s.cam((-0.663 + 0.89 * v, 2.451, 8.21 - 0.59 * u), (0, 2.047, 1.0), 49)
        else:
            s.cam(
                (0.261 + 4.12 * v, 2.6 + 3.12 * v, 10.967 + 6.76 * v), (0, 2.341 + 1.056 * v, 0.439), 54
            )
            sparkle(s, tr(k=1.37), u, 35)
    elif shot == "key":
        house(s, a, angle=1.41)
        pip(tr(0, 0.157, 0.41), wave=0.47, mood="joy")
        key(s, tr(0.984, 1.657, 1.44, ry=u * 2 - 0.93, k=1.06))
        s.cam((0.73, 1.74, 5.121 - v), (0.4, 1.714, 0.91), 54)
    elif shot == "exchange":
        # A portable two-character prop handoff, no teleport or ownership gap.
        # Independent grip envelopes overlap while the object stops moving.
        travel, donor, receiver = transfer_progress(u)
        prop = tr(-0.35 + 0.70 * travel, 1.53, 0.43, ry=0.10 * sin(pi * travel))
        mira(
            tr(-1.0, 0, 0, ry=0.14),
            mood="smile",
            turn=0.37,
            grips={1: (prop, Grip((-0.18, -0.18, 0.0), donor))},
        )
        pip(
            tr(0.95, 0, 0, ry=-0.14),
            mood="joy",
            turn=-0.35,
            grips={-1: (prop, Grip((0.18, -0.15, 0.0), receiver))},
        )
        s.box(prop, 0, 0, 0, 0.56, 0.26, 0.40, "d14d40", r=0.05)
        s.box(prop, 0, 0.13, 0, 0.58, 0.07, 0.42, GOLD)
        s.box(prop, 0, 0.18, 0, 0.10, 0.04, 0.43, MILK)
        s.box(prop, 0, 0.19, 0, 0.57, 0.035, 0.10, MILK)
        focus.append(tuple(prop[:3, 3]))
        s.cam((0.80 - 1.30 * v, 2.22, 8.2 - 0.40 * v), (0, 1.6, 0), 49)
    elif shot == "window":
        house(s, a, blink=(u * 6 % 2) < 0.8)
        s.cam((3.916 - 1.01 * v, 2.52, 6.9 - 0.614 * v), (2.71, 2.178, 0.02), 48)
    else:
        raise ValueError(shot)
    if motion and focus:
        eye, look, fov = s.camera
        eye, factor = fit_camera(eye, look, fov, focus)
        s.cam(eye, look, fov)
        s.motion_audit = {"fit": factor, "projected": project_points(eye, look, fov, focus).tolist()}
    return s
