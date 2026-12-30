"""Local, sample-accurate original dialogue/foley mixer and objective QA. No publishing or music."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import subprocess
import sys
import tempfile
import wave
from array import array
from collections import defaultdict
from pathlib import Path


class MixError(ValueError):
    pass


def _required(v, label):
    if not isinstance(v, str) or not v.strip():
        raise MixError(f"{label} required")
    return v.strip()


def _integer(v, label, lo=0, hi=None):
    if type(v) is not int or v < lo or (hi is not None and v > hi):
        raise MixError(f"invalid {label}")
    return v


def _number(v, label, lo, hi):
    if type(v) not in (int, float) or not math.isfinite(v) or not lo <= v <= hi:
        raise MixError(f"invalid {label}")
    return float(v)


def _sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def _db(x):
    return 20 * math.log10(x) if x > 0 else None


def _gain(db):
    return 10 ** (db / 20)


def _round(v):
    return round(v, 3) if v is not None and math.isfinite(v) else None


def _rms(x):
    return math.sqrt(sum(v * v for v in x) / len(x)) if x else 0.0


def _finite(s):
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def _exec(args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise MixError(f"local media tool failed: {type(ex).__name__}") from ex
    if r.returncode:
        raise MixError(f"local tool {Path(args[0]).name} failed: {r.stderr[-500:]}")
    return r.stdout, r.stderr


def _ffmpeg_input(path, sr, ch, raw):
    return (
        ["-f", "f32le", "-ar", str(sr), "-ac", str(ch), "-i", str(path)] if raw else ["-i", str(path)]
    )


def measure(path, sr, ch, *, target=-16.0, peak=-1.0, raw=False):
    inp = _ffmpeg_input(path, sr, ch, raw)
    base = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "info", *inp]
    _, log = _exec(
        base + ["-af", f"loudnorm=I={target}:LRA=7:TP={peak}:print_format=json", "-f", "null", "-"]
    )
    matches = re.findall(r'\{\s*"input_i"[\s\S]*?\}', log)
    if not matches:
        raise MixError("FFmpeg loudnorm did not return input measurements")
    loud = json.loads(matches[-1])
    _, ebu = _exec(base + ["-af", "ebur128=peak=true:framelog=verbose", "-f", "null", "-"])
    summary = ebu.rsplit("Summary:", 1)[-1]

    def capture(regex, text):
        m = re.search(regex, text)
        return _finite(m.group(1)) if m else None

    _, stats = _exec(base + ["-af", "aformat=sample_fmts=flt,astats=reset=0", "-f", "null", "-"])
    # astats logs per-channel and Overall; use only overall statistics.
    overall = stats.rsplit("Overall", 1)[-1]
    report = {
        "loudnorm": {
            k: _finite(loud.get(k)) for k in ("input_i", "input_tp", "input_lra", "input_thresh")
        },
        "ebur128": {
            "integrated_lufs": capture(r"\bI:\s*([-+\d.inf]+)\s+LUFS", summary),
            "loudness_range_lu": capture(r"\bLRA:\s*([-+\d.inf]+)\s+LU", summary),
            "true_peak_dbtp": capture(r"\bPeak:\s*([-+\d.inf]+)\s+dBFS", summary),
        },
        "astats": {
            k: capture(reg, overall)
            for k, reg in {
                "peak_dbfs": r"Peak level dB:\s*([-+\d.inf]+)",
                "rms_dbfs": r"RMS level dB:\s*([-+\d.inf]+)",
                "nan_count": r"Number of NaNs:\s*([-+\d.inf]+)",
                "inf_count": r"Number of Infs:\s*([-+\d.inf]+)",
                "samples": r"Number of samples:\s*([-+\d.inf]+)",
            }.items()
        },
    }
    return report


def _read_stem(row, base, sr, ch, end, start):
    # Inputs must be explicitly supplied files under the operator's manifest directory.
    path = (base / _required(row.get("path"), "stem path")).resolve()
    if not path.is_relative_to(base.resolve()) or not path.is_file():
        raise MixError("stem must be a file inside manifest directory")
    sha = row.get("sha256")
    # Hash and decode the same in-memory bytes, not two potentially changing reads.
    if path.stat().st_size > (end - start) * ch * 2 + 1_048_576:
        raise MixError("stem file has excessive size for the approved cue")
    blob = path.read_bytes()
    if (
        not isinstance(sha, str)
        or not re.fullmatch("[0-9a-f]{64}", sha)
        or hashlib.sha256(blob).hexdigest() != sha
    ):
        raise MixError("stem SHA-256 missing or does not match exact bytes")
    try:
        with wave.open(io.BytesIO(blob), "rb") as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getcomptype()) != (
                sr,
                ch,
                2,
                "NONE",
            ):
                raise MixError(
                    "stems must be uncompressed PCM16 WAV with matching sample rate and channel count; no implicit conversion"
                )
            if w.getnframes() != end - start:
                raise MixError("clip sample count does not match cue; trimming/padding is forbidden")
            data = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as ex:
        raise MixError("invalid PCM WAV stem") from ex
    pcm = array("h")
    pcm.frombytes(data)
    if sys.byteorder != "little":
        pcm.byteswap()
    if len(pcm) != (end - start) * ch:
        raise MixError("truncated WAV stem")
    return pcm


def _intervals(rows):
    out = []
    for start, end in sorted(rows):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def _gaps(active, duration):
    last = 0
    out = []
    for start, end in active:
        if start > last:
            out.append((last, start))
        last = end
    if last < duration:
        out.append((last, duration))
    return out


def _write_raw(path, values):
    if sys.byteorder != "little":
        values.byteswap()
    with path.open("wb") as f:
        values.tofile(f)
    if sys.byteorder != "little":
        values.byteswap()


def _probe(path):
    data, _ = _exec(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate,channels,duration_ts,time_base",
            "-of",
            "json",
            str(path),
        ]
    )
    rows = json.loads(data).get("streams", [])
    if len(rows) != 1:
        raise MixError("expected exactly one output audio stream")
    stream = rows[0]
    num, den = map(int, stream["time_base"].split("/"))
    sr = int(stream["sample_rate"])
    samples = int(stream["duration_ts"]) * num * sr
    if samples % den:
        raise MixError("nonintegral decoded duration in samples")
    return {"sample_rate": sr, "channels": int(stream["channels"]), "duration_samples": samples // den}


def validate_and_mix(manifest, base, output):
    """Create one review-only mix and QA report; leave supplied stems unchanged."""
    if not isinstance(manifest, dict) or "music" in manifest:
        raise MixError("dialogue/foley only; music is not accepted")
    version = _required(manifest.get("version"), "version")
    sr = _integer(manifest.get("sample_rate"), "sample_rate", 8000, 96000)
    ch = _integer(manifest.get("channels"), "channels", 1, 2)
    duration = _integer(manifest.get("duration_samples"), "duration_samples", 1, sr * 600)
    if duration * ch > 60_000_000:
        raise MixError("timeline too large for offline review mixer")
    target = _number(manifest.get("target_lufs", -16), "target_lufs", -24, -12)
    ceiling = _number(manifest.get("true_peak_ceiling_dbtp", -1), "true_peak_ceiling_dbtp", -6, -1)
    speech_rms = _number(
        manifest.get("speech_target_rms_dbfs", -20), "speech_target_rms_dbfs", -30, -12
    )
    effect_db = _number(manifest.get("foley_gain_db", -10), "foley_gain_db", -36, 0)
    duck_db = _number(manifest.get("duck_db", -12), "duck_db", -36, -6)
    fade = _integer(manifest.get("duck_fade_ms", 50), "duck_fade_ms", 10, 250) * sr // 1000
    allow_overlap = manifest.get("allow_dialogue_overlap", False)
    if type(allow_overlap) is not bool:
        raise MixError("allow_dialogue_overlap must be Boolean")
    speaker_stats = defaultdict(lambda: [0.0, 0])
    speaker_voices = {}
    cue_ids = set()
    clips = []
    input_issues = []
    dialogue = manifest.get("dialogue")
    foley = manifest.get("foley", [])
    if not isinstance(dialogue, list) or not dialogue or not isinstance(foley, list):
        raise MixError("approved dialogue and optional foley list required")
    for role, rows in [("dialogue", dialogue), ("foley", foley)]:
        for row in rows:
            if not isinstance(row, dict):
                raise MixError("cue must be object")
            cid = _required(row.get("cue_id"), "cue_id")
            if cid in cue_ids:
                raise MixError("duplicate cue id")
            cue_ids.add(cid)
            start = _integer(row.get("start_sample"), "start_sample", 0, duration - 1)
            end = _integer(row.get("end_sample"), "end_sample", start + 1, duration)
            kind = row.get("kind")
            if (role == "dialogue" and kind != "original_speech") or (
                role == "foley" and kind not in ("original_foley", "licensed_foley")
            ):
                raise MixError(
                    "only approved original speech and original/licensed non-musical foley permitted"
                )
            _required(row.get("rights_ref"), "rights_ref")
            _required(row.get("approval_ref"), "approval_ref")
            if row.get("approved") is not True:
                raise MixError("explicit exact-stem approval required")
            pcm = _read_stem(row, Path(base), sr, ch, end, start)
            # Integer squared sums are exact; full-scale source cannot be repaired by a mix.
            energy = sum(v * v for v in pcm) / (32768.0**2)
            rms = math.sqrt(energy / len(pcm))
            full_scale = sum(v in (-32768, 32767) for v in pcm)
            if full_scale:
                input_issues.append(
                    {"cue": cid, "issue": "source_full_scale_samples", "count": full_scale}
                )
            if role == "dialogue":
                speaker = _required(row.get("speaker_id"), "speaker_id")
                voice = _required(row.get("voice_id"), "voice_id")
                if speaker in speaker_voices and speaker_voices[speaker] != voice:
                    raise MixError("a character has inconsistent voice identity")
                if voice in speaker_voices.values() and speaker_voices.get(speaker) != voice:
                    raise MixError("characters must maintain distinct voice IDs")
                speaker_voices[speaker] = voice
                speaker_stats[speaker][0] += energy
                speaker_stats[speaker][1] += len(pcm)
                if rms == 0:
                    input_issues.append({"cue": cid, "issue": "silent_dialogue"})
            else:
                speaker = None
                voice = None
            clips.append((role, row, cid, start, end, pcm, speaker, voice, rms, full_scale))
    intervals = sorted((c[3], c[4]) for c in clips if c[0] == "dialogue")
    if not allow_overlap and sum(b - a for a, b in intervals) != sum(
        b - a for a, b in _intervals(intervals)
    ):
        raise MixError("overlapping dialogue requires explicit allow_dialogue_overlap")
    active = _intervals(intervals)
    gaps = _gaps(active, duration)
    marked = []
    gap_rows = manifest.get("intentional_gaps", [])
    if not isinstance(gap_rows, list) or any(not isinstance(r, dict) for r in gap_rows):
        raise MixError("intentional_gaps must be a list of justified interval objects")
    for row in gap_rows:
        a = _integer(row.get("start_sample"), "gap start", 0, duration - 1)
        b = _integer(row.get("end_sample"), "gap end", a + 1, duration)
        _required(row.get("reason"), "intentional gap reason")
        if not any(ga <= a < b <= gb for ga, gb in gaps):
            raise MixError("intentional gap overlaps an actual dialogue cue")
        marked.append((a, b, row["reason"]))
    gap_report = [
        {
            "start_sample": a,
            "end_sample": b,
            "duration_ms": round((b - a) * 1000 / sr, 2),
            "intentional": any(ga <= a and gb >= b for ga, gb, _ in marked),
            "reasons": [reason for ga, gb, reason in marked if ga <= a and gb >= b],
        }
        for a, b in gaps
    ]
    # Consistent per-character gain preserves the intra-voice dynamics and words.
    gain_by_speaker = {}
    for speaker, (energy, n) in speaker_stats.items():
        raw_level = _db(math.sqrt(energy / n))
        gain_by_speaker[speaker] = (
            max(-12, min(12, speech_rms - raw_level)) if raw_level is not None else 0.0
        )
    speech = array("f", [0.0]) * (duration * ch)
    effects = array("f", [0.0]) * (duration * ch)
    envelope = array("f", [1.0]) * duration
    duck = _gain(duck_db)
    mask = bytearray(duration)
    for a, b in active:
        mask[a:b] = b"\x01" * (b - a)
        for i in range(max(0, a - fade), min(duration, b + fade)):
            depth = (
                1.0
                if a <= i < b
                else ((i - (a - fade)) / max(1, fade) if i < a else ((b + fade - i) / max(1, fade)))
            )
            envelope[i] = min(envelope[i], 1 - (1 - duck) * max(0, min(depth, 1)))
    cue_report = []
    for role, row, cid, start, end, pcm, speaker, voice, rms, full_scale in clips:
        gain_db = gain_by_speaker[speaker] if role == "dialogue" else effect_db
        gain = _gain(gain_db) / 32768.0
        bus = speech if role == "dialogue" else effects
        for i, v in enumerate(pcm):
            p = start * ch + i
            bus[p] += v * gain * (envelope[start + i // ch] if role == "foley" else 1)
        cue_report.append(
            {
                "cue_id": cid,
                "kind": row["kind"],
                "speaker_id": speaker,
                "voice_id": voice,
                "sha256": row["sha256"],
                "approval_ref": row["approval_ref"],
                "rights_ref": row["rights_ref"],
                "start_sample": start,
                "end_sample": end,
                "raw_rms_dbfs": _round(_db(rms)),
                "gain_db": _round(gain_db),
                "source_full_scale_samples": full_scale,
            }
        )
    for cue in cue_report:
        if cue["kind"] == "original_speech":
            a, b = cue["start_sample"] * ch, cue["end_sample"] * ch
            fx_energy = sum(effects[i] ** 2 for i in range(a, b))
            raw_db = cue["raw_rms_dbfs"]
            cue_energy = (b - a) * _gain(raw_db + cue["gain_db"]) ** 2 if raw_db is not None else 0
            cue["dialogue_to_foley_db_proxy"] = (
                _round(10 * math.log10(cue_energy / fx_energy))
                if cue_energy > 0 and fx_energy > 0
                else None
            )
            cue["foley_energy_present"] = fx_energy > 0
    speech_energy = effect_energy = 0.0
    n = 0
    for frame, on in enumerate(mask):
        if on:
            for c in range(ch):
                p = frame * ch + c
                speech_energy += speech[p] ** 2
                effect_energy += effects[p] ** 2
                n += 1
    ratio = (
        10 * math.log10(speech_energy / effect_energy)
        if speech_energy > 0 and effect_energy > 0
        else None
    )
    # Mix float raw first to avoid clipping before fixed-gain normalization.
    for i, value in enumerate(effects):
        speech[i] += value
    del effects, envelope, mask, clips
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    destination = output / f"dialogue-{key}"
    if destination.exists():
        raise MixError("review bundle already exists; not overwritten")
    with tempfile.TemporaryDirectory(prefix="dialogue-mix-", dir=output) as td:
        temp = Path(td)
        raw = temp / "mix.f32le"
        wav = temp / "review_mix.wav"
        _write_raw(raw, speech)
        del speech
        before = measure(raw, sr, ch, target=target, peak=ceiling, raw=True)
        loud = before["loudnorm"]["input_i"]
        tp = before["loudnorm"]["input_tp"]
        if loud is None or tp is None:
            raise MixError("input audio has no measurable integrated loudness/true peak")
        gain_db = min(
            target - loud, ceiling - tp - 0.15
        )  # fixed gain only; no stretching, pitch changes, dynamic loudnorm or word trimming
        _exec(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "f32le",
                "-ar",
                str(sr),
                "-ac",
                str(ch),
                "-i",
                str(raw),
                "-af",
                f"volume={gain_db:.8f}dB",
                "-ar",
                str(sr),
                "-ac",
                str(ch),
                "-c:a",
                "pcm_s24le",
                "-n",
                str(wav),
            ]
        )
        after = measure(wav, sr, ch, target=target, peak=ceiling)
        probe = _probe(wav)
        if probe != {"sample_rate": sr, "channels": ch, "duration_samples": duration}:
            raise MixError("output sample count/rate/channel mismatch")
        issues = list(input_issues)
        final_loud = after["loudnorm"]["input_i"]
        final_peak = after["loudnorm"]["input_tp"]
        ebu_peak = after["ebur128"]["true_peak_dbtp"]
        sample_peak = after["astats"]["peak_dbfs"]
        if (
            final_loud is None
            or abs(final_loud - target) > 1.0
            or after["ebur128"]["integrated_lufs"] is None
            or abs(after["ebur128"]["integrated_lufs"] - target) > 1.0
        ):
            issues.append({"issue": "loudness_outside_target"})
        if final_peak is None or ebu_peak is None or max(final_peak, ebu_peak) > ceiling + 0.05:
            issues.append({"issue": "true_peak_ceiling_exceeded_or_unknown"})
        if sample_peak is None or sample_peak >= -0.0001:
            issues.append({"issue": "sample_clipping_or_unknown"})
        if any(after["astats"][k] not in (0, 0.0) for k in ("nan_count", "inf_count")):
            issues.append({"issue": "nonfinite_or_unknown_samples"})
        if after["loudnorm"]["input_lra"] is None or after["loudnorm"]["input_lra"] > 7:
            issues.append({"issue": "loudness_range_review"})
        if speech_energy == 0:
            issues.append({"issue": "silent_dialogue_bus"})
        if ratio is not None and ratio < 12:
            issues.append({"issue": "masked_dialogue_proxy"})
        for cue in cue_report:
            if cue["kind"] == "original_speech":
                raw = cue["raw_rms_dbfs"]
                cue["final_est_rms_dbfs"] = (
                    _round(raw + cue["gain_db"] + gain_db) if raw is not None else None
                )
                if cue["final_est_rms_dbfs"] is None or cue["final_est_rms_dbfs"] < -30:
                    issues.append({"issue": "quiet_dialogue_cue_proxy", "cue": cue["cue_id"]})
                proxy = cue["dialogue_to_foley_db_proxy"]
                if proxy is not None and proxy < 12:
                    issues.append({"issue": "masked_dialogue_cue_proxy", "cue": cue["cue_id"]})
        if any(g["duration_ms"] > 1000 and not g["intentional"] for g in gap_report):
            issues.append({"issue": "unmarked_dialogue_gap_review"})
        speaker_report = {
            sp: {
                "voice_id": speaker_voices[sp],
                "gain_db": _round(gain_by_speaker[sp]),
                "source_rms_dbfs": _round(_db(math.sqrt(e / n))),
                "mixed_dialogue_est_rms_dbfs": _round(
                    (_db(math.sqrt(e / n)) + gain_by_speaker[sp] + gain_db) if e else None
                ),
            }
            for sp, (e, n) in speaker_stats.items()
        }
        if any(
            v["mixed_dialogue_est_rms_dbfs"] is None or v["mixed_dialogue_est_rms_dbfs"] < -30
            for v in speaker_report.values()
        ):
            issues.append({"issue": "quiet_character_proxy"})
        report = {
            "schema_version": 1,
            "version": version,
            "bundle_key": key,
            "state": "blocked_review" if issues else "ready_for_human_review",
            "publication_authorized": False,
            "naturalness_verified": False,
            "word_intelligibility_verified": False,
            "no_paid_api": True,
            "probe": probe,
            "target_lufs": target,
            "true_peak_ceiling_dbtp": ceiling,
            "fixed_gain_db": _round(gain_db),
            "measured_before": before,
            "measured_after": after,
            "dialogue_to_foley_db": _round(ratio),
            "foley_energy_present_during_dialogue": effect_energy > 0,
            "duck_db": duck_db,
            "duck_fade_ms": manifest.get("duck_fade_ms", 50),
            "source_overlap_allowed": allow_overlap,
            "speakers": speaker_report,
            "cues": cue_report,
            "gaps": gap_report,
            "issues": issues,
            "review_mix_sha256": _sha(wav),
        }
        (temp / "report.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
        )
        # Never overwrite a previous bundle, even if another local process races.
        destination.mkdir()
        for name in ("review_mix.wav", "report.json"):
            (temp / name).rename(destination / name)
    return {"path": str(destination), "report": report}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        result = validate_and_mix(manifest, args.manifest.parent, args.output)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (MixError, ValueError, TypeError, KeyError, OSError) as exc:
        parser.exit(2, f"dialogue mix: {exc}\n")


if __name__ == "__main__":
    main()
