"""Renderer-neutral pose, locomotion, contact and mobile staging primitives.

Coordinates are metres, +Y up, +Z forward. Curves are deterministic and
stateless: preview, retry and frame-parallel render evaluate identical poses.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, pi, sin, sqrt

import numpy as np

Vec = tuple[float, float, float]


def smooth(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if n < 1e-9:
        raise ValueError("Zero direction")
    return v / n


@dataclass(frozen=True)
class Limb:
    joint: Vec
    end: Vec
    error: float


def solve_limb(root: Vec, end: Vec, upper: float, lower: float, pole: Vec) -> Limb:
    """Two-link position solve, clamping unreachable targets explicitly."""
    if upper <= 0 or lower <= 0 or not np.isfinite([*root, *end, *pole, upper, lower]).all():
        raise ValueError("Nonfinite pose or invalid limb length")
    r, target, p = (np.asarray(x, dtype=float) for x in (root, end, pole))
    delta = target - r
    distance = float(np.linalg.norm(delta))
    direction = delta / distance if distance > 1e-8 else np.array([0.0, -1.0, 0.0])
    d = min(upper + lower - 1e-7, max(abs(upper - lower) + 1e-7, distance))
    bend = p - direction * np.dot(p, direction)
    if np.linalg.norm(bend) < 1e-8:
        axis = np.eye(3)[np.argmin(np.abs(direction))]
        bend = axis - direction * np.dot(axis, direction)
    bend = unit(bend)
    along = (upper * upper - lower * lower + d * d) / (2 * d)
    h = sqrt(max(0.0, upper * upper - along * along))
    knee = r + direction * along + bend * h
    reached = r + direction * d
    return Limb(tuple(knee), tuple(reached), float(np.linalg.norm(target - reached)))


@dataclass(frozen=True)
class Foot:
    local: Vec
    world: Vec
    planted: bool


@dataclass(frozen=True)
class GaitPose:
    travel: float
    lateral: float
    pelvis_drop: float
    feet: tuple[Foot, Foot]
    arm_swing: float
    chest_roll: float
    head_roll: float


@dataclass(frozen=True)
class Step:
    start: float
    end: float
    foot: int
    landing: float


@dataclass(frozen=True)
class Gait:
    """Alternating footfalls preplanned from path length and clip duration."""

    distance: float
    duration: float
    stride: float = 0.55
    width: float = 0.49
    lift: float = 0.13
    ankle_y: float = 0.16

    def __post_init__(self):
        if not np.isfinite([self.distance, self.duration, self.stride, self.width, self.lift]).all():
            raise ValueError("Nonfinite gait")
        if self.distance < 0 or min(self.duration, self.stride, self.width) <= 0 or self.lift < 0:
            raise ValueError("Invalid gait")

    def steps(self) -> tuple[Step, ...]:
        if self.distance == 0:
            return ()
        count = max(2, ceil(self.distance / self.stride) + 1)
        if count % 2:
            count += 1
        step_distance = self.distance / (count - 1)
        slot = self.duration / count
        # Feet alternate, and each is planted until its next swing. End with both
        # feet under the pelvis, not one foot stranded behind the final mark.
        result = []
        for i in range(count):
            start = slot * i
            end = start + slot * 0.88
            landing = min(self.distance, (i + 1) * step_distance)
            result.append(Step(start, end, i % 2, landing))
        return tuple(result)

    def sample(self, time: float) -> GaitPose:
        t = max(0.0, min(self.duration, time))
        feet = []
        for j in (0, 1):
            distance = 0.0
            z = self.ankle_y
            planted = True
            for step in self.steps():
                if step.foot != j:
                    continue
                if t < step.start:
                    break
                if t < step.end:
                    q = (t - step.start) / (step.end - step.start)
                    distance += (step.landing - distance) * smooth(q)
                    z += self.lift * sin(pi * q) ** 1.4
                    planted = False
                    break
                distance = step.landing
            feet.append(((-1 if j == 0 else 1) * self.width / 2, z, distance, planted))
        # Base pelvis on the two actual footprints. A small support-side shift
        # creates readable weight transfer and never moves a world-space foot.
        mean = (feet[0][2] + feet[1][2]) / 2
        support = [f for f in feet if f[3]]
        side = support[0][0] * 0.13 if len(support) == 1 else 0.0
        lift = max(f[1] for f in feet) - self.ankle_y
        phase = (t / self.duration) * max(1, len(self.steps())) * pi
        # Avoid periodic movement after the stop.
        active = smooth(t / max(0.06, self.duration * 0.08)) * smooth(
            (self.duration - t) / max(0.06, self.duration * 0.08)
        )
        f = tuple(Foot((x - side, y, z - mean), (x, y, z), planted) for x, y, z, planted in feet)
        return GaitPose(
            mean,
            side,
            -0.12 + lift * 0.10,
            f,
            sin(phase) * active,
            0.08 * sin(phase) * active,
            -0.033 * sin(phase) * active,
        )


@dataclass(frozen=True)
class ActingPose:
    gaze: float
    head_turn: float
    head_nod: float
    eyebrow: float
    mouth: float
    blink: float
    chest: float
    breath: float
    hand: float
    eyelid: float = 0.0
    brow_slant: float = 0.0


# Expressive hand poses in the same local coordinates as the existing arm rig.
# They can be blended from locomotion/idle and never override prop contact.
STORY_WALKS = {"bus_stop": 1.75, "town_reunion": 1.60}

STORY_GESTURES = {
    "search": {1: (0.72, 2.48, 0.33)},
    "worry": {-1: (-0.33, 1.42, 0.48), 1: (0.33, 1.42, 0.48)},
    "point": {1: (1.39, 1.90, 0.34)},
    "relief": {-1: (-1.20, 1.66, 0.39), 1: (1.20, 1.66, 0.39)},
    "listen": {},
}


def gesture_target(name: str, side: int, amount: float, neutral: Vec) -> Vec:
    """Blend a named gesture over the underlying pose; locked grips take priority."""
    if name not in STORY_GESTURES or side not in (-1, 1):
        raise ValueError("Invalid story gesture")
    if not np.isfinite([amount, *neutral]).all():
        raise ValueError("Nonfinite gesture")
    target = STORY_GESTURES[name].get(side, neutral)
    q = smooth(amount)
    return tuple(a + (b - a) * q for a, b in zip(neutral, target, strict=True))


def pulse(t: float, begin: float, peak: float, end: float) -> float:
    if not begin < peak < end:
        raise ValueError("Action phases out of order")
    return smooth((t - begin) / (peak - begin)) * (1 - smooth((t - peak) / (end - peak)))


def act(name: str, u: float, t: float, phase: float = 0.0) -> ActingPose:
    """Layered, staggered action clips; gaze leads head and shoulders."""
    u = min(1.0, max(0.0, u))
    blink = max(0.0, 1 - abs((t + phase + 0.41) % 3.1 - 1.55) / 0.09)
    breath = 0.016 * sin((t + phase) * 2.8)
    if name == "react":
        gaze = pulse(u, 0.05, 0.20, 0.76)
        return ActingPose(
            gaze,
            0.24 * pulse(u, 0.13, 0.34, 0.83),
            -0.18 * pulse(u, 0.18, 0.48, 0.91),
            0.08 * pulse(u, 0.13, 0.35, 0.93),
            0.15 * pulse(u, 0.25, 0.52, 0.95),
            blink,
            -0.09 * pulse(u, 0.26, 0.59, 0.98),
            breath,
            0,
        )
    if name == "reach":
        hand = smooth((u - 0.24) / 0.30) * (1 - smooth((u - 0.78) / 0.22))
        return ActingPose(
            0.7 * pulse(u, 0.03, 0.25, 0.97),
            0.18 * pulse(u, 0.10, 0.36, 0.99),
            0.13 * hand,
            0.035 * hand,
            0.03 * hand,
            blink,
            0.13 * hand,
            breath,
            hand,
        )
    if name == "wave":
        hand = smooth((u - 0.08) / 0.20) * (1 - smooth((u - 0.76) / 0.24))
        return ActingPose(
            0.25 * hand,
            0.12 * hand,
            -0.04 * sin(t * 7) * hand,
            0.025 * hand,
            0.04 * hand,
            blink,
            0.04 * hand,
            breath,
            hand,
        )
    if name == "crouch":
        crouch = pulse(u, 0.05, 0.48, 0.96)
        return ActingPose(
            0.5 * crouch,
            0.10 * crouch,
            0.18 * crouch,
            0.025 * crouch,
            0.02 * crouch,
            blink,
            0.26 * crouch,
            breath,
            crouch,
        )
    if name in STORY_GESTURES:
        # Lead with eyes, follow with head and shoulders, then hold the readable
        # silhouette long enough for a viewer to recognize the intention.
        lead = pulse(u, 0.02, 0.18, 0.88)
        head = pulse(u, 0.09, 0.38, 0.97)
        hold = smooth((u - 0.14) / 0.24) * (1 - smooth((u - 0.80) / 0.20))
        if name == "search":
            scan = sin(2 * pi * (u - 0.12))
            return ActingPose(
                lead * scan,
                0.42 * head * scan,
                -0.08 * hold,
                0.035 * hold,
                0.025 * hold,
                blink,
                0.05 * head,
                breath,
                hold,
                0.25 * hold,
                -0.08 * hold,
            )
        if name == "worry":
            return ActingPose(
                -0.6 * lead,
                -0.13 * head,
                0.12 * head,
                0.025 * hold,
                0.05 * hold,
                blink,
                0.12 * hold,
                breath,
                hold,
                -0.15 * hold,
                0.28 * hold,
            )
        if name == "point":
            return ActingPose(
                lead,
                0.30 * head,
                -0.04 * head,
                0.05 * hold,
                0.02 * hold,
                blink,
                -0.045 * head,
                breath,
                hold,
                0.10 * hold,
                -0.10 * hold,
            )
        if name == "relief":
            return ActingPose(
                0.25 * lead,
                0.10 * head,
                -0.10 * head,
                0.055 * hold,
                0.06 * hold,
                blink,
                -0.11 * hold,
                breath,
                hold,
                -0.12 * hold,
                -0.12 * hold,
            )
        return ActingPose(
            0.35 * lead,
            0.15 * head,
            0.14 * pulse(u, 0.34, 0.52, 0.77),
            0.025 * hold,
            0,
            blink,
            0.05 * hold,
            breath,
            0,
            -0.06 * hold,
            0.08 * hold,
        )
    if name == "idle":
        return ActingPose(
            0.10 * sin(t * 1.8), 0.045 * sin(t * 1.5), 0.025 * sin(t * 2.2), 0, 0, blink, 0, breath, 0
        )
    raise ValueError(f"Unknown action: {name}")


def segment_matrix(start: Vec, end: Vec) -> np.ndarray:
    """Orient the long local Y axis along a limb; no renderer assumptions."""
    a, b = np.asarray(start), np.asarray(end)
    y = unit(b - a)
    ref = np.eye(3)[np.argmin(np.abs(y))]
    x = unit(np.cross(ref, y))
    z = np.cross(x, y)
    m = np.eye(4, dtype="f")
    m[:3, :3] = np.column_stack((x, y, z))
    m[:3, 3] = (a + b) / 2
    return m


def project_points(eye, look, fov, points, aspect=9 / 16):
    """Return normalized image coordinates using the actual portrait camera."""
    z = unit(np.asarray(eye, dtype=float) - np.asarray(look, dtype=float))
    x = unit(np.cross([0, 1, 0], z))
    y = np.cross(z, x)
    delta = np.asarray(points, dtype=float) - np.asarray(eye, dtype=float)
    depth = -(delta @ z)
    if np.any(depth <= 0.05):
        return None
    v = np.tan(np.radians(fov) / 2)
    return np.column_stack(
        (0.5 + (delta @ x) / (2 * depth * v * aspect), 0.5 + (delta @ y) / (2 * depth * v))
    )


def fit_camera(eye, look, fov, points, safe=(0.08, 0.24, 0.84, 0.92)):
    """Retreat from the current target only as far as the mobile safe region requires."""
    eye, look = np.asarray(eye, dtype=float), np.asarray(look, dtype=float)
    direction = eye - look
    if np.linalg.norm(direction) < 0.05:
        raise ValueError("Camera coincides with target")

    def fits(factor):
        v = project_points(look + direction * factor, look, fov, points)
        return (
            v is not None
            and (v[:, 0] >= safe[0]).all()
            and (v[:, 1] >= safe[1]).all()
            and (v[:, 0] <= safe[2]).all()
            and (v[:, 1] <= safe[3]).all()
        )

    if fits(1.0):
        return tuple(eye), 1.0
    if not fits(3.5):
        raise ValueError("Cannot fit staging targets in mobile guide")
    lo, hi = 1.0, 3.5
    # Sub-percent continuous distance changes prevent discrete zoom stepping.
    for _ in range(14):
        mid = (lo + hi) / 2
        if fits(mid):
            hi = mid
        else:
            lo = mid
    return tuple(look + direction * hi), hi


def planted_crouch(amount: float, shift: float = 0.0) -> GaitPose:
    """Lower the pelvis relative to two stationary ankle anchors.

    Returns the existing locomotion pose contract so the same limb solve
    handles standing, lowering and rising on any uniform-scale cast rig.
    Shift is lateral and must be included by the caller in the root origin.
    """
    if not np.isfinite([amount, shift]).all() or not 0 <= amount <= 1 or abs(shift) > 0.12:
        raise ValueError("Invalid crouch controls")
    f = tuple(Foot((0.245 * i - shift, 0.16, 0.0), (0.245 * i, 0.16, 0.0), True) for i in (-1, 1))
    return GaitPose(0, shift, -0.12 - 0.50 * amount, f, 0, 0, 0)
