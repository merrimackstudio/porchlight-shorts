"""Local, evidence-first creator research. No scraping, credentials or paid services required."""

from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Observation:
    platform: str
    video_id: str
    creator: str
    title: str
    published_at: datetime
    observed_at: datetime
    views: int
    source: str
    url: str
    format: str
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    follows: int | None = None
    average_percent_viewed: float | None = None
    stayed_to_watch: float | None = None
    series: str = ""
    part: int | None = None
    hook: str = ""
    beat: str = ""

    @property
    def age_hours(self) -> float:
        return (self.observed_at - self.published_at).total_seconds() / 3600


def timestamp(s: str) -> datetime:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamps must contain timezone offsets")
    return dt.astimezone(timezone.utc)


def number(value: str, *, integer: bool = True) -> int | float | None:
    if not value.strip():
        return None
    n = int(value) if integer else float(value)
    if not 0 <= n < 1e15:
        raise ValueError("invalid nonnegative measurement")
    return n


def load_csv(path: Path) -> list[Observation]:
    """Read only owner-exported or manually observed public data; missing is unknown."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {
            "platform",
            "video_id",
            "creator",
            "title",
            "published_at",
            "observed_at",
            "views",
            "source",
            "url",
            "format",
        }
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError(
                "missing CSV columns: " + ", ".join(sorted(required - set(reader.fieldnames or [])))
            )
        result = []
        seen = set()
        for i, row in enumerate(reader, 2):
            try:

                def field(key: str) -> str:
                    return (row.get(key) or "").strip()

                platform, source = field("platform").lower(), field("source")
                if platform not in {"youtube", "tiktok"}:
                    raise ValueError("unsupported platform")
                if source not in {"owner_export", "manual_public", "licensed_export"}:
                    raise ValueError("source must be owner_export, manual_public, or licensed_export")
                published, observed = timestamp(field("published_at")), timestamp(field("observed_at"))
                views = number(field("views"))
                if views is None or published > observed:
                    raise ValueError("views and valid observation dates are required")
                part = number(field("part"))
                if part not in {None, 1, 2} or (part is not None and not field("series")):
                    raise ValueError("part must be 1 or 2 and include series")
                avg = number(field("average_percent_viewed"), integer=False)
                stayed = number(field("stayed_to_watch"), integer=False)
                if stayed is not None and stayed > 100:
                    raise ValueError("stayed_to_watch must be between zero and 100")
                if source == "manual_public" and (
                    avg is not None or stayed is not None or field("follows")
                ):
                    raise ValueError("private metrics cannot be inferred from public observations")
                if not all(field(k) for k in ("video_id", "creator", "url", "format")):
                    raise ValueError("video id, creator, URL and format required")
                key = (platform, field("video_id"), observed)
                if key in seen:
                    raise ValueError("duplicate observation")
                seen.add(key)
                result.append(
                    Observation(
                        platform,
                        field("video_id"),
                        field("creator"),
                        field("title"),
                        published,
                        observed,
                        views,
                        source,
                        field("url"),
                        field("format"),
                        number(field("likes")),
                        number(field("comments")),
                        number(field("shares")),
                        number(field("follows")),
                        avg,
                        stayed,
                        field("series"),
                        part,
                        field("hook"),
                        field("beat"),
                    )
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"CSV row {i}: {exc}") from None
    return result


def samples_at(rows: list[Observation], age: float, tolerance: float) -> list[Observation]:
    """One observation per platform/video, nearest the same nominated publication age."""
    selected = {}
    for row in rows:
        delta = abs(row.age_hours - age)
        key = (row.platform, row.video_id)
        if delta <= tolerance and (key not in selected or delta < abs(selected[key].age_hours - age)):
            selected[key] = row
    return list(selected.values())


def ratio(numerator: int | None, denominator: int) -> float | None:
    return numerator / denominator if numerator is not None and denominator > 0 else None


def analyze(rows: list[Observation], age: float = 24, tolerance: float = 2) -> dict:
    if age <= 0 or not 0 <= tolerance <= age / 3:
        raise ValueError("invalid age window")
    sample = samples_at(rows, age, tolerance)
    reports = []
    for r in sample:
        # Compare only with previous posts of the same creator, platform and format.
        peers = [
            x.views
            for x in sample
            if x.platform == r.platform
            and x.creator == r.creator
            and x.format == r.format
            and x.published_at < r.published_at
            and x.video_id != r.video_id
        ]
        baseline = statistics.median(peers) if len(peers) >= 3 else None
        reports.append(
            {
                "platform": r.platform,
                "creator": r.creator,
                "video_id": r.video_id,
                "title": r.title,
                "url": r.url,
                "source": r.source,
                "age_hours": round(r.age_hours, 2),
                "views": r.views,
                "previous_comparable_posts": len(peers),
                "median_views": baseline,
                "breakout_multiple": ratio(r.views, baseline) if baseline else None,
                "share_rate": ratio(r.shares, r.views),
                "like_rate": ratio(r.likes, r.views),
                "comment_rate": ratio(r.comments, r.views),
                "follow_rate": ratio(r.follows, r.views),
                "average_percent_viewed": r.average_percent_viewed,
                "stayed_to_watch": r.stayed_to_watch,
                "hook": r.hook,
                "beat": r.beat,
                "format": r.format,
            }
        )
    pairs = []
    for r in sample:
        if r.part != 1:
            continue
        matches = [
            x
            for x in sample
            if x.part == 2
            and x.series == r.series
            and x.creator == r.creator
            and x.platform == r.platform
            and x.format == r.format
            and x.published_at > r.published_at
        ]
        if len(matches) == 1:
            x = matches[0]
            pairs.append(
                {
                    "series": r.series,
                    "platform": r.platform,
                    "part1": r.video_id,
                    "part2": x.video_id,
                    "part1_views": r.views,
                    "part2_views": x.views,
                    "part2_to_part1_view_ratio": ratio(x.views, r.views),
                }
            )
    return {
        "age_hours": age,
        "tolerance_hours": tolerance,
        "observations": len(sample),
        "outside_window_or_repeated": len(rows) - len(sample),
        "videos": reports,
        "series_pairs": pairs,
        "limitations": [
            "Public view counts are not retention or unique returning viewers.",
            "Series view ratio is a proxy, not a viewer identity match.",
            "At least three earlier comparable observations are required for a median.",
            "No cross-platform rankings or guaranteed viral predictions.",
        ],
    }


def youtube_request(resource: str, params: dict, key: str) -> dict:
    # Exact official endpoint; no pages, browser credentials, logs or scraping.
    url = "https://www.googleapis.com/youtube/v3/" + resource + "?" + urlencode({**params, "key": key})
    try:
        with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=20) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(
            f"YouTube API returned HTTP {exc.code}; check key, quota and API setup"
        ) from None
    except (URLError, TimeoutError):
        raise RuntimeError("YouTube API connection failed") from None


def youtube_discover(query: str, key: str, after: str, *, limit: int = 25) -> dict:
    """One search request + one metadata request; return source metrics unchanged, no persistence."""
    if not key or not query.strip() or not 1 <= limit <= 50:
        raise ValueError("provide an API key, query and limit 1–50")
    after = timestamp(after).isoformat().replace("+00:00", "Z")
    search = youtube_request(
        "search",
        {
            "part": "snippet",
            "type": "video",
            "q": query,
            "publishedAfter": after,
            "regionCode": "US",
            "relevanceLanguage": "en",
            "videoDuration": "short",
            "maxResults": limit,
            "order": "relevance",
        },
        key,
    )
    ids = list(
        dict.fromkeys(
            x["id"]["videoId"] for x in search.get("items", []) if x.get("id", {}).get("videoId")
        )
    )
    if not ids:
        return {"source": "YouTube Data API", "items": [], "note": "No matching results"}
    details = youtube_request(
        "videos", {"part": "snippet,contentDetails,statistics", "id": ",".join(ids)}, key
    )
    return {
        "source": "YouTube Data API",
        "note": "Short-duration search is not verified Shorts. Raw API fields only; no derived analytics or storage.",
        "items": details.get("items", []),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    report = commands.add_parser("report")
    report.add_argument("csv", type=Path)
    report.add_argument("--age", type=float, default=24)
    report.add_argument("--tolerance", type=float, default=2)
    discover = commands.add_parser("youtube-discover")
    discover.add_argument("query")
    discover.add_argument("--after", required=True)
    discover.add_argument("--limit", type=int, default=25)
    args = parser.parse_args(argv)
    try:
        if args.command == "report":
            result = analyze(load_csv(args.csv), args.age, args.tolerance)
        else:
            key = os.environ.get("YOUTUBE_API_KEY", "")
            result = youtube_discover(args.query, key, args.after, limit=args.limit)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
