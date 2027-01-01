"""Original, local editorial planning, correction and version-scoped review. No publishing."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import tempfile
from fractions import Fraction
from pathlib import Path

from . import caption_studio, repurpose, shot_review
from .controller import canonical, content_sha


def require(ok, message):
    if not ok:
        raise ValueError(message)


def exact(value, fields):
    require(isinstance(value, dict) and set(value) == set(fields), "Unexpected schema fields")
    return value


def integer(value, lo, hi):
    require(type(value) is int and lo <= value <= hi, "Invalid integer")
    return value


def identity(value):
    return shot_review.ident(value)


def bounded_json(path, expected=None):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "Local original file required")
    require(path.stat().st_size <= 16 * 1024**2, "JSON too large")
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if expected is not None:
        require(expected == actual, "Input SHA256 differs")
    return shot_review.json_unique(data), actual


def fresh_directory(path):
    p = Path(path)
    require(not p.exists() and not p.is_symlink() and p.parent.is_dir(), "Fresh output required")
    require(p.parent.absolute().resolve() == p.parent.absolute(), "Real output parent required")
    return p


def probe(source):
    p = Path(source)
    require(p.is_file() and not p.is_symlink(), "Local master required")
    r = repurpose.probe(p)
    result = json.loads(
        repurpose.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-count_frames",
                "-show_entries",
                "stream=nb_read_frames,avg_frame_rate,r_frame_rate,sample_aspect_ratio",
                "-of",
                "json",
                str(p),
            ]
        ).stdout
    )
    v = result["streams"][0]
    require(
        Fraction(v["avg_frame_rate"]) == Fraction(v["r_frame_rate"]) == 24
        and v.get("sample_aspect_ratio") in (None, "N/A", "1:1"),
        "Normalize square-pixel source to 24fps first",
    )
    n = int(v["nb_read_frames"])
    require(24 <= n <= 24 * 3600, "Unsupported source frame count")
    # A count/rate agreement alone does not prove CFR. Inspect decoded frame timestamps.
    stamps = json.loads(
        repurpose.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_frames",
                "-show_entries",
                "frame=best_effort_timestamp_time",
                "-of",
                "json",
                str(p),
            ]
        ).stdout
    )["frames"]
    require(len(stamps) == n, "Frame count changed during scan")
    timestamps = [float(s["best_effort_timestamp_time"]) for s in stamps]
    require(
        all(math.isfinite(t) and abs(t - i / 24) < 0.0011 for i, t in enumerate(timestamps)),
        "Source timestamps are not a zero-based 24fps timeline",
    )
    require(abs(r["duration"] - n / 24) < 0.12, "Container and frame durations differ")
    if r["audio"]:
        audio = json.loads(
            repurpose.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "a:0",
                    "-show_entries",
                    "stream=start_time,duration",
                    "-of",
                    "json",
                    str(p),
                ]
            ).stdout
        )["streams"][0]
        offset, duration = float(audio["start_time"]), float(audio["duration"])
        require(
            math.isfinite(offset)
            and abs(offset) < 0.0011
            and math.isfinite(duration)
            and abs(duration - n / 24) < 0.042,
            "Normalize source audio start and duration to the 24fps timeline",
        )
    return {**r, "frames": n}


def box(value, width, height):
    require(isinstance(value, list) and len(value) == 4, "Expected focus rectangle")
    x, y, w, h = value
    integer(x, 0, width - 1)
    integer(y, 0, height - 1)
    integer(w, 1, width - x)
    integer(h, 1, height - y)
    return x, y, x + w, y + h


def framing(shot, width, height):
    """Find one stable, maximum-size even 9:16 crop per editorial shot."""
    if not shot["coverage_verified"] or not shot["focus_boxes"]:
        return {"mode": "fit", "reason": "unknown full-shot subject/caption coverage"}
    boxes = [box(b, width, height) for b in shot["focus_boxes"]]
    k = min(width // 18, height // 32)
    if k == 0:
        return {"mode": "fit", "reason": "source too small"}
    w, h = 18 * k, 32 * k
    margin = max(2, round(min(width, height) * 0.025))
    left = max(0, min(b[0] for b in boxes) - margin)
    t = max(0, min(b[1] for b in boxes) - margin)
    r = min(width, max(b[2] for b in boxes) + margin)
    b = min(height, max(b[3] for b in boxes) + margin)

    def axis(lo, hi, crop, full):
        lower = max(0, hi - crop)
        upper = min(lo, full - crop)
        lower = ((lower + 1) // 2) * 2
        upper = (upper // 2) * 2
        if lower > upper:
            return None
        middle = round((lo + hi - crop) / 4) * 2
        return max(lower, min(upper, middle))

    x = axis(left, r, w, width)
    y = axis(t, b, h, height)
    if x is None or y is None:
        return {"mode": "fit", "reason": "subjects or captions would be cropped"}
    return {"mode": "crop", "box": [x, y, w, h], "protected_union": [left, t, r, b]}


def plan(source, editorial, alignment_path):
    exact(
        editorial,
        {
            "schema",
            "rights",
            "source_sha256",
            "alignment_sha256",
            "speech_approval_ref",
            "target_frames",
            "min_frames",
            "max_frames",
            "shots",
        },
    )
    require(editorial["schema"] == 1, "Unsupported schema")
    require(editorial["rights"] in {"original", "user_provided_authorized"}, "Rights required")
    identity(editorial["speech_approval_ref"])
    source_path = Path(source)
    require(
        source_path.is_file()
        and not source_path.is_symlink()
        and 0 < source_path.stat().st_size <= 20 * 1024**3,
        "Local source file required",
    )
    source_hash = repurpose.sha256(source_path)
    require(source_hash == editorial["source_sha256"], "Source hash differs")
    info = probe(source)
    original, alignment_hash = bounded_json(alignment_path, editorial["alignment_sha256"])
    duration_ms = round(info["frames"] / 24 * 1000)
    require(isinstance(original, list), "Expected alignment array")
    require(bool(original) or not info["audio"], "Audible input requires explicit speech alignment")
    words = caption_studio.normalize_words(original, duration_ms) if original else []
    lo = integer(editorial["min_frames"], 24, min(info["frames"], 24 * 90))
    hi = integer(editorial["max_frames"], lo, min(info["frames"], 24 * 90))
    goal = integer(editorial["target_frames"], lo, hi)
    shots = editorial["shots"]
    require(isinstance(shots, list) and 1 <= len(shots) <= 300, "Expected explicit ordered shots")
    prepared = []
    cursor, seen = 0, set()
    for s in shots:
        exact(s, {"id", "start_frame", "end_frame", "role", "coverage_verified", "focus_boxes"})
        sid = identity(s["id"])
        require(sid not in seen, "Duplicate shot")
        seen.add(sid)
        require(integer(s["start_frame"], 0, info["frames"] - 1) == cursor, "Shot gap/overlap")
        cursor = integer(s["end_frame"], cursor + 1, info["frames"])
        require(
            s["role"] in {"hook", "setup", "action", "reveal", "payoff", "hold"},
            "Unknown editorial role",
        )
        require(type(s["coverage_verified"]) is bool, "Coverage must be explicit")
        require(
            isinstance(s["focus_boxes"], list) and len(s["focus_boxes"]) <= 100, "Invalid focus list"
        )
        for b in s["focus_boxes"]:
            box(b, info["width"], info["height"])
        prepared.append({**s, "framing": framing(s, info["width"], info["height"])})
    require(cursor == info["frames"], "Shot plan must cover full source")

    speech_runs = []
    for w in original:
        start, end = Fraction(str(w["start"])) * 1000, Fraction(str(w["end"])) * 1000
        key = (w["beat"], w["speaker"])
        if speech_runs and speech_runs[-1][2] == key:
            speech_runs[-1] = (speech_runs[-1][0], end, key)
        else:
            speech_runs.append((start, end, key))

    def speech_boundary(frame):
        ms = Fraction(frame * 1000, 24)
        return not any(a < ms < b for a, b, _ in speech_runs)

    candidates = []
    for i, first in enumerate(prepared):
        # A meaningful opening needs an explicitly authored hook/action/reveal.
        if first["role"] not in {"hook", "action", "reveal"} or not speech_boundary(
            first["start_frame"]
        ):
            continue
        for j in range(i, len(prepared)):
            last = prepared[j]
            length = last["end_frame"] - first["start_frame"]
            if length > hi:
                break
            if length < lo or not speech_boundary(last["end_frame"]):
                continue
            selected = prepared[i : j + 1]
            roles = [x["role"] for x in selected]
            # No fabricated story importance: prefer operator-labeled hook and payoff.
            if roles[-1] not in {"reveal", "payoff"} or len(selected) < 2:
                continue
            score = (
                30 * (roles[0] == "hook")
                + 24 * (roles[-1] == "payoff")
                + 5 * ("reveal" in roles)
                - 20 * abs(length - goal) / goal
            )
            candidates.append(
                {
                    "id": f"clip-{first['start_frame']}-{last['end_frame']}",
                    "start_frame": first["start_frame"],
                    "end_frame": last["end_frame"],
                    "frames": length,
                    "score": round(score, 5),
                    "shots": selected,
                    "speech_safe_boundary": True,
                }
            )
    candidates.sort(key=lambda c: (-c["score"], c["start_frame"], c["end_frame"]))
    # Suggest long pauses only; audio/dialogue/story continuity remains unchanged.
    gaps = []
    for a, b in zip(words, words[1:]):
        if b["start_ms"] - a["end_ms"] >= 900:
            gaps.append(
                {
                    "start_ms": a["end_ms"],
                    "end_ms": b["start_ms"],
                    "action": "review_hold; do_not_auto_trim",
                }
            )
    # Preserve ties and avoid many near-identical candidates.
    unique = []
    for c in candidates:
        if any(
            min(c["end_frame"], x["end_frame"]) - max(c["start_frame"], x["start_frame"])
            > 0.8 * min(c["frames"], x["frames"])
            for x in unique
        ):
            continue
        unique.append(c)
        if len(unique) == 5:
            break
    return {
        "schema": 1,
        "status": "private_review_required",
        "source_sha256": source_hash,
        "alignment_sha256": alignment_hash,
        "editorial_sha256": content_sha(editorial),
        "source": info,
        "candidates": unique,
        "pacing_review": gaps,
        "publication_authorized": False,
        "limits": "Authored role/coverage evidence, not face tracking or automatic speech recognition",
    }


def render(source, editorial, alignment_path, clip_id, out, *, width=720, height=1280):
    p = plan(source, editorial, alignment_path)
    require(
        type(width) is int
        and type(height) is int
        and 180 <= width <= 1080
        and width * 16 == height * 9
        and not width % 2
        and not height % 2,
        "Exact even 9:16 preview dimensions required",
    )
    candidate = next((c for c in p["candidates"] if c["id"] == clip_id), None)
    require(candidate is not None, "Choose exact proposed clip ID")
    out = fresh_directory(out)
    with tempfile.TemporaryDirectory(prefix=".editorial-preview-", dir=out.parent) as folder:
        stage = Path(folder)
        # Copy and rehash source before rendering, never overwrite it.
        snapshot = stage / "source.mp4"
        shutil.copyfile(source, snapshot)
        require(repurpose.sha256(snapshot) == p["source_sha256"], "Source changed before render")
        filters = []
        for i, s in enumerate(candidate["shots"]):
            f = s["framing"]
            vf = "trim=start_frame={}:end_frame={},setpts=PTS-STARTPTS".format(
                s["start_frame"], s["end_frame"]
            )
            if f["mode"] == "crop":
                x, y, w, h = f["box"]
                vf += f",crop={w}:{h}:{x}:{y},scale={width}:{height}:flags=lanczos"
            else:
                vf += (
                    f",scale={width}:{height}:force_original_aspect_ratio=decrease:"
                    f"force_divisible_by=2:flags=lanczos,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
                )
            filters.append(f"[0:v]{vf},setsar=1,format=yuv420p[v{i}]")
        inputs = "".join(f"[v{i}]" for i in range(len(candidate["shots"])))
        filters.append(inputs + f"concat=n={len(candidate['shots'])}:v=1:a=0,settb=1/24,setpts=N[v]")
        audio_args = []
        if p["source"]["audio"]:
            # 48kHz -> exactly 2000 samples per 24fps frame. Do not time-stretch.
            first, last = candidate["start_frame"], candidate["end_frame"]
            filters.append(
                f"[0:a:0]aresample=48000,atrim=start_sample={first * 2000}:"
                f"end_sample={last * 2000},asetpts=PTS-STARTPTS[a]"
            )
            audio_args = ["-map", "[a]", "-c:a", "aac", "-b:a", "128k"]
        media = stage / "clip.mp4"
        script = stage / "filters.txt"
        script.write_text(";\n".join(filters), encoding="utf-8")
        repurpose.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-threads",
                "1",
                "-i",
                str(snapshot),
                "-filter_complex_threads",
                "1",
                "-filter_complex_script",
                str(script),
                "-map",
                "[v]",
                *audio_args,
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-crf",
                "18",
                "-preset",
                "fast",
                "-r",
                "24",
                "-fps_mode",
                "cfr",
                "-movflags",
                "+faststart",
                str(media),
            ]
        )
        observed = probe(media)
        require(
            (observed["width"], observed["height"], observed["frames"], observed["audio"])
            == (width, height, candidate["frames"], p["source"]["audio"]),
            "Output verification failed",
        )
        repurpose.run(
            ["ffmpeg", "-v", "error", "-xerror", "-threads", "1", "-i", str(media), "-f", "null", "-"]
        )
        receipt = {
            **p,
            "chosen_clip": candidate["id"],
            "media_sha256": repurpose.sha256(media),
            "rendered": observed,
            "audio_policy": "unchanged source time; no fetched or added audio",
        }
        out.mkdir()
        try:
            media.rename(out / "clip.mp4")
            (out / "receipt.json").write_bytes(canonical(receipt))
        except OSError:
            shutil.rmtree(out)
            raise
    return receipt


def correct_captions(alignment_path, patch, *, duration_ms):
    exact(patch, {"schema", "alignment_sha256", "speech_approval_ref", "corrections"})
    require(patch["schema"] == 1, "Unsupported patch")
    identity(patch["speech_approval_ref"])
    words, original_sha = bounded_json(alignment_path, patch["alignment_sha256"])
    caption_studio.normalize_words(words, duration_ms)
    corrected = [dict(w) for w in words]
    changes = patch["corrections"]
    require(isinstance(changes, list) and 1 <= len(changes) <= 500, "Expected explicit corrections")
    seen = set()
    for c in changes:
        exact(c, {"index", "old_text", "new_text", "reason", "reviewed_original_audio"})
        i = integer(c["index"], 0, len(words) - 1)
        require(i not in seen, "Conflicting correction")
        seen.add(i)
        require(c["reviewed_original_audio"] is True, "Listen to exact original audio first")
        require(c["old_text"] == words[i]["text"], "Stale text correction")
        caption_studio.safe_text(c["new_text"])
        require(c["new_text"] != c["old_text"], "No caption change")
        shot_review.note(c["reason"])
        corrected[i]["text"] = c["new_text"]
    caption_studio.normalize_words(corrected, duration_ms)
    return corrected, {
        "schema": 1,
        "status": "private_review_required",
        "source_alignment_sha256": original_sha,
        "patch_sha256": content_sha(patch),
        "corrected_alignment_sha256": content_sha(corrected),
        "changes": changes,
        "timings_and_speakers_unchanged": True,
        "publication_authorized": False,
    }


def caption_review(alignment_path, patch, out, font, duration_ms, width, height):
    corrected, receipt = correct_captions(alignment_path, patch, duration_ms=duration_ms)
    out = fresh_directory(out)
    with tempfile.TemporaryDirectory(prefix=".editorial-caption-", dir=out.parent) as folder:
        staged = Path(folder)
        alignment = staged / "corrected.json"
        alignment.write_bytes(canonical(corrected))
        report = caption_studio.build(
            alignment,
            staged / "captions",
            font,
            source_sha256=receipt["corrected_alignment_sha256"],
            approval_ref=patch["speech_approval_ref"],
            duration_ms=duration_ms,
            width=width,
            height=height,
        )
        (staged / "captions" / "corrected-alignment.json").write_bytes(canonical(corrected))
        receipt["caption_report"] = report["quality"]
        (staged / "captions" / "correction-receipt.json").write_bytes(canonical(receipt))
        # Destination must still not exist; move each output into new dir.
        out.mkdir()
        try:
            for f in (staged / "captions").iterdir():
                f.rename(out / f.name)
        except OSError:
            shutil.rmtree(out)
            raise
    return receipt


def scoped_note(database, root, payload):
    """Read and verify ledger evidence, export immutable range/asset note (not approval)."""
    exact(
        payload,
        {
            "schema",
            "version_id",
            "artifact_sha256",
            "manifest_raw_sha256",
            "first_frame",
            "last_frame",
            "asset",
            "severity",
            "note",
        },
    )
    require(payload["schema"] == 1, "Unsupported note schema")
    identity(payload["version_id"])
    shot_review.sha(payload["artifact_sha256"])
    shot_review.sha(payload["manifest_raw_sha256"])
    require(payload["severity"] in shot_review.SEVERITIES, "Invalid severity")
    shot_review.note(payload["note"])
    c = shot_review.open_db(database, True)
    try:
        c.execute("BEGIN")
        v = shot_review.row(c, "versions", payload["version_id"])
        require(
            v["superseded_by"] is None and v["artifact_sha256"] == payload["artifact_sha256"],
            "Stale version or artifact",
        )
        require(
            shot_review.effective(c, v) in {"draft", "in_review", "approved"},
            "Version requires a current evidence chain",
        )
        m = c.execute("SELECT * FROM manifests WHERE version_id=?", (v["id"],)).fetchone()
        require(
            m is not None and m["raw_sha256"] == payload["manifest_raw_sha256"],
            "Exact manifest required",
        )
        sh, _, ep = shot_review.shot_context(c, v["shot_id"])
        first = integer(payload["first_frame"], sh["first"], sh["last"])
        last = integer(payload["last_frame"], first, sh["last"])
        asset = payload["asset"]
        if asset is not None:
            exact(asset, {"id", "version", "sha256"})
            identity(asset["id"])
            integer(asset["version"], 1, 9999)
            shot_review.sha(asset["sha256"])
            a = c.execute(
                "SELECT a.* FROM assets a JOIN version_assets va ON a.id=va.asset_id "
                "AND a.version=va.asset_version WHERE va.version_id=? AND a.id=? "
                "AND a.version=?",
                (v["id"], asset["id"], asset["version"]),
            ).fetchone()
            require(
                a is not None and a["sha256"] == asset["sha256"], "Asset is not pinned to exact version"
            )
        size = shot_review.evidence(c, v, root)
        return {
            **payload,
            "note_sha256": content_sha(payload),
            "shot_id": sh["id"],
            "episode_id": ep["id"],
            "fps": ep["fps"],
            "start_seconds": (first - 1) / ep["fps"],
            "end_seconds": last / ep["fps"],
            "shot_relative_range": [first - sh["first"] + 1, last - sh["first"] + 1],
            "verified_bytes": size,
            "status": "private_editorial_note",
            "ledger_mutated": False,
            "publication_authorized": False,
        }
    finally:
        c.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "render"):
        s = sub.add_parser(name)
        s.add_argument("source", type=Path)
        s.add_argument("editorial", type=Path)
        s.add_argument("alignment", type=Path)
        if name == "render":
            s.add_argument("--clip-id", required=True)
            s.add_argument("--out", required=True, type=Path)
            s.add_argument("--width", default=720, type=int)
            s.add_argument("--height", default=1280, type=int)
    s = sub.add_parser("captions")
    for key in ("alignment", "patch", "out", "font"):
        s.add_argument(key, type=Path)
    s.add_argument("--duration-ms", type=int, required=True)
    s.add_argument("--width", type=int, default=720)
    s.add_argument("--height", type=int, default=1280)
    s = sub.add_parser("note")
    for key in ("database", "artifact_root", "payload"):
        s.add_argument(key, type=Path)
    s.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command in ("plan", "render"):
        editorial, _ = bounded_json(args.editorial)
        if args.command == "plan":
            result = plan(args.source, editorial, args.alignment)
        else:
            result = render(
                args.source,
                editorial,
                args.alignment,
                args.clip_id,
                args.out,
                width=args.width,
                height=args.height,
            )
    elif args.command == "captions":
        patch, _ = bounded_json(args.patch)
        result = caption_review(
            args.alignment, patch, args.out, args.font, args.duration_ms, args.width, args.height
        )
    else:
        payload, _ = bounded_json(args.payload)
        result = scoped_note(args.database, args.artifact_root, payload)
        note_path = fresh_directory(args.out)
        with note_path.open("xb") as f:
            f.write(canonical(result))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
