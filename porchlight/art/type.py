"""Phone-first captions. Coordinates use the 1080 by 1920 reference frame."""

from functools import lru_cache
from math import pi, sin

from PIL import ImageDraw, ImageFont

from ..models import ROOT
from .town import ease, pop

INK = "#17152e"
WHITE = "#fff9ec"
LEMON = "#ffe351"
FACES = ["BarlowCondensed_700Bold.ttf", "SpaceGrotesk_700Bold.ttf", "DMMono_400Regular.ttf"]
SAFE = (85, 174, 898, 1440)


@lru_cache(512)
def font(size, face=0):
    return ImageFont.truetype(str(ROOT / "fonts" / FACES[face]), max(1, int(size)))


def phrases(words):
    out = []
    for w in words:
        if (
            not out
            or len(out[-1]) >= 4
            or out[-1][-1]["text"].endswith((",", ".", "?", "!"))
            or len(" ".join(i["text"] for i in out[-1] + [w])) > 16
        ):
            out.append([])
        out[-1].append(w)
    return out


def label(frame, scene, t, note, series):
    scale = frame.width / 1080
    d = ImageDraw.Draw(frame)
    bounds = []

    def rect(x, y, w, h, r, c):
        d.rounded_rectangle(
            tuple(round(i * scale) for i in (x, y, x + w, y + h)), radius=round(r * scale), fill=c
        )

    def txt(text, x, y, size, color, face=0, stroke=0, anchor="mm", limit=800, record=False):
        f = font(round(size * scale), face)
        if f.getlength(text) > limit * scale:
            f = font(int(size * scale * limit * scale / f.getlength(text)), face)
        pos = (int(x * scale), int(y * scale))
        d.text(
            pos,
            text,
            font=f,
            fill=color,
            stroke_width=round(stroke * scale),
            stroke_fill=INK,
            anchor=anchor,
        )
        if record:
            bounds.append([round(c / scale) for c in d.textbbox(pos, text, font=f, anchor=anchor)])

    # Original porch icon and compact creator mark.
    rect(86, 180, 301, 59, 16, INK)
    x, y = 119, 211
    d.polygon(
        [
            (round((x + i) * scale), round((y + j) * scale))
            for i, j in [(-16, 12), (-16, -4), (0, -18), (16, -4), (16, 12)]
        ],
        fill=LEMON,
    )
    rect(x - 4, y, 8, 14, 1, INK)
    txt(series.upper(), 254, 208, 29, WHITE, 1, limit=207)
    u = (t - scene["start"]) / (scene["end"] - scene["start"])
    if scene["shot"] == "receipt":
        y = 819 + 720 * (1 - pop(u * 5)) + 630 * ease((u - 0.888) * 8.96)
        rect(144, y - 235, 709, 496, 21, INK)
        rect(144, y - 248, 709, 491, 21, "#fff5d9")
        rect(144, y - 248, 709, 90, 20, "#dc3247")
        rect(144, y - 185, 709, 30, 0, "#dc3247")
        txt("DELIVERY   /   007", 496, y - 208, 47, WHITE, 2)
        txt("CUSTOMER NOTE", 496, y - 71, 38, INK, 2)
        for n in range(17):
            rect(179 + 38 * n, y - 19, 22, 4, 1, "#a4817b")
        txt(note.upper(), 496, y + 70, 106, INK, 0, limit=621)
        for i in range(48):
            rect(219 + 11.6 * i, y + 158, 3 + (i * i % 7), 41, 0, INK)
    groups = (
        [scene["words"]]
        if scene["shot"] == "tip" and len(scene["line"]) < 21
        else phrases(scene["words"])
    )
    g = next((group for group in reversed(groups) if group[0]["start"] - 0.04 <= t), groups[0])
    if t > g[-1]["end"] + 0.37:
        return bounds
    active = next((i for i in reversed(range(len(g))) if g[i]["start"] - 0.018 <= t), 0)
    text = [w["text"].upper() for w in g]
    size = 118 if len(text) < 3 else 102
    gap = 28
    elapsed = t - g[active]["start"]
    widths = [font(size).getlength(v) for v in text]
    factor = min(1, 737 / (sum(widths) + gap * (len(text) - 1)))
    widths = [x * factor for x in widths]
    gap *= factor
    x = 495 - (sum(widths) + gap * (len(text) - 1)) / 2
    y = (1349 if scene["shot"] not in ("bike", "home") else 384) + 13 * (
        1 - pop((t - g[0]["start"] + 0.045) * 8)
    )
    for i, (word, width) in enumerate(zip(text, widths)):
        hot = i == active
        bounce = sin(pi * min(1, max(0, elapsed / 0.172))) if hot else 0
        pts = size * factor * (1 + 0.047 * bounce)
        h = y - 9 * bounce
        txt(word, x + width / 2, h + 7, pts, INK, stroke=12)
        txt(word, x + width / 2, h, pts, LEMON if hot else WHITE, stroke=9, record=True)
        x += width + gap
    return bounds
