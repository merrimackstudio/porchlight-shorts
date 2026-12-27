"""Original animated checkout comedy with shared prop/hand world targets."""

from math import cos, pi, sin

import numpy as np

from . import engine
from .clay_night import ClayStage, clay_mesh, human, link, pill
from .engine import tr
from .locomotion import smoothstep5
from .motion import fit_camera, project_points, solve_limb
from .precision_props import banana, ring_mesh


def install():
    # Clean shaded geometry: deliberately no texture grain or stochastic film effect.
    engine.bevel = clay_mesh
    engine.PALETTES["checkout"] = ("193a54", "37778c", "d2bcb0", "fff0bc")


def mix(a, b, v):
    return tuple((1 - v) * x + v * y for x, y in zip(a, b))


def cue(u, start, end):
    return smoothstep5((u - start) / (end - start))


def baby(stage, root, t, hands, mood):
    """Original infant silhouette; two fixed arm links and independent face."""
    skin, suit, hair = "b9875d", "f2c665", "3c2926"
    pill(stage, root, 0, 0.24, 0, 0.62, 0.65, 0.49, suit)
    pill(stage, root, 0, 0.08, 0.17, 0.52, 0.23, 0.53, "eeb35c")
    for sign in (-1, 1):
        # Feet hanging over the booster, steady seat contact.
        a = (sign * 0.16, 0.08, 0.18)
        b = (sign * 0.18, -0.10, 0.32)
        c = (sign * 0.18, -0.27, 0.34)
        link(stage, root, a, b, 0.19, suit)
        link(stage, root, b, c, 0.16, skin)
        pill(stage, root, c[0], c[1], c[2] + 0.08, 0.20, 0.14, 0.30, "f9f1d7")
    head = root @ tr(0, 0.83, 0.04, rz=0.05 * sin(t * 2), ry=0.11 * sin(t * 1.6))
    pill(stage, head, 0, 0, 0, 0.85, 0.86, 0.72, skin)
    for side in (-1, 1):
        pill(stage, head, side * 0.42, -0.035, 0, 0.15, 0.22, 0.17, skin)
    for j in range(3):
        pill(stage, head, -0.14 + j * 0.13, 0.40 + 0.04 * cos(j), 0.07, 0.19, 0.19, 0.29, hair)
    blink = max(0, 1 - abs(t % 3.3 - 1.7) / 0.11)
    h = (0.24 if mood == "shock" else 0.135 if mood == "smug" else 0.19) * (1 - 0.91 * blink)
    for side in (-1, 1):
        x = side * 0.18
        pill(stage, head, x, 0.09, 0.336, 0.20, h, 0.065, "fff9e5")
        pill(stage, head, x + 0.012 * sin(t * 2), 0.086, 0.379, 0.09, 0.65 * h, 0.041, "231c20")
        pill(
            stage,
            head,
            x,
            0.245 + (0.025 if mood == "shock" else 0),
            0.337,
            0.20,
            0.05,
            0.05,
            hair,
            rz=side * (0.20 if mood == "shock" else -0.14 if mood == "smug" else 0),
        )
    pill(stage, head, 0, -0.035, 0.367, 0.133, 0.13, 0.14, skin)
    pill(
        stage,
        head,
        0,
        -0.19,
        0.345,
        0.23,
        0.11 if mood == "smug" else 0.22 if mood == "shock" else 0.055,
        0.06,
        "623932",
        rz=0.10 if mood == "smug" else 0,
    )
    if mood == "smug":
        pill(stage, head, 0.015, -0.177, 0.385, 0.15, 0.032, 0.022, "fff3dd")
    endpoints = []
    for i, sign in enumerate((-1, 1)):
        shoulder = (sign * 0.26, 0.50, 0.025)
        sol = solve_limb(shoulder, hands[i], 0.28, 0.31, (sign, 0.04, -0.10))
        e, w = sol.joint, sol.end
        pill(stage, root, *shoulder, 0.23, 0.23, 0.23, suit)
        link(stage, root, shoulder, e, 0.205, suit)
        pill(stage, root, *e, 0.17, 0.17, 0.17, skin)
        link(stage, root, e, w, 0.16, skin)
        pill(stage, root, *w, 0.19, 0.19, 0.18, skin)
        stage.contact_errors.append(float(sol.error))
        endpoints.append(root @ tr(*w))
    return head, endpoints


