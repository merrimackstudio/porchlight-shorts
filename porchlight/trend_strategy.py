"""Evidence-backed editorial planning, not a simulation of platform ranking.

Keep public discovery and private first-party metrics separate. Never infer a
platform's hidden ranking weights from counts, and never mix platform counters.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from statistics import median
from typing import Literal

Platform = Literal["youtube", "tiktok"]


@dataclass(frozen=True)
class Signal:
    platform: Platform
    video_id: str
    creator: str
    published: datetime
    observed: datetime
    mechanism: str
    views: int
    breakout: float

    def validate(self) -> None:
        if self.platform not in ("youtube", "tiktok") or not self.video_id or not self.creator:
            raise ValueError("Missing source identity")
        if self.observed.tzinfo is None or self.published.tzinfo is None:
            raise ValueError("Evidence needs timezone-aware timestamps")
        if (
            self.observed < self.published
            or self.views < 0
            or not isfinite(self.breakout)
            or self.breakout <= 0
        ):
            raise ValueError("Invalid discovery metric")


@dataclass(frozen=True)
class Pitch:
    slug: str
    mechanism: str
    hook: str
    conflict: str
    change: str
    payoff: str
    props: tuple[str, ...]
    originality: int
    clarity: int
    acting: int
    shareability: int
    feasibility: int

    def validate(self) -> None:
        if not all((self.slug, self.mechanism, self.hook, self.conflict, self.change, self.payoff)):
            raise ValueError("A complete story arc is required")
        if not self.props or len(set(self.props)) != len(self.props):
            raise ValueError("List distinct, story-relevant physical props")
        if not all(1 <= n <= 5 for n in self.craft):
            raise ValueError("Editorial grades must be between 1 and 5")
        if self.originality < 3:
            raise ValueError("Reject derivative concepts")

    @property
    def craft(self) -> tuple[int, ...]:
        return self.originality, self.clarity, self.acting, self.shareability, self.feasibility


def summarize(signals: list[Signal], now: datetime, days: int = 30) -> dict:
    """Deduplicate independent creators, reject stale/future evidence."""
    if now.tzinfo is None or days < 1:
        raise ValueError("A dated observation window is required")
    creators: dict[tuple[str, str], dict[str, Signal]] = defaultdict(dict)
    for item in signals:
        item.validate()
        if not now - timedelta(days=days) <= item.published <= item.observed <= now:
            continue
        lane = creators[(item.platform, item.mechanism)]
        key = item.creator.casefold()
        if key not in lane or item.observed > lane[key].observed:
            lane[key] = item
    result = {}
    for (platform, mechanism), lane in sorted(creators.items()):
        values = list(lane.values())
        result.setdefault(mechanism, {})[platform] = {
            "independent_creators": len(values),
            "median_breakout": median(v.breakout for v in values),
            "view_range": [min(v.views for v in values), max(v.views for v in values)],
            "pattern_evidence": len(values) >= 3,
        }
    return result


def prioritize(pitches: list[Pitch], signals: list[Signal], now: datetime) -> list[dict]:
    evidence = summarize(signals, now)
    results = []
    ids = set()
    for p in pitches:
        p.validate()
        if p.slug in ids:
            raise ValueError("Duplicate concept")
        ids.add(p.slug)
        lanes = evidence.get(p.mechanism, {})
        confidence = sum(v["pattern_evidence"] for v in lanes.values())
        # Editorial rubric only: craft first, corroboration breaks ties.
        results.append(
            {
                "slug": p.slug,
                "hook": p.hook,
                "conflict": p.conflict,
                "change": p.change,
                "payoff": p.payoff,
                "props": list(p.props),
                "craft_score": sum(p.craft),
                "supported_platforms": confidence,
                "evidence": lanes,
                "label": "supported hypothesis" if confidence else "exploratory hypothesis",
            }
        )
    return sorted(results, key=lambda r: (-r["craft_score"], -r["supported_platforms"], r["slug"]))


@dataclass(frozen=True)
class Snapshot:
    platform: Platform
    video_id: str
    age_hours: float
    duration_seconds: float
    views: int
    likes: int | None = None
    shares: int | None = None
    stayed_to_watch: float | None = None
    average_view_seconds: float | None = None

    def metrics(self) -> dict:
        if (
            self.platform not in ("youtube", "tiktok")
            or self.age_hours < 0
            or self.duration_seconds <= 0
        ):
            raise ValueError("Invalid measured snapshot")
        vals = (self.views, self.likes, self.shares, self.average_view_seconds)
        if any(v is not None and (not isfinite(v) or v < 0) for v in vals):
            raise ValueError("Unexpected negative counter")
        if self.stayed_to_watch is not None and not 0 <= self.stayed_to_watch <= 1:
            raise ValueError("Stayed-to-watch is a fraction")
        return {
            "views": self.views,
            "likes_per_1000": None
            if not self.views or self.likes is None
            else 1000 * self.likes / self.views,
            "shares_per_1000": None
            if not self.views or self.shares is None
            else 1000 * self.shares / self.views,
            "stayed_to_watch": self.stayed_to_watch,
            "avg_fraction_viewed": None
            if self.average_view_seconds is None
            else self.average_view_seconds / self.duration_seconds,
        }


def matched_age(current: Snapshot, prior: list[Snapshot], hours_tolerance: float = 2) -> dict:
    """Compare only like platform, age and approximate length. Missing stays unknown."""
    cm = current.metrics()
    closest = {}
    for peer in prior:
        if (
            peer.platform != current.platform
            or peer.video_id == current.video_id
            or abs(peer.age_hours - current.age_hours) > hours_tolerance
            or not 0.67 * current.duration_seconds
            <= peer.duration_seconds
            <= 1.5 * current.duration_seconds
        ):
            continue
        old = closest.get(peer.video_id)
        if old is None or abs(peer.age_hours - current.age_hours) < abs(
            old.age_hours - current.age_hours
        ):
            closest[peer.video_id] = peer
    peers = list(closest.values())
    baseline = [p.metrics() for p in peers]
    out = {}
    for name, value in cm.items():
        vals = [x[name] for x in baseline if x[name] is not None]
        med = median(vals) if len(vals) >= 3 else None
        out[name] = {
            "value": value,
            "peer_median": med,
            "ratio_to_peer_median": value / med if value is not None and med else None,
            "sample_count": len(vals),
        }
    return {
        "platform": current.platform,
        "age_hours": current.age_hours,
        "matched_peers": len(peers),
        "metrics": out,
        "confidence": "directional" if len(peers) >= 3 else "insufficient baseline",
    }
