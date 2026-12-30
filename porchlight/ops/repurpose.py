"""Create traceable private clips and covers from rights-cleared local masters."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
PRESETS = {"short": (15, 60), "teaser": (5, 25), "trailer": (15, 90)}
TARGET = (1080, 1920)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, check=True, text=True, capture_output=True)


def probe(path: Path) -> dict[str, Any]:
    result = json.loads(
        run(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)]
        ).stdout
    )
    v = next((s for s in result["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        raise ValueError("source contains no video")
    a = next((s for s in result["streams"] if s["codec_type"] == "audio"), None)
    duration = float(result["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("invalid duration")
    # Rotation metadata changes the visible dimensions. Fail closed rather than
    # cropping based on unrotated coordinates.
    if any(int(s.get("rotation", 0)) % 360 for s in v.get("side_data_list", [])):
        raise ValueError("normalize rotation metadata before repurposing")
    return {
        "duration": duration,
        "width": int(v["width"]),
        "height": int(v["height"]),
        "fps": v["avg_frame_rate"],
        "audio": a is not None,
    }


def validate_plan(plan: dict[str, Any], source: Path) -> dict[str, Any]:
    if not source.is_file() or not source.stat().st_size:
        raise ValueError("source unavailable")
    if plan.get("schema") != 1:
        raise ValueError("unsupported schema")
    if plan.get("rights") not in {"original", "user_provided_authorized"}:
        raise ValueError("source rights not established")
    if plan.get("source_sha256") != sha256(source):
        raise ValueError("source SHA256 mismatch")
    info = probe(source)
    clips = plan.get("clips")
    if not isinstance(clips, list) or not clips or len(clips) > 20:
        raise ValueError("provide 1–20 explicit editorial clips")
    ids: set[str] = set()
    ranges: set[tuple[float, float]] = set()
    for c in clips:
        slug = c.get("id", "")
        if not SLUG.fullmatch(slug) or slug in ids:
            raise ValueError("invalid or duplicate clip id")
        ids.add(slug)
        kind = c.get("kind")
        if kind not in PRESETS:
            raise ValueError("unknown clip kind")
        start, end = float(c["start_s"]), float(c["end_s"])
        if not all(map(math.isfinite, (start, end))):
            raise ValueError("invalid clip range")
        low, high = PRESETS[kind]
        if not (0 <= start < end <= info["duration"] + 0.001 and low <= end - start <= high):
            raise ValueError(f"invalid {kind} range")
        if (start, end) in ranges:
            raise ValueError("duplicate clip range")
        ranges.add((start, end))
        for key in ("title", "editorial_reason"):
            if not isinstance(c.get(key), str) or not c[key].strip():
                raise ValueError(f"missing {key}")
        if len(c["title"]) > 100:
            raise ValueError("title exceeds 100 characters")
        if c.get("part") not in (None, 1, 2):
            raise ValueError("part must be 1 or 2")
        mode = c.get("framing", "fit")
        if mode not in {"fit", "crop"}:
            raise ValueError("unknown framing")
        if mode == "crop":
            crop = c.get("crop")
            if (
                not isinstance(crop, list)
                or len(crop) != 4
                or any(type(x) is not int or x < 0 for x in crop)
            ):
                raise ValueError("crop requires integer [x,y,width,height]")
            x, y, w, h = crop
            if not (w and h and x + w <= info["width"] and y + h <= info["height"]):
                raise ValueError("crop outside source")
            if any(i % 2 for i in (x, y, w, h)) or abs(w / h - 9 / 16) > 0.003:
                raise ValueError("crop must be even-aligned and approximately 9:16")
            if c.get("caption_safe") is not True:
                raise ValueError("manual caption/framing clearance required for crop")
        cover = float(c.get("cover_s", 0.5))
        if not math.isfinite(cover) or not 0 <= cover < end - start:
            raise ValueError("cover time outside clip")
    return info


def render(plan: dict[str, Any], source: Path, out: Path) -> dict[str, Any]:
    info = validate_plan(plan, source)
    out.mkdir(parents=True, exist_ok=True)
    # Check all destinations before the first render. Preserve existing outputs.
    destinations = [out / f"{c['id']}.{ext}" for c in plan["clips"] for ext in ("mp4", "jpg", "json")]
    if any(p.exists() for p in destinations):
        raise ValueError("output already exists")
    result = []
    for c in plan["clips"]:
        slug = c["id"]
        start, end = float(c["start_s"]), float(c["end_s"])
        length = end - start
        target = out / f"{slug}.mp4"
        stage = out / f".{slug}.partial.mp4"
        if stage.exists():
            raise ValueError("partial output exists: inspect before retry")
        if c.get("framing", "fit") == "crop":
            x, y, w, h = c["crop"]
            vf = f"crop={w}:{h}:{x}:{y},scale=1080:1920:flags=lanczos,setsar=1"
        else:
            vf = (
                "scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2"
                ":flags=lanczos,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
            )
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-i",
            str(source),
            "-ss",
            str(start),
            "-t",
            str(length),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(stage),
        ]
        try:
            run(cmd)
            checked = probe(stage)
            if (
                (checked["width"], checked["height"]) != TARGET
                or abs(checked["duration"] - length) > 0.12
                or checked["audio"] != info["audio"]
            ):
                raise ValueError("render output failed dimensions/duration/audio verification")
            run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(stage), "-f", "null", "-"])
            cover = out / f"{slug}.jpg"
            cover_stage = out / f".{slug}.partial.jpg"
            if cover_stage.exists():
                raise ValueError("partial cover exists")
            run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-n",
                    "-ss",
                    str(c.get("cover_s", 0.5)),
                    "-i",
                    str(stage),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "2",
                    "-update",
                    "1",
                    str(cover_stage),
                ]
            )
            if not cover_stage.is_file() or cover_stage.stat().st_size == 0:
                raise ValueError("cover creation failed")
            stage.rename(target)
            cover_stage.rename(cover)
            receipt = {
                "schema": 1,
                "status": "private_review_required",
                "id": slug,
                "kind": c["kind"],
                "title": c["title"],
                "part": c.get("part"),
                "editorial_reason": c["editorial_reason"],
                "source_sha256": plan["source_sha256"],
                "source_range_s": [start, end],
                "rights": plan["rights"],
                "audio_policy": "preserve_source_if_present",
                "media": target.name,
                "media_sha256": sha256(target),
                "cover": cover.name,
                "cover_sha256": sha256(cover),
                "cover_source_s": start + float(c.get("cover_s", 0.5)),
                "probe": checked,
                "publishing_authorized": False,
            }
            (out / f"{slug}.json").write_text(json.dumps(receipt, indent=2) + "\n")
            result.append(receipt)
        except BaseException:
            # Partial output is retained for diagnosis, never promoted.
            raise
    return {"schema": 1, "outputs": result}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "render"])
    parser.add_argument("plan", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    p = json.loads(args.plan.read_text())
    if args.action == "check":
        data = validate_plan(p, args.source)
    else:
        if args.out is None:
            parser.error("--out required for render")
        data = render(p, args.source, args.out)
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
