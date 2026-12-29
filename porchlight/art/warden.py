"""Original articulated fantasy creature transformation, Y-up metres.

A grounded mechanical guardian grows from a compact humanoid silhouette into
a long-limbed warden. Geometry is generated locally; no external models.
"""

from dataclasses import dataclass
from math import cos, isfinite, pi, sin

import numpy as np

from .effects import light
from .engine import tr
from .motion import solve_limb

Point = tuple[float, float, float]


def lerp(a, b, t):
    return a + (b - a) * t


def smooth(t):
    t = min(1.0, max(0.0, t))
    return t * t * t * (10 - 15 * t + 6 * t * t)


def link_matrix(a, b):
    """Stable armour orientation: no least-axis changes during this morph."""
    p, q = np.asarray(a), np.asarray(b)
    y = q - p
    y /= np.linalg.norm(y)
    x = np.cross(y, (0.0, 0.0, 1.0))
    x /= np.linalg.norm(x)
    z = np.cross(x, y)
    m = np.eye(4, dtype="f")
    m[:3, :3] = np.column_stack((x, y, z))
    m[:3, 3] = (p + q) / 2
    return m


@dataclass(frozen=True)
class HingeChain:
    root: Point
    hinge: Point
    end: Point
    upper: float
    lower: float


@dataclass(frozen=True)
class WardenPose:
    phase: float
    hip: float
    shoulder: float
    torso_width: float
    head: float
    legs: tuple[HingeChain, HingeChain]
    arms: tuple[HingeChain, HingeChain]
    eyes: float


