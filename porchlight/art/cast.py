"""Original, articulated characters and foreground props for Lantern Lane."""

from math import atan2, cos, hypot, pi, sin, sqrt

from .engine import tr
from .interaction import Grip, world_grip
from .motion import gesture_target, segment_matrix, solve_limb
from .rigs import rig_profile

NAVY = "232042"
RED = "fb4249"
GOLD = "ffd257"
MILK = "fff1ca"
HAIR = "44203a"
BROWN = "773751"
MINT = "38eec5"


def segment(s, p, x, y, u, v, z, width, col, depth=None):
    s.box(
        p,
        (x + u) / 2,
        (y + v) / 2,
        z,
        hypot(u - x, v - y) + 0.01,
        width,
        depth or width,
        col,
        rz=atan2(v - y, u - x),
        r=0.018,
    )


def ring(s, p, x, y, z, r, w, d, c, count=16):
    for j in range(count):
        a = j * 2 * pi / count
        s.box(p, x + r * cos(a), y + r * sin(a), z, w, r * 2 * pi / count * 1.04, d, c, rz=a, r=0.014)


def bike(s, p):
    b = s.box
    for x in (-0.91, 0.91):
        ring(s, p, x, 0.56, 0, 0.50, 0.126, 0.153, NAVY, 22)
        ring(s, p, x, 0.56, 0.054, 0.435, 0.055, 0.045, "ebf7fa", 20)
        for n in range(5):
            b(p, x, 0.56, 0, 0.014, 0.83, 0.023, "99b0dc", rz=n * pi / 5)
        b(p, x, 0.56, 0.075, 0.15, 0.15, 0.18, GOLD)
    for a in [
        (-0.91, 0.56, -0.28, 1.15),
        (-0.91, 0.56, -0.11, 0.52),
        (-0.11, 0.52, 0.64, 1.15),
        (-0.1, 0.52, -0.33, 1.38),
        (-0.28, 1.15, 0.61, 1.15),
        (0.91, 0.56, 0.51, 1.53),
    ]:
        segment(s, p, *a, 0.09, 0.093, MINT)
    b(p, -0.36, 1.36, 0.08, 0.49, 0.133, 0.32, NAVY, rz=0.035)
    b(p, 0.55, 1.54, 0.05, 0.11, 0.09, 0.64, "abbdea")
    for side in [-1, 1]:
        b(p, 0.55, 1.55, 0.055 + side * 0.3, 0.26, 0.12, 0.123, NAVY, rz=0.12)
    ring(s, p, -0.11, 0.52, 0.17, 0.14, 0.06, 0.04, GOLD, 12)
    segment(s, p, -0.11, 0.51, -0.27, 0.39, 0.22, 0.063, NAVY)
    b(p, -0.27, 0.38, 0.25, 0.24, 0.075, 0.16, "f94b35")
    b(p, 0.74, 1.28, 0.06, 0.18, 0.18, 0.18, MILK, glow=1)


def pizza(s, p):
    b = s.box
    b(p, 0, 0, 0, 1.36, 0.18, 1.04, "db884b", r=0.035)
    b(p, 0, 0.105, 0, 1.4, 0.075, 1.08, "ffce83", r=0.02)
    b(p, 0, -0.006, 0.529, 1.37, 0.12, 0.03, RED)
    for j in range(-5, 6, 2):
        b(p, 0.11 * j, 0, 0.55, 0.11, 0.103, 0.02, MILK)
    for j in range(10):
        a = j * pi / 10
        b(p, 0, 0.153, 0, 0.2, 0.016, 0.86, RED, ry=a)
        b(p, 0, 0.168, 0, 0.175, 0.015, 0.72, GOLD, ry=a)
    for x, z in ((0, 0), (-0.23, 0.03), (0.2, 0.08), (0.04, -0.21), (-0.06, 0.23)):
        b(p, x, 0.183, z, 0.112, 0.02, 0.112, "d92437", ry=0.4)


def key(s, p):
    ring(s, p, 0, 0.26, 0, 0.178, 0.1, 0.1, GOLD, 10)
    s.box(p, 0, -0.14, 0, 0.116, 0.56, 0.1, GOLD)
    for y in (-0.22, -0.37):
        s.box(p, 0.09, y, 0, 0.19, 0.092, 0.1, GOLD)


