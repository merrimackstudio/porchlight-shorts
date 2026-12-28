"""Local, evidence-first creator research. No scraping, credentials or paid services required."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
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
    evidence_ref: str = ""
    views_basis: str = "reported_views"
    duration_seconds: float | None = None
    audience_region: str = ""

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


REQUIRED = (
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
)
OPTIONAL = (
    "likes",
    "comments",
    "shares",
    "follows",
    "average_percent_viewed",
    "stayed_to_watch",
    "series",
    "part",
    "hook",
    "beat",
    "evidence_ref",
    "views_basis",
    "duration_seconds",
    "audience_region",
)
COLUMNS = REQUIRED + OPTIONAL
SOURCES = {"owner_export", "manual_public", "licensed_export"}
HOSTS = {
    "youtube": {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be", "studio.youtube.com"},
    "tiktok": {"www.tiktok.com", "tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"},
}


def validate_link(platform, url):
    link = urlsplit(url)
    if link.scheme != "https" or link.hostname not in HOSTS[platform] or link.username or link.password:
        raise ValueError("use an HTTPS source URL on the selected platform")
    if link.port not in (None, 443) or not link.path:
        raise ValueError("invalid platform URL")


def load_csv(path: Path) -> list[Observation]:
    """Read only owner-exported or manually observed public data; missing is unknown."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = set(REQUIRED)
        columns = reader.fieldnames or []
        if not required.issubset(columns):
            raise ValueError("missing CSV columns: " + ", ".join(sorted(required - set(columns))))
        if len(set(columns)) != len(columns):
            raise ValueError("duplicate CSV header")
        if set(columns) - set(COLUMNS):
            raise ValueError("unknown CSV columns: " + ", ".join(sorted(set(columns) - set(COLUMNS))))
        result = []
        seen = set()
        identities = {}
        for i, row in enumerate(reader, 2):
            try:
                if None in row or any(row[k] is None for k in columns):
                    raise ValueError("row does not match header width")

                def field(key: str) -> str:
                    return (row.get(key) or "").strip()

                platform, source = field("platform").lower(), field("source")
                if platform not in {"youtube", "tiktok"}:
                    raise ValueError("unsupported platform")
                if source not in SOURCES:
                    raise ValueError("source must be owner_export, manual_public, or licensed_export")
                published, observed = timestamp(field("published_at")), timestamp(field("observed_at"))
                views = number(field("views"))
                if views is None or published > observed:
                    raise ValueError("views and valid observation dates are required")
                part = number(field("part"))
                if part is not None and (not 1 <= part <= 99 or not field("series")):
                    raise ValueError("part must be 1–99 and include series")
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
                validate_link(platform, field("url"))
                if not field("title"):
                    raise ValueError("title required")
                if source == "licensed_export" and not field("evidence_ref"):
                    raise ValueError("licensed export needs a license/evidence reference")
                basis = field("views_basis").lower() or "reported_views"
                region = field("audience_region").upper()
                duration = number(field("duration_seconds"), integer=False)
                if duration is not None and not 0 < duration <= 86400:
                    raise ValueError("duration_seconds must be positive and <= 86400")
                if region and (len(region) != 2 or not region.isascii() or not region.isalpha()):
                    raise ValueError("audience_region must be an ISO two-letter code")
                key = (platform, field("video_id"), observed)
                metadata_key = key[:2]
                meta = (field("creator"), published, field("format").lower(), basis, region)
                if metadata_key in identities and identities[metadata_key] != meta:
                    raise ValueError("conflicting identity or metric definition for repeated video")
                identities[metadata_key] = meta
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
                        field("format").lower(),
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
                        field("evidence_ref"),
                        basis,
                        duration,
                        region,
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
        score = (delta, row.observed_at, row.source, row.views)
        old = selected.get(key)
        if delta <= tolerance and (
            old is None or score < (abs(old.age_hours - age), old.observed_at, old.source, old.views)
        ):
            selected[key] = row
    return sorted(selected.values(), key=lambda x: (x.platform, x.creator, x.published_at, x.video_id))


def ratio(numerator: int | None, denominator: int) -> float | None:
    return numerator / denominator if numerator is not None and denominator > 0 else None


