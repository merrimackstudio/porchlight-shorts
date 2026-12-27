"""Original neighborhood story set and reusable intention-led staging."""

from dataclasses import replace
from math import sin

import numpy as np

from .cast import GOLD, MILK, NAVY, actor
from .engine import Stage, tr
from .fair import actor_bounds
from .motion import (
    STORY_GESTURES,
    STORY_WALKS,
    Gait,
    act,
    fit_camera,
    planted_crouch,
    project_points,
    smooth,
)
from .rigs import rig_profile
from .town import shop, street, tree

NEIGHBORHOOD_SHOTS = {
    "bus_stop",
    "town_search",
    "town_ask",
    "town_point",
    "town_reunion",
}


def bus_shelter(s, p):
    """Recognizable town landmark, built entirely from original geometry."""
    b = s.box
    b(p, 0, 0.04, 0, 3.85, 0.16, 1.75, "d9b39a", r=0.03)
    for x in (-1.65, 1.65):
        b(p, x, 1.55, -0.52, 0.16, 3.0, 0.18, NAVY)
        b(p, x, 1.55, 0.52, 0.16, 3.0, 0.18, NAVY)
    b(p, 0, 3.12, 0, 3.75, 0.24, 1.75, "376b8b", r=0.07)
    b(p, 0, 2.96, 0.79, 3.70, 0.09, 0.1, GOLD, glow=0.3)
    b(p, 0, 0.65, -0.18, 3.12, 0.19, 0.69, "dd965a", r=0.045)
    for x in (-1.1, 1.1):
        b(p, x, 0.31, -0.18, 0.16, 0.60, 0.49, NAVY)
    # Graphic route/map board; no imitation of a real transit brand.
    b(p, -0.98, 1.88, -0.59, 0.94, 1.02, 0.1, NAVY, r=0.045)
    b(p, -0.98, 1.88, -0.52, 0.82, 0.88, 0.05, MILK)
    for j in range(5):
        b(p, -1.28 + j * 0.15, 1.53 + j * 0.15, -0.48, 0.12, 0.10, 0.04, "42a599")
    b(p, -0.68, 2.23, -0.45, 0.13, 0.13, 0.04, GOLD, glow=0.4)


def park(s, p, t):
    """A distinct community landmark to change the geography, not just the lens."""
    b = s.box
    b(p, 0, 0.02, 0, 5.0, 0.12, 4.0, "caad8d", r=0.09)
    b(p, 0, 0.16, -0.20, 2.3, 0.28, 2.3, "5e7a9c", r=0.22)
    b(p, 0, 0.30, -0.20, 1.95, 0.10, 1.95, "63d6d5", r=0.21, glow=0.15)
    b(p, 0, 0.72, -0.20, 0.55, 0.92, 0.55, "a0c7cf", r=0.10)
    b(p, 0, 1.12, -0.20, 1.05, 0.12, 1.05, "d6e5df", r=0.12)
    for j in range(8):
        angle = j * np.pi / 4
        x, z = 0.29 * np.cos(angle), 0.29 * np.sin(angle)
        b(
            p,
            x,
            1.27 + 0.14 * sin(t * 3 + j),
            z - 0.20,
            0.055,
            0.44,
            0.055,
            "b5f9ef",
            rz=0.24 * np.cos(angle),
            rx=0.24 * np.sin(angle),
            glow=0.2,
        )
    for x in (-2.05, 2.05):
        tree(s, p @ tr(x, 0, -1.6, k=0.72), 1)
    for j in range(6):
        b(p, -1.8 + j * 0.72, 0.18, 1.74, 0.42, 0.23, 0.30, "e5bd73", r=0.035)
    for x in (-1.85, 1.85):
        b(p, x, 0.61, 0.12, 0.20, 1.2, 1.02, "376b8b", r=0.06)
        b(p, x, 0.73, 0.12, 0.66, 0.10, 1.14, "dd965a", r=0.05)


