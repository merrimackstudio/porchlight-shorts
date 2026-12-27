"""Optional import of audited studioigor face-curves/1 tracks.

Time is relative to the original voice, not the pre-roll. Curves are per actor.
Do not let a narrator's track affect listening actors.
"""

from dataclasses import dataclass
from math import floor, isfinite


@dataclass(frozen=True)
class AnimatorCurves:
    fps: int
    lead_in: float
    duration: float
    frames: int
    shapes: tuple[str, ...]
    angles: tuple[str, ...]
    curves: dict[str, tuple[float, ...]]

    @classmethod
    def from_record(cls, record):
        if record.get("format") != "face-curves/1" or record.get("qa", {}).get("ok") is not True:
            raise ValueError("Unsupported or unapproved face-curve data")
        fps, frames = record["fps"], record["frames"]
        lead, duration = record["lead_in"], record["duration"]
        if type(fps) is not int or not 1 <= fps <= 240:
            raise ValueError("Invalid sampling rate")
        if type(frames) is not int or not 2 <= frames <= 240 * 900:
            raise ValueError("Invalid curve length")
        if not all(isfinite(v) and v >= 0 for v in (lead, duration)):
            raise ValueError("Invalid timeline")
        if lead + duration > (frames - 1) / fps + 1 / fps:
            raise ValueError("Incomplete audio span")
        shapes, angles = tuple(record["shape_curves"]), tuple(record["angle_curves"])
        names = shapes + angles
        if not names or len(set(names)) != len(names) or "jawOpen" not in shapes:
            raise ValueError("Invalid channel layout")
        if set(names) != set(record["curves"]):
            raise ValueError("Unexpected channel data")
        curves = {}
        for name in names:
            values = tuple(record["curves"][name])
            bound = (0, 1) if name in shapes else (-180, 180)
            if len(values) != frames or any(
                not isfinite(v) or not bound[0] <= v <= bound[1] for v in values
            ):
                raise ValueError("Invalid channel: " + name)
            curves[name] = values
        return cls(fps, lead, duration, frames, shapes, angles, curves)

    def sample(self, audio_seconds: float) -> dict[str, float]:
        if not isfinite(audio_seconds):
            raise ValueError("Nonfinite sample time")
        i = (audio_seconds + self.lead_in) * self.fps
        if i < 0 or i > self.frames - 1:
            return dict.fromkeys(self.shapes + self.angles, 0.0)
        a = floor(i)
        b = min(a + 1, self.frames - 1)
        f = i - a
        return {name: values[a] * (1 - f) + values[b] * f for name, values in self.curves.items()}