def analyze(rows: list[Observation], age: float = 24, tolerance: float = 2) -> dict:
    if (
        not math.isfinite(age)
        or not math.isfinite(tolerance)
        or age <= 0
        or not 0 <= tolerance <= age / 3
    ):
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
            and x.views_basis == r.views_basis
            and x.source == r.source
            and x.audience_region == r.audience_region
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
                "views_basis": r.views_basis,
                "evidence_ref": r.evidence_ref or None,
                "published_at": r.published_at.isoformat(),
                "observed_at": r.observed_at.isoformat(),
                "audience_region": r.audience_region or None,
                "duration_seconds": r.duration_seconds,
                "baseline_range": [min(peers), max(peers)] if baseline is not None else None,
                "evidence_strength": "insufficient"
                if len(peers) < 3
                else "small-sample"
                if len(peers) < 8
                else "descriptive",
                "series": r.series or None,
                "part": r.part,
            }
        )
    pairs, series_issues = series_analysis(sample)
    groups = segment_reports(reports)
    return {
        "age_hours": age,
        "tolerance_hours": tolerance,
        "observations": len(sample),
        "outside_window_or_repeated": len(rows) - len(sample),
        "videos": reports,
        "series_pairs": pairs,
        "series_issues": series_issues,
        "segments": groups,
        "coverage": {
            "views": len(sample),
            "average_percent_viewed": sum(r.average_percent_viewed is not None for r in sample),
            "stayed_to_watch": sum(r.stayed_to_watch is not None for r in sample),
            "share_counts": sum(r.shares is not None for r in sample),
            "creator_baseline": sum(r["median_views"] is not None for r in reports),
        },
        "limitations": [
            "Public view counts are not retention or unique returning viewers.",
            "Series view ratio is a proxy, not a viewer identity match.",
            "At least three earlier comparable observations are required for a median; source, view metric and audience region must also match.",
            "Segment observations and ratios are descriptive, not causal; missing retention is never imputed.",
            "No cross-platform rankings or guaranteed viral predictions.",
        ],
    }


def series_analysis(sample):
    cohorts = defaultdict(list)
    for r in sample:
        if r.series and r.part is not None:
            cohorts[
                (r.platform, r.creator, r.format, r.views_basis, r.source, r.audience_region, r.series)
            ].append(r)
    pairs, issues = [], []
    for key, entries in sorted(cohorts.items()):
        by_part = defaultdict(list)
        for row in entries:
            by_part[row.part].append(row)
        for part in range(1, max(by_part) + 1):
            first, second = by_part.get(part, []), by_part.get(part + 1, [])
            if part == max(by_part):
                if len(first) != 1:
                    issues.append(
                        {
                            "series": key[-1],
                            "platform": key[0],
                            "part": part,
                            "issue": "missing-or-ambiguous-part",
                        }
                    )
                continue
            if len(first) != 1 or len(second) != 1:
                issues.append(
                    {
                        "series": key[-1],
                        "platform": key[0],
                        "part": part,
                        "issue": "missing-or-ambiguous-adjacent-part",
                    }
                )
                continue
            x, y = first[0], second[0]
            if y.published_at <= x.published_at:
                issues.append(
                    {"series": key[-1], "platform": key[0], "part": part, "issue": "publication-order"}
                )
                continue
            pairs.append(
                {
                    "series": key[-1],
                    "platform": key[0],
                    "creator": key[1],
                    "format": key[2],
                    "views_basis": key[3],
                    "source": key[4],
                    "audience_region": key[5] or None,
                    "from_part": part,
                    "to_part": part + 1,
                    # Stable names retained for existing consumers: these mean the
                    # earlier/later adjacent part, not always literal parts 1 and 2.
                    "part1": x.video_id,
                    "part2": y.video_id,
                    "part1_views": x.views,
                    "part2_views": y.views,
                    "part2_to_part1_view_ratio": ratio(y.views, x.views),
                }
            )
    return pairs, issues