def scanner(stage, p, on):
    b = stage.box
    b(p, 0.035, 0.05, 0, 0.11, 0.23, 0.15, "31495c", rz=-0.12, r=0.033)
    b(p, 0.035, 0.19, 0.075, 0.21, 0.11, 0.25, "233b4d", r=0.027)
    b(p, 0.035, 0.19, 0.196, 0.19, 0.084, 0.018, "101e2a", r=0.013)
    b(p, 0.035, 0.09, 0.075, 0.071, 0.087, 0.043, "384857", rz=-0.12, r=0.011)
    b(p, 0.035, -0.054, 0, 0.12, 0.032, 0.153, "172e3a", rz=-0.12, r=0.009)
    b(
        p,
        0.035,
        0.19,
        0.20,
        0.15,
        0.055,
        0.018,
        "c8f7ff" if on else "5f8795",
        glow=0.8 if on else 0.03,
        r=0.006,
    )


def keys(stage, p):
    stage.mesh("keyring", ring_mesh(), p, "b9c8cd")
    # Two small links thread the main ring in perpendicular radial planes.
    # Their outer edges meet the key head and fob eyelet; no floating parts.
    for side in (-1, 1):
        radial = np.array((side, -1.0, 0.0)) / np.sqrt(2)
        link_pose = np.eye(4)
        link_pose[:3, :3] = np.column_stack((radial, (0, 0, 1), np.cross(radial, (0, 0, 1)))) * 0.36
        link_pose[:3, 3] = radial * 0.083
        stage.mesh("keyring", ring_mesh(), p @ link_pose, "c9d4d7")
    fob = p @ tr(0.108, -0.193, 0, rz=0.18)
    stage.box(fob, 0, 0, 0, 0.085, 0.21, 0.07, "4b5960", r=0.02)
    stage.box(fob, 0, 0.098, 0, 0.047, 0.050, 0.052, "4b5960", r=0.012)
    stage.box(fob, 0, 0.025, 0.04, 0.052, 0.065, 0.012, "9aa9ad", r=0.007)
    stage.box(fob, 0, -0.046, 0.04, 0.045, 0.043, 0.012, "da9371", r=0.007)
    blade = p @ tr(-0.11, -0.192, 0.008, rz=-0.23)
    stage.box(blade, 0, 0.014, 0, 0.055, 0.19, 0.03, "c1ced0", r=0.008)
    stage.box(blade, 0, 0.093, 0, 0.078, 0.066, 0.035, "c1ced0", r=0.010)
    for j, length in enumerate((0.034, 0.021, 0.043, 0.022)):
        stage.box(
            blade, -0.025 - length / 2, -0.026 - j * 0.022, 0, length, 0.016, 0.03, "c1ced0", r=0.003
        )


def juice(stage, p, scale=1):
    p = p @ tr(k=scale)
    stage.box(p, 0, 0.10, 0, 0.17, 0.25, 0.16, "f29246", r=0.012)
    stage.box(p, 0, 0.09, 0.088, 0.125, 0.13, 0.014, "ffedb0", r=0.006)
    stage.box(p, 0, 0.242, 0, 0.17, 0.034, 0.16, "f8b66a", r=0.004)
    for side in (-1, 1):
        stage.box(p, 0, 0.261, side * 0.041, 0.17, 0.019, 0.091, "f9c975", rx=side * 0.36, r=0.004)
    stage.box(p, 0, 0.283, 0, 0.17, 0.019, 0.025, "ffdc97", r=0.003)
    stage.box(p, 0.043, 0.318, 0.017, 0.019, 0.10, 0.019, "fff3e1", rz=0.16, r=0.005)
    stage.box(p, 0.026, 0.372, 0.017, 0.019, 0.039, 0.019, "fff3e1", rz=0.55, r=0.005)
    pill(stage, p, 0, 0.077, 0.099, 0.067, 0.067, 0.014, "f8a441")
    stage.box(p, 0, 0.022, 0.099, 0.090, 0.012, 0.007, "b86629", r=0.002)


