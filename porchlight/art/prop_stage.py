"""Time-based choreography for a physical reveal, shared by actor and props."""

from dataclasses import dataclass
from math import pi, sin

from .locomotion import smoothstep5


def ramp(t: float, a: float, b: float) -> float:
    if b <= a:
        raise ValueError("Cue must have positive duration")
    return smoothstep5((t - a) / (b - a))


@dataclass(frozen=True)
class RevealPose:
    reach: float
    press: float
    release: float
    lid_angle: float
    rise: float
    wobble: float
    reaction: float
    look: float
    blink: float


def reveal(t: float) -> RevealPose:
    """A complete setup, anticipation, contact, payoff and recovery.

    Contact is held until the latch opens. Lid clearance precedes the
    spring reveal. A damped return settles the toy rather than teleporting it.
    """
    reach = ramp(t, 2.85, 3.38)
    press = ramp(t, 3.38, 3.67) * (1 - ramp(t, 4.00, 4.24))
    release = ramp(t, 4.00, 4.65)
    lid = 1.88 * ramp(t, 3.70, 4.24)
    rise = ramp(t, 4.25, 4.82)
    wobble = 0.0
    if 4.82 < t < 6.10:
        p = (t - 4.82) / 1.28
        wobble = 0.19 * sin(5 * pi * p) * (1 - p) ** 2
    surprise = ramp(t, 4.25, 4.54) * (1 - 0.74 * ramp(t, 4.92, 6.2))
    look = ramp(t, 2.72, 3.25) * (1 - ramp(t, 4.24, 4.60))
    blink = max(0.0, 1 - abs(t - 1.20) / 0.10, 1 - abs(t - 5.72) / 0.10)
    return RevealPose(reach, press, release, lid, rise, wobble, surprise, look, blink)
