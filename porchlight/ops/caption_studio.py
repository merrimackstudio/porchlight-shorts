"""Private word-timed caption studio: exact original speech, speaker styling and readability QA."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

from PIL import ImageFont

SAFE_ZONE = (0.08, 0.10, 0.82, 0.78)
COLORS = ("#FEE06B", "#91DBFF", "#F5ADFF", "#ABF5BE", "#FFD1AB", "#BEBEFF")
SHA = re.compile(r"^[a-f0-9]{64}$")
OPAQUE_BLACK = "#101010"
BASE = "#FFFFFF"
FPS = 24


class CaptionError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise CaptionError(message)


def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def digest(value):
    require(isinstance(value, str) and SHA.fullmatch(value), "Expected exact lowercase SHA256")
    return value


def safe_text(value):
    require(
        isinstance(value, str)
        and len(value) <= 160
        and len(value.split()) == 1
        and value == value.strip()
        and not any(c in value for c in "{}\\<>")
        and not any(
            ord(c) < 32 or 0x7F <= ord(c) <= 0x9F or unicodedata.category(c) in {"Cf", "Cs"}
            for c in value
        ),
        "Word must be one exact plain-text aligned token; markup/control characters rejected",
    )
    return value


def ms(value):
    require(type(value) in (float, int), "Alignment timestamps must be numeric seconds")
    try:
        x = Decimal(str(value))
        require(x.is_finite() and 0 <= x <= 86400, "Invalid aligned timestamp")
        return int((x * 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        raise CaptionError("Invalid aligned timestamp") from None


def normalize_words(rows, duration_ms):
    require(
        type(duration_ms) is int and duration_ms > 0, "Exact video duration in milliseconds required"
    )
    require(isinstance(rows, list) and 0 < len(rows) <= 100000, "Expected timed original words")
    normalized = []
    previous = 0
    previous_actual = Decimal(0)
    for i, r in enumerate(rows):
        require(
            isinstance(r, dict) and set(r) == {"beat", "speaker", "start", "end", "text"},
            "Invalid alignment word schema",
        )
        beat = r["beat"]
        speaker = r["speaker"]
        require(
            type(beat) is int
            and beat >= 0
            and isinstance(speaker, str)
            and re.fullmatch(r"[A-Za-z0-9_. -]{1,60}", speaker),
            "Invalid beat/speaker identifier",
        )
        start, end = ms(r["start"]), ms(r["end"])
        actual_start = Decimal(str(r["start"]))
        actual_end = Decimal(str(r["end"]))
        require(
            previous <= start < end <= duration_ms
            and previous_actual <= actual_start < actual_end <= Decimal(duration_ms) / 1000,
            "Word timing overlap, inversion or outside duration",
        )
        normalized.append(
            {
                "index": i,
                "beat": beat,
                "speaker": speaker,
                "start_ms": start,
                "end_ms": end,
                "text": safe_text(r["text"]),
            }
        )
        previous = end
        previous_actual = actual_end
    return normalized


def color_luminance(color):
    require(isinstance(color, str) and re.fullmatch("#[A-Fa-f0-9]{6}", color), "Invalid RGB color")
    values = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in values]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(fg, bg):
    a, b = sorted((color_luminance(fg), color_luminance(bg)))
    return (b + 0.05) / (a + 0.05)


def ass_color(rgb):
    return "&H00" + rgb[5:7] + rgb[3:5] + rgb[1:3]


def tag_color(rgb):
    return "&H" + rgb[5:7] + rgb[3:5] + rgb[1:3] + "&"


def measure_line(tokens, font):
    text = " ".join(tokens)
    bbox = font.getbbox(text)
    # Include negative left bearing and trailing glyph overhang.
    return max(float(font.getlength(text)), bbox[2]) - min(0, bbox[0])


def wrap_words(words, font, max_width):
    tokens = [x["text"] for x in words]
    full = measure_line(tokens, font)
    if full <= max_width:
        return [tokens], [full]
    options = []
    for split in range(1, len(tokens)):
        a, b = tokens[:split], tokens[split:]
        widths = [measure_line(a, font), measure_line(b, font)]
        if max(widths) <= max_width:
            options.append((max(widths), abs(widths[0] - widths[1]), split, [a, b], widths))
    if not options:
        return None
    best = min(options, key=lambda x: x[:3])
    return best[3], best[4]


def centi(t):
    return (t + 5) // 10


def ass_time(t):
    # Input exact rounded centiseconds, no independent endpoint stretching.
    h, t = divmod(t, 360000)
    m, t = divmod(t, 6000)
    s, c = divmod(t, 100)
    return f"{h}:{m:02}:{s:02}.{c:02}"


def srt_time(t):
    h, t = divmod(t, 3600000)
    m, t = divmod(t, 60000)
    s, t = divmod(t, 1000)
    return f"{h:02}:{m:02}:{s:02},{t:03}"


def studio(
    words,
    *,
    duration_ms,
    width,
    height,
    font_path,
    source_sha256,
    approval_ref,
    font_px=None,
    safe_zone=SAFE_ZONE,
    max_words=7,
    max_phrase_ms=3200,
    max_gap_ms=550,
    max_hold_ms=350,
    max_cps=20.0,
):
    digest(source_sha256)
    require(
        isinstance(approval_ref, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", approval_ref),
        "Explicit original speech authorization reference required",
    )
    require(
        type(width) is int
        and type(height) is int
        and 180 <= width <= 4320
        and 320 <= height <= 7680
        and width * 16 == height * 9,
        "Use exact 9:16 dimensions",
    )
    require(
        len(safe_zone) == 4 and all(type(x) in (int, float) and math.isfinite(x) for x in safe_zone),
        "Invalid normalized safe box",
    )
    left, top, right, bottom = safe_zone
    require(0 <= left < right <= 1 and 0 <= top < bottom <= 1, "Invalid normalized safe box")
    require(
        type(max_words) is int
        and 1 <= max_words <= 16
        and type(max_phrase_ms) is int
        and 500 <= max_phrase_ms <= 5000
        and type(max_gap_ms) is int
        and 0 <= max_gap_ms <= 2000
        and type(max_hold_ms) is int
        and 0 <= max_hold_ms <= 1500
        and type(max_cps) in (int, float)
        and 5 <= max_cps <= 40,
        "Invalid caption pacing controls",
    )
    font_path = Path(font_path)
    require(
        font_path.is_file()
        and not font_path.is_symlink()
        and font_path.suffix.lower() in {".ttf", ".otf"},
        "Local TrueType/OpenType font required",
    )
    font_px = round(height * 0.041) if font_px is None else font_px
    require(
        type(font_px) is int and round(height * 0.020) <= font_px <= round(height * 0.090),
        "Font size outside supported bounds",
    )
    try:
        font = ImageFont.truetype(str(font_path), font_px)
    except OSError:
        raise CaptionError("Could not measure selected font") from None
    family, style = font.getname()
    require(family and not any(c in family for c in ",{}\\\n\r"), "Unsupported font family")
    bold = "bold" in style.lower()
    italic = "italic" in style.lower() or "oblique" in style.lower()
    asc, desc = font.getmetrics()
    sample_bbox = font.getbbox("Ag")
    glyph_h = sample_bbox[3] - sample_bbox[1]
    outline = max(2, round(font_px * 0.13))
    pad = outline + round(font_px * 0.12)
    max_width = (right - left) * width - 2 * pad
    anchor_x = round((left + right) * width / 2)
    anchor_y = math.floor(bottom * height - pad)
    supplied = normalize_words(words, duration_ms)
    speaker_colors = {
        speaker: COLORS[i % len(COLORS)]
        for i, speaker in enumerate(dict.fromkeys(w["speaker"] for w in supplied))
    }
    cues = []
    first = 0
    while first < len(supplied):
        chosen = None
        for stop in range(first + 1, min(len(supplied), first + max_words) + 1):
            subset = supplied[first:stop]
            if any(
                w["speaker"] != subset[0]["speaker"] or w["beat"] != subset[0]["beat"] for w in subset
            ):
                break
            if any(b["start_ms"] - a["end_ms"] > max_gap_ms for a, b in zip(subset, subset[1:])):
                break
            if subset[-1]["end_ms"] - subset[0]["start_ms"] > max_phrase_ms and len(subset) > 1:
                break
            layout = wrap_words(subset, font, max_width)
            if layout is None:
                break
            chosen = (stop, layout)
            if len(subset) >= 3 and re.search(r"[.!?][\"'’”]?$", subset[-1]["text"]):
                break
        require(chosen is not None, "A complete aligned word cannot fit safe width without truncation")
        stop, (lines, widths) = chosen
        ws = supplied[first:stop]
        start = ws[0]["start_ms"]
        spoken_end = ws[-1]["end_ms"]
        next_start = supplied[stop]["start_ms"] if stop < len(supplied) else duration_ms
        chars = len(" ".join(w["text"] for w in ws))
        desired = math.ceil(chars * 1000 / max_cps)
        end = min(
            next_start,
            duration_ms,
            spoken_end + max_hold_ms,
            max(spoken_end, start + desired),
            max(spoken_end, start + max_phrase_ms),
        )
        require(
            end >= spoken_end and centi(end) > centi(start),
            "Cue has no representable ASS display interval",
        )
        text_width = max(widths)
        line_h = asc + desc + round(font_px * 0.10)
        text_height = line_h * len(lines)
        # Conservative measured bounds, not a claim of exact libass rasterization.
        bx = (
            anchor_x - text_width / 2 - pad,
            anchor_y - text_height - pad,
            anchor_x + text_width / 2 + pad,
            anchor_y + pad,
        )
        normalized = [
            round(bx[0] / width, 6),
            round(bx[1] / height, 6),
            round(bx[2] / width, 6),
            round(bx[3] / height, 6),
        ]
        safe = (
            bx[0] >= left * width
            and bx[1] >= top * height
            and bx[2] <= right * width
            and bx[3] <= bottom * height
        )
        cps = chars * 1000 / (end - start)
        color = speaker_colors[ws[0]["speaker"]]
        cues.append(
            {
                "index": len(cues) + 1,
                "speaker": ws[0]["speaker"],
                "beat": ws[0]["beat"],
                "start_ms": start,
                "spoken_end_ms": spoken_end,
                "end_ms": end,
                "words": ws,
                "lines": lines,
                "cps": round(cps, 3),
                "safe": safe,
                "estimated_box_normalized": normalized,
                "measured_line_width_px": [round(v, 2) for v in widths],
                "speaker_highlight": color,
                "contrast_ratio": round(
                    min(contrast(color, OPAQUE_BLACK), contrast(BASE, OPAQUE_BLACK)), 3
                ),
            }
        )
        first = stop
    require(
        [w["text"] for c in cues for w in c["words"]] == [w["text"] for w in supplied],
        "Caption cue text changed original spoken token sequence",
    )
    require(
        all(
            a["end_ms"] <= b["start_ms"] and centi(a["end_ms"]) <= centi(b["start_ms"])
            for a, b in zip(cues, cues[1:])
        ),
        "Rounded cue overlap",
    )
    require(all(c["safe"] for c in cues), "Estimated glyph box exceeds normalized safe zone")
    require(
        all(c["contrast_ratio"] >= 4.5 for c in cues), "Configured speaker contrast is insufficient"
    )
    issues = [
        {"cue": c["index"], "code": "fast_reading", "cps": c["cps"], "limit": max_cps}
        for c in cues
        if c["cps"] > max_cps
    ]
    if glyph_h / height < 0.018:
        issues.append({"code": "small_measured_glyph", "sample_glyph_height_px": glyph_h})
    if len(speaker_colors) > len(COLORS):
        issues.append({"code": "speaker_palette_reused", "speaker_count": len(speaker_colors)})
    for w in supplied:
        if w["end_ms"] - w["start_ms"] < 1000 / FPS:
            issues.append({"code": "word_shorter_than_one_24fps_frame", "word_index": w["index"]})
    return {
        "schema_version": 1,
        "source_alignment_sha256": source_sha256,
        "declared_original_speech_approval_ref": approval_ref,
        "width": width,
        "height": height,
        "duration_ms": duration_ms,
        "fps": 24,
        "safe_zone": list(safe_zone),
        "font": {
            "sha256": file_sha(font_path),
            "family": family,
            "style": style,
            "size_px": font_px,
            "bold": bold,
            "italic": italic,
            "sample_glyph_height_px": glyph_h,
            "outline_px": outline,
        },
        "anchor_px": [anchor_x, anchor_y],
        "word_count": len(supplied),
        "cue_count": len(cues),
        "cues": cues,
        "quality": {
            "status": "private_review_required" if issues else "estimated_layout_pass",
            "issues": issues,
            "exact_word_sequence": True,
            "cue_nonoverlap": True,
            "configured_background": OPAQUE_BLACK,
            "actual_background_and_occlusion": "unknown_until_visual_review",
            "font_rasterization": "Pillow-measured estimate; verify actual libass render",
            "subjective_readability": "not_certified",
            "word_timing": "Aligned starts/ends preserved at milliseconds; ASS rounded to centiseconds, highlights until next word",
            "publish_attempted": False,
        },
    }


def srt(report):
    entries = []
    for c in report["cues"]:
        entries.append(
            f"{c['index']}\n{srt_time(c['start_ms'])} --> {srt_time(c['end_ms'])}\n"
            + "\n".join(" ".join(line) for line in c["lines"])
        )
    return "\n\n".join(entries) + "\n"


def ass(report):
    font = report["font"]
    family = font["family"]
    styles = f"Style: Caption,{family},{font['size_px']},{ass_color(BASE)},{ass_color(BASE)},{ass_color(OPAQUE_BLACK)},{ass_color(OPAQUE_BLACK)},{-1 if font['bold'] else 0},{-1 if font['italic'] else 0},0,0,100,100,0,0,3,{font['outline_px']},0,2,0,0,0,1"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {report["width"]}
PlayResY: {report["height"]}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{styles}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    x, y = report["anchor_px"]
    total = 0
    for c in report["cues"]:
        words = c["words"]
        for i, w in enumerate(words):
            st = centi(w["start_ms"])
            en = centi(words[i + 1]["start_ms"] if i + 1 < len(words) else c["end_ms"])
            require(en > st, "Aligned word too short to represent as an ASS event")
            cursor = 0
            lines = []
            for row in c["lines"]:
                parts = []
                for token in row:
                    color = c["speaker_highlight"] if cursor == i else BASE
                    parts.append(r"{\c" + tag_color(color) + "}" + token)
                    cursor += 1
                lines.append(" ".join(parts))
            payload = rf"{{\an2\pos({x},{y})\q2}}" + r"\N".join(lines)
            events.append(f"Dialogue: 0,{ass_time(st)},{ass_time(en)},Caption,,0,0,0,,{payload}")
            total += 1
    require(total == report["word_count"], "ASS word-timed event count mismatch")
    return header + "\n".join(events) + "\n"


def run(argv, *, cwd=None):
    try:
        p = subprocess.run(
            argv,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=900,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise CaptionError("Local FFmpeg or ffprobe unavailable") from None
    require(p.returncode == 0, "Local FFmpeg/ffprobe decode or composition failed")
    return p.stdout


def probe(path):
    data = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_streams",
                "-show_frames",
                "-show_entries",
                "stream=width,height,r_frame_rate,time_base:frame=best_effort_timestamp",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    require(len(data["streams"]) == 1 and data["frames"], "Missing video timing")
    v = data["streams"][0]
    require(Fraction(v["r_frame_rate"]) == FPS, "Expected exact 24fps source")
    timebase = Fraction(v["time_base"])
    pts = [int(f["best_effort_timestamp"]) * timebase for f in data["frames"]]
    require(
        all(abs(t - Fraction(i, FPS)) <= timebase for i, t in enumerate(pts))
        and all(b > a for a, b in zip(pts, pts[1:])),
        "Video source has timestamp gap/overlap or nonzero/non-CFR timeline",
    )
    return {"width": v["width"], "height": v["height"], "fps": 24, "frames": len(pts)}


def burn_preview(source, source_sha, report, stage):
    source = Path(source)
    require(
        source.is_file() and not source.is_symlink() and file_sha(source) == digest(source_sha),
        "Exact local approved source video SHA mismatch",
    )
    require(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and ffprobe required")
    staged = stage / "caption-input.mp4"
    shutil.copyfile(source, staged)
    require(file_sha(staged) == source_sha, "Staged video SHA mismatch")
    before = probe(staged)
    require(
        before["width"] == report["width"]
        and before["height"] == report["height"]
        and abs(Fraction(report["duration_ms"], 1000) - Fraction(before["frames"], FPS))
        <= Fraction(1, 1000),
        "Caption and video exact dimensions or duration mismatch",
    )
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-n",
            "-threads",
            "2",
            "-i",
            "caption-input.mp4",
            "-map",
            "0:v:0",
            "-an",
            "-vf",
            "ass=captions.ass:fontsdir=fonts",
            "-fps_mode",
            "passthrough",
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
            "caption-preview.mp4",
        ],
        cwd=stage,
    )
    output = stage / "caption-preview.mp4"
    after = probe(output)
    require(before == after, "Caption preview frame timing changed")
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-i",
            str(output),
            "-map",
            "0:v:0",
            "-f",
            "null",
            "-",
        ]
    )
    staged.unlink()
    return {
        "sha256": file_sha(output),
        "source_sha256": source_sha,
        "frames": after["frames"],
        "fps": 24,
        "width": after["width"],
        "height": after["height"],
        "audio": "silent_review_only",
        "actual_caption_pixels": "requires visual review; full decoded timing verified",
    }


def build(
    alignment_path,
    output_dir,
    font_path,
    *,
    source_sha256,
    approval_ref,
    duration_ms,
    width,
    height,
    burn_input=None,
    burn_source_sha256=None,
    **options,
):
    alignment_path = Path(alignment_path)
    require(
        alignment_path.is_file() and not alignment_path.is_symlink(),
        "Local original alignment required",
    )
    require(alignment_path.stat().st_size <= 64 * 1024 * 1024, "Alignment file too large")
    raw = alignment_path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest(source_sha256), "Alignment exact SHA mismatch")
    out = Path(output_dir)
    require(
        not out.exists()
        and not out.is_symlink()
        and out.parent.is_dir()
        and not out.parent.is_symlink(),
        "Output directory must be fresh",
    )
    report = studio(
        json.loads(raw),
        duration_ms=duration_ms,
        width=width,
        height=height,
        font_path=font_path,
        source_sha256=source_sha256,
        approval_ref=approval_ref,
        **options,
    )
    with tempfile.TemporaryDirectory(prefix=".caption-stage-", dir=out.parent) as tmp:
        stage = Path(tmp)
        (stage / "captions.srt").write_text(srt(report), encoding="utf-8")
        (stage / "captions.ass").write_text(ass(report), encoding="utf-8")
        if burn_input is not None:
            require(burn_source_sha256 is not None, "Exact burn-preview source SHA required")
            fonts = stage / "fonts"
            fonts.mkdir()
            f = fonts / ("verified" + Path(font_path).suffix.lower())
            shutil.copyfile(font_path, f)
            require(file_sha(f) == report["font"]["sha256"], "Font changed during staging")
            report["burn_preview"] = burn_preview(burn_input, burn_source_sha256, report, stage)
        else:
            require(burn_source_sha256 is None, "Unexpected unused burn-preview SHA")
        report["caption_files"] = {
            "srt_sha256": file_sha(stage / "captions.srt"),
            "ass_sha256": file_sha(stage / "captions.ass"),
        }
        (stage / "caption-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        out.mkdir()
        try:
            for p in stage.iterdir():
                if p.is_file():
                    p.rename(out / p.name)
        except OSError:
            shutil.rmtree(out)
            raise
    return report


def cli(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--alignment", required=True)
    p.add_argument("--alignment-sha256", required=True)
    p.add_argument("--original-speech-approval-ref", required=True)
    p.add_argument("--duration-ms", required=True, type=int)
    p.add_argument("--width", default=1080, type=int)
    p.add_argument("--height", default=1920, type=int)
    p.add_argument("--font", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--font-px", type=int)
    p.add_argument("--max-words", type=int, default=7)
    p.add_argument("--burn-input")
    p.add_argument("--burn-source-sha256")
    a = p.parse_args(argv)
    try:
        report = build(
            a.alignment,
            a.output_dir,
            a.font,
            source_sha256=a.alignment_sha256,
            approval_ref=a.original_speech_approval_ref,
            duration_ms=a.duration_ms,
            width=a.width,
            height=a.height,
            font_px=a.font_px,
            max_words=a.max_words,
            burn_input=a.burn_input,
            burn_source_sha256=a.burn_source_sha256,
        )
        print(
            json.dumps(
                {
                    "word_count": report["word_count"],
                    "cue_count": report["cue_count"],
                    "quality_status": report["quality"]["status"],
                    "issue_count": len(report["quality"]["issues"]),
                    "burn_preview": report.get("burn_preview"),
                },
                indent=2,
            )
        )
        return 0
    except (ValueError, OSError, KeyError, TypeError, OverflowError):
        print(
            "Caption studio refused invalid inputs, mismatched hashes or layout/encoding failure. Inspect private inputs.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