@dataclass(frozen=True)
class WardenCue:
    start: float = 0
    duration: float = 2.6
    origin: Point = (0, 0, 0)
    heading: float = 0
    palette: str = "ruby"

    def __post_init__(self):
        if len(self.origin) != 3 or not all(isfinite(v) and abs(v) <= 10000 for v in self.origin):
            raise ValueError("Invalid origin")
        object.__setattr__(self, "origin", tuple(self.origin))
        if (
            not isfinite(self.start)
            or not 0 <= self.start <= 3600
            or not isfinite(self.duration)
            or not 0.4 <= self.duration <= 8
        ):
            raise ValueError("Invalid transform timing")
        if (
            not isfinite(self.heading)
            or abs(self.heading) > 2 * pi
            or self.palette not in ("ruby", "cyan", "amber")
        ):
            raise ValueError("Invalid heading or palette")

    def sample(self, time):
        if not isfinite(time):
            raise ValueError("Nonfinite sample")
        q = smooth((time - self.start) / self.duration)
        hip = lerp(0.86, 1.45, q)
        shoulder = lerp(1.45, 2.23, q)
        width = lerp(0.5, 0.73, q)
        head = lerp(1.73, 2.54, q)
        legs = []
        arms = []
        for side in (-1, 1):
            # Feet remain exactly anchored throughout morph, not scaled with pelvis.
            root = (side * lerp(0.18, 0.26, q), hip, 0)
            end = (side * 0.27, 0.11, 0.04)
            lengths = (lerp(0.43, 0.76, q), lerp(0.43, 0.76, q))
            limb = solve_limb(root, end, *lengths, (0, 0, 1))
            if limb.error > 1e-5:
                raise ValueError("Unreachable planted leg")
            legs.append(HingeChain(root, limb.joint, end, *lengths))
            root = (side * (width / 2 + 0.10), shoulder, 0)
            end = (side * lerp(0.51, 0.94, q), lerp(0.74, 0.65, q), lerp(0.12, 0.26, q))
            length = (lerp(0.40, 0.9, q), lerp(0.40, 0.9, q))
            limb = solve_limb(root, end, *length, (side, 0, 0.2))
            if limb.error > 1e-5:
                raise ValueError("Unreachable wrist")
            arms.append(HingeChain(root, limb.joint, end, *length))
        return WardenPose(
            q, hip, shoulder, width, head, tuple(legs), tuple(arms), smooth((q - 0.55) / 0.35)
        )

    def world(self, p):
        x, y, z = p
        c, s = cos(self.heading), sin(self.heading)
        return (self.origin[0] + c * x + s * z, self.origin[1] + y, self.origin[2] - s * x + c * z)

    def render(self, stage, time):
        pose = self.sample(time)
        q = pose.phase
        metal = "364754"
        plates = "7c8f91"
        shadow = "17252d"
        trim = "ca9a59"
        eye = {"ruby": "ff304f", "cyan": "35ecff", "amber": "ffbc48"}[self.palette]
        p = tr(*self.origin, ry=self.heading)
        b = stage.box
        w = pose.torso_width
        # Chest layered armour and raised collar, extending with skeleton.
        center = (pose.hip + pose.shoulder) / 2
        h = pose.shoulder - pose.hip
        b(p, 0, center, 0, w, h, 0.34, metal, r=0.04)
        b(p, 0, pose.hip - 0.045, 0, w * 0.80, 0.19, 0.32, shadow, r=0.035)
        b(p, 0, center + 0.02, 0.185, w * 0.74, h * 0.60, 0.06, plates, r=0.018)
        for side in (-1, 1):
            b(
                p,
                side * w * 0.28,
                pose.shoulder - 0.10,
                0.20,
                w * 0.28,
                0.18,
                0.08,
                trim,
                rz=side * 0.14,
                r=0.026,
            )
            b(p, side * w * 0.35, center - 0.12, 0.20, 0.07, 0.22, 0.05, shadow, r=0.012)
        b(p, 0, pose.shoulder + 0.04, 0, 0.27, 0.15, 0.23, shadow)
        # Original head silhouette: brow armour, side plates, angled crown fins.
        b(p, 0, pose.head, 0, 0.40, 0.39, 0.33, metal, r=0.055)
        b(p, 0, pose.head - 0.07, 0.174, 0.29, 0.15, 0.055, shadow, r=0.018)
        for side in (-1, 1):
            b(p, side * 0.175, pose.head + 0.015, 0, 0.09, 0.27, 0.35, plates, r=0.028)
            b(
                p,
                side * 0.145,
                pose.head + 0.21 + 0.09 * q,
                -0.02,
                0.10,
                0.15 + 0.18 * q,
                0.19,
                trim,
                rz=-side * 0.22,
                r=0.02,
            )
            b(
                p,
                side * 0.094,
                pose.head + 0.045,
                0.183,
                0.13,
                0.046,
                0.028,
                eye if pose.eyes > 0 else shadow,
                glow=pose.eyes,
                r=0.011,
            )
            b(
                p,
                side * 0.103,
                pose.head + 0.096,
                0.187,
                0.15,
                0.045,
                0.045,
                plates,
                rz=-side * 0.12,
                r=0.012,
            )
            if pose.eyes > 0:
                light(
                    stage,
                    self.world((side * 0.094, pose.head + 0.045, 0.22)),
                    eye,
                    pose.eyes * 1.3,
                    0.95,
                )
        for chain in (*pose.legs, *pose.arms):
            # Each link is drawn along the exact solved hinge endpoints; end caps
            # and joint bearings stay centred on the same coordinates.
            for a, c, length in (
                (chain.root, chain.hinge, chain.upper),
                (chain.hinge, chain.end, chain.lower),
            ):
                m = p @ link_matrix(a, c)
                b(m, 0, 0, 0, 0.145, length - 0.02, 0.145, metal, r=0.022)
                b(m, 0, 0, 0.083, 0.09, length * 0.62, 0.035, plates, r=0.012)
                b(m, 0, -length * 0.30, 0, 0.19, 0.09, 0.19, shadow, r=0.017)
            for joint in (chain.root, chain.hinge, chain.end):
                b(p, *joint, 0.18, 0.18, 0.18, shadow, r=0.055)
                b(p, joint[0], joint[1], joint[2] + 0.083, 0.10, 0.10, 0.025, trim, r=0.025)
        for side, chain in zip((-1, 1), pose.legs):
            x, _, z = chain.end
            b(p, x, 0.055, z + 0.08, 0.24, 0.11, 0.36, shadow, r=0.026)
            b(p, x, 0.083, z + 0.19, 0.20, 0.056, 0.13, plates, r=0.014)
        for chain in pose.arms:
            x, y, z = chain.end
            b(p, x, y - 0.06, z, 0.18, 0.19, 0.15, plates, r=0.025)
            for dx in (-0.055, 0, 0.055):
                b(p, x + dx, y - 0.17 - 0.04 * q, z, 0.033, 0.09 + 0.08 * q, 0.07, shadow, r=0.009)
        return pose