def actor(
    s,
    p,
    t,
    *,
    pip=False,
    mood="smile",
    walk=0,
    carry=False,
    turn=0,
    nod=0,
    wave=0,
    tap=0,
    blink=0,
    gait=None,
    acting=None,
    grips=None,
    contact_motion=False,
    speech=None,
    rig=None,
    gesture=None,
):
    b = s.box
    profile = rig_profile(rig, pip)
    pip = profile.key == "pip"
    courier = profile.style == "courier"
    p = p @ tr(k=profile.scale)
    walk_angle = sin(t * 10) * walk
    bob = 0.047 * walk * (1.0 - cos(t * 20)) + 0.012 * sin(t * 3.5)
    base = p
    p = p @ tr(
        y=bob if gait is None else gait.pelvis_drop,
        rz=-0.044 * walk_angle if gait is None else gait.chest_roll,
    )
    if acting is not None:
        p = p @ tr(y=acting.breath, rx=acting.chest)
        turn += acting.head_turn
        nod += acting.head_nod
        blink = max(blink, acting.blink)
    skin = profile.skin
    jacket = profile.jacket
    trim = profile.trim
    hair = profile.hair
    if gait is not None:
        # The foot is placed in the unbobbed root frame; pelvis affects only
        # the upper body. The solved joints keep both links at fixed lengths.
        for side, foot in zip((-1, 1), gait.feet, strict=True):
            hip = (0.245 * side, 0.96 + gait.pelvis_drop, 0.0)
            target = foot.local
            result = solve_limb(hip, target, 0.445, 0.445, (0, 0, 1))
            if foot.planted:
                if not hasattr(s, "motion_contacts"):
                    s.motion_contacts = []
                s.motion_contacts.append(result.error)
            for a, c, width in [(hip, result.joint, 0.43), (result.joint, result.end, 0.39)]:
                length = sqrt(sum((i - j) ** 2 for i, j in zip(a, c, strict=True)))
                b(
                    base @ segment_matrix(a, c),
                    0,
                    0,
                    0,
                    width,
                    length + 0.025,
                    0.48,
                    profile.pants,
                    r=0.055,
                )
            # Contact foot yaw is rooted in the path, not the swinging knee.
            foot_p = base @ tr(*result.end)
            b(foot_p, 0, -0.035, 0.075, 0.486, 0.235, 0.703, profile.shoe, r=0.07)
            b(foot_p, 0, -0.103, 0.08, 0.50, 0.114, 0.725, MILK, r=0.036)
    else:
        for side in (-1, 1):
            leg = p @ tr(0.245 * side, 0.96, 0, rx=side * 0.67 * walk_angle)
            b(leg, 0, -0.376, 0, 0.46, 0.78, 0.52, profile.pants, r=0.06)
            b(leg, 0, -0.76, 0.077, 0.486, 0.262, 0.703, profile.shoe, r=0.07)
            b(leg, 0, -0.89, 0.08, 0.50, 0.124, 0.725, MILK, r=0.036)
            for i in range(2):
                b(leg, 0, -0.68, 0.297 + i * 0.066, 0.26, 0.041, 0.049, MILK)
    p = p @ tr(ry=0.082 * walk_angle, rx=0.11 * walk)
    if gait is not None:
        walk_angle = gait.arm_swing
    # Boxy bomber, long cuffs and contrasting knit details.
    b(p, 0, 1.407, 0, 1.02, 1.04, 0.64, jacket, r=0.09)
    b(p, 0, 1, 0, 1.05, 0.15, 0.677, trim)
    b(p, 0, 1.45, 0.331, 0.046, 0.81, 0.035, MILK)
    b(p, 0, 1.88, -0.06, 1.115, 0.244, 0.846, "c32137" if courier else trim, r=0.08)
    if courier:
        b(p, 0, 1.45, -0.47, 1.08, 1.02, 0.5, "bb2238", r=0.076)
        b(p, 0, 1.53, -0.739, 0.67, 0.48, 0.064, GOLD)
        b(p, 0, 1.53, -0.783, 0.28, 0.28, 0.04, RED, rz=0.785)
    if profile.style in ("swept", "bun"):
        b(p, 0, 1.60, 0.345, 0.60, 0.58, 0.045, trim, r=0.022)
        b(p, 0, 1.56, 0.385, 0.08, 0.50, 0.024, jacket, rz=0.05)
    if profile.style == "braids":
        b(p, 0, 1.50, 0.35, 0.48, 0.28, 0.050, trim, r=0.04)
    # The grip anchors live on the actual prop; both arm solves and the
    # drawn geometry use the same transform (also when the torso bobs).
    carried = p @ tr(0, 1.62, 0.72, rx=0.049 + 0.035 * walk_angle)
    if contact_motion and carry:
        grips = {side: (carried, Grip((side * 0.54, -0.235, -0.04))) for side in (-1, 1)}
    for i in [-1, 1]:
        b(p, 0.137 * i, 1.687, 0.367, 0.045, 0.36, 0.044, MILK, rz=0.12 * i)
        b(p, 0.153 * i, 1.49, 0.371, 0.063, 0.084, 0.056, NAVY)
        if acting is not None or gait is not None or grips:
            # A target-based arm library replaces single-piece limb swings.
            shoulder = (0.70 * i, 1.73, 0.0)
            hand = (0.78 * i, 0.89, 0.22 * i * walk_angle)
            if carry:
                hand = (0.60 * i, 1.56, 0.76)
            elif wave and i == 1:
                q = max(wave, acting.hand if acting else 0)
                hand = (0.78 + 0.18 * q, 1.13 + 1.15 * q, 0.19 + 0.09 * sin(t * 14) * q)
            elif tap and i == 1:
                q = min(1, tap + (acting.hand if acting else 0) * 0.25)
                hand = (0.70, 1.52 + 0.28 * q, 0.52 + 0.28 * q)
            if gesture is not None and acting is not None and not carry:
                hand = gesture_target(gesture, i, acting.hand, hand)
            if grips and i in grips:
                prop, grip = grips[i]
                solved, error = world_grip(p, prop, grip, hand, shoulder, i)
                if grip.weight >= 0.999999:
                    if not hasattr(s, "grip_contacts"):
                        s.grip_contacts = []
                    s.grip_contacts.append(error)
            else:
                solved = solve_limb(shoulder, hand, 0.43, 0.43, (i, 0, -0.1))
            for a, c, width in [(shoulder, solved.joint, 0.40), (solved.joint, solved.end, 0.35)]:
                length = sqrt(sum((j - k) ** 2 for j, k in zip(a, c, strict=True)))
                b(p @ segment_matrix(a, c), 0, 0, 0, width, length + 0.028, 0.46, jacket, r=0.065)
            hand_p = p @ tr(*solved.end)
            b(hand_p, 0, 0, 0, 0.31, 0.29, 0.34, skin, r=0.06)
            b(hand_p, -i * 0.12, 0.025, 0.06, 0.12, 0.15, 0.14, skin, r=0.03)
        else:
            arm = p @ tr(0.70 * i, 1.73, 0, rx=-0.43 * walk_angle * i, rz=i * 0.07)
            if carry:
                arm = p @ tr(0.674 * i, 1.655, 0, rx=-1.155, ry=-i * 0.18)
            if wave and i == 1:
                arm = p @ tr(0.62, 1.68, 0, rx=-0.43, rz=wave * (2.37 + 0.29 * sin(t * 14)))
            if tap and i == 1:
                arm = p @ tr(0.648, 1.73, 0, rx=-1.23 - tap * 0.78, ry=-0.15)
            b(arm, 0, -0.216, 0, 0.413, 0.72, 0.534, jacket, r=0.09)
            b(arm, 0, -0.5, 0, 0.418, 0.12, 0.546, trim)
            b(arm, 0, -0.755, 0, 0.383, 0.382, 0.404, skin, r=0.081)
            b(arm, -i * 0.158, -0.69, 0.109, 0.128, 0.191, 0.176, skin)
    if carry:
        pizza(s, carried if contact_motion else p @ tr(0, 1.69, 0.84, rx=0.049 + 0.035 * walk_angle))
    # Offset pivot at the neck. Faces look along local +Z.
    head = (
        p
        @ tr(
            0,
            2.025,
            0,
            rx=nod + 0.025 * sin(t * 3),
            ry=turn,
            rz=0.041 * sin(2.5 * t) + 0.04 * walk_angle,
        )
        @ tr(y=0.474)
    )
    b(head, 0, 0, 0, 1.34, 1.2, 1.106, skin, r=0.14)
    b(head, 0, 0.31, -0.279, 1.47, 0.81, 0.807, hair, r=0.12)
    for i in (-1, 1):
        b(head, i * 0.665, -0.038, 0.009, 0.199, 0.345, 0.24, skin)
        b(head, i * 0.652, 0.21, 0.212, 0.157, 0.503, 0.431, hair, rx=-0.11)
        if courier:
            b(head, i * 0.717, -0.208, 0.119, 0.107, 0.143, 0.127, GOLD)
            b(head, i * 0.578, -0.34, -0.41, 0.349, 0.94, 0.474, HAIR, rx=0.13, rz=0.19 * i)
    if pip:
        for i in range(5):
            b(
                head,
                (i - 2) * 0.278,
                0.526 + 0.085 * sin(i * 2),
                0.33,
                0.431,
                0.47,
                0.595,
                HAIR if i % 2 else "56203b",
                rx=-0.13,
                rz=0.3,
            )
        b(head, 0, 0.723, 0.016, 1.346, 0.334, 0.914, HAIR, rz=0.064)
        b(head, 0.211, 0.888, 0.29, 0.444, 0.23, 0.413, BROWN, rz=0.33)
        b(head, 0.456, 0.384, 0.635, 0.09, 0.243, 0.057, trim, rz=0.22)
    elif courier:
        for j in range(3):
            b(head, -0.396 + 0.398 * j, 0.396 + 0.057 * j, 0.45, 0.48, 0.236, 0.304, HAIR, rz=0.19)
        b(head, 0, 0.589, -0.04, 1.511, 0.48, 1.327, jacket, r=0.122)
        b(head, 0, 0.806, -0.04, 1.246, 0.186, 1.106, RED, r=0.084)
        b(head, 0, 0.918, -0.04, 0.185, 0.085, 0.182, GOLD)
        b(head, 0, 0.424, 0.668, 1.605, 0.128, 0.623, RED, rx=0.07)
        b(head, 0, 0.396, 0.872, 1.525, 0.084, 0.206, "a31e39")
        b(head, 0, 0.642, 0.636, 0.253, 0.253, 0.04, MILK, rz=pi / 4)
        b(head, 0, 0.642, 0.664, 0.13, 0.13, 0.03, GOLD, rz=pi / 4)
        b(head, 0, 0.035, -0.696, 0.62, 0.74, 0.676, HAIR, rx=0.36)
    elif profile.style == "braids":
        for i in (-1, 1):
            for j in range(4):
                b(
                    head,
                    i * (0.61 + 0.025 * j),
                    0.38 - j * 0.25,
                    -0.19,
                    0.29,
                    0.32,
                    0.35,
                    hair,
                    rz=i * 0.10,
                    r=0.06,
                )
            b(head, i * 0.70, -0.49, -0.16, 0.29, 0.09, 0.34, trim)
        for j in range(5):
            b(
                head,
                -0.53 + j * 0.26,
                0.55 + sin(j * 1.25) * 0.06,
                0.23,
                0.32,
                0.28,
                0.57,
                hair,
                rz=-0.15,
                r=0.07,
            )
    elif profile.style == "swept":
        b(head, 0.0, 0.57, 0, 1.43, 0.31, 1.10, hair, r=0.12)
        for j in range(4):
            b(head, -0.48 + j * 0.27, 0.61 + j * 0.045, 0.40, 0.39, 0.25, 0.45, hair, rz=-0.11, r=0.07)
        for i in (-1, 1):
            b(head, i * 0.43, -0.36, 0.48, 0.16, 0.23, 0.10, hair, r=0.035, rz=i * 0.27)
        b(head, 0, -0.43, 0.50, 0.56, 0.07, 0.09, hair, r=0.02)
    elif profile.style == "bun":
        b(head, 0, 0.57, 0, 1.43, 0.31, 1.11, hair, r=0.11)
        b(head, 0, 0.81, -0.43, 0.63, 0.55, 0.63, hair, r=0.12)
        b(head, 0, 0.65, -0.60, 0.67, 0.075, 0.62, trim)
        for i in (-1, 1):
            b(head, i * 0.53, 0.27, 0.18, 0.33, 0.46, 0.58, hair, rz=i * 0.28)
            b(head, i * 0.70, -0.17, 0.10, 0.12, 0.15, 0.12, GOLD)
    surprise = mood == "wow"
    for i in (-1, 1):
        x = i * 0.293 + (0.02 * acting.gaze if acting is not None else 0)
        z = 0.563
        aperture = 1 + (acting.eyelid if acting is not None else 0)
        h = (0.217 if surprise else 0.173) * aperture * (1 - 0.94 * blink)
        b(head, x, 0.000, z, 0.122, h, 0.04, "281934", r=0.038)
        if blink < 0.48:
            b(head, x - 0.017, 0.041, z + 0.024, 0.045, 0.049, 0.015, "fff9db", glow=0.4)
            b(head, x + 0.02, -0.035, z + 0.024, 0.027, 0.022, 0.015, BROWN)
        b(
            head,
            x,
            0.188
            + (0.047 if surprise else 0)
            + (0.047 * i if mood == "huh" else 0)
            + (acting.eyebrow if acting is not None else 0),
            z,
            0.209,
            0.047,
            0.044,
            hair,
            rz=(-0.115 * i if surprise else 0.101 * i)
            + (acting.brow_slant * i if acting is not None else 0),
        )
        b(head, i * 0.392, -0.164, 0.557, 0.169, 0.064, 0.021, "ff776f")
        for j in (0, 1):
            b(head, i * (0.34 + j * 0.058), -0.155, 0.575, 0.017, 0.039, 0.014, "ffd2a0", rz=-0.26)
    if speech is not None:
        # Shape geometry independently from the emotional brow and eyes.
        w, h = speech.width, speech.opening
        y = -0.215 - max(0.0, h - 0.04) * 0.18
        b(head, 0, y, 0.575, w, h, 0.04, HAIR, r=min(h * 0.35, 0.04))
        if h > 0.045 and speech.teeth > 0.02:
            teeth_h = min(0.05, h * 0.38) * speech.teeth
            b(head, 0, y + h / 2 - teeth_h / 2, 0.604, w * 0.78, teeth_h, 0.016, MILK)
        if h > 0.05 and speech.tongue > 0.02:
            tongue_h = min(0.046, h * 0.35) * speech.tongue
            b(head, 0, y - h / 2 + tongue_h / 2, 0.604, w * 0.56, tongue_h, 0.016, "ff6b68")
    elif mood == "worried":
        segment(s, head, -0.13, -0.25, -0.06, -0.199, 0.575, 0.04, HAIR)
        segment(s, head, 0.13, -0.25, 0.06, -0.199, 0.575, 0.04, HAIR)
        b(head, 0, -0.199, 0.575, 0.13, 0.04, 0.03, HAIR)
    elif mood == "smile":
        segment(s, head, -0.135, -0.183, -0.063, -0.24, 0.575, 0.04, HAIR)
        segment(s, head, 0.135, -0.183, 0.063, -0.24, 0.575, 0.04, HAIR)
        b(head, 0, -0.24, 0.575, 0.137, 0.04, 0.03, HAIR)
    elif mood == "joy":
        b(head, 0, -0.22, 0.575, 0.301, 0.173, 0.04, HAIR, r=0.06)
        b(head, 0, -0.17, 0.604, 0.254, 0.061, 0.018, MILK)
        b(head, 0, -0.287, 0.604, 0.172, 0.04, 0.018, "ff6b68")
    else:
        b(
            head,
            0,
            -0.228,
            0.57,
            0.147,
            (0.154 if surprise else 0.036) + (acting.mouth if acting is not None else 0),
            0.04,
            HAIR,
        )