def neighborhood_stage(
    shot, u, t, duration, speaker="narrator", speech=None, motion_action=None, motion_intensity=1.0
):
    if shot not in NEIGHBORHOOD_SHOTS:
        raise ValueError("Unknown neighborhood shot")
    s = Stage()
    street(s, t)
    if shot == "bus_stop":
        bus_shelter(s, tr(-2.4, 0, -1.9))
    elif shot in {"town_search", "town_reunion"}:
        park(s, tr(-2.3 if shot == "town_search" else -1.8, 0, -2.6), t)
    else:
        shop(s, tr(0, 0, -4.2))
        bus_shelter(s, tr(4.8, 0, -2.8))
    v = smooth(u)
    focus = []

    def person(who, p, action, mood, turn=0, gait=None, phase=0.0, override=False):
        profile = rig_profile(who)
        g = gait if gait is not None else planted_crouch(0)
        if gait is not None:
            p = p @ tr(g.lateral * profile.scale, 0, g.travel * profile.scale)
        name = motion_action if override and motion_action is not None else action
        a = act(name, u, t, phase)
        a = replace(
            a,
            gaze=a.gaze * motion_intensity,
            head_turn=a.head_turn * motion_intensity,
            head_nod=a.head_nod * motion_intensity,
            eyebrow=a.eyebrow * motion_intensity,
            mouth=a.mouth * motion_intensity,
            chest=a.chest * motion_intensity,
            hand=min(1, a.hand * motion_intensity),
            eyelid=a.eyelid * motion_intensity,
            brow_slant=a.brow_slant * motion_intensity,
        )
        actor(
            s,
            p,
            t,
            rig=who,
            mood=mood,
            gait=g,
            acting=a,
            turn=turn,
            gesture=name if name in STORY_GESTURES else None,
            contact_motion=True,
            speech=speech if speaker == who else None,
        )
        if speaker == who:
            s.speaking_actor = who
        focus.extend(actor_bounds(p, profile, g.pelvis_drop))
        # Keep actual extended hand envelopes inside the player safe area.
        for x in (-1.4, 1.4):
            focus.append((p @ np.array([x * profile.scale, 1.8 * profile.scale, 0.4, 1]))[:3])

    if shot == "bus_stop":
        person(
            "nova",
            tr(-0.30, 0, -1.22),
            "worry",
            "worried",
            gait=Gait(STORY_WALKS[shot], duration).sample(u * duration),
            override=True,
        )
        s.cam((0.8 - 0.7 * v, 2.55, 7.7), (-0.22, 1.55, 0.1), 48)
    elif shot == "town_search":
        person("nova", tr(0.1, 0, -0.35), "search", "worried", turn=0.10, override=True)
        s.cam((-0.75 + 1.35 * v, 2.36 + 0.12 * sin(u * 3.14), 6.0 - 0.38 * v), (0.10, 1.51, -0.35), 47)
    elif shot == "town_ask":
        person(
            "nova",
            tr(-0.9, 0, 0.08, ry=0.34),
            "worry" if speaker != "mira" else "listen",
            "worried",
            turn=0.12,
            override=speaker != "mira",
        )
        person(
            "mira",
            tr(0.92, 0, -0.05, ry=-0.34),
            "listen",
            "huh",
            turn=-0.10,
            phase=0.59,
            override=speaker == "mira",
        )
        s.cam((0.48 - 0.70 * v, 2.52, 9.2 - 0.45 * v), (0, 1.7, 0.03), 49)
    elif shot == "town_point":
        person("mira", tr(-0.48, 0, 0.15, ry=0.17), "point", "smile", override=True)
        person("nova", tr(1.23, 0, -0.18, ry=-0.15), "search", "huh", phase=0.61)
        s.cam((-0.55 + 0.75 * v, 2.5, 9.0), (0.25, 1.62, 0.1), 50)
    else:
        person(
            "nova",
            tr(-0.85, 0, -1.15, ry=0.14),
            "relief",
            "joy",
            gait=Gait(STORY_WALKS[shot], duration).sample(u * duration),
            override=True,
        )
        person("pip", tr(0.79, 0, 0.48, ry=-0.22), "relief", "joy", phase=0.73)
        s.cam((0.2 - 0.50 * v, 2.51, 8.8 - 0.2 * v), (0, 1.55, 0.18), 48)
    eye, look, fov = s.camera
    eye, factor = fit_camera(eye, look, fov, focus)
    s.cam(eye, look, fov)
    s.motion_audit = {"fit": factor, "projected": project_points(eye, look, fov, focus).tolist()}
    return s
