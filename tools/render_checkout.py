"""Render a 9:16 original voiced story from timed narration, no grain or music."""

import json
import math
import subprocess
import sys
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from porchlight.art import checkout_comedy as art
from porchlight.art import engine
from porchlight.art import type as cap
from porchlight.art.prop_audit import MotionSpan, audit_motion

folder = Path(sys.argv[1])
words = json.loads((folder / "spoken.json").read_text())
with wave.open(str(folder / "narration.wav"), "rb") as f:
    rate = f.getframerate()
    audio = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(float) / 32768
duration = len(audio) / rate
cuts = [0, 11, 21, 31, 46, 52, 56, 72, 78, 90, 103, 116]
assert len(words) == cuts[-1]
scenes = []
for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
    start = 0 if a == 0 else (words[a - 1]["end"] + words[a]["start"]) / 2
    end = duration if b == len(words) else (words[b - 1]["end"] + words[b]["start"]) / 2
    scenes.append(
        {
            "shot": f"checkout-{i}",
            "start": start,
            "end": end,
            "words": words[a:b],
            "line": " ".join(w["text"] for w in words[a:b]),
        }
    )
(folder / "board.json").write_text(json.dumps({"scenes": scenes}, indent=2))


def effects(when, freq, level, length=0.13, noise=0.12):
    k = int(when * rate)
    n = min(int(rate * length), len(audio) - k)
    if n < 1 or k < 0:
        return
    t = np.arange(n) / rate
    env = np.minimum(1, t * 250) * np.minimum(1, (length - t) * 120) * np.exp(-t * 12)
    rng = np.random.default_rng(k)
    audio[k : k + n] += (
        level * env * ((1 - noise) * np.sin(2 * np.pi * freq * t) + noise * rng.normal(size=n))
    )


# Original scanner beeps, button ticks and alarm pips. No music or external samples.
for ix in (21, 22, 31, 46, 49, 56, 64, 86, 90):
    effects(
        words[ix]["start"] + 0.1,
        1450 if ix in (21, 22, 31, 56) else 410 if ix != 90 else 760,
        0.105,
        0.14,
    )
for ix in (90, 94, 97):
    effects(words[ix]["start"] + 0.14, 760, 0.105, 0.18)
with wave.open(str(folder / "mix.wav"), "wb") as f:
    f.setparams((1, 2, rate, 0, "NONE", "NONE"))
    f.writeframes((np.clip(audio, -1, 1) * 30000).astype("<i2").tobytes())

art.install()


def frame_at(renderer, t):
    idx = next((i for i, sc in enumerate(scenes) if t < sc["end"]), len(scenes) - 1)
    sc = scenes[idx]
    span = sc["end"] - sc["start"]
    u = max(0, min(1, (t - sc["start"]) / span))
    stage, points, count = art.checkout_stage(idx, u, t, span)
    image = renderer.render(stage)
    boxes = cap.label(image, sc, t, "CHECKOUT", "Morrowquill Stories")
    # High-contrast, quiet game-like checkout HUD, within the player safe area.
    d = ImageDraw.Draw(image)
    scale = image.width / 1080
    label = "SELF-CHECKOUT" if idx < 2 else f"BANANAS: {count:02d}"
    if idx == 6:
        label = "UNEXPECTED ITEM"
    elif idx == 8 and u > 0.72 or idx == 9:
        label = "HELP REQUESTED"
    elif idx == 10:
        label = "EMPLOYEE OF THE MONTH"
    x, y = 85, 260
    f = cap.font(round(43 * scale), 1)
    d.rounded_rectangle(
        tuple(round(v * scale) for v in (x, y, 890, y + 72)), radius=round(15 * scale), fill="#172a36"
    )
    d.text((round(485 * scale), round((y + 35) * scale)), label, font=f, fill="#fbed8b", anchor="mm")
    return image, stage, points, boxes, idx


