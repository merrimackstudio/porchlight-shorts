"""Acoustically timed, actor-specific mouth poses; renderer independent."""

from dataclasses import dataclass
from math import isfinite

from .motion import smooth


# Six designed mouth targets, plus neutral rest. Shapes are geometry controls
# in portrait-friendly units; no narrator-driven jaw flapping.
@dataclass(frozen=True)
class Mouth:
    width: float
    opening: float
    teeth: float
    tongue: float


SHAPES = {
    "rest": Mouth(0.15, 0.014, 0, 0),
    "closed": Mouth(0.23, 0.018, 0, 0),
    "wide": Mouth(0.30, 0.093, 0.7, 0),
    "open": Mouth(0.23, 0.22, 0.25, 0.45),
    "round": Mouth(0.115, 0.16, 0, 0),
    "bite": Mouth(0.24, 0.055, 1, 0),
    "tongue": Mouth(0.20, 0.085, 0.2, 1),
}
PHONE_SHAPES = {
    **dict.fromkeys(("P", "B", "M"), "closed"),
    **dict.fromkeys(("AA", "AE", "AH", "AW", "AY", "EH"), "open"),
    **dict.fromkeys(("AO", "OW", "OY", "UH", "UW", "W", "R"), "round"),
    **dict.fromkeys(("IY", "IH", "EY", "S", "Z", "SH", "ZH", "CH", "JH", "Y"), "wide"),
    **dict.fromkeys(("F", "V"), "bite"),
    **dict.fromkeys(("TH", "DH", "L", "T", "D", "N"), "tongue"),
    **dict.fromkeys(("G", "K", "NG", "HH", "ER"), "wide"),
    **dict.fromkeys(("SIL", "SP", "<SIL>"), "rest"),
}


def shape(phone):
    return SHAPES[PHONE_SHAPES.get(phone.upper().rstrip("012"), "rest")]


def blend(a, b, weight):
    return Mouth(
        *(
            x + (y - x) * weight
            for x, y in zip(
                (a.width, a.opening, a.teeth, a.tongue),
                (b.width, b.opening, b.teeth, b.tongue),
                strict=True,
            )
        )
    )


def sample(cues, t):
    """Evaluate at absolute audio time with short continuous transitions.

    A cue's central shape is preserved; no interpolating across pauses.
    Bilabial closures are held within their actual acoustic intervals.
    """
    if not isfinite(t):
        raise ValueError("Nonfinite timeline position")
    rest = SHAPES["rest"]
    for i, cue in enumerate(cues):
        start, end = cue["start"], cue["end"]
        if not start <= t < end:
            continue
        target = shape(cue["phone"])
        prev = cues[i - 1] if i else None
        nxt = cues[i + 1] if i + 1 < len(cues) else None
        edge = min(0.033, (end - start) / 3)
        if edge <= 0:
            return rest
        left = shape(prev["phone"]) if prev and abs(prev["end"] - start) < 1e-4 else rest
        right = shape(nxt["phone"]) if nxt and abs(nxt["start"] - end) < 1e-4 else rest
        if t < start + edge:
            return blend(
                blend(left, target, 0.5) if prev and abs(prev["end"] - start) < 1e-4 else rest,
                target,
                smooth((t - start) / edge),
            )
        if t > end - edge:
            return blend(
                target,
                blend(target, right, 0.5) if nxt and abs(nxt["start"] - end) < 1e-4 else rest,
                smooth((t - (end - edge)) / edge),
            )
        return target
    return rest
