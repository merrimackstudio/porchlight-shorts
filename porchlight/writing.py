"""Editorial scripts and optional structured local generation."""

import requests

from .models import Story, dump, read
from .storyboard import SHOTS
from .topics import similar


def compose(ctx):
    if ctx.cfg.script_engine == "editor":
        story = ctx.seed.story
        if not story:
            raise ValueError("This seed requires Ollama or an edited script")
    else:
        r = read(ctx.dir / "research.json")
        brief = {k: r[k] for k in ("idea", "continuity", "world", "claims")}
        prompt = f"""Write a fresh English fictional first-person vertical town roleplay story.
        Follow this original brief {brief}. Keep continuity with these related stories while changing the plot and payoff: {r.get("related", [])[-4:]}. Use a natural hook with three to five words.
        Use 7 to 12 beats, 45 to 80 words total. One speakable line of 2 to 11 words per shot.
        Give viewers a mystery, a visible clue and an earned reveal. No invented factual claims.
        Spell out numbers and use common spoken words. Use 'my brother' rather than names.
        No copied characters, lyrics, brand names, hashtags, engagement bait or requests for parts.
        Use only these physical scenes and match what is visible precisely: {SHOTS}.
        Optionally assign motion_action (idle, react, reach, wave, crouch, search, worry, point, relief, listen) and motion_intensity (0–1.2) to match visible acting. Prefer anticipation and distinct reactions, not random movement.
        Optional speaker field: narrator (default), mira, pip, nova, father or mother. Actual dialogue only: mira in tip/portrait, either in exchange/siblings; nova in mailbox_open/ring_rescue, nova or father in fair_arrival/ring_return, father or mother in proposal; nova in bus_stop/town_search, nova or mira in town_ask/town_point, nova or pip in town_reunion. Other speech is narration. Preserve character continuity.
        A note is at most 14 characters. For knock allow 1.2 seconds of tail. Other tails 0.1 to 0.45.
        Honor the creator's latest direction where compatible: {ctx.direction}.
        Return only the story as JSON."""
        res = requests.post(
            "http://127.0.0.1:11434/api/generate",
            json={
                "model": ctx.cfg.model,
                "prompt": prompt,
                "format": Story.model_json_schema(),
                "think": False,
                "stream": False,
                "keep_alive": 0,
                "options": {"temperature": 0.66},
            },
            timeout=(5, 300),
        )
        res.raise_for_status()
        story = Story.model_validate_json(res.json()["response"])
    for path in (ctx.cfg.state / "jobs").glob("*/script.json"):
        if path.parent.resolve() == ctx.dir.resolve():
            continue
        prev = Story.model_validate(read(path))
        if similar(prev.beats[0].line, story.beats[0].line):
            raise ValueError("Hook too similar to another episode")
        if similar(" ".join(b.line for b in prev.beats), " ".join(b.line for b in story.beats)):
            raise ValueError("Script too similar to another episode")
        if [b.shot for b in prev.beats] == [b.shot for b in story.beats]:
            raise ValueError("Change the staging and sequence before making another episode")
    dump(ctx.dir / "script.json", story)
