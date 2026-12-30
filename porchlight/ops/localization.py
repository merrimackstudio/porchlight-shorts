"""Offline EN -> ES subtitle and voice-plan staging; never a translator or publisher."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import textwrap
from pathlib import Path


class LocalizationError(ValueError):
    pass


def _str(value, label):
    if not isinstance(value, str) or not value.strip():
        raise LocalizationError(f"{label} must be nonempty text")
    if any(ord(c) < 32 and c not in "\n\t\r" for c in value) or "\x7f" in value:
        raise LocalizationError(f"{label} contains control characters")
    return value


def _sha(value, label):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise LocalizationError(f"{label} needs exact lowercase SHA-256")
    return value


def _json(value):
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _key(value):
    return _digest(_json(value))


def _source_locale(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"en(?:-[A-Za-z0-9]{2,8})*", value, re.IGNORECASE
    ):
        raise LocalizationError("English source locale required")
    return value.lower()


def _target_locale(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"es(?:-[A-Za-z0-9]{2,8})*", value, re.IGNORECASE
    ):
        raise LocalizationError("Spanish target locale required")
    return value.lower()


def _positive_ms(value, label):
    if type(value) is not int or value < 0:
        raise LocalizationError(f"{label} must be integer milliseconds >= 0")
    return value


def timecode(ms):
    ms = _positive_ms(ms, "timestamp")
    seconds, milli = divmod(ms, 1000)
    mins, sec = divmod(seconds, 60)
    hrs, minute = divmod(mins, 60)
    return f"{hrs:02d}:{minute:02d}:{sec:02d},{milli:03d}"


def _wrap(text, width):
    # SRT line breaking does not translate, abbreviate, or discard words.
    clean = " ".join(text.split())
    if "<" in clean or ">" in clean or "-->" in clean:
        raise LocalizationError("subtitle markup is unsupported")
    lines = textwrap.wrap(clean, width=width, break_long_words=False, break_on_hyphens=False)
    return "\n".join(lines)


def prepare(source, translation):
    """Build deterministic review report. Supplied text is never generated or modified except wrapping."""
    if not isinstance(source, dict) or not isinstance(translation, dict):
        raise LocalizationError("source and translation must be objects")
    story = _str(source.get("story_id"), "story_id")
    version = _str(source.get("version"), "source version")
    media = _sha(source.get("media_sha256"), "media_sha256")
    source_lang = _source_locale(source.get("locale"))
    target_lang = _target_locale(translation.get("locale"))
    target_version = _str(translation.get("version"), "localization version")
    duration = _positive_ms(source.get("duration_ms"), "duration_ms")
    if not duration:
        raise LocalizationError("source duration must exceed zero")
    original_speakers = source.get("speakers")
    mapping = translation.get("speaker_mapping")
    if (
        not isinstance(original_speakers, dict)
        or not original_speakers
        or not isinstance(mapping, dict)
        or set(original_speakers) != set(mapping)
    ):
        raise LocalizationError("a complete, exactly matching speaker map is required")
    target_voices = set()
    voice_plan = {}
    for speaker, source_voice in original_speakers.items():
        _str(speaker, "speaker id")
        _str(source_voice, "source voice")
        item = mapping[speaker]
        if not isinstance(item, dict) or item.get("source_voice") != source_voice:
            raise LocalizationError(f"source voice changed for {speaker}")
        target_voice = _str(item.get("target_voice"), "target voice")
        if target_voice.casefold() in target_voices:
            raise LocalizationError("distinct characters require distinct target voice labels")
        target_voices.add(target_voice.casefold())
        voice_plan[speaker] = {
            "source_voice": source_voice,
            "target_voice": target_voice,
            "locale": target_lang,
        }
    source_rows = source.get("cues")
    target_rows = translation.get("cues")
    if not isinstance(source_rows, list) or not source_rows or not isinstance(target_rows, list):
        raise LocalizationError("nonempty source cues and supplied translated cues required")
    if len(source_rows) != len(target_rows):
        raise LocalizationError(
            "translations must contain exactly one corresponding row per source cue"
        )
    source_identity = {
        "story_id": story,
        "version": version,
        "media_sha256": media,
        "locale": source_lang,
        "duration_ms": duration,
        "speakers": original_speakers,
        "cues": source_rows,
    }
    content_key = _key(source_identity)
    # An operator must bind the translation to the exact source; no silently stale source.
    if translation.get("source_content_key") != content_key:
        raise LocalizationError("translation source_content_key does not match exact source")
    width = translation.get("max_chars_per_line", 42)
    max_cps = translation.get("max_chars_per_second", 17)
    if (
        type(width) is not int
        or not 1 <= width <= 42
        or type(max_cps) is not int
        or not 1 <= max_cps <= 20
    ):
        raise LocalizationError("line-width must be 1..42 and reading-speed cap 1..20")
    approved = translation.get("operator_approved")
    if type(approved) is not bool:
        raise LocalizationError("operator_approved must be an explicit Boolean")
    approval_ref = translation.get("approval_ref")
    if approved:
        _str(approval_ref, "operator approval reference")
    elif approval_ref is not None:
        raise LocalizationError("unapproved translations cannot contain approval reference")
    last_end = 0
    ids = set()
    results = []
    issues = []
    for index, (orig, trans) in enumerate(zip(source_rows, target_rows), 1):
        if not isinstance(orig, dict) or not isinstance(trans, dict):
            raise LocalizationError("cue rows must be objects")
        ci = _str(orig.get("cue_id"), "cue id")
        if ci in ids or trans.get("cue_id") != ci:
            raise LocalizationError("cue IDs must be unique and match order exactly")
        ids.add(ci)
        speaker = _str(orig.get("speaker"), "cue speaker")
        if speaker not in voice_plan or trans.get("speaker") != speaker:
            raise LocalizationError(f"cue {ci} has unknown or mismatched speaker")
        start = _positive_ms(orig.get("start_ms"), "start_ms")
        end = _positive_ms(orig.get("end_ms"), "end_ms")
        if start < last_end or end <= start or end > duration:
            raise LocalizationError(f"cue {ci} has invalid/overlapping source timing")
        last_end = end
        if any(
            k in trans and (type(trans[k]) is not int or trans[k] != orig[k])
            for k in ("start_ms", "end_ms")
        ):
            raise LocalizationError(f"cue {ci} cannot alter source timing")
        english = _str(orig.get("text"), "source text")
        spanish = _str(trans.get("text"), "translated text")
        wrapped = _wrap(spanish, width)
        lines = wrapped.splitlines()
        chars = len(" ".join(spanish.split()))
        cps = chars * 1000 / (end - start)
        row_issues = []
        if len(lines) > 2:
            row_issues.append("more_than_two_lines")
        if any(len(line) > width for line in lines):
            row_issues.append("line_too_long")
        if chars * 1000 > max_cps * (end - start):
            row_issues.append("reading_speed_exceeded")
        if row_issues:
            issues.append({"cue_id": ci, "issues": row_issues})
        results.append(
            {
                "index": index,
                "cue_id": ci,
                "speaker": speaker,
                "voice": voice_plan[speaker]["target_voice"],
                "start_ms": start,
                "end_ms": end,
                "source_text": english,
                "translated_text": spanish,
                "subtitle_text": wrapped,
                "characters": chars,
                "chars_per_second": round(cps, 2),
                "issues": row_issues,
            }
        )
    identity = {
        "media_sha256": media,
        "source_locale": source_lang,
        "locale": target_lang,
        "speaker_mapping": voice_plan,
        "cues": [
            {
                "cue_id": r["cue_id"],
                "speaker": r["speaker"],
                "start_ms": r["start_ms"],
                "end_ms": r["end_ms"],
                "subtitle_text": r["subtitle_text"],
                "source_text": r["source_text"],
            }
            for r in results
        ],
    }
    localization_key = _key(identity)
    version_key = _key(
        {
            "localization_key": localization_key,
            "source_content_key": content_key,
            "version": target_version,
            "approved_input": target_rows,
            "qa_width": width,
            "qa_speed": max_cps,
        }
    )
    # Approval references are not content keys, but remain immutable evidence in bundle manifest.
    return {
        "schema_version": 1,
        "story_id": story,
        "source_version": version,
        "version": target_version,
        "source_media_sha256": media,
        "source_content_key": content_key,
        "localization_key": localization_key,
        "localization_version_key": version_key,
        "source_sample_only": source.get("sample_only") is True,
        "source_locale": source_lang,
        "locale": target_lang,
        "duration_ms": duration,
        "operator_approved": approved,
        "approval_ref": approval_ref,
        "state": "review_required" if not approved or issues else "staged_for_human_review",
        "issues": issues,
        "speaker_mapping": voice_plan,
        "cues": results,
        "qa": {"max_chars_per_line": width, "max_chars_per_second": max_cps, "cue_count": len(results)},
        "language_quality_verified": False,
        "dubbing_generated": False,
        "publication_authorized": False,
        "cost_incurred": False,
    }


def content_key(source):
    """Compute the source key for the operator; prepare validates the full source later."""
    return _key(
        {
            "story_id": source["story_id"],
            "version": source["version"],
            "media_sha256": source["media_sha256"],
            "locale": _source_locale(source["locale"]),
            "duration_ms": source["duration_ms"],
            "speakers": source["speakers"],
            "cues": source["cues"],
        }
    )


def render_srt(report):
    blocks = [
        f"{r['index']}\n{timecode(r['start_ms'])} --> {timecode(r['end_ms'])}\n{r['subtitle_text']}"
        for r in report["cues"]
    ]
    return ("\n\n".join(blocks) + "\n").encode("utf-8")


def _stage(report, output, *, sample=False):
    if report["issues"]:
        raise LocalizationError(
            "subtitle QA failed; revise supplied translations without changing timing"
        )
    if not sample and report["source_sample_only"]:
        raise LocalizationError("demonstration assets cannot enter production staging")
    if not sample and not report["operator_approved"]:
        raise LocalizationError("operator approval required for production staging")
    if sample and report["operator_approved"]:
        raise LocalizationError("sample must remain explicitly unapproved")
    manifest = dict(
        report, state="sample_review_only" if sample else "staged_for_human_review", sample_only=sample
    )
    srt = render_srt(report)
    name = "subtitles." + report["locale"] + ".srt"
    manifest["files"] = {name: _digest(srt)}
    bundle = {"manifest.json": _json(manifest), name: srt}
    root = Path(output)
    root.mkdir(parents=True, exist_ok=True)
    # Separate namespace for demos; originals are never overwritten or modified.
    target = root / (("sample-" if sample else "localization-") + report["localization_key"])

    def existing():
        if (
            target.is_symlink()
            or not target.is_dir()
            or set(p.name for p in target.iterdir()) != set(bundle)
        ):
            raise LocalizationError(
                "existing localization bundle is incomplete or unsafe; not overwritten"
            )
        if any(
            (target / f).is_symlink() or not (target / f).is_file() or (target / f).read_bytes() != data
            for f, data in bundle.items()
        ):
            raise LocalizationError(
                "existing localization bundle differs; use a new version or resolve evidence manually"
            )

    try:
        target.mkdir()
    except FileExistsError:
        existing()
        return {
            "path": str(target),
            "localization_key": report["localization_key"],
            "idempotent": True,
            "state": manifest["state"],
        }
    for f, data in bundle.items():
        with (target / f).open("xb") as handle:
            handle.write(data)
    return {
        "path": str(target),
        "localization_key": report["localization_key"],
        "idempotent": False,
        "state": manifest["state"],
    }


def stage(source, translation, output):
    return _stage(prepare(source, translation), output)


def sample(kind):
    """Newly written demonstration inputs, not production approvals or existing show assets."""
    if kind == "synthetic":
        rows = [
            ("c1", "A", 0, 2000, "Hello.", "Hola."),
            ("c2", "B", 2500, 4500, "Good morning.", "Buenos días."),
        ]
        story = "synthetic-fixture"
    elif kind == "original":
        rows = [
            ("c1", "A", 0, 3600, "The elevator wants a tip.", "El ascensor quiere propina."),
            ("c2", "B", 3800, 7100, "Does it take coins?", "¿Acepta monedas?"),
            ("c3", "A", 7500, 10800, "No. It wants my job.", "No. Quiere mi trabajo."),
            ("c4", "B", 11100, 14500, "Well, it can have mine.", "Pues que se quede con el mío."),
        ]
        story = "elevator-job-original-demo"
    else:
        raise LocalizationError("unknown sample")
    # Demonstration hash refers to synthetic fixture bytes only, explicitly not a video master.
    s = {
        "sample_only": True,
        "story_id": story,
        "version": "demo-v1",
        "media_sha256": _digest(("fixture:" + story).encode()),
        "locale": "en-US",
        "duration_ms": rows[-1][3],
        "speakers": {"A": "demo-english-a", "B": "demo-english-b"},
        "cues": [
            {"cue_id": ci, "speaker": sp, "start_ms": t0, "end_ms": t1, "text": eng}
            for ci, sp, t0, t1, eng, _ in rows
        ],
    }
    t = {
        "source_content_key": content_key(s),
        "locale": "es-US",
        "version": "demo-v1",
        "operator_approved": False,
        "approval_ref": None,
        "speaker_mapping": {
            "A": {"source_voice": "demo-english-a", "target_voice": "demo-spanish-a"},
            "B": {"source_voice": "demo-english-b", "target_voice": "demo-spanish-b"},
        },
        "cues": [{"cue_id": ci, "speaker": sp, "text": es} for ci, sp, _, _, _, es in rows],
    }
    return s, t


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("source-key")
    q.add_argument("source", type=Path)
    for name in ("review", "stage"):
        q = sub.add_parser(name)
        q.add_argument("source", type=Path)
        q.add_argument("translation", type=Path)
        if name == "stage":
            q.add_argument("--output", type=Path, required=True)
    q = sub.add_parser("sample")
    q.add_argument("kind", choices=["synthetic", "original"])
    q.add_argument("--output", type=Path, required=True)
    a = p.parse_args(argv)
    try:
        if a.cmd == "sample":
            result = _stage(prepare(*sample(a.kind)), a.output, sample=True)
        else:
            s = json.loads(a.source.read_text(encoding="utf-8"))
            if a.cmd == "source-key":
                result = {"source_content_key": content_key(s)}
            else:
                t = json.loads(a.translation.read_text(encoding="utf-8"))
                result = prepare(s, t) if a.cmd == "review" else stage(s, t, a.output)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (LocalizationError, ValueError, TypeError, KeyError, OSError) as exc:
        p.exit(2, f"localization: {exc}\n")


if __name__ == "__main__":
    main()
