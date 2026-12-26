from __future__ import annotations

import math
import subprocess
import wave

import numpy as np

from .art.director import stage
from .art.engine import Renderer
from .art.type import label
from .models import dump, read


def draw(engine, board, t):
    sc = next((s for s in board["scenes"] if t < s["end"]), board["scenes"][-1])
    span = sc["end"] - sc["start"]
    s = stage(sc["shot"], (t - sc["start"]) / span, t, span)
    frame = engine.render(s)
    bounds = label(frame, sc, t, board["note"], board["series"])
    return frame, bounds


def mix(folder, board):
    """Original non-musical foley, timed to the actions. No external samples."""
    with wave.open(str(folder / "narration.wav"), "rb") as f:
        rate = f.getframerate()
        audio = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("f") / 32768.0
    rng = np.random.default_rng(278)

    def noise(when, level, kind="tap", length=0.24):
        k = int(when * rate)
        t = np.arange(min(len(audio) - k, int(length * rate))) / rate
        n = rng.standard_normal(len(t))
        if kind == "air":
            wavelet = np.convolve(n, np.ones(27) / 4, mode="same") * np.sin(t * np.pi / length) ** 2
        elif kind == "lock":
            wavelet = (n * 0.19 + np.sin(t * 18800) + np.sin(t * 22112) * 0.76) * np.exp(-21 * t)
        else:
            wavelet = (
                np.sin(2 * np.pi * t * (147 + 37 * np.exp(-80 * t)))
                + 0.65 * np.sin(1597 * t)
                + n * 0.15
            ) * np.exp(-22 * t) + n * 0.49 * np.exp(-160 * t)
        audio[k : k + len(t)] += (
            level * wavelet * np.minimum(t * 1100, 1) * np.minimum((length - t) * 340, 1)
        )

    for sc in board["scenes"]:
        start = sc["start"]
        span = sc["end"] - start
        if sc["shot"] == "run":
            for at in np.arange(0.09, span, 0.316):
                noise(start + at, 0.034, "tap", 0.17)
        if sc["shot"] == "receipt":
            noise(start, 0.071, "air", 0.26)
        if sc["shot"] == "door":
            noise(start + 0.424 * span, 0.073, "air", 0.28)
            noise(start + 0.57 * span, 0.145)
        if sc["shot"] == "knock":
            for u in (0.472, 0.794):
                noise(start + u * span, 0.321)
        if sc["shot"] == "build":
            for u in (0.14, 0.22, 0.35, 0.49, 0.62, 0.71):
                noise(start + (u - 0.093) * span, 0.044, "air", 0.29)
                noise(start + u * span, 0.10)
            noise(start + 0.778 * span, 0.084, "lock", 0.37)
        if sc["shot"] == "welcome":
            noise(start + 0.154 * span, 0.087, "lock")
    with wave.open(str(folder / "mix.wav"), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", "NONE"))
        f.writeframes((audio * (30000 / max(1, np.abs(audio).max()))).astype("<i2").tobytes())


def render(ctx):
    c = ctx.cfg
    path = ctx.dir
    board = read(path / "board.json")
    frames = math.ceil(board["scenes"][-1]["end"] * c.fps)
    mix(path, board)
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
        f"{c.width}x{c.height}",
        "-r",
        str(c.fps),
        "-i",
        "-",
        "-i",
        str(path / "mix.wav"),
        "-c:v",
        "libx264",
        "-crf",
        "16",
        "-preset",
        "veryfast",
        "-threads",
        "3",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-af",
        "loudnorm=I=-16:TP=-2:LRA=8",
        "-ar",
        "48000",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(path / "rendering.mp4"),
    ]
    g = Renderer(c.width, c.height, c.style)
    boxes = []
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(frames):
            frame, bb = draw(g, board, i / c.fps)
            boxes.extend(bb)
            proc.stdin.write(frame.tobytes())
            if i % 60 == 0:
                ctx.progress(i, frames)
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("FFmpeg failed")
    finally:
        g.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    (path / "rendering.mp4").replace(path / "short.mp4")
    dump(path / "layout.json", {"frames": frames, "boxes": boxes})
    preview(path)


def preview(path):
    """Create a small review copy for browsers built without H.264 support."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(path / "short.mp4")]
    size = ["-vf", "scale=540:960"]
    subprocess.run(
        cmd + size + ["-ss", "0.65", "-frames:v", "1", "-q:v", "2", str(path / "poster.jpg")],
        check=True,
    )
    options = (
        "-c:v libvpx-vp9 -deadline realtime -cpu-used 6 -crf 31 -b:v 0 "
        "-threads 3 -row-mt 1 -c:a libopus -b:a 96k"
    )
    subprocess.run(cmd + size + options.split() + [str(path / "preview.webm")], check=True)
