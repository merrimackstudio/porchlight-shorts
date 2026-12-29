"""Offline editorial planning and deterministic pre-render review."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Character(Contract):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,39}$")
    objective: str = Field(min_length=3, max_length=300)
    voice_key: str = Field(min_length=1, max_length=80)
    speech_style: str = Field(min_length=3, max_length=240)
    words_per_minute: float = Field(default=155, ge=80, le=240)


class Action(Contract):
    actor: str
    verb: str = Field(min_length=1, max_length=80)
    prop: str | None = None
    minimum_seconds: float = Field(gt=0, le=30)
    capability: Literal["ready", "needs_asset", "needs_motion"]
    contact: bool = False


class Beat(Contract):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,39}$")
    kind: Literal["hook", "setup", "escalation", "reveal", "payoff", "cliffhanger"]
    duration_seconds: float = Field(gt=0, le=30)
    location: str = Field(min_length=1, max_length=80)
    visible: list[str] = Field(min_length=1)
    speaker: str | None = None
    line: str = Field(default="", max_length=600)
    visual: str = Field(min_length=5, max_length=400)
    cause: list[str] = Field(default_factory=list)
    changes: str = Field(min_length=3, max_length=300)
    stakes_level: int = Field(ge=0, le=5)
    opens: list[str] = Field(default_factory=list)
    closes: list[str] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    introduces: list[str] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    pause_seconds: float = Field(default=0.15, ge=0, le=5)
    action_timing: Literal["parallel", "sequential"] = "parallel"

    @model_validator(mode="after")
    def dialogue_pair(self):
        if bool(self.line) != bool(self.speaker):
            raise ValueError("spoken line and speaker must be supplied together")
        return self


class Plan(Contract):
    schema_version: Literal[1] = 1
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")
    title: str = Field(min_length=3, max_length=100)
    format: Literal["drama", "comedy", "mystery", "other"]
    premise: str = Field(min_length=10, max_length=400)
    stakes: str = Field(min_length=5, max_length=300)
    outcome: str = Field(min_length=5, max_length=300)
    locations: list[str] = Field(min_length=1, max_length=40)
    props: list[str] = Field(default_factory=list, max_length=120)
    characters: list[Character] = Field(min_length=1, max_length=24)
    initial_facts: list[str] = Field(default_factory=list)
    beats: list[Beat] = Field(min_length=4, max_length=40)
    target_seconds: float = Field(ge=10, le=180)
    narrator_wpm: float = Field(default=155, ge=80, le=240)
    series: str | None = None
    part: int = Field(default=1, ge=1, le=2)
    incoming_questions: list[str] = Field(default_factory=list)
    final_part: bool = True

    @model_validator(mode="after")
    def series_contract(self):
        if (self.part == 2 or not self.final_part or self.incoming_questions) and not self.series:
            raise ValueError("paired episodes require a series")
        if self.part == 2 and (not self.final_part or not self.incoming_questions):
            raise ValueError("part two requires previous questions and must finish the story")
        if self.part == 1 and self.incoming_questions:
            raise ValueError("part one cannot declare previous questions")
        return self


def read_plan(path: Path) -> Plan:
    return Plan.model_validate_json(path.read_text(encoding="utf-8"))


def words(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)?", normalized, flags=re.UNICODE)


def signature(plan: Plan) -> str:
    # Hash plot and lines, not the filename, title or punctuation.
    value = " ".join(words(" ".join([plan.premise, plan.outcome] + [b.line for b in plan.beats])))
    return hashlib.sha256(value.encode()).hexdigest()


def shingles(value: str) -> set[tuple[str, ...]]:
    tokens = words(value)
    return {tuple(tokens[i : i + 3]) for i in range(max(0, len(tokens) - 2))}


def overlap(left: Plan, right: Plan) -> float:
    def material(p):
        return shingles(" ".join([p.premise, p.outcome] + [b.line for b in p.beats]))

    a, b = material(left), material(right)
    return len(a & b) / len(a | b) if a or b else 0.0


def audit(plan: Plan, slate: list[Plan] | None = None, previous: Plan | None = None) -> dict:
    issues = []
    timing = []

    def finding(level, code, message, beat=None):
        issues.append(dict(level=level, code=code, message=message, beat=beat))

    def error(code, message, beat=None):
        finding("blocker", code, message, beat)

    def review(code, message, beat=None):
        finding("review", code, message, beat)

    chars = {c.id: c for c in plan.characters}
    if len(chars) != len(plan.characters) or "narrator" in chars:
        error("cast_identity", "Character IDs must be unique and cannot be narrator.")
    if (
        len(set(plan.locations)) != len(plan.locations)
        or len(set(plan.props)) != len(plan.props)
        or not all(x.strip() for x in plan.locations + plan.props)
    ):
        error("asset_identity", "Locations and props must be uniquely named.")
    voice_to_cast = {}
    for c in plan.characters:
        if c.voice_key in voice_to_cast:
            review("voice_collision", f"{c.id} and {voice_to_cast[c.voice_key]} share a voice.")
        voice_to_cast[c.voice_key] = c.id
    if len({c.speech_style.casefold() for c in plan.characters}) != len(plan.characters):
        review("voice_style", "Distinguish character speech styles and objectives.")
    if len({c.objective.casefold() for c in plan.characters}) != len(plan.characters):
        review("same_objective", "Different characters have identical objectives.")
    if plan.beats[0].kind != "hook":
        error("first_hook", "The opening beat must be the hook.")
    if any(b.kind == "hook" for b in plan.beats[1:]):
        review("repeat_hook", "Do not restart the hook midway unless the story earns it.")

    facts = set(plan.initial_facts)
    unresolved = set(plan.incoming_questions)
    asked = set(unresolved)
    seen = set()
    elapsed = 0.0
    peak = 0
    for i, b in enumerate(plan.beats):
        if b.id in seen:
            error("duplicate_beat", "Beat IDs must be unique.", b.id)
        if i and not b.cause:
            error("missing_cause", "Connect this beat to an earlier cause.", b.id)
        if set(b.cause) - seen or b.id in b.cause:
            error("bad_cause", "Cause must refer to earlier beats only.", b.id)
        if set(b.requires) - facts:
            error("continuity", "A required story fact has not yet been established.", b.id)
        if set(b.closes) - unresolved:
            error("unearned_payoff", "Payoff closes a question that was not open.", b.id)
        if set(b.opens) & (asked | set(b.closes)) or len(set(b.opens)) != len(b.opens):
            error(
                "question_reuse",
                "Each open question must be unique and not close in the same beat.",
                b.id,
            )
        unresolved.difference_update(b.closes)
        unresolved.update(b.opens)
        asked.update(b.opens)
        facts.update(b.introduces)
        seen.add(b.id)
        if (
            b.location not in plan.locations
            or set(b.visible) - chars.keys()
            or len(set(b.visible)) != len(b.visible)
        ):
            error("unknown_scene_asset", "Location or visible character is undeclared.", b.id)
        if (
            b.speaker
            and b.speaker != "narrator"
            and (b.speaker not in b.visible or b.speaker not in chars)
        ):
            error("invisible_speaker", "Dialogue speaker must be visible or narrator.", b.id)
        if not b.actions:
            review(
                "static_beat",
                "Show a specific character or prop action, not only an illustration.",
                b.id,
            )
        for a in b.actions:
            if a.actor not in b.visible or (a.prop is not None and a.prop not in plan.props):
                error("action_asset", "Action actor/prop must be visible and declared.", b.id)
            if a.contact and not a.prop:
                error("contact_target", "Contact action needs a named prop target.", b.id)
            if a.capability != "ready":
                error("action_not_ready", f"{a.verb} requires {a.capability} before rendering.", b.id)
        if b.kind == "escalation" and b.stakes_level <= peak:
            review("flat_escalation", "Escalation does not increase the character's pressure.", b.id)
        peak = max(peak, b.stakes_level)
        wpm = chars[b.speaker].words_per_minute if b.speaker in chars else plan.narrator_wpm
        speech = len(words(b.line)) * 60 / wpm
        action_durations = [a.minimum_seconds for a in b.actions]
        action = (
            sum(action_durations)
            if b.action_timing == "sequential"
            else max(action_durations, default=0)
        )
        demand = max(speech, action) + b.pause_seconds
        timing.append(
            dict(
                beat=b.id,
                start=round(elapsed, 3),
                duration=b.duration_seconds,
                speech_seconds=round(speech, 3),
                action_seconds=round(action, 3),
                required_seconds=round(demand, 3),
            )
        )
        if demand > b.duration_seconds + 1e-6:
            error("timing_overflow", "Speech/action budget exceeds planned duration.", b.id)
        if i == 0 and speech > 2:
            error("hook_late", "Estimated spoken hook exceeds two seconds.", b.id)
        if i == 0 and (b.duration_seconds > 2 or not b.visual.strip()):
            review(
                "hook_visual",
                "Confirm the opening visual communicates the conflict within two seconds.",
                b.id,
            )
        elapsed += b.duration_seconds
    if abs(elapsed - plan.target_seconds) > 0.5:
        error("runtime_mismatch", "Beat allocation differs from target runtime by over half a second.")
    if not any(b.kind == "escalation" for b in plan.beats):
        review("no_escalation", "Provide a causal escalation of stakes.")
    if peak <= plan.beats[0].stakes_level:
        review("pressure_curve", "Pressure never increases beyond the opening beat.")
    if not asked:
        review("missing_question", "Declare the specific question the story opens and later answers.")
    if plan.final_part:
        if plan.beats[-1].kind != "payoff":
            error("missing_payoff", "Final episode must end with a payoff.")
        if unresolved:
            error("unresolved_questions", "Final episode leaves declared questions unresolved.")
    else:
        if plan.beats[-1].kind != "cliffhanger" or not unresolved:
            error(
                "missing_cliffhanger", "Part one must leave a specific question for its next episode."
            )
    if plan.part == 1 and previous is not None:
        error("unexpected_previous", "Only part two may declare a previous episode.")
    if plan.part == 2:
        if previous is None:
            error("previous_required", "Supply part one to check part two's payoff.")
        else:
            previous_result = audit(previous)
            if previous_result["status"] == "blocked":
                error("previous_blocked", "Part one fails its structural gate.")
            if previous.series != plan.series or previous.part != 1 or previous.final_part:
                error("wrong_previous", "Previous plan is not the matching part one.")
            if set(previous_result["open_questions"]) != set(plan.incoming_questions):
                error(
                    "series_questions", "Part two must inherit exactly the questions left by part one."
                )
            if set(previous_result["established_facts"]) - set(plan.initial_facts):
                error("series_continuity", "Part two must retain established part-one facts.")
            previous_cast = {c.id: c.voice_key for c in previous.characters}
            if any(
                c.id in previous_cast and previous_cast[c.id] != c.voice_key for c in plan.characters
            ):
                error("series_voice", "Returning characters must keep the same voice.")
    duplicate_matches = []
    for old in slate or []:
        if old.slug == plan.slug:
            error("duplicate_slug", f"Slate already contains slug {old.slug}.")
        similarity = overlap(plan, old)
        if signature(plan) == signature(old):
            error("exact_duplicate", f"Exact normalized story duplicate of {old.slug}.")
            duplicate_matches.append(dict(slug=old.slug, similarity=1.0))
        elif similarity >= 0.35:
            review("possible_duplicate", f"Review overlap with {old.slug}.")
            duplicate_matches.append(dict(slug=old.slug, similarity=round(similarity, 3)))
    status = "blocked" if any(i["level"] == "blocker" for i in issues) else "editor_review"
    return dict(
        slug=plan.slug,
        status=status,
        fingerprint=signature(plan),
        runtime_seconds=round(elapsed, 3),
        beat_timing=timing,
        issues=issues,
        open_questions=sorted(unresolved),
        established_facts=sorted(facts),
        duplicate_matches=duplicate_matches,
        human_review=[
            "Does the first visible action establish a concrete conflict, not just a generic phrase?",
            "Do actions cause later events, increase stakes, and create an earned reversal?",
            "Read dialogue aloud: distinguish voices, avoid forced slang, and verify emotional reactions.",
            "Verify contact, collision, path, prop and scene continuity in actual animation.",
            "Check the setup and payoff are satisfying independently of an engagement metric.",
            "Compare premise and distinctive visual beats against the private slate; lexical overlap is not proof.",
            "Measure actual recorded speech and full render; estimates cannot verify timing or audience retention.",
        ],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("schema", help="Print the versioned JSON input schema")
    board = sub.add_parser("animatic", help="Emit a timed review board before voice/render")
    board.add_argument("plan", type=Path)
    board.add_argument("--slate", type=Path, action="append", default=[])
    board.add_argument("--previous", type=Path)
    check = sub.add_parser("check", help="Review an original local story plan before rendering")
    check.add_argument("plan", type=Path)
    check.add_argument("--slate", type=Path, action="append", default=[])
    check.add_argument("--previous", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "schema":
            print(json.dumps(Plan.model_json_schema(), indent=2))
            return 0
        plan = read_plan(args.plan)
        result = audit(
            plan,
            [read_plan(p) for p in args.slate],
            read_plan(args.previous) if args.previous else None,
        )
        if args.command == "animatic":
            result["animatic"] = [
                dict(
                    **timing,
                    location=beat.location,
                    visible=beat.visible,
                    visual=beat.visual,
                    line=beat.line,
                    speaker=beat.speaker,
                    actions=[a.model_dump() for a in beat.actions],
                    cause=beat.cause,
                    change=beat.changes,
                    review="Verify the actual action, shot continuity and emotional reaction.",
                )
                for beat, timing in zip(plan.beats, result["beat_timing"], strict=True)
            ]
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 2 if result["status"] == "blocked" else 0
    except (OSError, ValueError, ValidationError) as exc:
        print(f"Invalid story plan: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
