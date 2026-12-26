"""Seed selection. Match themes, never copy another video's title or script."""

import os
import re
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher

import requests

from .models import Seed, dump, read


def normalize(text):
    return " ".join(re.findall("[a-z0-9]+", text.lower()))


def similar(x, y):
    a, b = normalize(x), normalize(y)
    return a == b or SequenceMatcher(None, a, b, autojunk=False).ratio() > 0.81


def signals(cfg):
    path = cfg.seeds / "trends.txt"
    local = (
        [
            normalize(s)
            for s in path.read_text().splitlines()
            if s.strip() and not s.lstrip().startswith("#")
        ]
        if path.exists()
        else []
    )
    if cfg.trends == "local":
        return local
    key = os.getenv("YOUTUBE_API_KEY")
    if not key:
        raise ValueError("YouTube trend mode needs YOUTUBE_API_KEY")
    since = datetime.now(UTC) - timedelta(days=14)
    r = requests.get(
        "https://www.googleapis.com/youtube/v3/search",
        headers={"X-Goog-Api-Key": key},
        params={
            "part": "snippet",
            "type": "video",
            "q": "Roblox town roleplay",
            "order": "viewCount",
            "videoDuration": "short",
            "maxResults": 25,
            "publishedAfter": since.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "relevanceLanguage": "en",
            "regionCode": "US",
        },
        timeout=20,
    )
    r.raise_for_status()
    # Only choose between creator-authored topics. Discard API metadata immediately.
    return [normalize(x["snippet"]["title"]) for x in r.json()["items"]] + local


def notes(cfg):
    path = cfg.state / "editor.json"
    return read(path) if path.exists() else {}


def choose(cfg, previous, slug=None, dry=False):
    candidates = []
    for file in sorted(cfg.seeds.glob("*.json")):
        s = Seed.model_validate(read(file))
        if slug and slug != s.slug:
            continue
        if not s.story and cfg.script_engine != "ollama":
            continue
        if any(old["slug"] == s.slug or similar(s.idea, old["idea"]) for old in previous):
            continue
        candidates.append(s)
    if not candidates:
        raise ValueError("No fresh eligible story. Add a new idea or enable local writing.")
    trend = signals(cfg.model_copy(update={"trends": "local"})) if dry else signals(cfg)
    preferred = normalize(notes(cfg).get("topic", ""))

    def match(s):
        words = {normalize(t) for t in s.tags}
        return (
            bool(preferred and any(t in preferred for t in words)),
            next(
                (
                    len(trend) - i
                    for i, x in enumerate(trend)
                    if any(f" {t} " in f" {x} " for t in words)
                ),
                0,
            ),
        )

    return max(candidates, key=match)


def discover(ctx):
    dump(ctx.dir / "topic.json", ctx.seed)
