"""Private thumbnail candidate generator (heuristics, not CTR predictions)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

PROFILES = {
    "youtube-long": ((1280, 720), (0.06, 0.07, 0.94, 0.91)),
    "youtube-shorts": ((1080, 1920), (0.08, 0.10, 0.82, 0.78)),
    "tiktok": ((1080, 1920), (0.08, 0.10, 0.76, 0.78)),
}
STYLES = ("clean", "ember", "framed")


def _pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageStat
    except ImportError as exc:
        raise RuntimeError("Pillow is required for image analysis and layout") from exc
    return Image, ImageDraw, ImageFont, ImageOps, ImageStat


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _run(cmd, timeout):
    try:
        return subprocess.run(cmd, capture_output=True, check=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError) as exc:
        raise RuntimeError(
            "local FFmpeg/FFprobe operation failed; verify source and installation"
        ) from exc


def source_duration(path):
    result = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=duration:format=duration",
            "-of",
            "json",
            str(path),
        ],
        30,
    )
    probe = json.loads(result.stdout)
    if not probe.get("streams"):
        raise ValueError("source contains no video stream")
    for value in (probe["streams"][0].get("duration"), probe.get("format", {}).get("duration")):
        try:
            duration = float(value)
            if math.isfinite(duration) and duration > 0:
                return duration
        except (ValueError, TypeError):
            pass
    raise ValueError("could not verify video duration")


def extract(path, at, output):
    _run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-ss",
            format(at, ".6f"),
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-frames:v",
            "1",
            "-an",
            "-sn",
            "-dn",
            "-threads",
            "1",
            "-y",
            str(output),
        ],
        90,
    )
    if not output.is_file() or not output.stat().st_size:
        raise ValueError("no frame extracted at requested timecode")


def _validate_bbox(box):
    if box is None:
        return
    if len(box) != 4 or any(
        not isinstance(v, (float, int)) or not math.isfinite(v) or not 0 <= v <= 1 for v in box
    ):
        raise ValueError("subject box must be normalized x0,y0,x1,y1 in [0,1]")
    if not box[0] < box[2] or not box[1] < box[3]:
        raise ValueError("subject box must have positive width and height")


def _validate_text(text):
    if (
        not isinstance(text, str)
        or len(text) > 50
        or ("\n" in text or "\r" in text)
        or not text.strip()
    ):
        raise ValueError("cover text must be a nonempty single line of up to 50 characters")
    if len(text.split()) > 7:
        raise ValueError("cover text should use at most seven short words")


def _safe_box(profile):
    (w, h), _safe = PROFILES[profile]
    return (round(_safe[0] * w), round(_safe[1] * h), round(_safe[2] * w), round(_safe[3] * h))


def _intersection_fraction(a, b):
    x0, y0, x1, y1 = a
    area = max(0, min(x1, b[2]) - max(x0, b[0])) * max(0, min(y1, b[3]) - max(y0, b[1]))
    return area / ((x1 - x0) * (y1 - y0)) if x0 < x1 and y0 < y1 else 0


def _font(size, font=None):
    _, _, ImageFont, _, _ = _pillow()
    # Pillow's bundled default uses scalable Aileron on recent Pillow versions.
    if font:
        return ImageFont.truetype(str(font), size=size)
    try:
        return ImageFont.truetype("DejaVuSansCondensed-Bold.ttf", size=size)
    except OSError:
        return ImageFont.load_default(size=size)


def _fit(source, out_size, mode, inset=0):
    Image, _, _, ImageOps, _ = _pillow()
    w, h = out_size
    sw, sh = source.size
    area_w, area_h = w - 2 * inset, h - 2 * inset
    scale = (max if mode == "cover" else min)(area_w / sw, area_h / sh)
    nw, nh = max(1, round(sw * scale)), max(1, round(sh * scale))
    x, y = (w - nw) // 2, (h - nh) // 2
    canvas = Image.new("RGB", (w, h), (17, 20, 27))
    canvas.paste(source.resize((nw, nh), Image.Resampling.LANCZOS), (x, y))
    return canvas, (x, y, nw / sw, nh / sh)


def _luminance(rgb):
    rgb = [c / 255 for c in rgb[:3]]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(fg, bg):
    one, two = sorted((_luminance(fg), _luminance(bg)))
    return (two + 0.05) / (one + 0.05)


def _percentile(hist, fraction):
    target = math.ceil(sum(hist) * fraction)
    running = 0
    for i, value in enumerate(hist):
        running += value
        if running >= target:
            return i
    return 255


def _word_wraps(text):
    """Enumerate contiguous exact-word partitions without rewriting the hook."""
    from itertools import combinations

    words = text.split()
    minimum = 2 if len(words) >= 4 else 1
    for count in range(minimum, min(3, len(words)) + 1):
        for cuts in combinations(range(1, len(words)), count - 1):
            edges = (0,) + cuts + (len(words),)
            yield [" ".join(words[a:b]) for a, b in zip(edges, edges[1:])]


def _layout_text(image, text, safe, style, font_path, subject=None):
    _, ImageDraw, *_ = _pillow()
    draw = ImageDraw.Draw(image)
    w, h = image.size
    sx0, sy0, sx1, sy1 = safe
    pad = max(10, round(w * 0.025))
    max_w = sx1 - sx0 - 4 * pad
    max_h = min(round(h * (0.27 if h > w else 0.40)), sy1 - sy0 - 4 * pad)
    candidates = []
    # A restrained hierarchy: earlier lines warm cream and slightly smaller,
    # final exact words larger and orange. Both pass contrast measurements.
    bg = (17, 20, 27) if style == "framed" else (22, 22, 27)
    cream = (255, 245, 229)
    orange = (255, 164, 79)
    fonts = {}
    for font_size in range(round(w * 0.144), round(w * 0.055) - 1, -3):
        for size in (font_size, round(font_size * 0.85)):
            if size not in fonts:
                fonts[size] = _font(size, font_path)
        for lines in _word_wraps(text):
            runs = []
            for idx, line in enumerate(lines):
                size = font_size if idx == len(lines) - 1 else round(font_size * 0.85)
                font = fonts[size]
                bounds = draw.textbbox((0, 0), line, font=font)
                runs.append((line, font, bounds))
            widths = [bounds[2] - bounds[0] for _, _, bounds in runs]
            heights = [bounds[3] - bounds[1] for _, _, bounds in runs]
            gutter = max(4, round(font_size * 0.12))
            panel_w, panel_h = max(widths) + 2 * pad, sum(heights) + gutter * (len(lines) - 1) + 2 * pad
            if max(widths) > max_w or panel_h > max_h or min(heights) / w < 0.035:
                continue
            x = sx0 + pad
            options = [
                (x, sy0 + pad, x + panel_w, sy0 + pad + panel_h),
                (x, sy1 - pad - panel_h, x + panel_w, sy1 - pad),
            ]
            if style == "framed":
                options.reverse()
            for preference, panel in enumerate(options):
                overlap = _intersection_fraction(subject, panel) if subject is not None else 0
                # Prioritize clearance and large glyphs; balance widths to avoid
                # a tiny orphan line when equally readable options exist.
                score = (
                    overlap <= 0.10,
                    min(heights) / w if overlap <= 0.10 else -overlap,
                    max(heights) / w,
                    -overlap,
                    min(widths) / max(widths),
                    -len(lines),
                    -preference,
                )
                candidates.append((score, panel, runs, gutter, heights))
        # If a sufficiently large non-overlapping composition has been found,
        # smaller iterations cannot improve its main size/clearance tradeoff.
        if any(c[0][0] and c[0][1] >= 0.085 for c in candidates):
            break
    if not candidates:
        return None
    _, panel, runs, gutter, heights = max(candidates, key=lambda c: c[0])
    draw.rounded_rectangle(panel, radius=pad, fill=bg)
    accent = max(3, round(pad * 0.3))
    draw.rounded_rectangle(
        (panel[0], panel[1] + pad // 2, panel[0] + accent, panel[3] - pad // 2),
        radius=accent // 2,
        fill=orange,
    )
    cursor = panel[1] + pad
    contrasts = []
    for idx, (line, font, bounds) in enumerate(runs):
        fg = orange if idx == len(runs) - 1 else cream
        draw.text((panel[0] + pad - bounds[0], cursor - bounds[1]), line, font=font, fill=fg)
        cursor += heights[idx] + gutter
        contrasts.append(_contrast(fg, bg))
    return panel, round(min(contrasts), 2), round(min(heights) / w, 4), [line for line, _, _ in runs]


def make_variant(frame, profile, style, text=None, subject_box=None, font_path=None):
    if profile not in PROFILES or style not in STYLES:
        raise ValueError("unsupported profile or style")
    _validate_bbox(subject_box)
    if text is not None:
        _validate_text(text)
    Image, ImageDraw, *_ = _pillow()
    frame = frame.convert("RGB")
    w, h = PROFILES[profile][0]
    # Clean and ember crop fill the canvas. Framed retains all source pixels.
    mode = "contain" if style == "framed" else "cover"
    inset = round(w * 0.015) if style == "framed" else 0
    image, transform = _fit(frame, (w, h), mode, inset)
    x, y, sx, sy = transform
    sw, sh = frame.size
    safe = _safe_box(profile)
    source_bounds = (x, y, x + sw * sx, y + sh * sy)
    content_kept = _intersection_fraction(source_bounds, (0, 0, w, h))
    subject = None
    if subject_box is not None:
        subject = (
            x + subject_box[0] * sw * sx,
            y + subject_box[1] * sh * sy,
            x + subject_box[2] * sw * sx,
            y + subject_box[3] * sh * sy,
        )
    # Scene contrast measured before overlays. Avoid conflating brand graphics
    # with the original visual content.
    hist = (
        image.crop(
            (
                max(0, source_bounds[0]),
                max(0, source_bounds[1]),
                min(w, source_bounds[2]),
                min(h, source_bounds[3]),
            )
        )
        .convert("L")
        .histogram()
    )
    contrast_spread = (_percentile(hist, 0.9) - _percentile(hist, 0.1)) / 255
    if style == "framed":
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(
            (inset // 2, inset // 2, w - inset // 2 - 1, h - inset // 2 - 1),
            radius=max(4, inset),
            outline=(232, 104, 42),
            width=max(2, inset // 3),
        )
    text_safe = text_contrast = text_height = overlap = None
    text_lines = None
    text_omitted = False
    # Clean never adds text: exactly what the source shows, subject to crop.
    if text is not None and style != "clean":
        layout = _layout_text(image, text, safe, style, font_path, subject)
        if layout is None:
            text_omitted = True
        else:
            panel, text_contrast, text_height, text_lines = layout
            text_safe = round(_intersection_fraction(panel, safe), 4)
            overlap = round(_intersection_fraction(subject, panel), 4) if subject is not None else None
    metrics = {
        "source_pixels_retained_fraction": round(content_kept, 4),
        "subject_in_canvas_fraction": round(_intersection_fraction(subject, (0, 0, w, h)), 4)
        if subject
        else None,
        "subject_in_safe_zone_fraction": round(_intersection_fraction(subject, safe), 4)
        if subject
        else None,
        "scene_luma_10_90_spread": round(contrast_spread, 4),
        "text_in_safe_zone_fraction": text_safe,
        "text_contrast_ratio": text_contrast,
        "text_rendered_height_fraction_of_width": text_height,
        "text_rendered_lines": text_lines,
        "subject_overlap_by_text_fraction": overlap,
    }
    warnings = []
    if text_omitted:
        warnings.append(
            "approved text could not fit as readable copy; omitted rather than reduced below minimum"
        )
    if content_kept < 0.8:
        warnings.append("more than 20% of source frame cropped")
    if subject is None:
        warnings.append("subject position unmeasured; inspect composition")
    elif metrics["subject_in_safe_zone_fraction"] < 0.9:
        warnings.append("subject extends beyond editorial safe area")
    if contrast_spread < 0.25:
        warnings.append("low visual tonal separation")
    if text_contrast is not None and text_contrast < 4.5:
        warnings.append("low rendered text contrast")
    if text_height is not None and text_height < 0.055:
        warnings.append("small rendered lettering; review on phone")
    if overlap is not None and overlap > 0.1:
        warnings.append("text obscures more than 10% of designated subject")
    quality = {
        "crop": round(100 * content_kept, 1),
        "safe_subject": None
        if subject is None
        else round(100 * metrics["subject_in_safe_zone_fraction"], 1),
        "contrast": round(min(100, 100 * contrast_spread / 0.50), 1),
        "legibility": None
        if text_contrast is None
        else round(min(100, 100 * min(text_contrast / 4.5, text_height / 0.055, text_safe)), 1),
    }
    return image, metrics, quality, warnings


def generate(
    source,
    output,
    profile,
    timecodes,
    *,
    rights_confirmed=False,
    text=None,
    text_confirmed=False,
    subject_box=None,
    font_path=None,
    styles=STYLES,
):
    if not rights_confirmed:
        raise ValueError("source rights confirmation is required")
    if (
        profile not in PROFILES
        or not styles
        or len(set(styles)) != len(styles)
        or any(s not in STYLES for s in styles)
    ):
        raise ValueError("select an explicit profile and unique supported styles")
    if text is not None:
        _validate_text(text)
        if not text_confirmed:
            raise ValueError("cover text must be approved for this story")
    _validate_bbox(subject_box)
    source = Path(source).resolve(strict=True)
    if not source.is_file():
        raise ValueError("source must be a local regular file")
    times = list(timecodes)
    if (
        not times
        or len(times) > 12
        or len(set(times)) != len(times)
        or any(not isinstance(t, (float, int)) or not math.isfinite(t) or t < 0 for t in times)
    ):
        raise ValueError("provide 1-12 distinct approved finite nonnegative timecodes")
    duration = source_duration(source)
    if any(t >= duration for t in times):
        raise ValueError("timecodes must be before video duration")
    out = Path(output)
    if not out.is_absolute():
        out = out.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    digest = _digest(source)
    Image, *_ = _pillow()
    candidates = []
    with TemporaryDirectory() as td:
        for i, at in enumerate(times, 1):
            still = Path(td) / "frame.png"
            extract(source, at, still)
            with Image.open(still) as im:
                frame = im.copy()
            for style in styles:
                img, metrics, quality, warnings = make_variant(
                    frame, profile, style, text, subject_box, font_path
                )
                filename = f"candidate-{i:02d}-{style}.jpg"
                dest = out / filename
                img.save(dest, quality=94, subsampling=0)
                candidates.append(
                    {
                        "file": filename,
                        "source_time_s": at,
                        "style": style,
                        "sha256": _digest(dest),
                        "width": img.width,
                        "height": img.height,
                        "cover_text": text if metrics["text_rendered_lines"] is not None else None,
                        "metrics": metrics,
                        "heuristic_scores_0_100": quality,
                        "warnings": warnings,
                    }
                )
    if _digest(source) != digest:
        raise ValueError("source changed during processing; discard candidates")
    result = {
        "schema_version": 1,
        "source_sha256": digest,
        "duration_s": duration,
        "profile": profile,
        "editorial_safe_zone_normalized": PROFILES[profile][1],
        "rights_confirmed_by_operator": True,
        "approved_timecodes_s": times,
        "status": "private_review_only",
        "score_note": "Editorial heuristics only; no predicted CTR, reach, or virality.",
        "candidates": candidates,
    }
    (out / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", required=True)
    p.add_argument("--output", required=True, help="new private directory, never overwritten")
    p.add_argument("--profile", choices=PROFILES, required=True)
    p.add_argument("--approved-timecode", action="append", type=float, required=True)
    p.add_argument("--rights-confirmed", action="store_true")
    p.add_argument("--cover-text")
    p.add_argument("--text-confirmed", action="store_true")
    p.add_argument("--subject-box", type=float, nargs=4)
    p.add_argument("--font", help="optional local font file")
    p.add_argument("--style", choices=STYLES, action="append")
    a = p.parse_args(argv)
    try:
        result = generate(
            a.source,
            a.output,
            a.profile,
            a.approved_timecode,
            rights_confirmed=a.rights_confirmed,
            text=a.cover_text,
            text_confirmed=a.text_confirmed,
            subject_box=a.subject_box,
            font_path=a.font,
            styles=a.style or STYLES,
        )
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        p.exit(
            2,
            f"error: {exc if isinstance(exc, (ValueError, RuntimeError)) else 'private file operation failed'}\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
