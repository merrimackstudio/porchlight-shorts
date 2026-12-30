"""Exact 24fps speech-cue interchange and optional native Blender face bake; review only."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import wave
from fractions import Fraction
from pathlib import Path

VISEMES = tuple("ABCDEFGHX")
FACE_CHANNELS = ("blink_left", "blink_right", "brow_raise", "brow_frown", "smile", "squint")
FPS = 24


class LipSyncError(ValueError):
    pass


def _str(v, label):
    if not isinstance(v, str) or not v.strip():
        raise LipSyncError(f"{label} required")
    return v


def _int(v, label, a, b):
    if type(v) is not int or not a <= v <= b:
        raise LipSyncError(f"{label} must be integer {a}..{b}")
    return v


def _fraction(v, label):
    if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
        raise LipSyncError(f"{label} must be finite and nonnegative")
    return Fraction(str(v))


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _read(base, path, wanted, max_bytes):
    target = (base / _str(path, "path")).resolve()
    if (
        not target.is_relative_to(base.resolve())
        or not target.is_file()
        or target.stat().st_size > max_bytes
    ):
        raise LipSyncError("input must be bounded local file within manifest directory")
    data = target.read_bytes()
    if not isinstance(wanted, str) or not re.fullmatch("[a-f0-9]{64}", wanted) or _hash(data) != wanted:
        raise LipSyncError("input SHA-256 mismatch")
    return data


def _pcm_len(data, sr):
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            if (
                w.getframerate() != sr
                or w.getsampwidth() != 2
                or w.getcomptype() != "NONE"
                or w.getnchannels() not in (1, 2)
            ):
                raise LipSyncError("exact PCM16 mono/stereo source at declared sample rate required")
            frames = w.getnframes()
            if len(w.readframes(frames)) != frames * w.getnchannels() * 2:
                raise LipSyncError("truncated approved stem")
            return frames
    except (wave.Error, EOFError) as ex:
        raise LipSyncError("invalid approved WAV stem") from ex


def _spans(rows, duration, kind):
    if not isinstance(rows, list) or len(rows) > 100000:
        raise LipSyncError("bounded ordered alignment list required")
    previous = Fraction(0)
    result = []
    for r in rows:
        if not isinstance(r, dict):
            raise LipSyncError("alignment row must be object")
        a = _fraction(r.get("start"), "start")
        b = _fraction(r.get("end"), "end")
        if not previous <= a < b <= duration:
            raise LipSyncError("alignment must be ordered, nonoverlapping, within exact stem.")
        value = r.get("value") if kind == "rhubarb" else r.get("text")
        if kind == "rhubarb" and value not in VISEMES:
            raise LipSyncError("Rhubarb shapes must be A–H/X")
        if kind == "provider_words":
            token_type = r.get("type", "word")
            if token_type not in ("word", "spacing", "audio_event"):
                raise LipSyncError("unknown provider token type")
            if token_type != "word":
                previous = b
                continue  # silence/spacing/audio events never imply a spoken mouth shape
            _str(value, "word text")
        result.append((a, b, value))
        previous = b
    return result


def _occupancy(events, frames, shapes=None):
    """Exact rational frame overlap, evaluated on [f/24,(f+1)/24)."""
    events = sorted(events)
    idx = 0
    result = []
    for frame in range(frames):
        a = Fraction(frame, FPS)
        b = Fraction(frame + 1, FPS)
        while idx < len(events) and events[idx][1] <= a:
            idx += 1
        k = idx
        weights = {v: Fraction(0) for v in shapes} if shapes else None
        occupied = Fraction(0)
        while k < len(events) and events[k][0] < b:
            start, end, value = events[k]
            amount = max(Fraction(0), min(b, end) - max(a, start)) * FPS
            if shapes:
                weights[value] += amount
            else:
                occupied += amount
            k += 1
        if shapes:
            voiced = sum(weights[v] for v in shapes if v != "X")
            if voiced > 1:
                raise LipSyncError("overlapping same-role viseme windows")
            # X includes explicitly timed rest plus unobserved intervals. Never infer missing mouth data.
            floats = [round(float(weights[v]), 6) for v in shapes[:-1]]
            total = sum(floats)
            if total > 1:
                floats = [v / total for v in floats]
            result.append([*floats, max(0.0, 1 - sum(floats))])
        else:
            if occupied > 1:
                raise LipSyncError("overlapping same-role word intervals")
            result.append(round(float(occupied), 6))
    return result


def _face(events, roles, frames):
    values = {role: {c: [0.0] * frames for c in FACE_CHANNELS} for role in roles}
    if not isinstance(events, list) or len(events) > 2000:
        raise LipSyncError("face_events must be bounded list")
    for e in events:
        if (
            not isinstance(e, dict)
            or e.get("role") not in roles
            or e.get("channel") not in FACE_CHANNELS
        ):
            raise LipSyncError("face events must address an independent visible-character channel")
        role = e["role"]
        ch = e["channel"]
        start = _int(e.get("start_frame"), "start_frame", 0, frames - 1)
        peak = _int(e.get("peak_frame"), "peak_frame", start, frames - 1)
        end = _int(e.get("end_frame"), "end_frame", peak + 1, frames)
        weight = _fraction(e.get("peak_weight"), "peak_weight")
        if weight > 1:
            raise LipSyncError("face weight must be <= 1")
        _str(e.get("direction_ref"), "authored facial direction reference")
        for f in range(start, end):
            x = Fraction(f - start, peak - start) if f < peak else Fraction(end - f, end - peak)
            old = values[role][ch][f]
            values[role][ch][f] = max(old, round(float(weight * x), 6))
    return values


def compile_manifest(manifest, folder):
    """Validate exact source/alignments, emit compatible occupancy, word activity and expression tracks."""
    if (
        not isinstance(manifest, dict)
        or manifest.get("fps") != FPS
        or type(manifest.get("fps")) is not int
    ):
        raise LipSyncError("24fps exact frame basis required")
    frames = _int(manifest.get("frames"), "frames", 1, 24 * 900)
    sr = _int(manifest.get("sample_rate"), "sample_rate", 8000, 96000)
    if sr % FPS:
        raise LipSyncError("sample rate must divide into exact 24fps frame intervals")
    roles = manifest.get("roles")
    if (
        not isinstance(roles, list)
        or not 1 <= len(roles) <= 24
        or any(
            not isinstance(r, str) or not r.strip() or r.strip().casefold() == "narrator" for r in roles
        )
        or len(set(r.casefold() for r in roles)) != len(roles)
        or frames * len(roles) > 250000
    ):
        raise LipSyncError("unique visible roles required; off-screen narrator is excluded")
    duration = Fraction(frames, FPS)
    timeline = {r: [] for r in roles}
    word_events = {r: [] for r in roles}
    spans = {r: [] for r in roles}
    evidence = []
    voices = {}
    ids = set()
    folder = Path(folder)
    tracks = manifest.get("tracks")
    if not isinstance(tracks, list) or not tracks or len(tracks) > 500:
        raise LipSyncError("approved exact tracks required")
    for row in tracks:
        if not isinstance(row, dict) or row.get("role") not in roles:
            raise LipSyncError("track role must be visible cast")
        role = row["role"]
        cue_id = _str(row.get("cue_id"), "cue_id")
        if cue_id in ids:
            raise LipSyncError("duplicate cue id")
        ids.add(cue_id)
        voice = _str(row.get("voice_id"), "voice_id")
        if role in voices and voices[role] != voice:
            raise LipSyncError("same character cannot change voice ID")
        if voice in voices.values() and voices.get(role) != voice:
            raise LipSyncError("distinct characters require distinct voice IDs")
        voices[role] = voice
        if row.get("approved") is not True or row.get("kind") != "original_speech":
            raise LipSyncError("exact approved original speech required")
        _str(row.get("approval_ref"), "approval_ref")
        _str(row.get("rights_ref"), "rights_ref")
        stem = row.get("stem_sha256")
        alignment_sha = row.get("alignment_sha256")
        if row.get("alignment_stem_sha256") != stem:
            raise LipSyncError("alignment is not bound to exact source stem hash")
        _str(row.get("alignment_ref"), "alignment provenance")
        data = _read(folder, row.get("stem_file"), stem, 160_000_000)
        sample_len = _pcm_len(data, sr)
        if sample_len <= 0:
            raise LipSyncError("empty source stem")
        start_sample = _int(row.get("offset_samples"), "offset_samples", 0, frames * sr // FPS - 1)
        offset = Fraction(start_sample, sr)
        length = Fraction(sample_len, sr)
        if offset + length > duration:
            raise LipSyncError("source extends beyond video frame timeline")
        for a, b in spans[role]:
            if max(a, offset) < min(b, offset + length):
                raise LipSyncError("overlapping same-character tracks")
        spans[role].append((offset, offset + length))
        kind = row.get("alignment_kind")
        if kind not in ("rhubarb", "provider_words"):
            raise LipSyncError("alignment_kind must be rhubarb or provider_words")
        doc = json.loads(_read(folder, row.get("alignment_file"), alignment_sha, 8_000_000))
        if not isinstance(doc, dict):
            raise LipSyncError("alignment object required")
        if kind == "rhubarb":
            meta = doc.get("metadata")
            if not isinstance(meta, dict):
                raise LipSyncError("Rhubarb metadata required")
            declared = _fraction(meta.get("duration"), "Rhubarb duration")
            # Rhubarb reports durations truncated to a centisecond, not exact sample counts.
            if declared <= 0 or declared > length or length - declared > Fraction(1, 100):
                raise LipSyncError("Rhubarb duration disagrees with actual stem")
            parsed = _spans(doc.get("mouthCues"), declared, kind)
            if not parsed:
                raise LipSyncError("Rhubarb mouth cue list is empty")
            timeline[role].extend((a + offset, b + offset, v) for a, b, v in parsed)
        else:
            # The provider supplied word times only. No phoneme or mouth shape is invented.
            parsed = _spans(doc.get("words"), length, kind)
            if not parsed:
                raise LipSyncError("provider word list is empty")
            word_events[role].extend((a + offset, b + offset, v) for a, b, v in parsed)
        evidence.append(
            {
                "cue_id": cue_id,
                "role": role,
                "voice_id": voice,
                "stem_sha256": stem,
                "alignment_sha256": alignment_sha,
                "alignment_kind": kind,
                "offset_samples": start_sample,
                "stem_samples": sample_len,
                "approval_ref": row["approval_ref"],
                "rights_ref": row["rights_ref"],
                "alignment_ref": row["alignment_ref"],
                "cue_count": len(parsed),
            }
        )
    word_rows = {
        r: [
            {"start_seconds": float(a), "end_seconds": float(b), "text": v}
            for a, b, v in sorted(word_events[r])
        ]
        for r in roles
    }
    role_weights = {r: _occupancy(timeline[r], frames, VISEMES) for r in roles}
    activity = {r: _occupancy(word_events[r], frames) for r in roles}
    face = _face(manifest.get("face_events", []), roles, frames)
    unresolved = [x["cue_id"] for x in evidence if x["alignment_kind"] == "provider_words"]
    return {
        "format": "porchlight-viseme-weights/1",
        "fps": FPS,
        "frames": frames,
        "visemes": list(VISEMES),
        "role_weights": role_weights,
        "word_activity": activity,
        "word_events": word_rows,
        "face_channels": face,
        "timing": "exact rational 24fps occupancy; X silence/rest/unknown; word-only has no inferred visemes",
        "evidence": evidence,
        "word_only_tracks": unresolved,
        "sample_rate": sr,
        "state": "word_alignment_review_required" if unresolved else "viseme_review_required",
        "naturalness_verified": False,
        "phoneme_timing_verified": False,
        "publication_authorized": False,
    }


def bake_blender(report, bindings, scene=None):
    """Bake review data to pre-existing shape keys on an isolated Blender copy.

    bindings: role -> {'object': object_name, 'visemes': {A: actual_key,...,X: actual_key},
                       'face': {blink_left: key_name,...}, 'word_activity': optional independent key}
    Existing animation/driver data is rejected rather than replaced. A caller should save a separate .blend.
    """
    import bpy  # optional local Blender runtime, never imported by normal compile

    scene = scene or bpy.context.scene
    if (
        not isinstance(report, dict)
        or report.get("format") != "porchlight-viseme-weights/1"
        or report.get("fps") != FPS
        or report.get("visemes") != list(VISEMES)
    ):
        raise LipSyncError("invalid or incompatible lip-sync report")
    for role, rows in report.get("role_weights", {}).items():
        if len(rows) != report.get("frames") or any(
            not isinstance(row, list)
            or len(row) != len(VISEMES)
            or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in row)
            or abs(sum(row) - 1) > 1e-5
            for row in rows
        ):
            raise LipSyncError("invalid normalized viseme rows")
    if (
        scene.render.fps != FPS
        or scene.render.fps_base != 1
        or scene.frame_start != 1
        or scene.frame_end != report["frames"]
    ):
        raise LipSyncError("Blender scene must use exact 24fps and frame 1..report.frames")
    roles = set(report["role_weights"])
    if set(bindings) != roles:
        raise LipSyncError("one explicit shape-key mapping per visible role required")
    seen = set()
    plans = []
    for role in sorted(roles):
        cfg = bindings[role]
        obj = bpy.data.objects.get(_str(cfg.get("object"), "object name"))
        if obj is None or obj.type != "MESH" or obj.data.shape_keys is None:
            raise LipSyncError("bound object lacks native mesh shape keys")
        keydata = obj.data.shape_keys
        if keydata.as_pointer() in seen or keydata.animation_data is not None:
            raise LipSyncError("shared or existing animation data must not be overwritten")
        seen.add(keydata.as_pointer())
        vis = cfg.get("visemes")
        face = cfg.get("face", {})
        if (
            not isinstance(vis, dict)
            or set(vis) != set(VISEMES)
            or not isinstance(face, dict)
            or set(face) - set(FACE_CHANNELS)
        ):
            raise LipSyncError("complete viseme mapping and independent face channels required")
        if any(any(report["face_channels"][role][c]) and c not in face for c in FACE_CHANNELS):
            raise LipSyncError("authored face channel has no native shape-key binding")
        mapping = {
            name: [row[i] for row in report["role_weights"][role]] for i, name in enumerate(VISEMES)
        }
        channels = [(vis[v], mapping[v]) for v in VISEMES] + [
            (face[c], report["face_channels"][role][c]) for c in face
        ]
        if cfg.get("word_activity") is not None:
            channels.append((cfg["word_activity"], report["word_activity"][role]))
        names = [_str(name, "shape key name") for name, _ in channels]
        if len(set(names)) != len(names):
            raise LipSyncError("face/word/viseme bindings must be distinct")
        keys = []
        for name, curve in channels:
            key = keydata.key_blocks.get(name)
            if key is None or key == keydata.reference_key or key.slider_min > 0 or key.slider_max < 1:
                raise LipSyncError("missing, basis, or incompatible native shape key")
            if len(curve) != report["frames"] or any(
                not math.isfinite(v) or not 0 <= v <= 1 for v in curve
            ):
                raise LipSyncError("invalid bake curve")
            keys.append((key, curve))
        plans.append((role, keydata, keys))
    counts = {}
    # Validate all role mappings before any native data modification.
    for role, keydata, keys in plans:
        n = 0
        for key, curve in keys:
            for index, value in enumerate(curve, 1):
                key.value = value
                if not key.keyframe_insert(data_path="value", frame=index):
                    raise LipSyncError("Blender refused shape-key insertion")
                n += 1
        action = keydata.animation_data.action
        for curve in action.fcurves:
            for point in curve.keyframe_points:
                point.interpolation = "LINEAR"
        counts[role] = n
    scene.frame_set(1)
    return {"native_keyframes": counts, "fps": FPS, "frames": report["frames"], "review_only": True}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args(argv)
    try:
        report = compile_manifest(json.loads(a.manifest.read_text(encoding="utf-8")), a.manifest.parent)
        with a.output.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
        print(
            json.dumps(
                {
                    "output": str(a.output),
                    "state": report["state"],
                    "frames": report["frames"],
                    "word_only_tracks": report["word_only_tracks"],
                }
            )
        )
    except (LipSyncError, ValueError, TypeError, KeyError, OSError) as exc:
        p.exit(2, f"lip sync: {exc}\n")


if __name__ == "__main__":
    main()
