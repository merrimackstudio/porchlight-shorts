"""A fail-closed evaluated motion gate for an authored interaction shot."""

from dataclasses import dataclass
from math import dist, isfinite


@dataclass(frozen=True)
class MotionSpan:
    name: str
    start: int
    end: int
    minimum: float
    max_step: float

    def __post_init__(self):
        if not self.name or self.start < 1 or self.end <= self.start:
            raise ValueError("Invalid motion span")
        if not all(isfinite(x) and x > 0 for x in (self.minimum, self.max_step)):
            raise ValueError("Motion thresholds must be positive and finite")


def audit_motion(tracks, spans, frames, *, required_names=()):
    """Check complete evaluated samples for all declared moving objects.

    Tracks are frame-indexed samples of consistent world-space markers.
    A span must visibly move, cannot teleport, and cannot go missing. The
    maximum step is evaluated across the entire shot, including its boundaries.
    This does not replace geometric collision or human editorial checks.
    """
    if frames < 2 or not spans:
        raise ValueError("Need frames and required motion spans")
    omitted = set(required_names) - {span.name for span in spans}
    if omitted:
        raise ValueError("Undeclared required interaction tracks: " + ", ".join(sorted(omitted)))
    result = {}
    for span in spans:
        values = tracks.get(span.name)
        if span.end > frames or values is None or len(values) != frames:
            raise ValueError(f"Incomplete evaluated motion: {span.name}")
        if not values[0] or any(
            len(v) != len(values[0]) or not all(isfinite(x) for x in v) for v in values
        ):
            raise ValueError(f"Invalid evaluated samples: {span.name}")
        steps = [dist(a, b) for a, b in zip(values, values[1:])]
        segment = values[span.start - 1 : span.end]
        excursion = max(dist(segment[0], v) for v in segment)
        key = f"{span.name}:{span.start}-{span.end}"
        result[key] = {
            "excursion": excursion,
            "max_frame_step": max(steps),
            "passed": excursion >= span.minimum and max(steps) <= span.max_step,
        }
    if not all(v["passed"] for v in result.values()):
        raise ValueError(
            "Motion gate failed: " + str([k for k, v in result.items() if not v["passed"]])
        )
    return result
