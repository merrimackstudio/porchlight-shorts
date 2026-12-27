"""Hard technical gates plus explicit editorial checks at sign-off."""

from __future__ import annotations

import json
import subprocess

import numpy as np

from .art.type import SAFE
from .models import Scene, Story, dump, fingerprint, read, sha


def digest(folder):
    return fingerprint(
        {
            name: sha(folder / name)
            for name in (
                "short.mp4",
                "words.srt",
                "research.json",
                "script.json",
                "board.json",
                "timing.json",
                "layout.json",
                "topic.json",
            )
        }
    )


def verify(ctx, save=True):
    p = ctx.dir
    c = ctx.cfg
    movie = str(p / "short.mp4")
    raw = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", movie]
    )
    probe = json.loads(raw)
    video = next(x for x in probe["streams"] if x["codec_type"] == "video")
    audio = next(x for x in probe["streams"] if x["codec_type"] == "audio")
    duration = float(probe["format"]["duration"])
    measured = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            movie,
            "-vn",
            "-af",
            "loudnorm=I=-16:TP=-2:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    levels = json.loads(measured.stderr[measured.stderr.rfind("{") : measured.stderr.rfind("}") + 1])
    loud, peak = float(levels["input_i"]), float(levels["input_tp"])
    b = read(p / "board.json")
    s = [Scene.model_validate(item) for item in b["scenes"]]
    w = [word for sc in s for word in sc.words]
    story = Story.model_validate(read(p / "script.json"))
    research = read(p / "research.json")
    layout = read(p / "layout.json")
    x, y, X, Y = SAFE
    # Decode the actual output and sample at 4 Hz for blank or static shots.
    frames = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-i",
            movie,
            "-an",
            "-vf",
            "fps=4,scale=54:96",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    pixels = np.frombuffer(frames, np.uint8).reshape(-1, 96, 54).astype(float)
    variation = np.abs(np.diff(pixels, axis=0)).mean(axis=(1, 2))
    checks = {
        "vertical": (video["width"], video["height"]) == (1080, 1920),
        "codec": video["codec_name"] == "h264"
        and video["pix_fmt"] == "yuv420p"
        and audio["codec_name"] == "aac",
        "frames": int(video["nb_frames"]) == layout["frames"]
        and abs(int(video["nb_frames"]) / c.fps - float(video["duration"])) < 0.05,
        "duration": 4 < duration <= c.max_seconds and abs(duration - s[-1].end) < 0.25,
        "loudness": -18 <= loud <= -13 and peak <= -1,
        "hook": s[0].words[-1].end <= 2.0,
        "timing": all(0 <= word.start < word.end <= duration + 0.03 for word in w)
        and all(i.end <= j.start + 0.01 for i, j in zip(w, w[1:])),
        "transcript": [item.text for item in w]
        == [token for beat in story.beats for token in beat.line.split()],
        "captions": bool(layout["boxes"])
        and all(x <= a < d <= X and y <= e < f <= Y and f - e >= 43 for a, e, d, f in layout["boxes"]),
        "visual_changes": all(variation[j : j + 12].max() > 0.78 for j in range(len(variation) - 11)),
        "nonblank": float(pixels.std(axis=(1, 2)).min()) > 10,
        "identity": b["style"] == c.style and b["series"] == c.series,
        "declared_evidence": bool(research["sources"])
        and all(
            any(claim in row["supports"] for row in research["sources"]) for claim in research["claims"]
        ),
    }
    if b.get("animation_engine", "classic") in ("motion_v1", "motion_v2"):
        audit = layout.get("motion_audit", {})
        checks["motion_samples"] = audit.get("sampled_frames") == layout["frames"]
        checks["motion_framing"] = (
            audit.get("unsafe_frames") == 0 and audit.get("projected_points", 0) > 0
        )
        checks["motion_contact"] = audit.get("max_contact_error_m", float("inf")) <= 0.011
        if any(
            sc.shot
            in {
                "run",
                "fair_arrival",
                "ring_rescue",
                "ring_return",
                "proposal",
                "bus_stop",
                "town_search",
                "town_ask",
                "town_point",
                "town_reunion",
                "vip_hook",
                "vip_queue",
                "vip_arrival",
                "vip_departure",
                "vip_payoff",
            }
            for sc in s
        ):
            checks["motion_contact"] &= audit.get("stance_samples", 0) > 0
    if b.get("animation_engine") == "motion_v2":
        checks["grip_contact"] = audit.get("max_grip_error_m", float("inf")) <= 0.011
        if any(
            sc.shot
            in {
                "run",
                "tip",
                "receipt",
                "lot",
                "knock",
                "exchange",
                "ring_rescue",
                "ring_return",
                "proposal",
            }
            for sc in s
        ):
            checks["grip_contact"] &= audit.get("grip_samples", 0) > 0
    report = {
        "passed": all(checks.values()),
        "checks": checks,
        "duration": duration,
        "lufs": loud,
        "true_peak": peak,
        "hook_seconds": s[0].words[-1].end,
        "digest": digest(p),
        "manual": research["review"],
    }
    if b.get("animation_engine", "classic") in ("motion_v1", "motion_v2"):
        report["motion_audit"] = layout.get("motion_audit", {})
    if save:
        dump(p / "quality.json", report)
    if not report["passed"]:
        raise ValueError("Review failed checks: " + ", ".join(k for k, v in checks.items() if not v))
    return report
