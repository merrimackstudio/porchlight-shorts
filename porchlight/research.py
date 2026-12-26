"""Match original stories to a local reference library and flag unsupported claims."""

from datetime import UTC, datetime

from .models import Source, dump, read
from .topics import normalize


def references(folder, seed):
    corpus = folder / "world" / "references.json"
    topics = {normalize(tag) for tag in seed.tags}
    found = []
    if corpus.exists():
        for entry in read(corpus):
            if topics.intersection(map(normalize, entry["tags"])):
                found.append(Source.model_validate(entry["source"]))
    by_url = {s.url: s for s in found + seed.sources}
    return [s.model_dump() for s in by_url.values()]


def investigate(ctx):
    seed = ctx.seed
    cast = read(ctx.cfg.seeds / "world" / "cast.json")
    sources = references(ctx.cfg.seeds, seed)
    if not sources:
        raise ValueError("Attach source notes to the story brief")
    if ctx.cfg.trends == "youtube":
        sources.append(
            {
                "url": "https://www.youtube.com/results?search_query=Roblox+town+roleplay",
                "note": "Theme discovery via Data API search over the last 14 days. Short duration results include other formats.",
                "supports": [],
            }
        )
    missing = [c for c in seed.claims if not any(c in s["supports"] for s in sources)]
    if missing:
        raise ValueError("Missing a source for a declared real-world claim")
    # Identify related stories for a human continuity check. No model input from YouTube.
    related = []
    for path in (ctx.cfg.state / "jobs").glob("*/topic.json"):
        if path.parent.resolve() == ctx.dir.resolve():
            continue
        past = read(path)
        shared = sorted(set(seed.tags) & set(past["tags"]))
        if shared:
            related.append({"slug": past["slug"], "shared": shared, "continuity": past["continuity"]})
    dump(
        ctx.dir / "research.json",
        dict(
            fiction=True,
            idea=seed.idea,
            continuity=seed.continuity,
            world=cast,
            sources=sources,
            claims=seed.claims,
            related=related,
            assembled_utc=datetime.now(UTC).isoformat(),
            review=[
                "Verify each real-world claim against the cited source.",
                "Check character continuity and visual payoff.",
                "Confirm commercial rights and attribution for every asset.",
            ],
        ),
    )
