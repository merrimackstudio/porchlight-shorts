"""Read-only first-party analytics and privacy-aware owner-export cohort analysis."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib import error, parse, request

UTC = dt.timezone.utc
SCHEMA_VERSION = 1
WINDOWS = {"24h": (24, 3), "7d": (168, 12)}
EXPORTS = {"youtube_owner_export", "tiktok_owner_export"}
API_SOURCES = {
    "youtube_data_api",
    "youtube_analytics_api",
    "tiktok_display_api",
    "youtube_vidiq_owned",
    "tiktok_vidiq_owned",
}
SOURCES = EXPORTS | API_SOURCES
METRICS = {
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
COUNTS = {
    "views",
    "engaged_views",
    "likes",
    "comments",
    "shares",
    "subscribers_gained",
    "followers_gained",
}
FORMATS = {"short", "long", "unknown"}
THEMES = {
    "town_rule": "Test a fresh fictional town rule with a different consequence, location and payoff.",
    "relationship_drama": "Test a new believable relationship dilemma, distinct motivations and a fresh reveal.",
    "animal_comedy": "Test a different animal character, prop interaction and physical punchline.",
    "workplace_comedy": "Test a new workplace conflict with original characters, escalating stakes and payoff.",
    "mystery": "Test a new clue, setting and resolution; avoid reusing a creator's distinctive plot.",
}
ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
TT_ID = re.compile(r"^[0-9]{1,32}$")


def now() -> dt.datetime:
    return dt.datetime.now(UTC)


def stamp(value: str | dt.datetime) -> str:
    try:
        value = (
            dt.datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        )
    except ValueError:
        raise ValueError("Invalid ISO 8601 timestamp") from None
    if not isinstance(value, dt.datetime) or value.utcoffset() is None:
        raise ValueError("Timestamps must be timezone-aware ISO 8601")
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("Invalid ISO calendar date") from None


def parse_stamp(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def checked_id(value: Any, label: str, pattern=ID) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"Invalid {label}")
    return value


def normalize(row: dict[str, Any]) -> dict[str, Any]:
    """Strict schema: only normalized metrics, no tokens, source/ownership never guessed."""
    if not isinstance(row, dict) or row.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Expected normalized schema_version 1")
    allowed = {
        "schema_version",
        "source",
        "platform",
        "channel_id",
        "video_id",
        "published_at",
        "observed_at",
        "format",
        "region",
        "coverage",
        "period_start",
        "period_end",
        "metrics",
        "theme",
        "title",
        "owned",
    }
    if set(row) - allowed:
        raise ValueError("Unexpected normalized fields")
    source, platform = row.get("source"), row.get("platform")
    if (
        source not in SOURCES
        or platform not in {"youtube", "tiktok"}
        or not source.startswith(platform + "_")
    ):
        raise ValueError("Invalid source/platform combination")
    owned = row.get("owned")
    if type(owned) is not bool or (
        source
        in EXPORTS
        | {"youtube_analytics_api", "tiktok_display_api", "youtube_vidiq_owned", "tiktok_vidiq_owned"}
        and not owned
    ):
        raise ValueError("Owner exports and owner APIs require explicit owned=true")
    if source == "youtube_data_api" and owned:
        raise ValueError("Public Data API cannot independently verify ownership")
    channel_id = checked_id(row.get("channel_id"), "channel_id")
    video_id = checked_id(row.get("video_id"), "video_id")
    published, observed = stamp(row["published_at"]), stamp(row["observed_at"])
    if published > observed:
        raise ValueError("Observation precedes publication")
    fmt = row.get("format", "unknown")
    if fmt not in FORMATS:
        raise ValueError("Invalid format")
    region = row.get("region", "unknown")
    if region not in {"worldwide", "unknown"} and (
        not isinstance(region, str) or not re.fullmatch("[A-Z]{2}", region)
    ):
        raise ValueError("Region must be worldwide, unknown or country code")
    coverage = row.get("coverage")
    period_start, period_end = row.get("period_start"), row.get("period_end")
    if coverage not in {"lifetime", "calendar_range"}:
        raise ValueError("Specify coverage as lifetime or calendar_range")
    if coverage == "calendar_range":
        if not period_start or not period_end or date(period_start) > date(period_end):
            raise ValueError("Calendar-range observations require valid period dates")
        if date(period_end) > parse_stamp(observed).date():
            raise ValueError("Report period exceeds observation date")
    elif period_start is not None or period_end is not None:
        raise ValueError("Lifetime snapshots cannot specify calendar periods")
    if source == "youtube_analytics_api" and coverage != "calendar_range":
        raise ValueError("Creator Analytics reports are calendar-range, not exact lifetime snapshots")
    if (
        source
        in {"youtube_data_api", "tiktok_display_api", "youtube_vidiq_owned", "tiktok_vidiq_owned"}
        and coverage != "lifetime"
    ):
        raise ValueError("Public/display counts are cumulative snapshots")
    metric_data = row.get("metrics")
    if not isinstance(metric_data, dict) or set(metric_data) - METRICS:
        raise ValueError("Unknown metrics")
    metrics = {}
    for key, val in metric_data.items():
        if val is None:
            continue
        if (
            isinstance(val, bool)
            or not isinstance(val, (int, float))
            or val < 0
            or val > 2**63 - 1
            or not math.isfinite(val)
        ):
            raise ValueError(f"Invalid {key}: expected finite nonnegative number")
        if key in COUNTS and (not isinstance(val, int) or val > 2**63 - 1):
            raise ValueError(f"{key} must be an integer count")
        if key in {"completion_percentage", "viewed_vs_swiped_percentage"} and val > 100:
            raise ValueError(f"{key} cannot exceed 100")
        metrics[key] = val
    if not metrics:
        raise ValueError("No known observed metrics")
    if source in {"youtube_data_api", "youtube_vidiq_owned"} and set(metrics) - {
        "views",
        "likes",
        "comments",
    }:
        raise ValueError("Public API does not expose owner-only metrics")
    if source in {"tiktok_display_api", "tiktok_vidiq_owned"} and set(metrics) - {
        "views",
        "likes",
        "comments",
        "shares",
    }:
        raise ValueError("Display API does not expose retention or follower attribution")
    if (
        platform == "youtube"
        and "followers_gained" in metrics
        or platform == "tiktok"
        and "subscribers_gained" in metrics
    ):
        raise ValueError("Platform-specific subscriber/follower metric mismatch")
    title = row.get("title", "")
    theme = row.get("theme", "")
    if not isinstance(title, str) or len(title) > 512 or theme not in set(THEMES) | {""}:
        raise ValueError("Invalid title or theme")
    if source in API_SOURCES and theme:
        raise ValueError("Themes are creator-assigned metadata for export analysis only")
    return dict(
        schema_version=SCHEMA_VERSION,
        source=source,
        platform=platform,
        channel_id=channel_id,
        video_id=video_id,
        published_at=published,
        observed_at=observed,
        format=fmt,
        region=region,
        coverage=coverage,
        period_start=period_start,
        period_end=period_end,
        metrics=metrics,
        theme=theme,
        title=title,
        owned=owned,
    )


class Store:
    def __init__(self, db: str | Path):
        self.conn = sqlite3.connect(db)
        self.conn.execute("""CREATE TABLE IF NOT EXISTS ops_analytics_snapshots (
            source TEXT NOT NULL, platform TEXT NOT NULL, channel_id TEXT NOT NULL,
            video_id TEXT NOT NULL, observed_at TEXT NOT NULL, coverage TEXT NOT NULL,
            period_key TEXT NOT NULL, payload TEXT NOT NULL, 
            PRIMARY KEY(source,platform,channel_id,video_id,observed_at,coverage,period_key)
        )""")
        self.conn.commit()

    def close(self):
        self.conn.close()

    def ingest(
        self, rows: Iterable[dict[str, Any]], *, current: dt.datetime | None = None
    ) -> dict[str, int]:
        clock = current or now()
        cutoff = stamp(clock - dt.timedelta(days=30))
        checked = [normalize(row) for row in rows]
        inserted = duplicates = 0
        with self.conn:
            self._purge(cutoff)
            for row in checked:
                if row["observed_at"] > stamp(clock + dt.timedelta(minutes=5)):
                    raise ValueError("Future observation rejected")
                if row["source"] in API_SOURCES and row["observed_at"] < cutoff:
                    raise ValueError("API snapshot older than 30 days; do not retain expired data")
                period = (row["period_start"] or "") + ":" + (row["period_end"] or "")
                key = tuple(
                    row[k]
                    for k in ("source", "platform", "channel_id", "video_id", "observed_at", "coverage")
                ) + (period,)
                payload = json.dumps(row, sort_keys=True, separators=(",", ":"))
                prior = self.conn.execute(
                    """SELECT payload FROM ops_analytics_snapshots
                    WHERE source=? AND platform=? AND channel_id=? AND video_id=? AND observed_at=?
                    AND coverage=? AND period_key=?""",
                    key,
                ).fetchone()
                if prior:
                    if prior[0] != payload:
                        raise ValueError(
                            "Conflicting duplicate snapshot; reconcile source export before importing"
                        )
                    duplicates += 1
                else:
                    self.conn.execute(
                        "INSERT INTO ops_analytics_snapshots VALUES (?,?,?,?,?,?,?,?)", key + (payload,)
                    )
                    inserted += 1
        return {"inserted": inserted, "duplicates": duplicates}

    def _purge(self, cutoff: str) -> int:
        cur = self.conn.execute(
            "DELETE FROM ops_analytics_snapshots WHERE source IN ("
            + ",".join("?" for _ in API_SOURCES)
            + ") AND observed_at < ?",
            (*sorted(API_SOURCES), cutoff),
        )
        return cur.rowcount

    def purge(self, *, current: dt.datetime | None = None) -> int:
        with self.conn:
            return self._purge(stamp((current or now()) - dt.timedelta(days=30)))

    def delete_channel(self, platform: str, channel_id: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM ops_analytics_snapshots WHERE platform=? AND channel_id=?",
                (platform, channel_id),
            )
            return cur.rowcount

    def rows(self, *, current: dt.datetime | None = None) -> list[dict[str, Any]]:
        self.purge(current=current)
        return [
            json.loads(p[0])
            for p in self.conn.execute(
                "SELECT payload FROM ops_analytics_snapshots ORDER BY source,platform,channel_id,video_id,observed_at,coverage,period_key"
            )
        ]


def count_field(obj: dict, key: str) -> int | None:
    value = obj.get(key)
    if value is None:
        return None
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    raise ValueError(f"Invalid API count {key}")


def youtube_public_rows(response: dict, observed_at: str) -> list[dict]:
    result = []
    for item in response.get("items", []):
        snippet, stats = item["snippet"], item.get("statistics", {})
        if item.get("status", {}).get("privacyStatus") != "public":
            continue
        metrics = {
            k: count_field(stats, v)
            for k, v in {"views": "viewCount", "likes": "likeCount", "comments": "commentCount"}.items()
        }
        if not any(v is not None for v in metrics.values()):
            continue
        result.append(
            normalize(
                dict(
                    schema_version=1,
                    source="youtube_data_api",
                    platform="youtube",
                    owned=False,
                    channel_id=snippet["channelId"],
                    video_id=item["id"],
                    published_at=snippet["publishedAt"],
                    observed_at=observed_at,
                    format="unknown",
                    region="worldwide",
                    coverage="lifetime",
                    title=snippet.get("title", ""),
                    metrics=metrics,
                )
            )
        )
    return result


YA_METRICS = {
    "views": "views",
    "engagedViews": "engaged_views",
    "likes": "likes",
    "comments": "comments",
    "shares": "shares",
    "subscribersGained": "subscribers_gained",
    "estimatedMinutesWatched": "watch_minutes",
    "averageViewDuration": "average_view_seconds",
    "averageViewPercentage": "average_view_percentage",
}
YA_DEFAULT = (
    "views",
    "estimatedMinutesWatched",
    "averageViewDuration",
    "averageViewPercentage",
    "likes",
    "comments",
    "shares",
    "subscribersGained",
)


def youtube_owner_rows(
    response: dict,
    channel_id: str,
    video_id: str,
    published_at: str,
    observed_at: str,
    fmt: str = "unknown",
) -> list[dict]:
    """One day dimension required; coverage reflects returned days, not requested/truncated end."""
    names = [h["name"] for h in response.get("columnHeaders", [])]
    if len(names) != len(set(names)) or "day" not in names or set(names) - ({"day"} | set(YA_METRICS)):
        raise ValueError("Expected supported day-dimension creator report")
    result = []
    for values in response.get("rows", []):
        if len(values) != len(names):
            raise ValueError("API report row width mismatch")
        item = dict(zip(names, values))
        day = item.pop("day")
        date(day)
        metrics = {YA_METRICS[k]: v for k, v in item.items()}
        if not any(v is not None for v in metrics.values()):
            continue
        result.append(
            normalize(
                dict(
                    schema_version=1,
                    platform="youtube",
                    source="youtube_analytics_api",
                    owned=True,
                    channel_id=channel_id,
                    video_id=video_id,
                    published_at=published_at,
                    observed_at=observed_at,
                    format=fmt,
                    region="worldwide",
                    coverage="calendar_range",
                    period_start=day,
                    period_end=day,
                    metrics=metrics,
                )
            )
        )
    return result


def tiktok_display_rows(response: dict, channel_id: str, observed_at: str) -> list[dict]:
    if response.get("error", {}).get("code") != "ok":
        raise ValueError("TikTok did not confirm successful authorized query")
    result = []
    for item in response.get("data", {}).get("videos", []):
        metrics = {
            key: count_field(item, field)
            for key, field in {
                "views": "view_count",
                "likes": "like_count",
                "comments": "comment_count",
                "shares": "share_count",
            }.items()
        }
        if not any(v is not None for v in metrics.values()):
            continue
        result.append(
            normalize(
                dict(
                    schema_version=1,
                    platform="tiktok",
                    source="tiktok_display_api",
                    owned=True,
                    channel_id=channel_id,
                    video_id=item["id"],
                    published_at=stamp(dt.datetime.fromtimestamp(item["create_time"], UTC)),
                    observed_at=observed_at,
                    format="unknown",
                    region="worldwide",
                    coverage="lifetime",
                    title=item.get("title", ""),
                    metrics=metrics,
                )
            )
        )
    return result


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_json(
    url: str,
    *,
    params: dict,
    token: str | None = None,
    key: str | None = None,
    body: dict | None = None,
) -> dict:
    """Fixed endpoints only; credentials in headers; error payloads/URLs never printed."""
    endpoints = {
        "https://youtube.googleapis.com/youtube/v3/videos",
        "https://youtube.googleapis.com/youtube/v3/channels",
        "https://youtubeanalytics.googleapis.com/v2/reports",
        "https://open.tiktokapis.com/v2/video/query/",
        "https://open.tiktokapis.com/v2/user/info/",
    }
    if url not in endpoints:
        raise ValueError("Unapproved API endpoint")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if key:
        headers["X-Goog-Api-Key"] = key
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = request.Request(
        url + "?" + parse.urlencode(params),
        headers=headers,
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with request.build_opener(NoRedirect).open(req, timeout=20) as response:
            result = json.load(response)
    except error.HTTPError as exc:
        raise RuntimeError(
            f"Official API returned HTTP {exc.code}; verify authorization, quota and supported fields"
        ) from None
    except (error.URLError, TimeoutError, json.JSONDecodeError):
        raise RuntimeError("Official API unavailable or invalid JSON") from None
    if not isinstance(result, dict):
        raise ValueError("Official API returned an unexpected response")
    return result


def chunks(items: Iterable[str], size: int):
    values = list(dict.fromkeys(items))
    for i in range(0, len(values), size):
        yield values[i : i + size]


def fetch_youtube_public(ids: list[str], key: str, *, transport: Callable = get_json) -> list[dict]:
    if not key:
        raise ValueError("YOUTUBE_API_KEY not configured")
    for i in ids:
        checked_id(i, "YouTube video ID", YT_ID)
    output = []
    for batch in chunks(ids, 50):
        response = transport(
            "https://youtube.googleapis.com/youtube/v3/videos",
            params={
                "part": "snippet,statistics,status",
                "id": ",".join(batch),
                "fields": "items(id,snippet(channelId,publishedAt,title),statistics(viewCount,likeCount,commentCount),status(privacyStatus))",
            },
            key=key,
        )
        output.extend(youtube_public_rows(response, stamp(now())))
    return output


def fetch_youtube_owner(
    video_id: str,
    start: str,
    end: str,
    token: str,
    *,
    metrics: tuple[str, ...] = YA_DEFAULT,
    transport: Callable = get_json,
) -> list[dict]:
    if not token:
        raise ValueError("YOUTUBE_ANALYTICS_ACCESS_TOKEN not configured")
    checked_id(video_id, "YouTube video ID", YT_ID)
    if date(start) > date(end) or date(end) > now().date():
        raise ValueError("Invalid analytics calendar dates")
    if not metrics or set(metrics) - set(YA_METRICS):
        raise ValueError("Unsupported metrics")
    # Explicit authenticated ownership check, requires youtube.readonly alongside yt-analytics.readonly.
    channels = transport(
        "https://youtube.googleapis.com/youtube/v3/channels",
        params={"part": "id", "mine": "true", "fields": "items(id)"},
        token=token,
    )
    channel_ids = {x["id"] for x in channels.get("items", [])}
    videos = transport(
        "https://youtube.googleapis.com/youtube/v3/videos",
        params={
            "part": "snippet,status",
            "id": video_id,
            "fields": "items(id,snippet(channelId,publishedAt),status(privacyStatus))",
        },
        token=token,
    )
    matching = [
        v
        for v in videos.get("items", [])
        if v["id"] == video_id
        and v["snippet"]["channelId"] in channel_ids
        and v.get("status", {}).get("privacyStatus") == "public"
    ]
    if len(matching) != 1:
        raise ValueError("Authenticated public video ownership could not be verified")
    snippet = matching[0]["snippet"]
    response = transport(
        "https://youtubeanalytics.googleapis.com/v2/reports",
        params={
            "ids": "channel==" + snippet["channelId"],
            "startDate": start,
            "endDate": end,
            "dimensions": "day",
            "filters": "video==" + video_id,
            "metrics": ",".join(metrics),
            "sort": "day",
        },
        token=token,
    )
    return youtube_owner_rows(
        response, snippet["channelId"], video_id, snippet["publishedAt"], stamp(now())
    )


def fetch_tiktok_owned(ids: list[str], token: str, *, transport: Callable = get_json) -> list[dict]:
    if not token:
        raise ValueError("TIKTOK_DISPLAY_ACCESS_TOKEN not configured")
    for i in ids:
        checked_id(i, "TikTok video ID", TT_ID)
    user = transport(
        "https://open.tiktokapis.com/v2/user/info/", params={"fields": "open_id"}, token=token
    )
    if user.get("error", {}).get("code") != "ok":
        raise ValueError("TikTok account identity could not be verified")
    channel_id = checked_id(user.get("data", {}).get("user", {}).get("open_id"), "TikTok open_id")
    output = []
    for batch in chunks(ids, 20):
        response = transport(
            "https://open.tiktokapis.com/v2/video/query/",
            params={"fields": "id,create_time,title,like_count,comment_count,share_count,view_count"},
            token=token,
            body={"filters": {"video_ids": batch}},
        )
        output.extend(tiktok_display_rows(response, channel_id, stamp(now())))
    return output


def age_hours(row: dict) -> float:
    return (parse_stamp(row["observed_at"]) - parse_stamp(row["published_at"])).total_seconds() / 3600


def choose_cohort_rows(
    rows: list[dict], window: str, *, as_of: str | None = None, lookback_days: int = 90
) -> list[dict]:
    """Independent owner exports ONLY; one nearest observed age per video and source."""
    age, tol = WINDOWS[window]
    end = parse_stamp(stamp(as_of)) if as_of is not None else now()
    if lookback_days < 1 or lookback_days > 365:
        raise ValueError("lookback_days must be 1..365")
    chosen = {}
    for r in rows:
        if (
            r["source"] not in EXPORTS
            or not r["owned"]
            or r["coverage"] != "lifetime"
            or r["format"] == "unknown"
            or r["region"] == "unknown"
        ):
            continue
        observed = parse_stamp(r["observed_at"])
        if (
            observed > end
            or observed < end - dt.timedelta(days=lookback_days)
            or abs(age_hours(r) - age) > tol
        ):
            continue
        key = tuple(r[k] for k in ("source", "platform", "channel_id", "video_id", "format", "region"))
        # Tie prefers earlier observation; no latest/highest-view cherry picking.
        candidate = (abs(age_hours(r) - age), r["observed_at"])
        if key not in chosen or candidate < chosen[key][0]:
            chosen[key] = (candidate, r)
    return [v[1] for _, v in sorted(chosen.items())]


def calculated(row: dict) -> dict[str, float]:
    if row["source"] not in EXPORTS or not row["owned"]:
        raise ValueError("No derived metrics permitted from direct API data")
    m = dict(row["metrics"])
    # Never substitute public views for engaged views; separate denominator names.
    for key in ("shares", "subscribers_gained", "followers_gained"):
        if key not in m:
            continue
        for denominator in ("views", "engaged_views"):
            if m.get(denominator, 0) > 0:
                m[f"{key}_per_1k_{denominator}"] = 1000 * m[key] / m[denominator]
    if "engaged_views" in m and m.get("views", 0) > 0:
        m["engaged_per_1k_views"] = 1000 * m["engaged_views"] / m["views"]
    return m


def confidence(n: int) -> str:
    return "insufficient" if n < 5 else "low" if n < 10 else "moderate" if n < 20 else "higher"


def compare(
    rows: list[dict], window: str, *, as_of: str | None = None, lookback_days: int = 90
) -> list[dict]:
    """Owner-export channel historical baseline, same source/region/format/window."""
    if window not in WINDOWS:
        raise ValueError("Unknown window")
    chosen = choose_cohort_rows(rows, window, as_of=as_of, lookback_days=lookback_days)
    result = []
    for r in chosen:
        same = [
            s
            for s in chosen
            if s["video_id"] != r["video_id"]
            and all(s[k] == r[k] for k in ("source", "platform", "channel_id", "format", "region"))
            and s["published_at"] < r["published_at"]
            and s["observed_at"] <= r["observed_at"]
        ]
        baseline = [calculated(s) for s in same]
        metric_results = {}
        for metric, value in sorted(calculated(r).items()):
            values = [m[metric] for m in baseline if metric in m]
            n = len(values)
            med = statistics.median(values) if values else None
            ratio = (value / med) if n >= 5 and med is not None and med > 0 else None
            if ratio is not None and not math.isfinite(ratio):
                ratio = None
            metric_results[metric] = {
                "value": value,
                "baseline_n": n,
                "baseline_median": med if n >= 5 else None,
                "multiple": round(ratio, 4) if ratio is not None else None,
                "confidence": confidence(n),
            }
        primary = metric_results.get("engaged_views") or metric_results.get("views")
        outlier = bool(primary and primary["multiple"] is not None and primary["multiple"] >= 2)
        recommendation = THEMES.get(r["theme"]) if outlier else None
        result.append(
            {
                "source": r["source"],
                "platform": r["platform"],
                "channel_id": r["channel_id"],
                "video_id": r["video_id"],
                "title": r["title"],
                "region": r["region"],
                "format": r["format"],
                "window": window,
                "observed_age_hours": round(age_hours(r), 2),
                "theme": r["theme"],
                "metrics": metric_results,
                "outlier": outlier,
                "recommendation": recommendation,
            }
        )
    return result


def report(rows: list[dict], *, as_of: str | None = None, lookback_days: int = 90) -> dict:
    return {
        "schema_version": 1,
        "raw_api_rows": [r for r in rows if r["source"] in API_SOURCES],
        "owner_export_cohorts": {
            w: compare(rows, w, as_of=as_of, lookback_days=lookback_days) for w in WINDOWS
        },
        "notes": [
            "API observations are source facts, not ranked or scored.",
            "Historical comparisons use independently obtained creator-owned lifetime exports only.",
            "Missing observations are unknown; confidence is a sample-size heuristic, not statistical certainty.",
        ],
    }


def cli(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default="plotroar-analytics.sqlite3")
    subs = p.add_subparsers(dest="command", required=True)
    imp = subs.add_parser("import")
    imp.add_argument("json")
    score = subs.add_parser("score")
    score.add_argument("--window", choices=WINDOWS, required=True)
    score.add_argument("--as-of")
    score.add_argument("--lookback-days", type=int, default=90)
    rep = subs.add_parser("report")
    rep.add_argument("--as-of")
    rep.add_argument("--lookback-days", type=int, default=90)
    subs.add_parser("purge")
    dele = subs.add_parser("delete-channel")
    dele.add_argument("platform", choices=["youtube", "tiktok"])
    dele.add_argument("channel_id")
    yt = subs.add_parser("youtube-public")
    yt.add_argument("ids", nargs="+")
    ya = subs.add_parser("youtube-owner")
    ya.add_argument("video_id")
    ya.add_argument("start")
    ya.add_argument("end")
    ya.add_argument("--metrics", default=",".join(YA_DEFAULT))
    tt = subs.add_parser("tiktok-owned")
    tt.add_argument("ids", nargs="+")
    tt.add_argument(
        "--confirm-display-authorization",
        action="store_true",
        required=True,
        help="Confirm approved Display app and owner authorization for these videos",
    )
    a = p.parse_args(argv)
    db = Store(a.db)
    try:
        if a.command == "import":
            rows = json.loads(Path(a.json).read_text(encoding="utf-8"))
            if not isinstance(rows, list):
                raise ValueError("Import JSON must contain an array of normalized records")
            result = db.ingest(rows)
        elif a.command == "score":
            result = compare(db.rows(), a.window, as_of=a.as_of, lookback_days=a.lookback_days)
        elif a.command == "report":
            result = report(db.rows(), as_of=a.as_of, lookback_days=a.lookback_days)
        elif a.command == "purge":
            result = {"deleted": db.purge()}
        elif a.command == "delete-channel":
            result = {"deleted": db.delete_channel(a.platform, a.channel_id)}
        elif a.command == "youtube-public":
            result = db.ingest(fetch_youtube_public(a.ids, os.environ.get("YOUTUBE_API_KEY", "")))
        elif a.command == "youtube-owner":
            result = db.ingest(
                fetch_youtube_owner(
                    a.video_id,
                    a.start,
                    a.end,
                    os.environ.get("YOUTUBE_ANALYTICS_ACCESS_TOKEN", ""),
                    metrics=tuple(a.metrics.split(",")),
                )
            )
        else:
            result = db.ingest(
                fetch_tiktok_owned(a.ids, os.environ.get("TIKTOK_DISPLAY_ACCESS_TOKEN", ""))
            )
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (ValueError, RuntimeError, OSError, sqlite3.Error, KeyError, TypeError) as exc:
        # Never include potentially sensitive provider response bodies, tokens, or full request URLs.
        # All provider content and parse-error fragments remain private.
        if isinstance(exc, RuntimeError):
            message = str(exc)
        else:
            message = "Invalid, conflicting or unavailable data; inspect inputs and schema locally"
        print("analytics: " + message, file=sys.stderr)
        return 2
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(cli())
