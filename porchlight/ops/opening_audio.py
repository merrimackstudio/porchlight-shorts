"""Timeline-aligned audible onset and dead-air measurement from decoded PCM."""

from __future__ import annotations

import math
import subprocess
import sys
import tempfile
from array import array
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

RATE = 16000
WINDOW = 160  # 10 ms
MIN_RUN = 3  # 30 ms sustained audible signal
MAX_SECONDS = 600
THRESHOLD_DBFS = -42.0


@dataclass(frozen=True)
class QuietOverride:
    """Explicit editorial exception bound to one exact master and quiet interval."""

    video_sha256: str
    reason: str
    until_seconds: float

    def __post_init__(self) -> None:
        if len(self.video_sha256) != 64 or any(c not in "0123456789abcdef" for c in self.video_sha256):
            raise ValueError("quiet override requires exact lowercase master SHA-256")
        if not self.reason.strip() or len(self.reason) > 500:
            raise ValueError("quiet override requires a concise editorial reason")
        if not math.isfinite(self.until_seconds) or not 0.1 < self.until_seconds <= 4:
            raise ValueError("quiet override requires a finite limit above 0.1s and at most 4s")


def measure(path: Path, video_start: Fraction, duration: Fraction, channels: int, timeout: int) -> dict:
    """Preserve audio/video PTS relationship, including late starts and timestamp gaps."""
    if type(channels) is not int or not 1 <= channels <= 8 or not 0 < duration <= MAX_SECONDS:
        raise ValueError("opening audio analysis supports 1–8 channels and up to 600s")
    target = math.ceil(duration * RATE)
    # Copy input timestamps, subtract exact first decoded video PTS in the audio time base,
    # preserve internal discontinuities using hard padding/trim, then pad missing tail to video.
    # No downmix: the loudest channel RMS avoids falsely canceling anti-phase stereo.
    shift = f"asetpts=PTS-({video_start.numerator}/{video_start.denominator})/TB"
    filters = f"{shift},aresample={RATE}:async=1:min_hard_comp=0.001:first_pts=0,apad=whole_len={target},atrim=end_sample={target}"
    with tempfile.TemporaryDirectory(prefix="plotroar-opening-audio-") as tmp:
        raw = Path(tmp) / "signal.f32"
        result = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-err_detect",
                "explode",
                "-copyts",
                "-i",
                str(path),
                "-map",
                "0:a:0",
                "-vn",
                "-af",
                filters,
                "-c:a",
                "pcm_f32le",
                "-f",
                "f32le",
                str(raw),
            ],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if (
            result.returncode
            or result.stderr
            or not raw.is_file()
            or raw.stat().st_size != target * channels * 4
        ):
            raise ValueError(
                "could not obtain exact timeline-aligned PCM: "
                + result.stderr.decode("utf-8", errors="replace")[-600:]
            )
        levels: list[bool] = []
        threshold_power = 10 ** (THRESHOLD_DBFS / 10)
        peak = 0.0
        full_scale_samples = 0
        with raw.open("rb") as stream:
            while chunk := stream.read(WINDOW * channels * 4):
                values = array("f")
                values.frombytes(chunk)
                if sys.byteorder != "little":
                    values.byteswap()
                if not all(math.isfinite(v) for v in values):
                    raise ValueError("nonfinite decoded audio sample")
                count = len(values) // channels
                peak = max(peak, max(map(abs, values)))
                full_scale_samples += sum(abs(v) >= 1 for v in values)
                power = max(sum(v * v for v in values[c::channels]) / count for c in range(channels))
                levels.append(power >= threshold_power)
    # A single encoder transient/click is not a sustained opening.
    audible: list[tuple[int, int]] = []
    i = 0
    while i < len(levels):
        if not levels[i]:
            i += 1
            continue
        start = i
        while i < len(levels) and levels[i]:
            i += 1
        if i - start >= MIN_RUN and min(i * WINDOW, target) - start * WINDOW >= MIN_RUN * WINDOW:
            audible.append((start * WINDOW, min(i * WINDOW, target)))
    quiet = []
    previous = 0
    for start, end in audible:
        if start > previous:
            quiet.append((previous, start))
        previous = end
    if previous < target:
        quiet.append((previous, target))

    # Limit report volume while retaining exact longest measurements.
    def longest(limit: int) -> float:
        return max((max(0, min(end, limit) - start) for start, end in quiet), default=0) / RATE

    return {
        "onset_seconds": audible[0][0] / RATE if audible else None,
        "onset_window_end_seconds": (audible[0][0] + WINDOW) / RATE if audible else None,
        "first_10s_longest_dead_air_seconds": longest(min(target, 10 * RATE)),
        "full_longest_dead_air_seconds": longest(target),
        "dead_air_intervals_over_0_8s": [
            {"start": start / RATE, "end": end / RATE, "duration": (end - start) / RATE}
            for start, end in quiet
            if end - start >= 0.8 * RATE
        ],
        "sample_rate_hz": RATE,
        "channels": channels,
        "timeline_samples_per_channel": target,
        "window_seconds": WINDOW / RATE,
        "sustained_seconds": MIN_RUN * WINDOW / RATE,
        "threshold_dbfs": THRESHOLD_DBFS,
        "peak_dbfs": 20 * math.log10(peak) if peak else None,
        "resampled_full_scale_sample_count": full_scale_samples,
    }


def evaluate(
    metrics: dict,
    first_frame_seconds: float,
    video_sha256: str,
    override: QuietOverride | None = None,
) -> tuple[dict, dict]:
    onset = metrics["onset_seconds"]
    onset_window_end = metrics["onset_window_end_seconds"]
    valid_override = override is not None and override.video_sha256 == video_sha256
    allowed = valid_override and onset is not None and onset_window_end <= override.until_seconds
    if override is not None and not valid_override:
        state = "FAIL"
        message = "Quiet override does not match this master"
    elif onset is None:
        state = "FAIL"
        message = "No sustained audible signal anywhere in video"
    elif onset_window_end <= 0.10:
        state = "PASS"
        message = "Sustained audible opening within 100 ms"
    elif allowed:
        state = "WARN"
        message = "Late onset explicitly excepted for this exact master; editorial review required"
    else:
        state = "FAIL"
        message = "Opening lacks sustained audible audio within 100 ms"
    opening = {
        "status": state,
        "message": message,
        **metrics,
        "first_video_frame_seconds": first_frame_seconds,
        "onset_within_first_frame": onset is not None and onset_window_end <= first_frame_seconds,
        "override": {
            "reason": override.reason,
            "until_seconds": override.until_seconds,
            "matched_master": valid_override,
        }
        if override
        else None,
    }
    unapproved = [
        i
        for i in metrics["dead_air_intervals_over_0_8s"]
        if not (allowed and i["start"] == 0 and i["end"] <= override.until_seconds)
    ]
    dead_air = {
        "status": "WARN" if unapproved or (allowed and onset_window_end > 0.10) else "PASS",
        "message": "Dead-air intervals require creative review",
        "unapproved_intervals": unapproved,
        "first_10s_longest_dead_air_seconds": metrics["first_10s_longest_dead_air_seconds"],
        "full_longest_dead_air_seconds": metrics["full_longest_dead_air_seconds"],
    }
    return opening, dead_air
