"""Deterministic object-space grip constraints and contact events.

All matrices use the shared Y-up, metres convention. Contact windows are
independent of frame rate; the renderer and Foley mixer share their schedule.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .motion import Vec, smooth, solve_limb


@dataclass(frozen=True)
class ContactWindow:
    approach: float
    contact: float
    release: float
    finish: float

    def __post_init__(self):
        if not np.isfinite([self.approach, self.contact, self.release, self.finish]).all():
            raise ValueError("Nonfinite contact time")
        if not 0 <= self.approach < self.contact <= self.release < self.finish <= 1:
            raise ValueError("Invalid contact window")

    def weight(self, u: float) -> float:
        return smooth((u - self.approach) / (self.contact - self.approach)) * (
            1 - smooth((u - self.release) / (self.finish - self.release))
        )


@dataclass(frozen=True)
class Grip:
    """An anchor in the prop's local coordinate system, with a contact blend."""

    anchor: Vec
    weight: float = 1.0

    def __post_init__(self):
        if not np.isfinite([*self.anchor, self.weight]).all() or not 0 <= self.weight <= 1:
            raise ValueError("Invalid grip")


def point(matrix, xyz: Vec) -> Vec:
    return tuple((np.asarray(matrix, dtype=float) @ np.array([*xyz, 1.0]))[:3])


def world_grip(actor_matrix, prop_matrix, grip: Grip, rest: Vec, shoulder: Vec, side: int):
    """Blend to an anchor and solve in the actor's local frame.

    Return the articulated solution and *world-space* missed-contact error.
    Non-unit actor scale is accounted for (e.g. child and adult rigs).
    """
    transform = np.asarray(actor_matrix, dtype=float)
    if transform.shape != (4, 4) or not np.isfinite(transform).all():
        raise ValueError("Invalid actor transform")
    desired = point(prop_matrix, grip.anchor)
    target = point(np.linalg.inv(transform), desired)
    pose = tuple(np.asarray(rest) * (1 - grip.weight) + np.asarray(target) * grip.weight)
    limb = solve_limb(shoulder, pose, 0.43, 0.43, (side, 0, -0.1))
    error = float(np.linalg.norm(np.subtract(point(transform, limb.end), desired)))
    return limb, error


KNOCKS = (
    ContactWindow(0.29, 0.472, 0.515, 0.62),
    ContactWindow(0.65, 0.794, 0.837, 0.95),
)


def knock_weight(u: float) -> float:
    return max(window.weight(u) for window in KNOCKS)


@dataclass(frozen=True)
class SoundCue:
    time: float
    kind: str
    level: float
    length: float


def contact_cues(shot: str, start: float, duration: float) -> tuple[SoundCue, ...]:
    """Absolute event time in seconds, consistent with the animation timeline."""
    from .motion import STORY_WALKS, Gait

    if shot in STORY_WALKS:
        return tuple(
            SoundCue(start + step.end, "tap", 0.025, 0.15)
            for step in Gait(STORY_WALKS[shot], duration).steps()
        )

    if shot == "run":
        return tuple(
            SoundCue(start + step.end, "tap", 0.034, 0.17) for step in Gait(3.95, duration).steps()
        )
    if shot == "knock":
        return tuple(
            SoundCue(start + window.contact * duration, "tap", 0.20, 0.24) for window in KNOCKS
        )
    if shot == "fair_arrival":
        return tuple(
            SoundCue(start + step.end, "tap", level, 0.15)
            for distance, level in ((2.08, 0.025), (1.47, 0.037))
            for step in Gait(distance, duration).steps()
        )
    if shot == "ring_rescue":
        return (SoundCue(start + 0.46 * duration, "lock", 0.025, 0.12),)
    if shot in {"exchange", "ring_return"}:
        return (SoundCue(start + 0.50 * duration, "air", 0.025, 0.14),)
    return ()


def transfer_progress(u: float) -> tuple[float, float, float]:
    """Object travel, sender grip, receiver grip for a continuous handoff.

    The sender keeps hold until the receiver has fully acquired the prop.
    Motion pauses during the overlap to give both actors a readable beat.
    """
    travel = 0.5 * smooth(u / 0.35) + 0.5 * smooth((u - 0.62) / 0.38)
    sender = 1 - smooth((u - 0.50) / 0.12)
    receiver = smooth((u - 0.35) / 0.15)
    return travel, sender, receiver