if len(sys.argv) > 2 and sys.argv[2] == "check":
    g = engine.Renderer(270, 480, "checkout")
    sheet = Image.new("RGB", (270 * 4, 480 * 3))
    for i, sc in enumerate(scenes):
        frame, *rest = frame_at(g, (sc["start"] + sc["end"]) / 2)
        sheet.paste(frame, ((i % 4) * 270, (i // 4) * 480))
    g.close()
    sheet.save(folder / "review.jpg")
    sys.exit(0)

width, height, fps = 1080, 1920, 30
frames = math.ceil(duration * fps)
g = engine.Renderer(width, height, "checkout")
cmd = [
    "ffmpeg",
    "-v",
    "error",
    "-y",
    "-f",
    "rawvideo",
    "-pix_fmt",
    "rgb24",
    "-s",
    f"{width}x{height}",
    "-r",
    str(fps),
    "-i",
    "-",
    "-i",
    str(folder / "mix.wav"),
    "-c:v",
    "libx264",
    "-preset",
    "veryfast",
    "-crf",
    "20",
    "-maxrate",
    "4200k",
    "-bufsize",
    "6000k",
    "-pix_fmt",
    "yuv420p",
    "-threads",
    "3",
    "-movflags",
    "+faststart",
    "-af",
    "loudnorm=I=-16:TP=-2:LRA=8",
    "-ar",
    "48000",
    "-c:a",
    "aac",
    "-b:a",
    "160k",
    str(folder / "rendering.mp4"),
]
proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
audit = {
    "frames": frames,
    "focus_samples": 0,
    "unsafe": 0,
    "caption_boxes": 0,
    "unsafe_captions": 0,
    "limb_samples": 0,
    "max_limb_error": 0,
}
tracks = defaultdict(lambda: defaultdict(list))
try:
    for i in range(frames):
        image, stage, pts, boxes, shot = frame_at(g, i / fps)
        audit["focus_samples"] += len(pts)
        audit["unsafe"] += int(
            not (
                (pts[:, 0] >= 0.07999).all()
                and (pts[:, 0] <= 0.84001).all()
                and (pts[:, 1] >= 0.23999).all()
                and (pts[:, 1] <= 0.92001).all()
            )
        )
        audit["caption_boxes"] += len(boxes)
        audit["unsafe_captions"] += sum(
            not (85 <= x < X <= 898 and 174 <= y < Y <= 1440) for x, y, X, Y in boxes
        )
        errors = stage.contact_errors + [e[2] for e in getattr(stage, "clay_arm_audit", [])]
        audit["limb_samples"] += len(errors)
        audit["max_limb_error"] = max(audit["max_limb_error"], max(errors))
        for name, point in stage.required_motion.items():
            tracks[shot][name].append(point)
        proc.stdin.write(image.tobytes())
        if i % 60 == 0:
            print(i, frames, flush=True)
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError("encode failed")
finally:
    g.close()
    if proc.poll() is None:
        proc.kill()
        proc.wait()

# Each dynamic required prop must actually move throughout its shot segment.
# Track lengths refer to the actual visible intervals, not unrelated camera moves.
requirements = {
    0: ("banana",),
    1: ("scanner",),
    2: ("banana", "scanner"),
    3: ("scanner",),
    4: ("remove_button", "add_button"),
    5: ("keys", "scanner"),
    6: ("keys",),
    7: ("scanner_transfer",),
    8: ("help_button", "alert_light"),
    9: ("alert_light",),
    10: ("juice", "alert_light"),
}
motion = {}
for shot, names in requirements.items():
    for name in names:
        values = tracks[shot][name]
        scalar = name == "alert_light"
        span = MotionSpan(name, 1, len(values), 0.5 if scalar else 0.01, 1.01 if scalar else 0.25)
        motion[f"shot{shot}/{name}"] = next(
            iter(audit_motion({name: values}, [span], len(values), required_names=(name,)).values())
        )
audit["motion_tracks"] = motion
(folder / "audit.json").write_text(json.dumps(audit, indent=2))
if audit["unsafe"] or audit["unsafe_captions"] or audit["max_limb_error"] > 1e-5:
    raise RuntimeError(f"QA failed: {audit}")
(folder / "rendering.mp4").replace(folder / "short.mp4")
print(json.dumps(audit), flush=True)
