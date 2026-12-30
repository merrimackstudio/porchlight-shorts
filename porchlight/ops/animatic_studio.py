"""Local storyboard-to-animatic editorial workflow with immutable 24fps cuts."""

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
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageOps

from ..editorial_interop import export_otio, shot_plan

FPS = 24
MAX_FRAMES = 900 * FPS
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
SHA = re.compile("^[a-f0-9]{64}$")


class AnimaticError(ValueError):
    """Invalid editorial data or unverified local media."""


def require(value, message):
    if not value:
        raise AnimaticError(message)


def keys(obj, required, optional=()):
    require(
        isinstance(obj, dict) and set(required) <= set(obj) <= set(required) | set(optional),
        "Unexpected or missing editorial fields",
    )


def ident(value):
    require(isinstance(value, str) and SAFE.fullmatch(value), "Invalid opaque identifier")
    return value


def text(value):
    require(
        isinstance(value, str)
        and len(value) <= 4000
        and all(ord(c) >= 32 or c in "\n\t" for c in value),
        "Invalid editorial note",
    )
    return value


def num(value, lo=1, hi=MAX_FRAMES):
    require(type(value) is int and lo <= value <= hi, "Invalid integer frame count or range")
    return value


def sha(value):
    require(isinstance(value, str) and SHA.fullmatch(value), "Expected exact SHA256")
    return value


def canonical(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def manifest_sha(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def path_string(value):
    require(
        isinstance(value, str)
        and value
        and len(value) <= 1024
        and "\\" not in value
        and ":" not in value
        and not any(ord(c) < 32 for c in value),
        "Invalid relative local asset path",
    )
    p = Path(value)
    require(
        not p.is_absolute() and p.parts and all(x not in {".", ".."} for x in p.parts),
        "Absolute or escaping paths are forbidden",
    )
    return p.as_posix()


def local_path(root, relative):
    p = root
    for part in Path(path_string(relative)).parts:
        p = p / part
        require(not p.is_symlink(), "Symlink media inputs forbidden")
    require(p.is_file() and p.resolve().is_relative_to(root), "Missing or external local media")
    return p


def read_json(path):
    p = Path(path)
    require(
        p.is_file() and not p.is_symlink() and p.stat().st_size <= 32 * 1024 * 1024,
        "Invalid local JSON",
    )

    def pairs(items):
        out = {}
        for key, value in items:
            require(key not in out, "Duplicate JSON keys")
            out[key] = value
        return out

    return json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=pairs)


def save_json(path, obj):
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )


def asset(obj, *, pose=False):
    if obj is None and not pose:
        return None
    if pose:
        keys(obj, ("path", "sha256", "approval_ref", "label"))
        return {
            "path": path_string(obj["path"]),
            "sha256": sha(obj["sha256"]),
            "approval_ref": ident(obj["approval_ref"]),
            "label": text(obj["label"]),
        }
    keys(obj, ("kind", "path", "sha256", "approval_ref"), ("source_start_frame",))
    require(obj["kind"] in {"still", "playblast"}, "Only authorized still or playblast media")
    result = {
        "kind": obj["kind"],
        "path": path_string(obj["path"]),
        "sha256": sha(obj["sha256"]),
        "approval_ref": ident(obj["approval_ref"]),
    }
    if obj["kind"] == "playblast":
        result["source_start_frame"] = num(obj.get("source_start_frame", 0), 0, MAX_FRAMES)
    else:
        require(obj.get("source_start_frame", 0) == 0, "A still cannot have a source-frame trim")
    return result


def validate_shot(shot):
    keys(shot, ("shot_id", "duration_frames", "intent", "pose_refs", "media"))
    require(
        isinstance(shot["pose_refs"], list) and len(shot["pose_refs"]) <= 24,
        "Invalid rough pose board references",
    )
    poses = [asset(p, pose=True) for p in shot["pose_refs"]]
    require(len({(p["path"], p["sha256"]) for p in poses}) == len(poses), "Duplicate pose references")
    return {
        "shot_id": ident(shot["shot_id"]),
        "duration_frames": num(shot["duration_frames"]),
        "intent": text(shot["intent"]),
        "pose_refs": poses,
        "media": asset(shot["media"]),
    }