def store(stage, t, flash, button, button_kind, count):
    b = stage.box
    p = tr()
    b(p, 0, -0.12, 0, 32, 0.24, 32, "8e9c98", r=0.02)
    for x in range(-6, 7):
        b(p, x, 0.005, 0, 0.018, 0.012, 11, "909c9f", r=0.003)
    for z in range(-5, 6):
        b(p, 0, 0.006, z, 12, 0.012, 0.016, "909c9f", r=0.002)
    b(p, 0, 6, -3.0, 32, 12, 0.25, "356b7b", r=0.02)
    b(p, 0, 3.25, -2.83, 12, 0.18, 0.1, "f3d27c", r=0.02)
    # Shelving and product packages stay behind actor's playing area.
    for sx in (-3.2, 3.3):
        b(p, sx, 1.65, -2.58, 2.32, 3.3, 0.62, "e1ddc9", r=0.06)
        for row in range(3):
            yy = 0.45 + row * 0.9
            b(p, sx, yy, -2.19, 2.19, 0.065, 0.72, "415b62", r=0.014)
            for j in range(5):
                x = sx - 0.88 + j * 0.43
                b(
                    p,
                    x,
                    yy + 0.23,
                    -2.12,
                    0.34,
                    0.39,
                    0.34,
                    ("e7a556", "7dc2aa", "d97b80", "a4a5cb", "e9cb6a")[(j + row) % 5],
                    r=0.026,
                )
                b(p, x, yy + 0.24, -1.93, 0.23, 0.12, 0.012, "f4e8c9", r=0.008)
    # Booster chair and scanner console: separate meshes, real button travel.
    b(p, -0.72, 0.53, 0.06, 0.72, 0.09, 0.66, "687f87", r=0.035)
    for sx in (-0.99, -0.45):
        b(p, sx, 0.25, 0.06, 0.08, 0.48, 0.47, "657b83", r=0.022)
    b(p, -0.72, 0.68, -0.25, 0.72, 0.35, 0.08, "657b83", r=0.035)
    b(p, 0.24, 0.62, -0.54, 0.75, 1.23, 0.72, "657a86", r=0.07)
    b(p, 0.24, 1.22, -0.52, 0.86, 0.12, 0.75, "c9e4dd", r=0.045)
    b(p, 0.28, 1.64, -0.65, 0.71, 0.65, 0.17, "284354", r=0.045)
    b(p, 0.28, 1.64, -0.545, 0.59, 0.49, 0.025, "cbe2b3" if not flash else "ffc1a9", glow=0.14, r=0.02)
    for j in range(3):
        b(p, 0.21, 1.81 - j * 0.12, -0.525, 0.38 - 0.07 * j, 0.055, 0.011, "587f72", r=0.004)
    for j in range(min(9, int(count / 4) + 1)):
        b(
            p,
            0.06 + (j % 3) * 0.11,
            1.42 + (j // 3) * 0.027,
            -0.521,
            0.081,
            0.012,
            0.009,
            "4c7760",
            r=0.003,
        )
    b(p, 0.05, 1.30, 0.10, 0.92, 0.13, 0.24, "334e59", r=0.027)
    for i, kind in enumerate(("remove", "add", "help")):
        x = (0.37, -0.22, -0.04)[i]
        depth = 0.04 * button if kind == button_kind else 0
        b(p, x, 1.39 - depth, 0.15, 0.13, 0.065, 0.14, ("e68b7b", "86cb9e", "f9c64f")[i], r=0.019)
    b(p, 0.61, 2.08, -0.61, 0.07, 0.43, 0.07, "475f65", r=0.013)
    pill(
        stage,
        p,
        0.61,
        2.34,
        -0.61,
        0.21,
        0.24,
        0.21,
        "f85142" if flash else "cc9758",
        glow=1.1 if flash else 0.08,
    )


def checkout_stage(i, u, t, span):
    s = ClayStage()
    s.contact_errors = []
    s.required_motion = {}
    points = []
    v = cue(u, 0, 1)
    child = tr(-0.72, 0.62, 0.12)
    mom_root = tr(0.97, 0, -0.48)
    att_root = tr(0.65, 0, 0.0) if i == 7 else tr(1.96, 0, -1.28, ry=-0.28)
    # Positions are in the child's skeletal coordinates.
    L = (-0.34, 0.33, 0.35)
    R = (0.34, 0.31, 0.29)
    left, right = L, R
    hold_banana = False
    hold_scanner = False
    hold_keys = False
    hold_juice = False
    transfer_scanner = False
    scan = False
    flash = False
    button = 0.0
    button_kind = ""
    count = 1
    mom_mood = "neutral"
    baby_mood = "smug"
    mom_hands = None
    attendant = False
    if i == 0:
        left = mix(L, (-0.29, 0.52, 0.32), cue(u, 0.15, 0.55))
        hold_banana = True
        mom_mood = "happy"
        mom_hands = [(-0.61, 1.35, 0.31), (0.57, 1.03, 0.14)]
    elif i == 1:
        right = mix(R, (0.48, 0.48, 0.31), cue(u, 0.15, 0.75))
        hold_scanner = True
        hold_banana = True
    elif i == 2:
        # A repeated scan physically moves the scanner and the item.
        pulse = 0.5 - 0.5 * cos(2 * pi * (2.8 * u))
        right = (0.40, 0.46 + 0.12 * pulse, 0.29 + 0.15 * pulse)
        left = (-0.28, 0.39 + 0.038 * pulse, 0.43)
        hold_banana = True
        hold_scanner = True
        scan = pulse > 0.70
        count = 1 + int(8 * u)
    elif i == 3:
        right = (0.43, 0.44 + 0.09 * sin(2 * pi * 3 * u), 0.38)
        left = (-0.30, 0.38, 0.44)
        hold_scanner = True
        hold_banana = True
        scan = sin(2 * pi * 3 * u) > 0.35
        count = int(8 + 29 * cue(u, 0, 0.7))
        mom_mood = "shock"
        spread = cue(u, 0.20, 0.65)
        mom_hands = [
            mix((-0.57, 1.03, 0.14), (-0.61, 1.71, 0.45), spread),
            mix((0.57, 1.03, 0.14), (0.63, 1.71, 0.45), spread),
        ]
    elif i == 4:
        # Separate, spring-returning add/remove buttons and timed palm targets.
        phase = cue(u, 0.05, 0.27) * (1 - cue(u, 0.38, 0.54))
        phase2 = cue(u, 0.56, 0.76) * (1 - cue(u, 0.86, 1))
        button = max(phase, phase2)
        button_kind = "remove" if phase > phase2 else "add"
        mom_hands = [(-0.55, 1.47 - 0.04 * phase, 0.58), (0.57, 1.03, 0.14)]
        right = mix(R, (0.50, 0.90 - 0.04 * phase2, 0.03), phase2)
        hold_scanner = False
        count = 36 if phase > 0.5 else 37
        mom_mood = "suspicious"
    elif i == 5:
        attendant = True
        mom_mood = "panic"
        mom_hands = [
            (-0.57, 1.03, 0.14),
            mix((0.57, 1.03, 0.14), (0.67, 1.72, 0.46), cue(u, 0.12, 0.58)),
        ]
        hold_keys = True
        hold_scanner = True
        left = mix(L, (-0.31, 0.38, 0.36), cue(u, 0.32, 0.72))
        right = mix(R, (0.43, 0.48, 0.35), cue(u, 0.32, 0.72))
        scan = cue(u, 0.65, 0.85) > 0.5
        count = 37
    elif i == 6:
        hold_keys = True
        hold_scanner = True
        scan = sin(pi * u) > 0.65
        left = (-0.25, 0.38 + 0.10 * cue(u, 0.25, 0.55), 0.44)
        right = (0.42, 0.46, 0.43)
        flash = u > 0.35
        mom_mood = "shock"
        attendant = True
        count = 37
    elif i == 7:
        # Scanner leaves the child's hand with a visible transfer arc.
        a = cue(u, 0.2, 0.7)
        right = mix((0.43, 0.46, 0.35), R, a)
        hold_scanner = u < 0.2
        transfer_scanner = u >= 0.2
        attendant = True
        mom_mood = "suspicious"
        baby_mood = "shock"
        count = 37
    elif i == 8:
        button = cue(u, 0.48, 0.73) * (1 - cue(u, 0.83, 1))
        button_kind = "help"
        right = mix(R, (0.68, 0.88 - 0.04 * button, 0.03), cue(u, 0.26, 0.67) * (1 - cue(u, 0.88, 1)))
        attendant = True
        mom_mood = "neutral"
        flash = u > 0.76
        count = 37
    elif i == 9:
        flash = sin(t * 5) > 0
        attendant = True
        mom_mood = "panic"
        baby_mood = "smug"
        count = 37
        mom_hands = [
            mix((-0.57, 1.03, 0.14), (-0.64, 1.66, 0.44), cue(u, 0.05, 0.4)),
            mix((0.57, 1.03, 0.14), (0.63, 1.66, 0.44), cue(u, 0.14, 0.53)),
        ]
    else:
        flash = sin(t * 5) > 0
        hold_juice = True
        baby_mood = "smug"
        count = 37
        mom_mood = "panic"
        left = mix(L, (-0.22, 0.65, 0.44), cue(u, 0.12, 0.48) * (1 - cue(u, 0.65, 0.95)))
    store(s, t, flash, button, button_kind, count)
    head, hands = baby(s, child, t, [left, right], baby_mood)
    mom = None
    if i != 7:
        mom = human(
            s,
            mom_root,
            t,
            "mom",
            mom_mood,
            hands=mom_hands,
            look=-0.28 if i != 8 else 0.5,
            lean=0.1 * sin(t * 2),
        )
    transfer_pose = None
    if attendant:
        if i == 7:
            # Both hand paths derive from one deliberate handoff position.
            # The adult grips the scanner before the child releases it.
            shared = np.array((-0.72 + 0.43, 0.62 + 0.46 - 0.045, 0.12 + 0.35 + 0.045))
            adult_grip = shared + np.array((0.12, 0.05, 0))
            end = np.array((0.40, 1.52, 0.40))
            world = mix(adult_grip, end, cue(u, 0.2, 0.82))
            init = np.array((0.04, 1.17, 0.13))
            world = mix(init, world, cue(u, 0, 0.2))
            target = tuple((np.array(world) - att_root[:3, 3]) / 1.06)
            solved = solve_limb((-0.365, 1.57, 0.015), target, 0.43, 0.43, (-1, 0, -0.14))
            aroot = human(
                s, att_root, t, "traveler", "suspicious", hands=[target, (0.57, 1.03, 0.14)], look=-0.45
            )
            s.contact_errors.append(float(solved.error))
            transfer_pose = aroot @ tr(*solved.end) @ tr(-0.12, -0.05, 0, ry=-0.3)
        else:
            human(s, att_root, t, "traveler", "shock" if flash else "suspicious", look=-0.4)

    def register(name, mat):
        s.required_motion[name] = tuple(float(x) for x in mat[:3, 3])

    register("child_hand_left", hands[0])
    register("child_hand_right", hands[1])
    if i == 4:
        register(
            "remove_button", tr(0.37, 1.39 - (0.04 * button if button_kind == "remove" else 0), 0.15)
        )
        register("add_button", tr(-0.22, 1.39 - (0.04 * button if button_kind == "add" else 0), 0.15))
    if i == 8:
        register("help_button", tr(-0.04, 1.39 - 0.04 * button, 0.15))
    if i in (8, 9, 10):
        s.required_motion["alert_light"] = (float(flash),)

    if hold_banana:
        p = hands[0] @ tr(0.015, 0.035, 0.09, rz=0.55 - 0.15 * sin(t * 3))
        banana(s, p)
        register("banana", p)
    else:
        banana(s, tr(-0.03, 1.34, -0.28, rz=0.25))
    if hold_scanner:
        p = hands[1] @ tr(0, -0.045, 0.045, ry=-1.15 + 0.20 * sin(t * 4))
        scanner(s, p, scan)
        register("scanner", p)
    elif transfer_scanner:
        scanner(s, transfer_pose, False)
        register("scanner_transfer", transfer_pose)
    else:
        scanner(s, tr(0.51, 1.31, -0.21, rz=-pi / 2), False)
    if hold_keys:
        p = hands[0] @ tr(0.01, -0.06, 0.065, rz=0.3 * sin(t * 5))
        keys(s, p)
        register("keys", p)
    if hold_juice:
        p = hands[0] @ tr(0, 0.04, 0.10, rz=-0.25 * cue(u, 0.12, 0.48))
        juice(s, p)
        register("juice", p)
        s.box(tr(), -0.86, 0.64, 0.62, 0.83, 0.07, 0.34, "687f87", r=0.026)
        for j in range(4):
            juice(s, tr(-1.13 + 0.17 * j, 0.674, 0.62), 0.79)

    if scan and "scanner" in s.required_motion:
        target = s.required_motion.get("banana", s.required_motion.get("keys"))
        if target is not None:
            # A small glow at the scanned item gives the action an exact visual hit.
            pill(s, tr(*target), 0, 0, 0.12, 0.05, 0.05, 0.045, "ff4949", glow=0.9)
            register("scan_target", tr(*target))

    # Unambiguous visual focus: full shot, close face/hand and reaction cuts.
    def subject(p, center, extent):
        for dx in (-extent[0], extent[0]):
            for dy in (-extent[1], extent[1]):
                for dz in (-extent[2], extent[2]):
                    c = np.array([center[0] + dx, center[1] + dy, center[2] + dz, 1])
                    points.append((p @ c)[:3])

    # Deliberate inserts and reaction shots: do not force every character
    # into a wide portrait frame. Hands and faces drive the scene.
    if i in (0, 1, 2, 6, 10):
        subject(child, (0, 0.60, 0.15), (0.48, 0.49, 0.34))
        eye = (0.10 + 0.24 * v, 1.80, 3.75 - 0.22 * v)
        look = (-0.58, 1.27, 0.18)
        fov = 42
    elif i == 3:
        subject(mom, (0, 1.98, 0.1), (0.59, 0.77, 0.42))
        subject(tr(0.24, 1.64, -0.54), (0, 0, 0), (0.32, 0.29, 0.1))
        eye = (0.8 - 0.25 * v, 2.48, 4.6 - 0.20 * v)
        look = (0.62, 1.96, -0.20)
        fov = 43
    elif i in (4, 8):
        subject(tr(-0.12, 1.42, 0.15), (0, 0, 0), (0.48, 0.15, 0.17))
        subject(hands[1], (0, 0, 0), (0.15, 0.15, 0.15))
        eye = (0.63 - 0.10 * v, 2.30, 2.95 - 0.10 * v)
        look = (-0.10, 1.40, 0.16)
        fov = 42
    elif i in (5, 9):
        subject(mom, (0, 1.96, 0.1), (0.58, 0.73, 0.42))
        subject(att_root, (0, 2.0, 0.10), (0.54, 0.68, 0.37))
        subject(tr(0.61, 2.34, -0.61), (0, 0, 0), (0.13, 0.13, 0.13))
        eye = (1.18 - 0.18 * v, 2.65, 4.7 - 0.16 * v)
        look = (1.10, 2.03, -0.65)
        fov = 43
    else:
        subject(child, (0, 0.65, 0.12), (0.49, 0.54, 0.34))
        subject(att_root, (0, 1.70, 0.06), (0.49, 0.73, 0.34))
        eye = (0.10 + 0.12 * v, 2.26, 4.8 - 0.18 * v)
        look = (0.07, 1.62, 0.05)
        fov = 44
    for name, value in s.required_motion.items():
        if (
            len(value) == 3
            and name not in ("child_hand_left", "child_hand_right")
            and i in (0, 1, 2, 6, 7, 10)
        ):
            subject(
                tr(*value), (0, 0, 0), (0.31, 0.31, 0.18) if name == "banana" else (0.20, 0.20, 0.18)
            )
    eye, factor = fit_camera(eye, look, fov, points)
    s.cam(eye, look, fov)
    projected = project_points(eye, look, fov, points)
    return s, projected, count
