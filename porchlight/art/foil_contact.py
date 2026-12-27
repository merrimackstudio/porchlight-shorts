"""Reusable seam geometry and keyed, normalized contact phases.

All positions are in Blender coordinates (Z up). The same sampler defines the
mesh shape key and the wrist contact anchors, avoiding independently animated
targets that drift off the prop.
"""

from dataclasses import dataclass
from math import cos, isfinite, pi, sin


def ease(x: float) -> float:
    """Clamped smoothstep with zero velocity at each endpoint."""
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


@dataclass(frozen=True)
class FoilProfile:
    center_y: float = -0.32
    bottom: float = 0.82
    top: float = 1.43
    half_width: float = 0.235
    belly: float = 0.135
    spread: float = 0.17
    nx: int = 24
    nz: int = 18

    def __post_init__(self) -> None:
        scalar = (self.center_y, self.bottom, self.top, self.half_width, self.belly, self.spread)
        if not all(isfinite(v) for v in scalar):
            raise ValueError("Nonfinite foil profile")
        if not (self.top > self.bottom and self.half_width > 0 and self.belly > 0 and self.spread >= 0):
            raise ValueError("Invalid foil dimensions")
        if not (2 <= self.nx <= 128 and 2 <= self.nz <= 128):
            raise ValueError("Unsupported mesh resolution")

    def point(self, i: int, j: int, side: int, opening: float) -> tuple[float, float, float]:
        if not (0 <= i <= self.nx and 0 <= j <= self.nz and side in (-1, 1)):
            raise ValueError("Invalid foil sample")
        if not isfinite(opening) or not 0 <= opening <= 1:
            raise ValueError("Opening must be between 0 and 1")
        a = i / self.nx * 2 - 1
        h = j / self.nz
        width = self.half_width * (0.91 + 0.09 * sin(pi * h))
        bulge = self.belly * sin(pi * h) ** 0.76 * max(0, 1 - a * a) ** 0.42
        lip = opening * self.spread * h**4 * max(0, 1 - a * a) ** 0.7
        wrinkle = 0.006 * sin(27 * a + 8 * h) * sin(pi * h) * (1 - a * a)
        return (
            a * width,
            self.center_y + side * (bulge + lip + wrinkle),
            self.bottom + (self.top - self.bottom) * h + 0.013 * opening * h**4 * cos(pi * a),
        )

    def lip(self, i: int, side: int, opening: float) -> tuple[float, float, float]:
        return self.point(i, self.nz, side, opening)


@dataclass(frozen=True)
class PeelCue:
    """Approach, then peel, then settle. Times are normalized clip fractions."""

    contact_end: float = 0.20
    peel_start: float = 0.22
    peel_end: float = 0.61

    def __post_init__(self) -> None:
        if not 0 < self.contact_end <= self.peel_start < self.peel_end <= 1:
            raise ValueError("Contact must precede the peel")

    def sample(self, t: float) -> tuple[float, float]:
        if not isfinite(t):
            raise ValueError("Invalid clip time")
        return ease(t / self.contact_end), ease(
            (t - self.peel_start) / (self.peel_end - self.peel_start)
        )