def normalize_script(script):
    keys(
        script,
        ("schema", "project_id", "fps", "width", "height", "declared_total_frames", "beats"),
        ("editor_note",),
    )
    require(
        type(script["schema"]) is int
        and script["schema"] == 1
        and type(script["fps"]) is int
        and script["fps"] == FPS,
        "Storyboard is schema 1 at exactly 24fps",
    )
    width = num(script["width"], 180, 2160)
    height = num(script["height"], 320, 3840)
    require(
        width * 16 == height * 9 and width % 2 == height % 2 == 0, "Use even exact 9:16 proxy canvas"
    )
    total = num(script["declared_total_frames"])
    require(
        isinstance(script["beats"], list) and 1 <= len(script["beats"]) <= 400,
        "Expected bounded ordered story beats",
    )
    beats = []
    shot_ids = set()
    beat_ids = set()
    for beat in script["beats"]:
        keys(beat, ("beat_id", "summary", "duration_frames", "shots"))
        bid = ident(beat["beat_id"])
        require(bid not in beat_ids, "Duplicate beat ID")
        beat_ids.add(bid)
        duration = num(beat["duration_frames"])
        require(
            isinstance(beat["shots"], list) and 1 <= len(beat["shots"]) <= 100,
            "Missing storyboard shots",
        )
        shots = [validate_shot(s) for s in beat["shots"]]
        require(
            sum(s["duration_frames"] for s in shots) == duration,
            "Shot durations do not exactly cover story beat",
        )
        for s in shots:
            require(s["shot_id"] not in shot_ids, "Duplicate shot/clip ID")
            shot_ids.add(s["shot_id"])
        beats.append(
            {
                "beat_id": bid,
                "summary": text(beat["summary"]),
                "duration_frames": duration,
                "shots": shots,
            }
        )
    require(
        sum(b["duration_frames"] for b in beats) == total and 1 <= len(shot_ids) <= 400,
        "Story beats do not cover exactly the declared total duration",
    )
    return {
        "schema": 1,
        "project_id": ident(script["project_id"]),
        "fps": FPS,
        "width": width,
        "height": height,
        "declared_total_frames": total,
        "editor_note": text(script.get("editor_note", "")),
        "beats": beats,
    }


def shot_index(script):
    return {s["shot_id"]: (b["beat_id"], s) for b in script["beats"] for s in b["shots"]}


def ranges(script, ordering):
    by_id = shot_index(script)
    require(
        isinstance(ordering, list)
        and len(ordering) == len(by_id)
        and len(set(ordering)) == len(by_id)
        and set(ordering) == set(by_id),
        "Cut order must be an exact permutation of all shot/clip IDs",
    )
    clips = []
    beat_ranges = {b["beat_id"]: [] for b in script["beats"]}
    pos = 0
    for sid in ordering:
        bid, s = by_id[sid]
        end = pos + s["duration_frames"]
        clips.append(
            {
                "shot_id": sid,
                "beat_id": bid,
                "start_frame": pos,
                "end_frame": end,
                "duration_frames": s["duration_frames"],
                "intent": s["intent"],
                "pose_refs": s["pose_refs"],
                "media": s["media"],
            }
        )
        br = beat_ranges[bid]
        if br and br[-1]["end_frame"] == pos:
            br[-1]["end_frame"] = end
        else:
            br.append({"start_frame": pos, "end_frame": end})
        pos = end
    require(pos == script["declared_total_frames"], "Cut lost or duplicated duration")
    return clips, beat_ranges


