"""Reusable contact ownership for a physically staged handoff.

Both actors target a shared prop transform. Ownership changes only while
the prop is held by both actors, or during a specifically authored free
motion phase. A successful numeric gate does not imply collision-free meshes.
"""

from dataclasses import dataclass
from math import dist, isfinite

from .locomotion import smoothstep5

Point = tuple[float, float, float]


@dataclass(frozen=True)
class HandoffPose:
    prop: Point
    sender_weight: float
    receiver_weight: float
    owners: tuple[str, ...]


@dataclass(frozen=True)
class HandoffPlan:
    sender: str
    receiver: str
    start: Point
    meeting: Point
    end: Point
    arrive: float = 0.35
    acquire: float = 0.48
    release: float = 0.62

    def __post_init__(self):
        if not self.sender or not self.receiver or self.sender == self.receiver:
            raise ValueError("Distinct actors required")
        if not 0 < self.arrive < self.acquire < self.release < 1:
            raise ValueError("Handoff must include overlap")
        if not all(
            len(p) == 3 and all(isfinite(x) for x in p) for p in (self.start, self.meeting, self.end)
        ):
            raise ValueError("Invalid handoff targets")

    def sample(self, t: float) -> HandoffPose:
        if not isfinite(t):
            raise ValueError("Invalid sample time")
        t = max(0, min(1, t))
        if t <= self.arrive:
            a, b, f = self.start, self.meeting, smoothstep5(t / self.arrive)
        else:
            a, b, f = self.meeting, self.end, smoothstep5((t - self.release) / (1 - self.release))
        prop = tuple(x + (y - x) * f for x, y in zip(a, b))
        receiver = smoothstep5((t - self.arrive) / (self.acquire - self.arrive))
        sender = 1 - smoothstep5((t - self.acquire) / (self.release - self.acquire))
        owners = tuple(
            n for n, w in ((self.sender, sender), (self.receiver, receiver)) if w >= 1 - 1e-8
        )
        return HandoffPose(prop, sender, receiver, owners)


@dataclass(frozen=True)
class OwnershipFrame:
    frame: int
    position: Point
    holders: tuple[str, ...]
    contact_errors: dict[str, float]


def audit_ownership(samples, *, maximum_gap=0.012, maximum_step=0.18, allowed_free=()):
    if len(samples) < 2 or not all(isfinite(x) and x > 0 for x in (maximum_gap, maximum_step)):
        raise ValueError("Incomplete ownership audit")
    prev = None
    holds = 0
    for sample in samples:
        if (
            sample.frame < 1
            or len(sample.position) != 3
            or not all(isfinite(x) for x in sample.position)
        ):
            raise ValueError("Invalid evaluated ownership sample")
        owners = set(sample.holders)
        if len(owners) != len(sample.holders):
            raise ValueError("Duplicate owner")
        if not owners and sample.frame not in allowed_free:
            raise ValueError("Unowned prop outside authored free motion")
        for owner in owners:
            err = sample.contact_errors.get(owner)
            if err is None or not isfinite(err) or not 0 <= err <= maximum_gap:
                raise ValueError(f"Missing or detached grip: {owner}")
            holds += 1
        if prev is not None:
            if sample.frame != prev.frame + 1:
                raise ValueError("Nonconsecutive ownership frames")
            if dist(sample.position, prev.position) > maximum_step:
                raise ValueError("Prop teleported")
            prior = set(prev.holders)
            if owners and prior and not prior & owners:
                raise ValueError("Ownership switched without shared contact")
        prev = sample
    return {"frames": len(samples), "held_contact_samples": holds, "passed": True}
