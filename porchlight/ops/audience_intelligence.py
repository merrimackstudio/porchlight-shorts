"""Read-only PlotRoar audience/retention evidence from authorized owner exports."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import statistics
import sys
from pathlib import Path

UTC = dt.timezone.utc
WINDOWS = {"24h": (24, 3), "7d": (168, 12)}
EXPORT_SOURCES = {"youtube_owner_export", "tiktok_owner_export"}
RAW_SOURCES = {
    "youtube_analytics_api",
    "tiktok_display_api",
    "youtube_vidiq_owned",
    "tiktok_vidiq_owned",
    "authorized_connector",
}
THEMES = {
    "hook_confusing": "Test an opening frame showing the central conflict before exposition.",
    "pacing_slow": "Test a cut with shorter setup and earlier consequential action.",
    "plot_confusing": "Test a causal visual clue before the reveal.",
    "caption_hard_to_read": "Test larger, high-contrast, safe-area captions across mobile players.",
    "audio_hard_to_hear": "Test intelligible voices and quieter effects without new voice purchases.",
    "animation_clipping": "Fix physical contacts and visually review the interaction before release.",
    "character_likeable": "Test a distinct new character with the same broad comic role, not the same design.",
    "twist_liked": "Test a new reveal using a different setting, evidence and character motivation.",
    "part_two_requested": "Test a clearly labeled continuation with a real payoff and honest next-post time.",
}
RETENTION_METRICS = {
    "absolute_audience_watch_ratio",
    "retained_viewers_percent",
    "relative_retention_index",
}
DENOMINATORS = {"views", "engaged_views", "start_events", "viewers", "unknown"}
SHOT_TYPES = {"wide", "medium", "close", "insert", "reaction", "transition", "unknown"}
TOK = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
THEME_MIN = 3
COMMENT_MIN = 10
RETENTION_MIN = 100
BASELINE_MIN = 5


def utc(value):
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise ValueError("Expected ISO timestamp") from None
    if t.utcoffset() is None:
        raise ValueError("Timezone required")
    return t.astimezone(UTC)


def iso(value):
    return utc(value).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def ident(value):
    if not isinstance(value, str) or not TOK.fullmatch(value):
        raise ValueError("Expected bounded opaque ID")
    return value


def checked_numeric(value, low, high):
    if type(value) not in (float, int) or not low <= value <= high or not math.isfinite(value):
        raise ValueError("Invalid numeric observation")
    return float(value)


def exact_keys(obj, allowed, required=()):
    if not isinstance(obj, dict) or set(obj) - set(allowed) or set(required) - set(obj):
        raise ValueError("Invalid object schema")


def normalize(row):
    allowed = (
        "schema_version",
        "source",
        "platform",
        "owned",
        "channel_id",
        "video_id",
        "published_at",
        "observed_at",
        "format",
        "region",
        "coverage",
        "period_start",
        "period_end",
        "duration_seconds",
        "retention",
        "timeline",
        "comments",
        "aggregate_metrics",
        "metrics",
        "title",
        "theme",
    )
    exact_keys(
        row,
        allowed,
        (
            "schema_version",
            "source",
            "platform",
            "owned",
            "channel_id",
            "video_id",
            "published_at",
            "observed_at",
            "format",
            "region",
            "coverage",
            "duration_seconds",
        ),
    )
    if (
        row["schema_version"] != 1
        or row["source"] not in EXPORT_SOURCES | RAW_SOURCES
        or row["platform"] not in {"youtube", "tiktok"}
    ):
        raise ValueError("Unknown schema/platform/source")
    platform = row["platform"]
    source = row["source"]
    if source != "authorized_connector" and not source.startswith(platform + "_"):
        raise ValueError("Platform/source mismatch")
    if row["owned"] is not True:
        raise ValueError("Only explicitly creator-owned observations are accepted")
    pub = iso(row["published_at"])
    obs = iso(row["observed_at"])
    if obs < pub:
        raise ValueError("Observation before publication")
    if row["format"] not in {"short", "long", "unknown"}:
        raise ValueError("Unknown format")
    region = row["region"]
    if region not in {"worldwide", "unknown"} and (
        not isinstance(region, str) or not re.fullmatch("[A-Z]{2}", region)
    ):
        raise ValueError("Invalid region")
    cov = row["coverage"]
    normalized = dict(
        schema_version=1,
        source=source,
        platform=platform,
        owned=True,
        channel_id=ident(row["channel_id"]),
        video_id=ident(row["video_id"]),
        published_at=pub,
        observed_at=obs,
        format=row["format"],
        region=region,
        coverage=cov,
        duration_seconds=checked_numeric(row["duration_seconds"], 0.1, 86400),
    )
    if cov == "lifetime":
        if row.get("period_start") is not None or row.get("period_end") is not None:
            raise ValueError("Do not mix lifetime and calendar coverage")
    elif cov == "calendar_range":
        try:
            start = dt.date.fromisoformat(row["period_start"])
            end = dt.date.fromisoformat(row["period_end"])
        except (KeyError, ValueError, TypeError):
            raise ValueError("Calendar coverage requires inclusive dates") from None
        if start > end or end > utc(obs).date():
            raise ValueError("Invalid calendar range")
        normalized.update(period_start=start.isoformat(), period_end=end.isoformat())
    else:
        raise ValueError("Invalid coverage")
    if source == "youtube_analytics_api" and cov != "calendar_range":
        raise ValueError(
            "Creator Analytics calendar report cannot be treated as exact lifetime snapshot"
        )
    if source == "tiktok_display_api" and cov != "lifetime":
        raise ValueError("Display API count observation is lifetime")
    duration = normalized["duration_seconds"]
    for field in ("title", "theme"):
        if field in row and not isinstance(row[field], str):
            raise ValueError("Invalid optional export metadata")
    if "metrics" in row and "aggregate_metrics" in row:
        raise ValueError("Provide one aggregate metrics mapping")
    metrics = row.get("aggregate_metrics", row.get("metrics", {}))
    # Accept the existing analytics_ops normalized keys, but never estimate time-series from aggregates.
    allowed_metrics = {
        "views",
        "engaged_views",
        "likes",
        "comments",
        "shares",
        "subscribers_gained",
        "followers_gained",
        "watch_minutes",
        "average_view_seconds",
        "average_view_percentage",
        "completion_percentage",
        "viewed_vs_swiped_percentage",
    }
    exact_keys(metrics, allowed_metrics)
    normalized["aggregate_metrics"] = {
        k: None if v is None else checked_numeric(v, 0, 2**63 - 1) for k, v in metrics.items()
    }
    r = row.get("retention")
    normalized["retention"] = None
    if r is not None:
        if source == "tiktok_display_api":
            raise ValueError("Display API does not expose retention curves")
        exact_keys(
            r, ("metric", "denominator", "sample_count", "points"), ("metric", "denominator", "points")
        )
        metric = r["metric"]
        denom = r["denominator"]
        if metric not in RETENTION_METRICS or denom not in DENOMINATORS:
            raise ValueError("Unknown retention metric or denominator definition")
        count = r.get("sample_count")
        if count is not None and (type(count) is not int or not 0 <= count <= 2**63 - 1):
            raise ValueError("Invalid sample count")
        if not isinstance(r["points"], list) or len(r["points"]) > 10000:
            raise ValueError("Invalid retention point array")
        pts = {}
        high = (
            100
            if metric == "retained_viewers_percent"
            else 1
            if metric == "relative_retention_index"
            else 100
        )
        for point in r["points"]:
            exact_keys(point, ("at_seconds", "value"), ("at_seconds", "value"))
            t = checked_numeric(point["at_seconds"], 0, duration)
            v = checked_numeric(point["value"], 0, high)
            if t in pts and pts[t] != v:
                raise ValueError("Conflicting observation at same retention timestamp")
            pts[t] = v
        normalized["retention"] = {
            "metric": metric,
            "denominator": denom,
            "sample_count": count,
            "points": [{"at_seconds": t, "value": pts[t]} for t in sorted(pts)],
        }
    timeline = []
    if "timeline" in row and not isinstance(row["timeline"], list):
        raise ValueError("Timeline must be a list")
    for event in row.get("timeline", []):
        # No captions/scripts or free-form labels: only event IDs and typed local metadata.
        exact_keys(
            event,
            ("event_id", "kind", "start_seconds", "end_seconds", "shot_type", "caption_present"),
            ("event_id", "kind", "start_seconds", "end_seconds"),
        )
        eid = ident(event["event_id"])
        kind = event["kind"]
        if kind not in {"shot", "caption", "reveal", "hook", "payoff", "cta"}:
            raise ValueError("Unknown event")
        st = checked_numeric(event["start_seconds"], 0, duration)
        en = checked_numeric(event["end_seconds"], 0, duration)
        if st >= en:
            raise ValueError("Invalid event interval")
        shot = event.get("shot_type", "unknown")
        cap = event.get("caption_present")
        if shot not in SHOT_TYPES or (cap is not None and type(cap) is not bool):
            raise ValueError("Invalid event metadata")
        timeline.append(
            dict(
                event_id=eid,
                kind=kind,
                start_seconds=st,
                end_seconds=en,
                shot_type=shot,
                caption_present=cap,
            )
        )
    by_id = {}
    for event in timeline:
        if event["event_id"] in by_id and by_id[event["event_id"]] != event:
            raise ValueError("Conflicting event ID")
        by_id[event["event_id"]] = event
    normalized["timeline"] = sorted(
        by_id.values(), key=lambda e: (e["start_seconds"], e["end_seconds"], e["event_id"])
    )
    comments = row.get("comments", [])
    if not isinstance(comments, list) or len(comments) > 100000:
        raise ValueError("Invalid redacted comment theme array")
    by_id = {}
    for comment in comments:
        exact_keys(comment, ("local_id", "themes"), ("local_id", "themes"))
        key = ident(comment["local_id"])
        # local_id must be a locally generated opaque ID; no username/account ID.
        tags = comment["themes"]
        if not isinstance(tags, list) or not all(t in THEMES for t in tags):
            raise ValueError("Unknown redacted comment theme")
        tags = sorted(set(tags))
        if key in by_id and by_id[key] != tags:
            raise ValueError("Conflicting duplicate comment classification")
        by_id[key] = tags
    normalized["comments"] = [dict(local_id=k, themes=v) for k, v in sorted(by_id.items())]
    return normalized


def unique_rows(rows):
    by_key = {}
    for raw in rows:
        r = normalize(raw)
        key = tuple(
            r.get(k)
            for k in (
                "source",
                "platform",
                "channel_id",
                "video_id",
                "observed_at",
                "format",
                "region",
                "coverage",
                "period_start",
                "period_end",
            )
        )
        if key in by_key and by_key[key] != r:
            raise ValueError("Conflicting duplicate observation")
        by_key[key] = r
    return sorted(
        by_key.values(),
        key=lambda r: (r["platform"], r["source"], r["channel_id"], r["video_id"], r["observed_at"]),
    )


def age_hours(row):
    return (utc(row["observed_at"]) - utc(row["published_at"])).total_seconds() / 3600


def cohorts(rows, window, as_of, lookback_days=90):
    target, tolerance = WINDOWS[window]
    end = utc(as_of)
    if not 1 <= lookback_days <= 365:
        raise ValueError("Invalid lookback")
    picks = {}
    for row in rows:
        if (
            row["source"] not in EXPORT_SOURCES
            or row["coverage"] != "lifetime"
            or row["format"] == "unknown"
            or row["region"] == "unknown"
        ):
            continue
        obs = utc(row["observed_at"])
        age = age_hours(row)
        if obs > end or obs < end - dt.timedelta(days=lookback_days) or abs(age - target) > tolerance:
            continue
        key = tuple(
            row[k] for k in ("source", "platform", "channel_id", "video_id", "format", "region")
        )
        rank = (abs(age - target), obs)
        if key not in picks or rank < picks[key][0]:
            picks[key] = (rank, row)
    return [picks[k][1] for k in sorted(picks)]


def comparable_retention(row):
    r = row["retention"]
    return (
        r is not None
        and r["metric"] != "relative_retention_index"
        and r["denominator"] != "unknown"
        and r["sample_count"] is not None
        and r["sample_count"] >= RETENTION_MIN
        and len(r["points"]) >= 2
    )


def intervals(row):
    """Actual recorded adjacent points only: no interpolation, no estimated timestamps."""
    if not comparable_retention(row):
        return []
    r = row["retention"]
    duration = row["duration_seconds"]
    scale = 100 if r["metric"] == "absolute_audience_watch_ratio" else 1
    pairs = []
    for x, y in zip(r["points"], r["points"][1:]):
        st = x["at_seconds"]
        en = y["at_seconds"]
        width = en - st
        if width <= 0 or width > min(5.0, duration * 0.12):
            continue
        pairs.append(
            dict(
                start_seconds=st,
                end_seconds=en,
                start_progress=st / duration,
                end_progress=en / duration,
                drop_percentage_points=round((x["value"] - y["value"]) * scale, 5),
            )
        )
    return pairs


def baseline_eligible(candidate, other):
    if (
        candidate["video_id"] == other["video_id"]
        or other["published_at"] >= candidate["published_at"]
        or other["observed_at"] > candidate["observed_at"]
    ):
        return False
    if any(candidate[k] != other[k] for k in ("source", "platform", "channel_id", "format", "region")):
        return False
    if not comparable_retention(other):
        return False
    a = candidate["retention"]
    b = other["retention"]
    if a["metric"] != b["metric"] or a["denominator"] != b["denominator"]:
        return False
    return 0.7 <= other["duration_seconds"] / candidate["duration_seconds"] <= 1.3


def matching_interval(target, other_intervals):
    candidates = [
        p
        for p in other_intervals
        if abs(p["start_progress"] - target["start_progress"]) <= 0.025
        and abs(p["end_progress"] - target["end_progress"]) <= 0.025
    ]
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda p: (
            abs(p["start_progress"] - target["start_progress"])
            + abs(p["end_progress"] - target["end_progress"]),
            p["start_seconds"],
            p["end_seconds"],
        ),
    )


def samples_confidence(n):
    return (
        "insufficient" if n < BASELINE_MIN else "low" if n < 10 else "moderate" if n < 20 else "higher"
    )


def retention_hypotheses(candidate, peers):
    observations = []
    if not comparable_retention(candidate):
        return {
            "status": "insufficient_or_noncomparable",
            "raw_retention": candidate["retention"],
            "hypotheses": [],
        }
    base = [intervals(p) for p in peers if baseline_eligible(candidate, p)]
    for pair in intervals(candidate):
        if pair["drop_percentage_points"] < 5:
            continue
        values = []
        for p in base:
            match = matching_interval(pair, p)
            if match is not None:
                values.append(match["drop_percentage_points"])
        n = len(values)
        median = statistics.median(values) if n >= BASELINE_MIN else None
        unusually_large = median is not None and pair["drop_percentage_points"] - median >= 3
        aligned = [
            e
            for e in candidate["timeline"]
            if e["start_seconds"] < pair["end_seconds"] and e["end_seconds"] > pair["start_seconds"]
        ]
        # No causal attribution from correlation; describe the actual alignment only.
        if not aligned:
            action = "Review the marked interval and test an alternate shot composition before assigning a cause."
        elif any(e["kind"] == "caption" for e in aligned):
            action = "Review caption timing and legibility against the marked action; test one alternate cut."
        elif any(e["kind"] == "hook" for e in aligned):
            action = "Test a clearer first frame and earlier visual conflict while preserving the original story."
        elif any(e["kind"] in {"reveal", "payoff"} for e in aligned):
            action = "Review whether a visual clue or clearer character reaction before the reveal improves comprehension."
        else:
            action = "Review shot pacing, physical contacts and action visibility; test one revised transition."
        observations.append(
            {
                **pair,
                "baseline_n": n,
                "baseline_median_drop_pp": median,
                "confidence": samples_confidence(n),
                "unusually_large_vs_baseline": unusually_large,
                "aligned_events": aligned,
                "hypothesis": action,
                "causality": "unverified",
            }
        )
    # Maximum three evidence intervals, deterministic largest dip, then earliest; no fabricated causes.
    observations.sort(key=lambda x: (-x["drop_percentage_points"], x["start_seconds"]))
    return {
        "status": "observed",
        "metric": candidate["retention"]["metric"],
        "denominator": candidate["retention"]["denominator"],
        "sample_count": candidate["retention"]["sample_count"],
        "hypotheses": observations[:3],
    }


def comments_hypotheses(row):
    n = len(row["comments"])
    if n < COMMENT_MIN:
        return {"status": "insufficient", "sample_count": n, "themes": []}
    counts = {}
    for comment in row["comments"]:
        for tag in comment["themes"]:
            counts[tag] = counts.get(tag, 0) + 1
    return {
        "status": "observed",
        "sample_count": n,
        "themes": [
            {
                "theme": tag,
                "distinct_classified_comments": num,
                "hypothesis": THEMES[tag],
                "uncertainty": "Self-selected classified comment sample; not representative of all viewers.",
            }
            for tag, num in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
            if num >= THEME_MIN
        ],
    }


def raw_view(row):
    # Never return local comment identifiers or raw comment text (not accepted).
    return {k: v for k, v in row.items() if k != "comments"}


def report(rows, *, as_of=None, lookback_days=90):
    as_of = as_of or dt.datetime.now(UTC).isoformat()
    end = utc(as_of)
    normalized = unique_rows(rows)
    if any(utc(r["observed_at"]) > end for r in normalized):
        raise ValueError("Future observations beyond as_of")
    raw = [
        raw_view(r)
        for r in normalized
        if r["source"] in RAW_SOURCES and utc(r["observed_at"]) >= end - dt.timedelta(days=30)
    ]
    results = {}
    for win in WINDOWS:
        selected = cohorts(normalized, win, as_of, lookback_days)
        results[win] = [
            {
                "source": r["source"],
                "platform": r["platform"],
                "channel_id": r["channel_id"],
                "video_id": r["video_id"],
                "format": r["format"],
                "region": r["region"],
                "observed_at": r["observed_at"],
                "observed_age_hours": round(age_hours(r), 2),
                "retention": retention_hypotheses(r, selected),
                "comment_themes": comments_hypotheses(r),
            }
            for r in selected
        ]
    return {
        "schema_version": 1,
        "as_of": iso(as_of),
        "raw_authorized_observations": raw,
        "owner_export_intelligence": results,
        "notes": [
            "Direct API and connector provenance are isolated, raw-only, and excluded from hypotheses.",
            "Retention requires true timestamped observations and known comparable denominator/sample; aggregate stats do not provide a curve.",
            "Thresholds are heuristics; no causal, significance or audience-wide inference. No raw comments or author IDs are retained or emitted.",
        ],
    }


def cli(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", help="Normalized creator-owned JSON array")
    p.add_argument("--as-of", help="Timezone-aware report cutoff")
    p.add_argument("--lookback-days", type=int, default=90)
    a = p.parse_args(argv)
    try:
        data = json.loads(Path(a.input).read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Expected array")
        print(
            json.dumps(
                report(data, as_of=a.as_of, lookback_days=a.lookback_days), indent=2, allow_nan=False
            )
        )
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        print(
            "audience intelligence: invalid or unavailable input; inspect schema locally",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
