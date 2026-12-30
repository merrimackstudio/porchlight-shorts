"""Offline, deterministic editorial preflight for two-part original short stories.

This is an editorial rubric, not a model of viewer behaviour or a virality predictor.
No network, paid service, publication, or collection of third-party story text occurs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCHEMA = "plotroar-story-intelligence-v1"
DURATION_MS = 60000
MAX_HOOK_MS = 2000
PLOT_FIELDS = ("setting", "conflict", "mechanism", "twist", "payoff")
ALLOWED_INSIGHT_RIGHTS = {"owned", "licensed", "user_supplied", "public_abstract_observation"}
WEIGHTS = {
    "hook": 15,
    "causality": 15,
    "escalation": 12,
    "payoff": 13,
    "dialogue": 10,
    "pacing": 12,
    "visuals": 8,
    "originality": 10,
    "release_integrity": 5,
}
WORD_RE = re.compile("[^\\W_]+(?:['’\\-][^\\W_]+)*", re.UNICODE)
STOP = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "for",
    "from",
    "had",
    "has",
    "he",
    "her",
    "his",
    "i",
    "in",
    "is",
    "it",
    "my",
    "of",
    "on",
    "or",
    "our",
    "she",
    "that",
    "the",
    "their",
    "they",
    "this",
    "to",
    "was",
    "were",
    "when",
    "with",
    "you",
    "town",
}


def words(value: str) -> list[str]:
    """Unicode word tokens; contractions and hyphenated words count as one."""
    return WORD_RE.findall(unicodedata.normalize("NFKC", str(value)))


def normalized(value: Any) -> str:
    return " ".join((w.casefold().replace("’", "'") for w in words(str(value))))


def _tokens(value: Any) -> set[str]:
    return set(normalized(value).split()) - STOP


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _array(value: Any) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _integer(value: Any) -> bool:
    return isinstance(value, int) and (not isinstance(value, bool))


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and (not isinstance(value, bool)) and math.isfinite(value)


def _issue(code: str, message: str, *, path: str = "") -> dict[str, str]:
    return {"code": code, "message": message, "path": path}


def _date(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be ISO-8601 text")
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None or d.utcoffset() is None:
        raise ValueError("timestamp needs explicit UTC offset")
    return d


def release_caption(slot: Mapping[str, Any] | None) -> str | None:
    """Return accurate local Part 2 slot caption only for a confirmed, aware slot.

    No wall-clock assumptions: caller supplies its actual approved schedule and platform.
    The timezone label is calculated for the date, including DST, not hardcoded.
    """
    if slot is None or slot.get("confirmed") is not True:
        return None
    if not _nonempty(slot.get("platform")) or not _nonempty(slot.get("tz")):
        raise ValueError("confirmed release requires platform and IANA timezone")
    d = _date(slot.get("at"))
    if slot.get("part1_at") is not None and d <= _date(slot["part1_at"]):
        raise ValueError("Part 2 must follow Part 1")
    try:
        local = d.astimezone(ZoneInfo(slot["tz"]))
    except (KeyError, ZoneInfoNotFoundError) as exc:
        raise ValueError("invalid IANA timezone") from exc
    return f"Part 2: {local.strftime('%a %b')} {local.day}, {local.year} · {local.strftime('%I:%M %p').lstrip('0')} {local.tzname()} ({slot['platform']})"


def canonical_plot(plot: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple((normalized(plot.get(f, "")) for f in PLOT_FIELDS))


def plot_fingerprint(plot: Mapping[str, Any]) -> str:
    """Exact normalized structured plot fingerprint (not title or wording only)."""
    return hashlib.sha256(
        json.dumps(canonical_plot(plot), ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def plot_similarity(left: Mapping[str, Any], right: Mapping[str, Any]) -> float:
    """Weighted Jaccard comparison of five explicit editorial plot fields.

    Mechanism, twist and payoff weigh more than shared setting; lexical screening is
    imperfect and never guarantees originality. No remote embeddings are required.
    """
    weights = (0.1, 0.15, 0.25, 0.25, 0.25)
    total = 0.0
    for key, weight in zip(PLOT_FIELDS, weights):
        a, b = (_tokens(left.get(key, "")), _tokens(right.get(key, "")))
        if a or b:
            total += weight * len(a & b) / len(a | b)
    return round(total, 4)


def compare_history(candidate: Mapping[str, Any], history: Sequence[Mapping[str, Any]]) -> dict:
    """Screen all supplied entries, including rejected/drafted concepts, for reuse."""
    title = normalized(candidate.get("title", ""))
    plot = _map(candidate.get("plot"))
    canon = canonical_plot(plot)
    matches, malformed = ([], [])
    for index, raw in enumerate(history):
        item = _map(raw)
        old = _map(item.get("plot"))
        oldcanon = canonical_plot(old)
        if (
            _nonempty(candidate.get("id"))
            and item.get("id") == candidate.get("id")
            and item.get("revision_of_same_concept") is True
        ):
            continue
        if not all(oldcanon) or not _nonempty(item.get("title")):
            malformed.append(index)
            if _nonempty(item.get("title")) and title and title == normalized(item["title"]):
                matches.append(
                    {
                        "id": item.get("id", f"entry-{index}"),
                        "title": item["title"],
                        "similarity": 0.0,
                        "level": "duplicate",
                        "same_title": True,
                        "exact_plot": False,
                        "same_core": False,
                    }
                )
            continue
        sim = plot_similarity(plot, old)
        exact_plot = bool(all(canon) and canon == oldcanon)
        same_core = bool(all(canon[2:]) and canon[2:] == oldcanon[2:])
        same_title = bool(title and title == normalized(item["title"]))
        level = (
            "duplicate"
            if same_title or exact_plot or same_core or (sim >= 0.7)
            else "review"
            if sim >= 0.43
            else "distinct"
        )
        matches.append(
            {
                "id": item.get("id", f"entry-{index}"),
                "title": item["title"],
                "similarity": sim,
                "level": level,
                "same_title": same_title,
                "exact_plot": exact_plot,
                "same_core": same_core,
            }
        )
    return {
        "fingerprint": plot_fingerprint(plot),
        "screened": len(matches),
        "malformed_indexes": malformed,
        "nearest": sorted(matches, key=lambda x: (-x["similarity"], x["title"]))[:5],
        "duplicates": [x for x in matches if x["level"] == "duplicate"],
        "review": [x for x in matches if x["level"] == "review"],
        "history_complete": False,
        "limitation": "Lexical structured screen only; supply full history and review paraphrased similarity.",
    }


def validate_insights(insights: Sequence[Mapping[str, Any]], selected: Sequence[str]) -> dict:
    """Retain only explicitly approved abstract observations; no transcript or story recreation.

    Metrics are reported verbatim only when the caller supplied a measured numeric value,
    unit, supporting reference and an aware observation timestamp. No trend estimates.
    """
    approved, rejected, seen = ({}, [], set())
    for i, raw in enumerate(insights):
        x = _map(raw)
        ident = x.get("id")
        err = []
        if not _nonempty(ident) or ident in seen:
            err.append("missing_or_duplicate_id")
            if isinstance(ident, str):
                approved.pop(ident, None)
        if _nonempty(ident):
            seen.add(ident)
        if (
            x.get("approved") is not True
            or not isinstance(x.get("rights"), str)
            or x.get("rights") not in ALLOWED_INSIGHT_RIGHTS
        ):
            err.append("rights_or_approval_missing")
        if x.get("abstract_only") is not True or any(
            (
                k in x
                for k in (
                    "transcript",
                    "verbatim_text",
                    "story_text",
                    "script",
                    "lyrics",
                    "character_names",
                    "plot",
                )
            )
        ):
            err.append("not_abstract_only")
        if not _nonempty(x.get("lesson")) or not _nonempty(x.get("source_ref")):
            err.append("provenance_or_lesson_missing")
        try:
            observed = _date(x.get("observed_at"))
        except (ValueError, TypeError):
            observed = None
            err.append("observation_timestamp_missing")
        verified_metrics = []
        for metric in _array(x.get("metrics")):
            m = _map(metric)
            try:
                _date(m.get("observed_at"))
            except (ValueError, TypeError):
                err.append("metric_timestamp_missing")
                continue
            if (
                m.get("verified") is not True
                or not _num(m.get("value"))
                or m["value"] < 0
                or (not all((_nonempty(m.get(k)) for k in ("name", "unit", "source_ref"))))
            ):
                err.append("unverified_metric")
                continue
            verified_metrics.append(
                {k: m[k] for k in ("name", "unit", "value", "source_ref", "observed_at")}
            )
        if err:
            rejected.append({"index": i, "id": ident, "reasons": sorted(set(err))})
            continue
        approved[ident] = {
            "id": ident,
            "lesson": x["lesson"],
            "source_ref": x["source_ref"],
            "observed_at": observed.isoformat(),
            "rights": x["rights"],
            "metrics": verified_metrics,
        }
    selected_clean = [x for x in selected if isinstance(x, str)]
    if len(set(selected_clean)) != len(selected_clean):
        rejected.append({"id": "selected", "reasons": ["duplicate_insight_selection"]})
    return {
        "selected": [approved[x] for x in dict.fromkeys(selected_clean) if x in approved],
        "unavailable_selected": [x for x in selected_clean if x not in approved],
        "rejected": rejected,
        "approved_count": len(approved),
        "warning": "Observational abstract lessons only; supplied metrics are not predictions.",
    }


def _dialogue_lines(beat: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [_map(x) for x in _array(beat.get("dialogue"))]


def measure_spoken_ms(lines: Sequence[Mapping[str, Any]], roles: Mapping[str, Any]) -> int:
    """Estimated read duration with per-speaker wpm and explicit pause_ms.

    Not speech synthesis or audio alignment. Floor 120, ceiling 205 wpm protects budget.
    Invalid roles/pause values are separately rejected by the full gate.
    """
    duration = 0.0
    for line in lines:
        speaker = line.get("speaker")
        role = _map(roles.get(speaker, {})) if isinstance(speaker, str) else {}
        wpm = role.get("wpm", 165)
        wpm = wpm if _num(wpm) and 120 <= wpm <= 205 else 165
        pause = line.get("pause_ms", 0)
        pause = pause if _integer(pause) and pause >= 0 else 0
        duration += len(words(str(line.get("text", "")))) * 60000 / wpm + pause
    return math.ceil(duration)


def evaluate(
    candidate: Mapping[str, Any],
    *,
    history: Sequence[Mapping[str, Any]] = (),
    insights: Sequence[Mapping[str, Any]] = (),
    release_slot: Mapping[str, Any] | None = None,
    previous_ctas: Sequence[str] = (),
) -> dict:
    """Validate, score and explain a script candidate without external side effects.

    `verdict=ready_for_human_review` is only editorial structural readiness. It is not
    approval to record, publish, spend, or a promise of traffic. A failed gate wins over score.
    """
    errors: list[dict] = []
    warnings: list[dict] = []
    score = {k: 0 for k in WEIGHTS}

    def err(c, m, p=""):
        errors.append(_issue(c, m, path=p))

    def warn(c, m, p=""):
        warnings.append(_issue(c, m, path=p))

    if not _nonempty(candidate.get("title")) or not _nonempty(candidate.get("id")):
        err("identity", "Candidate needs a stable ID and title.")
    if candidate.get("original_fiction") is not True or candidate.get("rights_confirmed") is not True:
        err("rights", "Explicit original fiction and rights confirmation needed.")
    plot = _map(candidate.get("plot"))
    if not all((_nonempty(plot.get(f)) and len(_tokens(plot[f])) >= 2 for f in PLOT_FIELDS)):
        err(
            "plot_signature",
            "Supply meaningful independent setting, conflict, mechanism, twist and payoff fields.",
            "plot",
        )
    comparison = compare_history(candidate, history)
    if comparison["duplicates"]:
        err(
            "duplicate_plot",
            "Prior title or core plot is duplicate/near-duplicate; revise mechanism, twist and payoff.",
            "plot",
        )
    if comparison["review"]:
        warn("similar_plot", "Review possible prior-plot similarity before production.", "plot")
    if comparison["malformed_indexes"]:
        warn("history_incomplete", "Malformed historical entries were not compared.", "history")
    if not comparison["screened"]:
        warn(
            "history_missing",
            "No usable history was supplied; originality not independently established.",
            "history",
        )
    score["originality"] = (
        0
        if comparison["duplicates"]
        else 4
        if not comparison["screened"]
        else 6
        if comparison["review"] or comparison["malformed_indexes"]
        else 10
    )
    evidence = validate_insights(insights, _array(candidate.get("insight_ids")))
    if len(_array(candidate.get("insight_ids"))) != len(
        [x for x in _array(candidate.get("insight_ids")) if isinstance(x, str)]
    ):
        err("insight_ids", "Selected insight IDs must be strings.", "insight_ids")
    applications = _map(candidate.get("insight_applications"))
    evidence["comparison"] = []
    for selected in evidence["selected"]:
        application = applications.get(selected["id"])
        if (
            not _nonempty(application)
            or len(words(application)) < 6
            or normalized(application) == normalized(selected["lesson"])
        ):
            err(
                "insight_application",
                "Each selected lesson needs a distinct original implementation explanation, not copied wording.",
                "insight_applications",
            )
        else:
            evidence["comparison"].append(
                {
                    "id": selected["id"],
                    "abstract_lesson": selected["lesson"],
                    "original_application": application,
                }
            )
    if evidence["unavailable_selected"]:
        err(
            "unapproved_insight",
            "Selected abstract insight has missing rights, provenance, or measured evidence.",
            "insight_ids",
        )
    if evidence["rejected"]:
        warn("insights_rejected", "Unapproved/raw/unverified insight records excluded.", "insights")
    if candidate.get("trend_claims"):
        err(
            "trend_claims",
            "Do not claim popularity/virality from an editorial score; report verified supplied metrics separately.",
            "trend_claims",
        )
    hook = _map(candidate.get("hook"))
    hook_req = ["visible_object", "observable_action", "visible_consequence", "visual_question"]
    hook_checks = [
        hook.get("silent_visual") is True,
        _integer(hook.get("start_ms")) and hook["start_ms"] == 0,
        _integer(hook.get("end_ms")) and 0 < hook["end_ms"] <= MAX_HOOK_MS,
        all((_nonempty(hook.get(k)) for k in hook_req)),
    ]
    score["hook"] = round(WEIGHTS["hook"] * sum(hook_checks) / len(hook_checks))
    if not all(hook_checks):
        err(
            "silent_hook",
            "First 0–2 seconds needs a silent legible object, visible action/consequence and question.",
            "hook",
        )
    roles = _map(candidate.get("roles"))
    profiles = []
    for name, raw in roles.items():
        r = _map(raw)
        if (
            not _nonempty(name)
            or not _nonempty(r.get("voice_profile"))
            or (not _nonempty(r.get("motivation")))
            or (not _num(r.get("wpm")))
            or (not 120 <= r["wpm"] <= 205)
        ):
            err(
                "role",
                "Each speaker needs distinct voice direction, motivation and 120–205 wpm.",
                f"roles.{name}",
            )
        profiles.append(normalized(r.get("voice_profile", "")))
    if len(roles) < 2 or len(set(profiles)) != len(profiles) or "" in profiles:
        err("distinct_roles", "At least two different character-specific voices are required.", "roles")
    episodes = [_map(x) for x in _array(candidate.get("episodes"))]
    if len(episodes) != 2 or [x.get("part") for x in episodes] != [1, 2]:
        err("two_parts", "Exactly two ordered parts are required.", "episodes")
    elif (
        not all((_nonempty(_map(episodes[1].get("hook")).get(k)) for k in hook_req))
        or _map(episodes[1].get("hook")).get("silent_visual") is not True
    ):
        err(
            "second_silent_hook",
            "Part 2 also needs an explicit silent visual object, action, consequence and question.",
            "episodes[1].hook",
        )
        score["hook"] = min(score["hook"], 8)
    all_beats = []
    all_ids = set()
    line_count = valid_lines = beat_count = valid_links = visual_ok = pace_ok = 0
    stakes = []
    payoff_links = []
    setups = set()
    questions = set()
    resolved = set()
    twists = 0
    metrics = []
    open_question = None
    used_speakers = Counter()
    openings = Counter()
    cta_history = {normalized(x) for x in previous_ctas}
    for ep_no, ep in enumerate(episodes, 1):
        pp = f"episodes[{ep_no - 1}]"
        beats = [_map(x) for x in _array(ep.get("beats"))]
        cursor = 0
        spoken = total_words = 0
        if len(beats) < 5:
            err("beat_density", "At least five meaningful visual beats per part.", pp)
        for index, b in enumerate(beats):
            bp = f"{pp}.beats[{index}]"
            beat_count += 1
            ident = b.get("id")
            kind = b.get("kind")
            if not _nonempty(ident) or ident in all_ids:
                err("beat_id", "Beat ID must be non-empty and unique across both parts.", bp)
                ident = f"invalid-{ep_no}-{index}"
            start, end = (b.get("start_ms"), b.get("end_ms"))
            valid_time = (
                _integer(start) and _integer(end) and (start == cursor) and (start < end <= DURATION_MS)
            )
            if index == 0 and (kind != "hook" or not _integer(end) or end > MAX_HOOK_MS):
                err(
                    "episode_hook",
                    "Both episodes begin with a concrete visual hook within two seconds.",
                    bp,
                )
            if not valid_time:
                err(
                    "timeline",
                    "Beats must be contiguous non-overlapping integer milliseconds within 0–60,000.",
                    bp,
                )
            else:
                cursor = end
            lines = _dialogue_lines(b)
            duration = measure_spoken_ms(lines, roles)
            spoken += duration
            total_words += sum((len(words(str(line.get("text", "")))) for line in lines))
            action_ms = b.get("action_ms", 0)
            if not _integer(action_ms) or action_ms < 0:
                err("action_budget", "Action duration must be nonnegative integer milliseconds.", bp)
                action_ms = 0
            if valid_time and max(duration, action_ms) <= end - start:
                pace_ok += 1
            else:
                err(
                    "speech_overrun",
                    "Estimated spoken words and pauses do not fit this visual beat.",
                    bp,
                )
            for j, line in enumerate(lines):
                line_count += 1
                lp = f"{bp}.dialogue[{j}]"
                speaker, t = (line.get("speaker"), line.get("text"))
                pause = line.get("pause_ms", 0)
                if (
                    not isinstance(speaker, str)
                    or speaker not in roles
                    or (not _nonempty(t))
                    or (not _integer(pause))
                    or (pause < 0)
                ):
                    err(
                        "dialogue",
                        "Dialogue requires a declared speaker, text and nonnegative integer pause_ms.",
                        lp,
                    )
                    continue
                count = len(words(t))
                used_speakers[speaker] += 1
                if count > 27:
                    warn(
                        "long_line",
                        "Consider cutting exposition into shorter character-specific deliveries.",
                        lp,
                    )
                else:
                    valid_lines += 1
                first = " ".join(normalized(t).split()[:4])
                openings[first] += 1
            cause = _array(b.get("caused_by"))
            causal = (
                index == 0
                and ep_no == 1
                and (not cause)
                or bool(cause and all((isinstance(x, str) and x in all_ids for x in cause)))
            )
            if causal and _nonempty(b.get("consequence")):
                valid_links += 1
            else:
                err(
                    "causal_link",
                    "Every beat after the opening must depend on an earlier beat and state its consequence.",
                    bp,
                )
            if (
                _nonempty(b.get("visual"))
                and _nonempty(b.get("prop_or_location"))
                and _nonempty(b.get("action"))
            ):
                visual_ok += 1
            else:
                err(
                    "visual_action",
                    "Give an observable visual action and specific prop or location, not dialogue-only narration.",
                    bp,
                )
            if _integer(b.get("stakes")) and 0 <= b["stakes"] <= 5:
                stakes.append((ep_no, kind, b["stakes"]))
            else:
                err("stakes", "Editorial stakes must be integer 0–5 (not a trend metric).", bp)
            if kind == "setup":
                setups.add(ident)
            if kind == "twist":
                twists += 1
                if not _array(b.get("pays_off")):
                    err(
                        "unseeded_twist",
                        "Twist must pay off at least one previously planted setup.",
                        bp,
                    )
            for setup in _array(b.get("pays_off")):
                if not isinstance(setup, str) or setup not in setups or setup == ident:
                    err("unseeded_payoff", "Payoff must refer to an earlier explicit setup beat.", bp)
                else:
                    payoff_links.append(setup)
            if kind == "cliffhanger":
                q = b.get("question_id")
                if (
                    ep_no != 1
                    or index != len(beats) - 1
                    or (not _nonempty(q))
                    or (not _nonempty(b.get("question")))
                ):
                    err(
                        "cliffhanger",
                        "Part 1 must end with a concrete unresolved question and stable ID.",
                        bp,
                    )
                else:
                    questions.add(q)
                    open_question = q
            for q in _array(b.get("resolves_questions")):
                if ep_no != 2 or not isinstance(q, str) or q not in questions:
                    err(
                        "question_resolution",
                        "Only a previously posed Part 1 question may be resolved in Part 2.",
                        bp,
                    )
                else:
                    resolved.add(q)
            all_ids.add(ident)
            all_beats.append(b)
        if cursor != DURATION_MS:
            err("duration", "Each part must end at exactly 60,000 ms.", pp)
        if spoken > DURATION_MS:
            err("total_speech_overrun", "Estimated speech exceeds one minute.", pp)
        if total_words > 150:
            err(
                "word_ceiling",
                "Each part has a hard 150 spoken-word ceiling, independent of estimated character speed.",
                pp,
            )
        elif total_words < 75:
            warn(
                "word_budget",
                "Review sparse dialogue; timing estimate is not an actual aligned voice master.",
                pp,
            )
        metrics.append(
            {
                "part": ep_no,
                "word_count": total_words,
                "estimated_spoken_ms": spoken,
                "planned_duration_ms": cursor,
            }
        )
        cta = _map(ep.get("cta"))
        text = cta.get("text", "")
        if not _nonempty(text) or cta.get("type") not in (
            ("follow_for_part2", "return_for_part2")
            if ep_no == 1
            else ("follow_next_story", "share", "comment")
        ):
            err(
                "cta_type",
                "Part 1 CTA invites Part 2; Part 2 CTA invites share/follow/comment without a false third part.",
                pp + ".cta",
            )
        if normalized(text) in cta_history and _nonempty(text):
            warn("repeated_cta", "Vary exact CTA wording from previous stories.", pp + ".cta")
        cta_history.add(normalized(text))
        if ep_no == 2 and re.search("\\bpart\\s*(?:3|three|2|two)\\b", normalized(text)):
            err(
                "false_next_part",
                "Part 2 closes the story; CTA cannot promise another part.",
                pp + ".cta",
            )
    if not open_question or open_question not in resolved:
        err(
            "unresolved_cliffhanger",
            "Part 2 must explicitly resolve the Part 1 cliffhanger.",
            "episodes",
        )
    if len(episodes) == 2 and (
        not _array(episodes[1].get("beats"))
        or _map(_array(episodes[1].get("beats"))[-1]).get("kind") != "resolution"
    ):
        err(
            "final_resolution",
            "Part 2 must finish with its earned resolution, not an unrelated cliffhanger.",
            "episodes[1]",
        )
    if not any((b.get("kind") == "resolution" for b in all_beats)):
        err("missing_resolution", "Part 2 needs an earned concrete outcome.", "episodes")
    if not twists or not payoff_links:
        err("missing_twist_payoff", "At least one seeded twist and payoff required.", "episodes")
    if setups - set(payoff_links):
        warn(
            "unpaid_setups", "Some explicit setups have no payoff; review before animation.", "episodes"
        )
    p1 = [v for ep, k, v in stakes if ep == 1 and k != "resolution"]
    p2 = [v for ep, k, v in stakes if ep == 2 and k != "resolution"]
    rising = bool(p1 and p2 and (max(p1) >= p1[0] + 2) and (max(p2) >= max(p1)))
    if not rising:
        err(
            "flat_stakes",
            "Escalate from opening to Part 1 cliffhanger and at least maintain peak stakes in Part 2.",
            "episodes",
        )
    if len(used_speakers) < 2:
        err("one_voice", "At least two characters should actually speak.", "roles")
    if any((v > 1 and len(k.split()) >= 3 for k, v in openings.items())):
        warn(
            "repeated_dialogue_open",
            "Repeated line openings may sound robotic; review speaker rhythm.",
            "episodes",
        )
    try:
        expected_caption = release_caption(release_slot)
    except (TypeError, ValueError, AttributeError):
        expected_caption = None
        err(
            "invalid_release_slot",
            "Confirmed release requires exact aware timestamp, timezone and platform.",
            "release_slot",
        )
    if episodes:
        cta = _map(episodes[0].get("cta"))
        provided = cta.get("next_slot_caption")
        if expected_caption is not None and provided != expected_caption:
            err(
                "next_slot_mismatch",
                "Part 1's release caption must exactly match the confirmed Part 2 slot.",
                "episodes[0].cta.next_slot_caption",
            )
        if expected_caption is None and provided not in (None, ""):
            err(
                "unconfirmed_release_slot",
                "Never promise an unconfirmed Part 2 time.",
                "episodes[0].cta.next_slot_caption",
            )
        if re.search(
            "\\b(?:today|tomorrow|tonight|\\d{1,2}(?::\\d{2})?\\s*(?:am|pm|a\\.m\\.|p\\.m\\.))\\b",
            str(cta.get("text", "")),
            re.I,
        ):
            err(
                "unconfirmed_release_time" if expected_caption is None else "next_slot_mismatch",
                "Keep exact release time in the generated slot caption only, not independently typed CTA text.",
                "episodes[0].cta.text",
            )

    def fraction(k, ok, count):
        score[k] = round(WEIGHTS[k] * ok / count) if count else 0

    fraction("causality", valid_links, beat_count)
    fraction("visuals", visual_ok, beat_count)
    fraction("pacing", pace_ok, beat_count)
    score["escalation"] = WEIGHTS["escalation"] if rising and twists else 4 if twists else 0
    score["payoff"] = (
        WEIGHTS["payoff"]
        if open_question in resolved
        and payoff_links
        and any((b.get("kind") == "resolution" for b in all_beats))
        else 4
        if payoff_links
        else 0
    )
    fraction("dialogue", valid_lines, line_count)
    if len(used_speakers) < 2 or any((e["code"] in {"role", "distinct_roles"} for e in errors)):
        score["dialogue"] = min(score["dialogue"], 4)
    score["release_integrity"] = (
        0
        if any(
            (
                e["code"].startswith(
                    ("cta", "next_slot", "unconfirmed_release", "invalid_release", "false_next")
                )
                for e in errors
            )
        )
        else 5
    )
    rating = sum(score.values())
    return {
        "schema": SCHEMA,
        "candidate_id": candidate.get("id"),
        "verdict": "revise" if errors else "ready_for_human_review",
        "editorial_score": rating,
        "rubric": {k: {"points": v, "maximum": WEIGHTS[k]} for k, v in score.items()},
        "errors": errors,
        "warnings": warnings,
        "history": comparison,
        "evidence": evidence,
        "episodes": metrics,
        "next_slot_caption": expected_caption,
        "limits": [
            "No guarantee of virality or originality; scores are deterministic editorial checks.",
            "Actual audio pacing, animation, framing, platform suitability and publication need separate review.",
        ],
        "side_effects": {"network_calls": 0, "paid_calls": 0, "publication": False},
    }


def story_lab_plans(candidate: Mapping[str, Any]) -> list[dict]:
    """Adapt the explicit two-part concept to the existing Story Lab v1 Plan contract.

    Multiple speakers in one beat, missing visible roles or undeclared prop actions are
    rejected rather than guessed. Asset capability stays a director declaration and
    defaults to needs_motion/needs_asset. This function does not write files or render.
    """

    def slug(value):
        return re.sub("[^a-z0-9]+", "-", normalized(value)).strip("-")[:54]

    def stable_role(value):
        result = slug(value)
        if not result or not result[0].isalpha():
            result = "role-" + result
        return result[:40] if len(result) >= 2 else result + "-role"

    role_data = _map(candidate.get("roles"))
    aliases = {name: stable_role(name) for name in role_data}
    if len(set(aliases.values())) != len(aliases):
        raise ValueError("role IDs collide after normalization")
    narration = next((r for n, r in role_data.items() if aliases[n] == "narrator"), {})
    chars = [
        {
            "id": aliases[n],
            "objective": r["motivation"],
            "voice_key": r.get("voice_key", "editorial-" + aliases[n]),
            "speech_style": r["voice_profile"],
            "words_per_minute": r["wpm"],
        }
        for n, r in role_data.items()
        if aliases[n] != "narrator"
    ]
    episodes = _array(candidate.get("episodes"))
    if len(episodes) != 2:
        raise ValueError("adapter requires exactly two parts")
    series = slug(candidate["id"])
    if len(series) < 2:
        raise ValueError("candidate ID needs a valid Story Lab slug")
    setup_paid = {p for ep in episodes for beat in ep["beats"] for p in _array(beat.get("pays_off"))}
    ids = {beat["id"]: stable_role(beat["id"]) for ep in episodes for beat in ep["beats"]}
    if len(set(ids.values())) != len(ids):
        raise ValueError("beat IDs collide after normalization")
    plot = candidate["plot"]
    premise = candidate.get("premise") or f"{plot['setting']}. {plot['conflict']}. {plot['mechanism']}."
    if len(premise) > 400:
        raise ValueError("premise exceeds Story Lab contract")
    outcome = candidate.get("outcome") or plot["payoff"]
    result = []
    established: list[str] = []
    unresolved: list[str] = []
    paid_setup_ids: set[str] = set()
    kinds = {
        "hook": "hook",
        "setup": "setup",
        "escalation": "escalation",
        "twist": "reveal",
        "cliffhanger": "cliffhanger",
        "resolution": "payoff",
        "beat": "setup",
    }
    for i, ep in enumerate(episodes, 1):
        incoming = list(unresolved)
        previous = list(established)
        local_seen: set[str] = set()
        new_beats = []
        locations, props = (set(), set())
        for b in ep["beats"]:
            if b.get("kind") not in kinds:
                raise ValueError(f"unsupported beat kind: {b.get('kind')}")
            location = b.get("location")
            if not _nonempty(location):
                raise ValueError(f"beat {b['id']} lacks explicit location")
            visible = _array(b.get("visible_roles"))
            if not visible or any((n not in aliases or aliases[n] == "narrator" for n in visible)):
                raise ValueError(f"beat {b['id']} needs explicit valid on-screen actors")
            speaker_lines = _dialogue_lines(b)
            if len(speaker_lines) > 1:
                raise ValueError(
                    f"beat {b['id']} has multiple speakers; split it into contiguous beats for Story Lab"
                )
            line = speaker_lines[0] if speaker_lines else {}
            speaker = aliases[line["speaker"]] if line else None
            actor = b.get("actor")
            if actor not in visible:
                raise ValueError(f"beat {b['id']} has no declared on-screen action actor")
            duration_ms = b["end_ms"] - b["start_ms"]
            action_ms = b.get("action_ms")
            if not _integer(action_ms) or not 0 < action_ms <= duration_ms:
                raise ValueError(f"beat {b['id']} requires a positive explicit action budget")
            prop = b.get("prop")
            if b.get("contact") is True and (not _nonempty(prop)):
                raise ValueError(f"beat {b['id']} contact action needs a named prop")
            readiness = b.get("action_readiness", "needs_asset" if prop else "needs_motion")
            if readiness not in ("ready", "needs_asset", "needs_motion"):
                raise ValueError(f"beat {b['id']} has invalid director-declared readiness")
            if readiness == "ready" and (not _nonempty(b.get("readiness_evidence"))):
                raise ValueError(f"beat {b['id']} may not assert ready without director evidence")
            locations.add(location)
            if prop:
                props.add(prop)
            opens = []
            if b.get("kind") == "setup" and b["id"] in setup_paid:
                opens.append("setup-" + ids[b["id"]])
            if b.get("kind") == "cliffhanger":
                opens.append(b["question_id"])
            closes = []
            for ref in _array(b.get("pays_off")):
                if ref not in paid_setup_ids:
                    closes.append("setup-" + ids[ref])
                    paid_setup_ids.add(ref)
            closes.extend(_array(b.get("resolves_questions")))
            causes = _array(b.get("caused_by"))
            local_causes = [ids[ref] for ref in causes if ref in local_seen]
            if new_beats and (not local_causes):
                raise ValueError(
                    f"beat {b['id']} needs a causal link within its own episode for Story Lab"
                )
            intro = "beat-" + ids[b["id"]]
            new_beats.append(
                {
                    "id": ids[b["id"]],
                    "kind": kinds[b["kind"]],
                    "duration_seconds": duration_ms / 1000,
                    "location": location,
                    "visible": [aliases[n] for n in visible],
                    "speaker": speaker,
                    "line": line.get("text", ""),
                    "visual": b["visual"],
                    "cause": local_causes,
                    "changes": b["consequence"],
                    "stakes_level": b["stakes"],
                    "opens": opens,
                    "closes": closes,
                    "requires": ["beat-" + ids[ref] for ref in causes],
                    "introduces": [intro],
                    "actions": [
                        {
                            "actor": aliases[actor],
                            "verb": b["action"],
                            "prop": prop,
                            "minimum_seconds": action_ms / 1000,
                            "capability": readiness,
                            "contact": b.get("contact") is True,
                        }
                    ],
                    "pause_seconds": line.get("pause_ms", 0) / 1000,
                    "action_timing": "parallel",
                }
            )
            local_seen.add(b["id"])
            established.append(intro)
            unresolved = [q for q in unresolved if q not in closes]
            unresolved.extend(opens)
        result.append(
            {
                "schema_version": 1,
                "slug": f"{series}-p{i}",
                "title": f"{candidate['title']} — Part {i}",
                "format": candidate.get("format", "drama"),
                "premise": premise,
                "stakes": plot["conflict"],
                "outcome": outcome,
                "locations": sorted(locations),
                "props": sorted(props),
                "characters": chars,
                "initial_facts": previous,
                "beats": new_beats,
                "target_seconds": 60,
                "narrator_wpm": narration.get("wpm", 165),
                "series": series,
                "part": i,
                "incoming_questions": incoming,
                "final_part": i == 2,
            }
        )
    return result


def audit_with_story_lab(candidate: Mapping[str, Any]) -> dict:
    """Invoke the existing local foundation when installed; separate editorial from render readiness."""
    from porchlight.story_lab import Plan, audit

    plans = [Plan.model_validate(p) for p in story_lab_plans(candidate)]
    first = audit(plans[0])
    second = audit(plans[1], previous=plans[0])
    return {
        "status": "blocked" if "blocked" in (first["status"], second["status"]) else "editor_review",
        "plans": [first, second],
        "note": "Action capability and actual animation remain unverified unless separately declared and tested.",
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--history", type=Path)
    parser.add_argument("--insights", type=Path)
    parser.add_argument("--release-slot", type=Path)
    parser.add_argument(
        "--story-lab", action="store_true", help="Also validate the existing local Story Lab v1 plans"
    )
    args = parser.parse_args(argv)

    def load(p, default):
        return json.loads(p.read_text(encoding="utf-8")) if p else default

    try:
        candidate = load(args.candidate, {})
        history = load(args.history, [])
        insights = load(args.insights, [])
        slot = load(args.release_slot, None)
        if (
            not isinstance(candidate, Mapping)
            or not isinstance(history, list)
            or (not isinstance(insights, list))
            or (slot is not None and (not isinstance(slot, Mapping)))
        ):
            raise ValueError("candidate and slot must be objects; history and insights arrays")
        report = evaluate(candidate, history=history, insights=insights, release_slot=slot)
        if args.story_lab and (not report["errors"]):
            try:
                report["story_lab"] = audit_with_story_lab(candidate)
            except (ImportError, ValueError, TypeError, KeyError) as exc:
                report["story_lab"] = {"status": "blocked", "error": str(exc)}
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(json.dumps({"schema": SCHEMA, "verdict": "invalid_input", "error": str(exc)}, indent=2))
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if report["errors"] or report.get("story_lab", {}).get("status") == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