def make_cut(script, *, version=1, parent_sha=None, ordering=None, edit_note=""):
    source = normalize_script(script)
    num(version, 1, 1000000)
    require(
        (version == 1 and parent_sha is None) or (version > 1 and parent_sha is not None),
        "Version lineage mismatch",
    )
    if parent_sha is not None:
        sha(parent_sha)
    order = list(shot_index(source)) if ordering is None else ordering
    clips, beat_ranges = ranges(source, order)
    audit = {
        "fps": FPS,
        "frames": source["declared_total_frames"],
        "shots": [
            {"id": s["shot_id"], "start_frame": s["start_frame"], "end_frame": s["end_frame"]}
            for s in clips
        ],
    }
    shot_plan(audit)  # Exact compatibility with existing editorial cut audits.
    return {
        "schema": 1,
        "project_id": source["project_id"],
        "version": version,
        "parent_manifest_sha256": parent_sha,
        "edit_note": text(edit_note),
        "state": "private_editorial_review",
        "fps": FPS,
        "width": source["width"],
        "height": source["height"],
        "frames": source["declared_total_frames"],
        "script": source,
        "script_sha256": manifest_sha(source),
        "cut_order": list(order),
        "clips": clips,
        "beat_ranges": beat_ranges,
        "shot_plan": audit,
        "publish_attempted": False,
    }


def validate_cut(cut):
    require(isinstance(cut, dict), "Expected immutable cut manifest")
    expected = make_cut(
        cut["script"],
        version=cut["version"],
        parent_sha=cut["parent_manifest_sha256"],
        ordering=cut["cut_order"],
        edit_note=cut["edit_note"],
    )
    require(expected == cut, "Cut manifest differs from canonical re-derived storyboard timeline")
    return expected


def reorder_cut(parent, ordering, *, parent_sha, edit_note):
    parent = validate_cut(parent)
    require(manifest_sha(parent) == sha(parent_sha), "Parent cut SHA mismatch")
    child = make_cut(
        parent["script"],
        version=parent["version"] + 1,
        parent_sha=parent_sha,
        ordering=ordering,
        edit_note=edit_note,
    )
    require(
        child["frames"] == parent["frames"] and child["script_sha256"] == parent["script_sha256"],
        "Reorder changed source content or duration",
    )
    return child