def segment_reports(reports):
    segments = defaultdict(list)
    for row in reports:
        # Avoid pooling creators, metrics, audience samples or platforms.
        key = (
            row["platform"],
            row["creator"],
            row["format"],
            row["views_basis"],
            row["source"],
            row["audience_region"] or "",
            row["hook"].strip().casefold() or "(untagged)",
        )
        segments[key].append(row)
    results = []
    keys = ("platform", "creator", "format", "views_basis", "source", "audience_region", "hook")
    metrics = ("views", "breakout_multiple", "share_rate", "average_percent_viewed", "stayed_to_watch")
    for key, items in sorted(segments.items()):
        result = dict(zip(keys, key, strict=True))
        result["sample_size"] = len(items)
        result["metrics"] = {}
        for metric in metrics:
            values = [row[metric] for row in items if row[metric] is not None]
            result["metrics"][metric] = {
                "known": len(values),
                "median": statistics.median(values) if len(values) >= 3 else None,
                "range": [min(values), max(values)] if len(values) >= 3 else None,
            }
        result["interpretation"] = "insufficient sample" if len(items) < 3 else "descriptive only"
        results.append(result)
    return results


def markdown(report):
    """Readable evidence report; escape untrusted CSV text in Markdown table cells."""

    def show(v):
        if v is None:
            return "unknown"
        if isinstance(v, float):
            return f"{v:.3g}"
        return (
            str(v)
            .replace("|", "\\|")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", " ")
            .replace("\r", " ")
        )

    lines = [
        f"# Trend Lab — {report['age_hours']:g}h ± {report['tolerance_hours']:g}h",
        "",
        f"Comparable observations: {report['observations']}; excluded or repeated: {report['outside_window_or_repeated']}.",
        "",
        "## Video evidence",
        "| Platform | Creator | Video | Observed age | Views | Baseline n | Median | Multiple | Retention % | Source |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in report["videos"]:
        fields = (
            row["platform"],
            row["creator"],
            row["title"],
            row["age_hours"],
            row["views"],
            row["previous_comparable_posts"],
            row["median_views"],
            row["breakout_multiple"],
            row["average_percent_viewed"],
            row["source"],
        )
        lines.append("| " + " | ".join(map(show, fields)) + " |")
    lines.extend(
        [
            "",
            "## Hook cohorts",
            "| Platform | Creator | Format | Hook | Samples | Known view % | Median view % |",
            "|---|---|---|---|---:|---:|---:|",
        ]
    )
    for row in report["segments"]:
        a = row["metrics"]["average_percent_viewed"]
        lines.append(
            "| "
            + " | ".join(
                map(
                    show,
                    (
                        row["platform"],
                        row["creator"],
                        row["format"],
                        row["hook"],
                        row["sample_size"],
                        a["known"],
                        a["median"],
                    ),
                )
            )
            + " |"
        )
    lines.extend(["", "## Series continuation (view-count ratio only)"])
    for r in report["series_pairs"]:
        lines.append(
            f"- {show(r['series'])}: {r['from_part']} → {r['to_part']}, {show(r['part2_to_part1_view_ratio'])}× views"
        )
    for r in report["series_issues"]:
        lines.append(
            f"- Incomplete evidence: {show(r['series'])}, part {r['part']} ({show(r['issue'])})."
        )
    lines.extend(["", "## Limitations"] + ["- " + x for x in report["limitations"]])
    return "\n".join(lines) + "\n"


def normalize_owner_export(
    path, *, platform, creator, observed_at, format_name, views_basis, mapping=None
):
    """Normalize an explicitly owner-authorized Studio CSV; never guesses timestamps."""
    if (
        platform not in HOSTS
        or not creator.strip()
        or not format_name.strip()
        or not views_basis.strip()
    ):
        raise ValueError("platform, creator, format and view definition required")
    observed = timestamp(observed_at).isoformat()
    raw = path.read_bytes()
    evidence = "owner_csv_sha256:" + hashlib.sha256(raw).hexdigest()
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    columns = reader.fieldnames or []
    if len(columns) != len(set(columns)) or not columns:
        raise ValueError("missing or duplicate export headers")
    aliases = {
        "video_id": ("video_id", "Video ID", "Content"),
        "title": ("title", "Video title", "Title"),
        "published_at": ("published_at", "Published at", "Video publish time"),
        "views": ("views", "Views"),
        "url": ("url", "URL", "Video URL"),
        "likes": ("likes", "Likes"),
        "comments": ("comments", "Comments"),
        "shares": ("shares", "Shares"),
        "follows": ("follows", "Subscribers gained", "Followers gained"),
        "average_percent_viewed": ("average_percent_viewed", "Average percentage viewed (%)"),
        "stayed_to_watch": ("stayed_to_watch", "Stayed to watch (%)"),
        "duration_seconds": ("duration_seconds", "Duration (seconds)"),
    }
    mapping = mapping or {}
    if (
        not isinstance(mapping, dict)
        or set(mapping) - set(aliases)
        or any(not isinstance(v, str) or v not in columns for v in mapping.values())
    ):
        raise ValueError("mapping must name supported fields and exact export columns")
    lookup = {}
    for field, choices in aliases.items():
        if field in mapping:
            lookup[field] = mapping[field]
            continue
        matches = [c for c in columns if c.casefold() in {x.casefold() for x in choices}]
        if len(matches) > 1:
            raise ValueError(f"ambiguous export columns for {field}; provide --mapping")
        if matches:
            lookup[field] = matches[0]
    if not {"video_id", "title", "published_at", "views"}.issubset(lookup):
        raise ValueError("owner export needs video ID, title, exact published timestamp and views")
    if len(set(lookup.values())) != len(lookup):
        raise ValueError("one export column cannot represent multiple metrics")
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    seen = set()
    for i, row in enumerate(reader, 2):
        if None in row or any(row[c] is None for c in columns):
            raise ValueError(f"CSV row {i}: row does not match header width")
        values = {k: (row[c] or "").strip() for k, c in lookup.items()}
        # Studio aggregate rows have no video ID. Do not silently count them.
        if not values["video_id"] and values["title"].lower() in {"", "total"}:
            continue
        if not values["video_id"] or not values["title"]:
            raise ValueError(f"CSV row {i}: video ID/title required")
        if values["video_id"] in seen:
            raise ValueError(f"CSV row {i}: duplicate video ID in export")
        seen.add(values["video_id"])
        values.update(
            platform=platform,
            creator=creator,
            source="owner_export",
            observed_at=observed,
            format=format_name.lower(),
            views_basis=views_basis.lower(),
            evidence_ref=evidence,
        )
        try:
            values["published_at"] = timestamp(values["published_at"]).isoformat()
            if timestamp(values["published_at"]) > timestamp(observed):
                raise ValueError("publication after observation")
            if number(values["views"]) is None:
                raise ValueError("views required")
            for k in ("likes", "comments", "shares", "follows"):
                number(values.get(k, ""))
            for k in ("average_percent_viewed", "stayed_to_watch", "duration_seconds"):
                n = number(values.get(k, ""), integer=False)
                if n is not None and k == "stayed_to_watch" and n > 100:
                    raise ValueError("stayed_to_watch must be between zero and 100")
                if n is not None and k == "duration_seconds" and not 0 < n <= 86400:
                    raise ValueError("duration_seconds must be positive and <= 86400")
            if not values.get("url"):
                if platform == "youtube":
                    # Build only an HTTPS URL for a simple video identifier.
                    if (
                        not values["video_id"].isascii()
                        or not values["video_id"].replace("-", "").replace("_", "").isalnum()
                    ):
                        raise ValueError("invalid video ID")
                    values["url"] = "https://www.youtube.com/watch?v=" + values["video_id"]
                else:
                    raise ValueError("TikTok export requires video URL")
            validate_link(platform, values["url"])
        except ValueError as exc:
            raise ValueError(f"CSV row {i}: {exc}") from None
        writer.writerow(values)
    return output.getvalue()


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


def youtube_discover(
    query: str,
    key: str,
    after: str,
    *,
    limit: int = 25,
    before: str | None = None,
    region: str = "US",
    language: str = "en",
    order: str = "relevance",
) -> dict:
    """One search request + one metadata request; return source metrics unchanged, no persistence."""
    if not key or not query.strip() or not 1 <= limit <= 50:
        raise ValueError("provide an API key, query and limit 1–50")
    start = timestamp(after)
    end = timestamp(before) if before else None
    if end and end <= start:
        raise ValueError("before must be after after")
    if len(region) != 2 or not region.isascii() or not region.isalpha():
        raise ValueError("region must be an ISO two-letter code")
    if len(language) not in (2, 3) or not language.isascii() or not language.isalpha():
        raise ValueError("language must be an alphabetic language code")
    if order not in {"relevance", "date", "viewCount"}:
        raise ValueError("unsupported search order")
    after = start.isoformat().replace("+00:00", "Z")
    optional = {"publishedBefore": end.isoformat().replace("+00:00", "Z")} if end else {}
    search = youtube_request(
        "search",
        {
            "part": "snippet",
            "type": "video",
            "q": query,
            "publishedAfter": after,
            "regionCode": region.upper(),
            "relevanceLanguage": language.lower(),
            "videoDuration": "short",
            "maxResults": limit,
            "order": order,
            **optional,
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
    report.add_argument("--windows", help="comma-separated age:tolerance pairs, e.g. 24:2,72:4")
    report.add_argument("--markdown", action="store_true")
    report.add_argument("--platform", choices=sorted(HOSTS))
    report.add_argument("--format")
    report.add_argument("--creator")
    report.add_argument("--hook")
    report.add_argument("--source", choices=sorted(SOURCES))
    report.add_argument("--views-basis")
    commands.add_parser("template")
    import_owner = commands.add_parser("import-owner")
    import_owner.add_argument("csv", type=Path)
    import_owner.add_argument("--platform", choices=sorted(HOSTS), required=True)
    import_owner.add_argument("--creator", required=True)
    import_owner.add_argument("--observed-at", required=True)
    import_owner.add_argument("--format", required=True)
    import_owner.add_argument("--views-basis", required=True)
    import_owner.add_argument("--mapping", type=Path)
    import_owner.add_argument("--confirm-owner-export", action="store_true", required=True)
    import_owner.add_argument(
        "--confirm-cumulative",
        action="store_true",
        required=True,
        help="Confirm counts and percentages are from publication through observed-at",
    )
    discover = commands.add_parser("youtube-discover")
    discover.add_argument("query")
    discover.add_argument("--after", required=True)
    discover.add_argument("--limit", type=int, default=25)
    discover.add_argument("--before")
    discover.add_argument("--region", default="US")
    discover.add_argument("--language", default="en")
    discover.add_argument("--order", choices=("relevance", "date", "viewCount"), default="relevance")
    args = parser.parse_args(argv)
    try:
        if args.command == "template":
            print(",".join(COLUMNS))
            return 0
        if args.command == "import-owner":
            mapping = json.loads(args.mapping.read_text()) if args.mapping else None
            print(
                normalize_owner_export(
                    args.csv,
                    platform=args.platform,
                    creator=args.creator,
                    observed_at=args.observed_at,
                    format_name=args.format,
                    views_basis=args.views_basis,
                    mapping=mapping,
                ),
                end="",
            )
            return 0
        if args.command == "report":
            rows = load_csv(args.csv)
            filters = {
                "platform": args.platform,
                "format": args.format,
                "creator": args.creator,
                "hook": args.hook,
                "source": args.source,
                "views_basis": args.views_basis,
            }
            rows = [
                r
                for r in rows
                if all(
                    v is None or getattr(r, k).casefold() == v.casefold() for k, v in filters.items()
                )
            ]
            if args.windows:
                windows = []
                for item in args.windows.split(","):
                    a, b = item.split(":")
                    windows.append((float(a), float(b)))
                if not 1 <= len(windows) <= 10 or len(set(windows)) != len(windows):
                    raise ValueError("select 1–10 distinct age:tolerance windows")
                reports = [analyze(rows, a, b) for a, b in windows]
                if args.markdown:
                    print("\n".join(markdown(r) for r in reports))
                    return 0
                result = {
                    "reports": reports,
                    "filters": {k: v for k, v in filters.items() if v is not None},
                }
            else:
                result = analyze(rows, args.age, args.tolerance)
                if args.markdown:
                    print(markdown(result), end="")
                    return 0
        else:
            key = os.environ.get("YOUTUBE_API_KEY", "")
            result = youtube_discover(
                args.query,
                key,
                args.after,
                limit=args.limit,
                before=args.before,
                region=args.region,
                language=args.language,
                order=args.order,
            )
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
