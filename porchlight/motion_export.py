"""Portable deterministic motion clips for external renderers such as Blender.

Only animation data is emitted; no credentials, media, publishing or network.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from .art.motion import Gait, act


def export_clip(distance: float, duration: float, fps: int, action: str) -> dict:
    if not 12 <= fps <= 60 or not 0.25 <= duration <= 60:
        raise ValueError("Duration must be .25–60 s and FPS 12–60")
    gait = Gait(distance, duration)
    count = max(1, round(duration * fps))
    return {
        "schema": "porchlight.motion.v1",
        "coordinates": "+Y up, +Z forward, metres",
        "fps": fps,
        "duration": duration,
        "action": action,
        "frames": [
            {
                "frame": i + 1,
                "time": i / fps,
                "gait": asdict(gait.sample(i / fps)),
                "acting": asdict(act(action, min(1, i / max(1, count - 1)), i / fps)),
            }
            for i in range(count)
        ],
    }


def cli():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--distance", type=float, default=2.0)
    ap.add_argument("--duration", type=float, default=3.0)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--action", choices=["idle", "react", "reach", "wave", "crouch"], default="idle")
    ap.add_argument("--output", type=Path, required=True)
    arg = ap.parse_args()
    result = export_clip(arg.distance, arg.duration, arg.fps, arg.action)
    arg.output.parent.mkdir(parents=True, exist_ok=True)
    arg.output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    cli()
