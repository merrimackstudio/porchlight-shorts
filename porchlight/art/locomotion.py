"""Deterministic planted-foot staging and analytic limb targets.

The stance foot is a *world-space* anchor, not a sinusoidal offset from the torso.
A finite sequence begins and ends with two planted feet; swing velocity and
height both reach zero at the endpoints. Character rigs can sample this at any FPS.
"""

from dataclasses import dataclass
from math import pi, sin, sqrt


def smoothstep5(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * x * (10 - 15 * x + 6 * x * x)


@dataclass(frozen=True)
class GaitPose:
    left: tuple[float, float, float]
    right: tuple[float, float, float]
    pelvis: tuple[float, float, float]
    support: str
    phase: float
    swing: str | None


@dataclass(frozen=True)
class WalkCue:
    start: float = 0.25
    step_seconds: float = 0.65
    steps: int = 4
    stride: float = 0.39
    width: float = 0.30
    lift: float = 0.115
    hip_height: float = 0.99
    ankle_height: float = 0.10

    def __post_init__(self):
        if self.steps < 2 or self.steps % 2:
            raise ValueError("Walk must use an even number of steps")
        if not all(
            v > 0 for v in (self.step_seconds, self.stride, self.width, self.lift, self.hip_height)
        ):
            raise ValueError("Walk dimensions and timing must be positive")
        if self.start < 0 or self.ankle_height < 0 or self.hip_height <= self.ankle_height:
            raise ValueError("Invalid staging heights or start")

    @property
    def end(self) -> float:
        return self.start + self.step_seconds * self.steps

    @property
    def distance(self) -> float:
        return (self.steps - 1) * self.stride

    def sample(self, seconds: float) -> GaitPose:
        left_y = right_y = 0.0
        moving = (seconds - self.start) / self.step_seconds
        if moving <= 0:
            return self._pose(left_y, right_y, 0, 0, None, 0.0, 0.0)
        for i in range(self.steps):
            side = "L" if i % 2 == 0 else "R"
            target = min((i + 1) * self.stride, self.distance)
            p = moving - i
            if p >= 1:
                if side == "L":
                    left_y = target
                else:
                    right_y = target
                continue
            phase = min(1.0, max(0.0, p))
            motion = smoothstep5(phase)
            height = self.lift * sin(pi * phase) ** 2
            if side == "L":
                left_y += (target - left_y) * motion
                return self._pose(left_y, right_y, height, 0.0, "L", phase, moving)
            right_y += (target - right_y) * motion
            return self._pose(left_y, right_y, 0.0, height, "R", phase, moving)
        return self._pose(left_y, right_y, 0, 0, None, 1.0, self.steps)

    def root_distance(self, steps_elapsed: float) -> float:
        """Continuous velocity with smooth acceleration and braking."""
        t = max(0.0, min(self.steps, steps_elapsed))

        def integral(x):
            return x**3 - 0.5 * x**4

        if t < 1:
            return self.stride * integral(t)
        if t > self.steps - 1:
            return self.distance - self.stride * integral(self.steps - t)
        return self.stride * (t - 0.5)

    def _pose(self, left_y, right_y, lh, rh, swing, p, elapsed):
        # The balance shifts toward the support foot only while a foot is raised.
        weight = (sin(pi * p) ** 2) if swing else 0.0
        bias = self.width * 0.23 * weight * (1 if swing == "L" else -1)
        bob = 0.027 * weight
        return GaitPose(
            (-self.width / 2, left_y, self.ankle_height + lh),
            (self.width / 2, right_y, self.ankle_height + rh),
            (bias, self.root_distance(elapsed), self.hip_height + bob),
            "R" if swing == "L" else "L" if swing == "R" else "both",
            p,
            swing,
        )


def two_bone_joint(root, target, pole, upper: float, lower: float):
    """Solve a two-segment limb without silently stretching bones."""
    v = tuple(t - origin for origin, t in zip(root, target))
    distance = sqrt(sum(x * x for x in v))
    if upper <= 0 or lower <= 0 or not abs(upper - lower) + 1e-7 < distance < upper + lower - 1e-7:
        raise ValueError("Unreachable limb target")
    u = tuple(x / distance for x in v)
    proj = sum(x * y for x, y in zip(pole, u))
    p = tuple(x - proj * y for x, y in zip(pole, u))
    n = sqrt(sum(x * x for x in p))
    if n < 1e-8:
        raise ValueError("Degenerate knee pole")
    along = (upper * upper - lower * lower + distance * distance) / (2 * distance)
    side = sqrt(max(0.0, upper * upper - along * along))
    return tuple(origin + along * a + side * b / n for origin, a, b in zip(root, u, p))
