"""Fail-closed local assembly of independently verified PNG segments at exactly 24fps."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from fractions import Fraction
from pathlib import Path

from .controller import content_sha, file_sha, validate_manifest, validate_png

SHA = re.compile(r"^[a-f0-9]{64}$")
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
MAX_FRAMES = 100000
FPS = 24


class AssemblyError(ValueError):
    """Invalid local plan, provenance or decoded media."""


def require(value, message):
    if not value:
        raise AssemblyError(message)


def keys(obj, required, optional=()):
    require(
        isinstance(obj, dict) and set(required) <= set(obj) <= set(required) | set(optional),
        "Invalid plan/receipt fields",
    )


def digest(x):
    require(isinstance(x, str) and SHA.fullmatch(x), "Invalid SHA256")
    return x


def integer(x, minimum=1, maximum=MAX_FRAMES):
    require(type(x) is int and minimum <= x <= maximum, "Invalid bounded integer")
    return x


def local_path(root: Path, relative: str, *, directory=False):
    require(
        isinstance(relative, str)
        and relative
        and "\\" not in relative
        and not any(ord(c) < 32 for c in relative),
        "Invalid relative local input path",
    )
    p = Path(relative)
    require(
        not p.is_absolute() and all(x not in {".", ".."} for x in p.parts),
        "Paths must stay under input root",
    )
    current = root
    for part in p.parts:
        current = current / part
        require(not current.is_symlink(), "Symlink inputs are not permitted")
    require(
        (current.is_dir() if directory else current.is_file())
        and current.resolve().is_relative_to(root),
        "Missing or external local input",
    )
    return current


def read_json(path):
    require(path.stat().st_size <= 64 * 1024 * 1024, "JSON file exceeds safety bound")

    def unique(pairs):
        d = {}
        for k, v in pairs:
            require(k not in d, "Duplicate JSON keys")
            d[k] = v
        return d

    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=unique,
        parse_constant=lambda _: (_ for _ in ()).throw(AssemblyError("Nonfinite JSON number")),
    )


def verified_json(root, relative, expected):
    obj = read_json(local_path(root, relative))
    require(content_sha(obj) == digest(expected), "Canonical JSON SHA256 mismatch")
    return obj


def command(args, timeout=900):
    """Fixed argument-list calls only; never invoke shell or execute a source file."""
    try:
        p = subprocess.run(
            args,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise AssemblyError("Local FFmpeg/ffprobe unavailable or timed out") from None
    require(p.returncode == 0, f"Local {Path(args[0]).name} verification/encoding failed")
    return p.stdout


def sha_copy(source, target, expected, nbytes):
    require(
        source.is_file() and not source.is_symlink() and source.stat().st_size == nbytes,
        "Frame or audio byte count mismatch",
    )
    fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as inp, target.open("xb") as out:
        h = hashlib.sha256()
        count = 0
        for b in iter(lambda: inp.read(1024 * 1024), b""):
            count += len(b)
            require(count <= nbytes, "Input changed during staging")
            h.update(b)
            out.write(b)
    require(count == nbytes and h.hexdigest() == expected, "Staged content SHA256 mismatch")


def verify_plan(plan):
    keys(
        plan, ("schema", "timeline_id", "fps", "width", "height", "frame_count", "segments"), ("audio",)
    )
    require(type(plan["schema"]) is int and plan["schema"] == 1, "Unsupported assembly schema")
    require(
        isinstance(plan["timeline_id"], str) and SAFE.fullmatch(plan["timeline_id"]),
        "Invalid timeline ID",
    )
    require(type(plan["fps"]) is int and plan["fps"] == FPS, "Timeline fps must be 24")
    for name in ("width", "height"):
        x = integer(plan[name], 2, 8192)
        require(x % 2 == 0, "Preview-compatible dimensions must be even")
    integer(plan["frame_count"])
    require(isinstance(plan["segments"], list) and bool(plan["segments"]), "Missing ordered segments")
    last = 0
    source_frames = set()
    for seg in plan["segments"]:
        keys(
            seg,
            (
                "provenance",
                "manifest",
                "manifest_sha256",
                "source",
                "source_sha256",
                "receipt",
                "receipt_sha256",
                "artifact_dir",
                "frame_start",
                "frame_end",
                "global_start",
                "global_end",
            ),
        )
        require(
            seg["provenance"] in {"native_worker_receipt", "operator_reconciled_segment"},
            "Unknown provenance",
        )
        for name in ("manifest_sha256", "source_sha256", "receipt_sha256"):
            digest(seg[name])
        for name in ("frame_start", "frame_end", "global_start", "global_end"):
            integer(seg[name])
        require(
            seg["global_start"] == last + 1 and seg["global_end"] >= seg["global_start"],
            "Global timeline gap, overlap or disorder",
        )
        require(seg["global_end"] <= plan["frame_count"], "Segment extends beyond timeline")
        require(
            seg["frame_end"] - seg["frame_start"] == seg["global_end"] - seg["global_start"],
            "Local/global frame count mismatch",
        )
        for frame in range(seg["frame_start"], seg["frame_end"] + 1):
            key = (seg["manifest_sha256"], frame)
            require(key not in source_frames, "Duplicate source-frame allocation in timeline")
            source_frames.add(key)
        last = seg["global_end"]
    require(last == plan["frame_count"], "Global timeline count mismatch")
    if plan.get("audio") is not None:
        a = plan["audio"]
        keys(a, ("path", "sha256", "bytes", "approval_ref", "kind"))
        digest(a["sha256"])
        integer(a["bytes"], 44, 20 * 1024 * 1024 * 1024)
        require(
            isinstance(a["approval_ref"], str) and SAFE.fullmatch(a["approval_ref"]),
            "Exact user audio approval reference required",
        )
        require(
            a["kind"]
            in {"user_supplied_audio", "approved_original_narration", "approved_original_mix"},
            "Only approved audio assets accepted",
        )
    return plan


def check_segment(root, seg, plan, stage):
    manifest = verified_json(root, seg["manifest"], seg["manifest_sha256"])
    validate_manifest(manifest)
    settings = manifest["settings"]
    require(manifest["input_sha256"] == seg["source_sha256"], "Source and manifest identity mismatch")
    source = local_path(root, seg["source"])
    require(file_sha(source) == seg["source_sha256"], "Source SHA256 mismatch")
    w = settings["width"] * settings["resolution_percent"] // 100
    h = settings["height"] * settings["resolution_percent"] // 100
    require(
        (w, h) == (plan["width"], plan["height"])
        and settings["fps"] == FPS
        and settings["fps_base"] == 1
        and settings["frame_step"] == 1
        and settings["format"] == "PNG"
        and settings["color_mode"] == "RGB"
        and settings["color_depth"] == "8",
        "Expected exact dimensions, 24fps, contiguous 8-bit RGB PNG",
    )
    start, end = seg["frame_start"], seg["frame_end"]
    require(
        settings["frame_start"] <= start <= end <= settings["frame_end"],
        "Segment outside manifest frame range",
    )
    count = end - start + 1
    receipt = verified_json(root, seg["receipt"], seg["receipt_sha256"])
    require(isinstance(receipt, dict), "Receipt must be a JSON object")
    identity = {
        "schema": 1,
        "job_id": manifest["job_id"],
        "manifest_sha256": seg["manifest_sha256"],
        "input_sha256": seg["source_sha256"],
        "settings": settings,
        "frame_start": start,
        "frame_end": end,
        "frames_present": count,
    }
    require(
        all(receipt.get(k) == v for k, v in identity.items()),
        "Receipt exact manifest or frame identity mismatch",
    )
    if seg["provenance"] == "native_worker_receipt":
        require(
            receipt.get("state") == "validated"
            and isinstance(receipt.get("host"), str)
            and receipt["host"]
            and isinstance(receipt.get("worker"), str),
            "Native validated receipt identity required",
        )
        require(
            any(
                x["worker"] == receipt["worker"] and x["start"] == start and x["end"] == end
                for x in manifest["segments"]
            ),
            "Native receipt does not match exact planned worker allocation",
        )
        if receipt["worker"] == "ps4":
            require(receipt["host"] == "plotroar-ps4", "PS4 receipt host identity mismatch")
        info = receipt.get("ffprobe")
        require(
            isinstance(info, dict)
            and info.get("codec_name") == "png"
            and info.get("width") == w
            and info.get("height") == h
            and str(info.get("nb_read_frames")) == str(count),
            "Native receipt probe mismatch",
        )
        provenance = {
            "kind": "native_worker_receipt",
            "declared_worker": receipt["worker"],
            "declared_host": receipt["host"],
            "claims": "Native receipt fields and imported content verified; no signature or execution attestation",
        }
    else:
        keys(receipt, tuple(identity) + ("state", "operator_evidence", "outputs"))
        require(
            receipt["state"] == "operator_reconciled"
            and isinstance(receipt["operator_evidence"], str)
            and SAFE.fullmatch(receipt["operator_evidence"]),
            "Operator reconciliation evidence reference required",
        )
        require(
            any(x["start"] <= start <= end <= x["end"] for x in manifest["segments"]),
            "Reconciled segment is outside offered ranges",
        )
        provenance = {
            "kind": "operator_reconciled_segment",
            "operator_evidence": receipt["operator_evidence"],
            "claims": "Independently reconciled image sequence; no worker, lease or native validation claim",
        }
    outputs = receipt.get("outputs")
    require(isinstance(outputs, list) and len(outputs) == count, "Incomplete per-frame hashes")
    folder = local_path(root, seg["artifact_dir"], directory=True)
    expected = {f"frame_{n:04d}.png" for n in range(start, end + 1)}
    require(
        {p.name for p in folder.glob("frame_*.png")} == expected, "Unexpected or missing frame files"
    )
    seen = set()
    staged = []
    for out in outputs:
        require(
            isinstance(out, dict) and {"frame", "bytes", "name", "sha256"} <= set(out),
            "Malformed frame receipt",
        )
        n = integer(out["frame"], start, end)
        name = f"frame_{n:04d}.png"
        require(out["name"] == name and n not in seen, "Incorrect frame name or duplicate")
        seen.add(n)
        sha = digest(out["sha256"])
        nbytes = integer(out["bytes"], 25, 256 * 1024 * 1024)
        global_n = seg["global_start"] + n - start
        target = stage / f"frame_{global_n:06d}.png"
        sha_copy(local_path(root, str(Path(seg["artifact_dir"]) / name)), target, sha, nbytes)
        validate_png(target, w, h, settings)
        staged.append({"global_frame": global_n, "source_frame": n, "sha256": sha, "bytes": nbytes})
    require(seen == set(range(start, end + 1)), "Incomplete source frame range")
    return {
        "job_id": manifest["job_id"],
        "manifest_sha256": seg["manifest_sha256"],
        "source_sha256": seg["source_sha256"],
        "receipt_sha256": seg["receipt_sha256"],
        "global_start": seg["global_start"],
        "global_end": seg["global_end"],
        "settings": settings,
        "provenance": provenance,
        "frames": sorted(staged, key=lambda x: x["global_frame"]),
    }


def image_args(stage):
    return [
        "-f",
        "image2",
        "-framerate",
        "24",
        "-start_number",
        "1",
        "-i",
        str(stage / "frame_%06d.png"),
    ]


def decoded_hashes(input_args):
    output = command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-threads",
            "2",
            *input_args,
            "-map",
            "0:v:0",
            "-an",
            "-c:v",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-fps_mode",
            "passthrough",
            "-f",
            "framehash",
            "-hash",
            "sha256",
            "-",
        ]
    )
    hs = [
        line.split(",")[-1].strip() for line in output.splitlines() if line and not line.startswith("#")
    ]
    require(bool(hs) and all(SHA.fullmatch(h) for h in hs), "Invalid decoded pixel hashes")
    return hs


def stage_audio(root, plan, stage, allow_approved_audio):
    a = plan.get("audio")
    if a is None:
        return None
    require(allow_approved_audio, "Explicit approved-audio assembly flag is required")
    source = local_path(root, a["path"])
    target = stage / "approved.wav"
    sha_copy(source, target, a["sha256"], a["bytes"])
    try:
        with wave.open(str(target), "rb") as w:
            require(
                w.getcomptype() == "NONE"
                and w.getframerate() == 48000
                and w.getnchannels() in (1, 2)
                and w.getsampwidth() in (2, 3, 4),
                "Approved audio must be uncompressed 48kHz mono/stereo PCM WAV",
            )
            count = w.getnframes()
            require(
                count == plan["frame_count"] * 2000, "Audio exact length mismatch: no trim/pad/retime"
            )
            bytes_read = 0
            for chunk in iter(lambda: w.readframes(65536), b""):
                bytes_read += len(chunk)
            require(bytes_read == count * w.getnchannels() * w.getsampwidth(), "Truncated PCM WAV")
    except (wave.Error, EOFError):
        raise AssemblyError("Invalid PCM WAV") from None
    return target


def pcm_hash(path):
    result = command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-c:a",
            "pcm_s32le",
            "-f",
            "hash",
            "-hash",
            "sha256",
            "-",
        ]
    )
    require(re.fullmatch(r"SHA256=[a-f0-9]{64}", result.strip()), "Invalid decoded audio hash")
    return result.strip()


def inspect_video(path, plan, has_audio, master=False):
    info = json.loads(
        command(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    )
    vids = [s for s in info["streams"] if s["codec_type"] == "video"]
    aud = [s for s in info["streams"] if s["codec_type"] == "audio"]
    require(
        len(vids) == 1 and len(aud) == int(has_audio) and len(info["streams"]) == 1 + int(has_audio),
        "Unexpected output streams",
    )
    v = vids[0]
    require(
        (v["width"], v["height"]) == (plan["width"], plan["height"])
        and Fraction(v["r_frame_rate"]) == 24
        and v["codec_name"] == ("ffv1" if master else "h264"),
        "Output format mismatch",
    )
    frames = json.loads(
        command(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_frames",
                "-show_entries",
                "frame=best_effort_timestamp",
                "-of",
                "json",
                str(path),
            ]
        )
    )["frames"]
    require(len(frames) == plan["frame_count"], "Decoded output frame count mismatch")
    time_base = Fraction(v["time_base"])
    pts = [int(f["best_effort_timestamp"]) * time_base for f in frames]
    require(
        all(b > a for a, b in zip(pts, pts[1:]))
        and all(abs(t - Fraction(i, 24)) <= time_base for i, t in enumerate(pts)),
        "Output PTS gap, overlap or non-24fps cadence",
    )
    # Full decode, including audio when present; no decoder warnings tolerated.
    command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-threads",
            "2",
            "-i",
            str(path),
            "-map",
            "0",
            "-f",
            "null",
            "-",
        ]
    )
    if has_audio:
        # Master PCM sample count (decode) and preview stream-level duration sanity.
        a = aud[0]
        require(
            a["sample_rate"] == "48000" and a["codec_name"].startswith("pcm_" if master else "aac"),
            "Output audio format mismatch",
        )
        if not master:
            require(
                "duration" in a
                and abs(Fraction(a["duration"]) - Fraction(plan["frame_count"], 24)) <= Fraction(1, 24),
                "Preview audio duration mismatch",
            )
    return {
        "sha256": file_sha(path),
        "bytes": path.stat().st_size,
        "decoded_frames": len(frames),
        "fps": 24,
        "time_base": str(time_base),
        "audio_streams": len(aud),
        "video_codec": v["codec_name"],
    }


def assemble(plan, input_root, output_dir, *, allow_approved_audio=False):
    plan = verify_plan(plan)
    root = Path(input_root).resolve(strict=True)
    require(root.is_dir(), "Input root must be local directory")
    out = Path(output_dir)
    require(
        not out.exists()
        and not out.is_symlink()
        and out.parent.is_dir()
        and not out.parent.is_symlink(),
        "Output directory must not already exist",
    )
    require(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and ffprobe required")
    # Stage into private sibling dir and move verified output atomically only at completion.
    with tempfile.TemporaryDirectory(prefix=".film-stage-", dir=out.parent) as tmp:
        stage = Path(tmp) / "frames"
        stage.mkdir()
        bundle = Path(tmp) / "bundle"
        bundle.mkdir()
        provenance = [check_segment(root, s, plan, stage) for s in plan["segments"]]
        audio = stage_audio(root, plan, stage, allow_approved_audio)
        input_hashes = decoded_hashes(image_args(stage))
        require(len(input_hashes) == plan["frame_count"], "Staged image decode count mismatch")
        master = bundle / "master.mkv"
        preview = bundle / "preview.mp4"
        common = [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-n",
            "-threads",
            "2",
            *image_args(stage),
        ]
        if audio:
            common += ["-i", str(audio)]
        common += ["-map", "0:v:0", "-fps_mode", "passthrough", "-threads", "2"]
        audio_master = ["-map", "1:a:0", "-c:a", "copy"] if audio else ["-an"]
        audio_preview = ["-map", "1:a:0", "-c:a", "aac", "-b:a", "192k"] if audio else ["-an"]
        command(
            [
                *common,
                "-c:v",
                "ffv1",
                "-level",
                "3",
                "-slicecrc",
                "1",
                "-pix_fmt",
                "bgr0",
                *audio_master,
                str(master),
            ]
        )
        command(
            [
                *common,
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "14",
                "-pix_fmt",
                "yuv420p",
                "-video_track_timescale",
                "24000",
                "-movflags",
                "+faststart",
                *audio_preview,
                str(preview),
            ]
        )
        require(
            decoded_hashes(["-i", str(master)]) == input_hashes,
            "Lossless master RGB frame SHA256 mismatch",
        )
        if audio:
            require(pcm_hash(master) == pcm_hash(audio), "Lossless master decoded PCM hash mismatch")
        md = inspect_video(master, plan, bool(audio), master=True)
        pd = inspect_video(preview, plan, bool(audio))
        result = {
            "schema": 1,
            "timeline_id": plan["timeline_id"],
            "plan_sha256": content_sha(plan),
            "frame_count": plan["frame_count"],
            "fps": FPS,
            "frame_order": "explicit contiguous global sequence",
            "duration_seconds": str(Fraction(plan["frame_count"], FPS)),
            "segments": provenance,
            "decoded_rgb_sha256": input_hashes,
            "master": dict(filename=master.name, **md, pixel_exact=True),
            "preview": dict(filename=preview.name, **pd, pixel_exact=False),
            "audio": None
            if audio is None
            else {
                "sha256": plan["audio"]["sha256"],
                "kind": plan["audio"]["kind"],
                "declared_approval_ref": plan["audio"]["approval_ref"],
                "sample_rate": 48000,
                "sample_frames": plan["frame_count"] * 2000,
            },
            "visibility": "private_review_only",
            "publication_attempted": False,
            "subjective_audio_and_visual_review": "not_verified_by_assembly",
        }
        (bundle / "assembly-receipt.json").write_text(
            json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        )
        # mkdir provides a no-overwrite reservation; remove it on move error.
        out.mkdir()
        try:
            for p in bundle.iterdir():
                p.rename(out / p.name)
        except OSError:
            shutil.rmtree(out)
            raise
    return result


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--input-root", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--allow-approved-audio", action="store_true")
    a = parser.parse_args(argv)
    try:
        require(a.plan.is_file() and not a.plan.is_symlink(), "Invalid local plan")
        result = assemble(
            read_json(a.plan), a.input_root, a.output_dir, allow_approved_audio=a.allow_approved_audio
        )
        print(
            json.dumps(
                {
                    "state": "verified_private_review",
                    "plan_sha256": result["plan_sha256"],
                    "frame_count": result["frame_count"],
                    "master": result["master"],
                    "preview": result["preview"],
                },
                indent=2,
            )
        )
        return 0
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        print(
            "Assembly refused: invalid local input, verification failure or output conflict; inspect locally.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