def command(args, *, cwd=None, timeout=900):
    try:
        p = subprocess.run(
            args,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise AnimaticError("Local FFmpeg tool unavailable or timed out") from None
    require(p.returncode == 0, "Local FFmpeg/ffprobe transform or decode failed")
    return p.stdout


def probe_video(path, *, input_format=None):
    format_args = ["-f", input_format] if input_format else []
    out = json.loads(
        command(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                *format_args,
                "-select_streams",
                "v:0",
                "-show_streams",
                "-show_frames",
                "-show_entries",
                "stream=codec_name,width,height,r_frame_rate,time_base:frame=best_effort_timestamp",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    require(len(out["streams"]) == 1 and bool(out["frames"]), "No decoded video frames")
    v = out["streams"][0]
    require(Fraction(v["r_frame_rate"]) == FPS, "Playblast must be true 24fps; no automatic retiming")
    tb = Fraction(v["time_base"])
    pts = [int(x["best_effort_timestamp"]) * tb for x in out["frames"]]
    require(
        all(b > a for a, b in zip(pts, pts[1:]))
        and all(abs(t - Fraction(i, FPS)) <= tb for i, t in enumerate(pts)),
        "Video has nonzero/irregular timestamps or frame gap",
    )
    return {
        "width": v["width"],
        "height": v["height"],
        "frames": len(pts),
        "fps": FPS,
        "codec": v["codec_name"],
    }


def verified_copy(root, ref, target):
    source = local_path(root, ref["path"])
    h = hashlib.sha256()
    fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    count = 0
    with os.fdopen(fd, "rb") as inp, target.open("xb") as out:
        for block in iter(lambda: inp.read(1024 * 1024), b""):
            count += len(block)
            require(count <= 20 * 1024 * 1024 * 1024, "Asset exceeds local safety limit")
            h.update(block)
            out.write(block)
    require(count > 0 and h.hexdigest() == ref["sha256"], "Local staged asset SHA mismatch")
    return target


def inspect_image(path):
    try:
        with Image.open(path) as image:
            require(
                image.format in {"PNG", "JPEG", "WEBP"} and getattr(image, "n_frames", 1) == 1,
                "Still board must be a single PNG/JPEG/WebP",
            )
            require(
                1 <= image.width <= 8192 and 1 <= image.height <= 8192, "Unsupported board dimensions"
            )
            image.verify()
        with Image.open(path) as image:
            image.load()
            return ImageOps.exif_transpose(image).convert("RGB")
    except (OSError, Image.DecompressionBombError):
        raise AnimaticError("Invalid or unreadable local storyboard still") from None


def render_frames(root, cut, stage):
    frames = stage / "frames"
    inputs = stage / "inputs"
    frames.mkdir()
    inputs.mkdir()
    verified = []
    size = (cut["width"], cut["height"])
    for index, clip in enumerate(cut["clips"]):
        ref = clip["media"]
        require(ref is not None, "Unselected storyboard media; complete rough cut before rendering")
        poses = []
        for i, pose in enumerate(clip["pose_refs"]):
            path = verified_copy(root, pose, inputs / f"pose_{index:03d}_{i:02d}.img")
            img = inspect_image(path)
            poses.append(
                {
                    "label": pose["label"],
                    "sha256": pose["sha256"],
                    "size": list(img.size),
                    "declared_approval_ref": pose["approval_ref"],
                }
            )
        source = verified_copy(root, ref, inputs / f"asset_{index:03d}.media")
        start, end = clip["start_frame"], clip["end_frame"]
        if ref["kind"] == "still":
            img = inspect_image(source)
            source_size = list(img.size)
            resized = ImageOps.contain(img, size, Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", size, (0, 0, 0))
            canvas.paste(resized, ((size[0] - resized.width) // 2, (size[1] - resized.height) // 2))
            first = frames / f"frame_{start:06d}.png"
            canvas.save(first, "PNG")
            # A planned still hold intentionally repeats its exact image once per timeline frame.
            for n in range(start + 1, end):
                os.link(first, frames / f"frame_{n:06d}.png")
            media_info = {
                "kind": "still",
                "source_dimensions": source_size,
                "intentional_held_frames": end - start,
            }
        else:
            suffix = Path(ref["path"]).suffix.lower()
            allowed_formats = {".mp4": "mov", ".mov": "mov", ".mkv": "matroska"}
            require(suffix in allowed_formats, "Playblast must be a local MP4/MOV/MKV file")
            fmt = allowed_formats[suffix]
            info = probe_video(source, input_format=fmt)
            source_start = ref["source_start_frame"]
            require(
                source_start + end - start <= info["frames"],
                "Playblast trim exceeds decoded local source range",
            )
            source_end = source_start + end - start
            vf = (
                f"trim=start_frame={source_start}:end_frame={source_end},setpts=PTS-STARTPTS,"
                f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease,"
                f"pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=rgb24"
            )
            command(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-xerror",
                    "-nostdin",
                    "-n",
                    "-threads",
                    "2",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-f",
                    fmt,
                    "-i",
                    str(source),
                    "-map",
                    "0:v:0",
                    "-an",
                    "-vf",
                    vf,
                    "-fps_mode",
                    "passthrough",
                    "-c:v",
                    "png",
                    "-threads",
                    "1",
                    "-start_number",
                    str(start),
                    str(frames / "frame_%06d.png"),
                ]
            )
            require(
                all((frames / f"frame_{n:06d}.png").is_file() for n in range(start, end)),
                "Missing decoded playblast frames",
            )
            media_info = {
                "kind": "playblast",
                "source_video": info,
                "source_start_frame": source_start,
                "source_end_frame": source_end,
            }
        expected = {f"frame_{n:06d}.png" for n in range(end)}
        require(
            {p.name for p in frames.iterdir()} == expected,
            "Storyboard proxy frame gap, repeat or extra frame",
        )
        verified.append(
            {
                "shot_id": clip["shot_id"],
                "beat_id": clip["beat_id"],
                "start_frame": start,
                "end_frame": end,
                "source_sha256": ref["sha256"],
                "declared_approval_ref": ref["approval_ref"],
                "verified_pose_refs": poses,
                **media_info,
            }
        )
    require(len(list(frames.iterdir())) == cut["frames"], "Incomplete storyboard reel")
    return frames, verified


def otio_export(cut, path, media_name):
    try:
        import opentimelineio as otio
    except ImportError:
        raise AnimaticError(
            "Install optional repository-pinned OpenTimelineIO==0.18.1 for native .otio export"
        ) from None
    fps, total, shots = shot_plan(cut["shot_plan"])
    # Existing adapter supplies native exact source ranges; these are planned
    # cut points in a verified animatic rather than automatic scene detections.
    export_otio(fps, total, shots, shots, path, media_name)
    timeline = otio.adapters.read_from_file(str(path))
    timeline.name = f"{cut['project_id']} animatic v{cut['version']:03d}"
    timeline.tracks[0].name = "Verified planned storyboard cut"
    timeline.metadata["porchlight"] = {
        "cut_sha256": manifest_sha(cut),
        "basis": "planned verified animatic, not scene detection",
    }
    for clip, source in zip(timeline.tracks[0], cut["clips"], strict=True):
        clip.metadata["porchlight"] = {
            "shot_id": source["shot_id"],
            "beat_id": source["beat_id"],
            "cut_start_frame": source["start_frame"],
            "cut_end_frame": source["end_frame"],
        }
    otio.adapters.write_to_file(timeline, str(path))
    check = otio.adapters.read_from_file(str(path))
    if check.duration() != otio.opentime.RationalTime(total, FPS) or len(check.tracks[0]) != len(shots):
        raise AnimaticError("OTIO planned timeline round-trip mismatch")
    for clip, shot in zip(check.tracks[0], shots, strict=True):
        expected = otio.opentime.TimeRange(
            otio.opentime.RationalTime(shot.start, FPS),
            otio.opentime.RationalTime(shot.end - shot.start, FPS),
        )
        require(
            clip.name == shot.id
            and clip.source_range == expected
            and clip.media_reference.target_url == media_name,
            "OTIO media reference/source-range mismatch",
        )
    return {"status": "native_otio_roundtrip_verified", "sha256": file_sha(path)}


def render(cut, input_root, output_dir, *, otio_requested=False):
    cut = validate_cut(cut)
    root = Path(input_root).resolve(strict=True)
    out = Path(output_dir)
    require(
        root.is_dir()
        and out.parent.is_dir()
        and not out.parent.is_symlink()
        and not out.exists()
        and not out.is_symlink(),
        "Use local input root and fresh output directory",
    )
    require(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Local FFmpeg/ffprobe required")
    if otio_requested:
        try:
            import opentimelineio  # noqa: F401
        except ImportError:
            raise AnimaticError("Native OTIO requested but optional dependency missing") from None
    with tempfile.TemporaryDirectory(prefix=".animatic-", dir=out.parent) as temp:
        stage = Path(temp)
        frames, verified = render_frames(root, cut, stage)
        deliver = stage / "deliver"
        deliver.mkdir()
        name = f"{cut['project_id']}-animatic-v{cut['version']:03d}.mp4"
        movie = deliver / name
        command(
            [
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-nostdin",
                "-n",
                "-f",
                "image2",
                "-framerate",
                "24",
                "-start_number",
                "0",
                "-i",
                str(frames / "frame_%06d.png"),
                "-map",
                "0:v:0",
                "-an",
                "-fps_mode",
                "passthrough",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-threads",
                "2",
                "-video_track_timescale",
                "24000",
                "-movflags",
                "+faststart",
                str(movie),
            ]
        )
        info = probe_video(movie)
        require(
            info["frames"] == cut["frames"]
            and (info["width"], info["height"]) == (cut["width"], cut["height"]),
            "Final animatic frame count/dimensions mismatch",
        )
        command(
            [
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-nostdin",
                "-i",
                str(movie),
                "-map",
                "0:v:0",
                "-f",
                "null",
                "-",
            ]
        )
        all_streams = json.loads(
            command(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type",
                    "-of",
                    "json",
                    str(movie),
                ]
            )
        )
        require(
            [x["codec_type"] for x in all_streams["streams"]] == ["video"],
            "Silent animatic must have exactly one video stream",
        )
        otio_status = {"status": "not_requested"}
        if otio_requested:
            otio_status = otio_export(cut, deliver / "animatic.otio", name)
        save_json(deliver / "cut.json", cut)
        save_json(deliver / "shot-plan.json", cut["shot_plan"])
        report = {
            "schema": 1,
            "project_id": cut["project_id"],
            "version": cut["version"],
            "cut_sha256": manifest_sha(cut),
            "parent_manifest_sha256": cut["parent_manifest_sha256"],
            "filename": name,
            "sha256": file_sha(movie),
            "duration_seconds": str(Fraction(cut["frames"], FPS)),
            "decode": info,
            "verified_media": verified,
            "otio": otio_status,
            "audio": "silent_private_review",
            "scope": "Technical editorial proxy; aesthetic or story approval not verified",
            "publish_attempted": False,
        }
        save_json(deliver / "animatic-receipt.json", report)
        out.mkdir()
        try:
            for f in deliver.iterdir():
                f.rename(out / f.name)
        except OSError:
            shutil.rmtree(out)
            raise
    return report


def output_new(path, obj):
    path = Path(path)
    require(not path.exists() and not path.is_symlink(), "Output already exists")
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def cli(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="command", required=True)
    plan = subs.add_parser("plan")
    plan.add_argument("--script", required=True)
    plan.add_argument("--output", required=True)
    edit = subs.add_parser("reorder")
    edit.add_argument("--cut", required=True)
    edit.add_argument("--parent-sha256", required=True)
    edit.add_argument("--ordering", required=True, help="Local JSON array of exact shot IDs")
    edit.add_argument("--edit-note", required=True)
    edit.add_argument("--output", required=True)
    ren = subs.add_parser("render")
    ren.add_argument("--cut", required=True)
    ren.add_argument("--input-root", required=True)
    ren.add_argument("--output-dir", required=True)
    ren.add_argument("--otio", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.command == "plan":
            cut = make_cut(read_json(a.script))
            output_new(a.output, cut)
            result = {
                "cut_sha256": manifest_sha(cut),
                "frames": cut["frames"],
                "version": cut["version"],
            }
        elif a.command == "reorder":
            cut = reorder_cut(
                read_json(a.cut),
                read_json(a.ordering),
                parent_sha=a.parent_sha256,
                edit_note=a.edit_note,
            )
            output_new(a.output, cut)
            result = {
                "cut_sha256": manifest_sha(cut),
                "frames": cut["frames"],
                "version": cut["version"],
            }
        else:
            report = render(read_json(a.cut), a.input_root, a.output_dir, otio_requested=a.otio)
            result = {
                k: report[k] for k in ("cut_sha256", "version", "sha256", "decode", "otio", "audio")
            }
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (ValueError, KeyError, TypeError, OverflowError, OSError, RuntimeError):
        print(
            "Animatic studio refused invalid local data, media verification or output conflict. Inspect private input.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
