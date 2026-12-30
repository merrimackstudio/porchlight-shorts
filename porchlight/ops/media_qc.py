"""Deterministic, local QC for a rendered PlotRoar master (never publishes)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from .opening_audio import QuietOverride
from .opening_audio import evaluate as evaluate_opening
from .opening_audio import measure as measure_opening

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"


@dataclass(frozen=True)
class Config:
    expected_duration: float | None = None
    expected_frames: int | None = None
    expected_size: tuple[int, int] | None = (1080, 1920)
    duration_tolerance: float = 0.10
    audio_alignment_tolerance: float = 0.25
    black_min: float = 0.30
    freeze_min: float = 0.80
    freeze_fail: float = 2.00
    silence_noise_db: float = -48.0
    silence_min: float = 0.8
    silence_fail: float = 4.0
    peak_warn_db: float = -0.1
    rms_warn_db: float = -35.0
    require_audio: bool = True
    opening_quiet_override: QuietOverride | None = None
    require_captions: bool = False
    require_collision_report: bool = False
    safe_zone: tuple[float, float, float, float] = (0.08, 0.10, 0.82, 0.78)
    vmaf_warn: float = 85.0
    timeout: int = 600

    def __post_init__(self) -> None:
        values = (
            self.duration_tolerance,
            self.audio_alignment_tolerance,
            self.black_min,
            self.freeze_min,
            self.freeze_fail,
            self.silence_min,
            self.silence_fail,
        )
        if not all(math.isfinite(n) and n > 0 for n in values):
            raise ValueError("QC interval thresholds must be positive and finite")
        if self.freeze_min > self.freeze_fail or self.silence_min > self.silence_fail:
            raise ValueError("Detection minimum cannot exceed failure threshold")
        if self.expected_duration is not None and (
            not math.isfinite(self.expected_duration) or self.expected_duration <= 0
        ):
            raise ValueError("expected_duration must be positive")
        if self.expected_frames is not None and self.expected_frames < 1:
            raise ValueError("expected_frames must be positive")
        if self.expected_size is not None and min(self.expected_size) < 1:
            raise ValueError("expected_size dimensions must be positive")
        if not all(
            math.isfinite(v)
            for v in (
                self.silence_noise_db,
                self.peak_warn_db,
                self.rms_warn_db,
                self.vmaf_warn,
            )
        ):
            raise ValueError("Level thresholds must be finite")
        x1, y1, x2, y2 = self.safe_zone
        if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
            raise ValueError("Invalid safe_zone bounds")
        if self.timeout <= 0:
            raise ValueError("timeout must be positive")


@dataclass
class Report:
    video: str
    checks: dict[str, dict[str, Any]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def add(self, name: str, status: str, message: str, **details: Any) -> None:
        self.checks[name] = {"status": status, "message": message, **details}

    def as_dict(self) -> dict[str, Any]:
        states = {check["status"] for check in self.checks.values()}
        status = FAIL if FAIL in states else WARN if WARN in states else PASS
        return {
            "schema": "plotroar-media-qc-v1",
            "video": self.video,
            "status": status,
            "checks": self.checks,
            "metadata": self.metadata,
            "release_authorized": False,
            "limits": [
                "Automated signal checks are not a substitute for visual review.",
                "Caption anchors do not establish rendered glyph bounds.",
                "Collision audit provenance is not visual collision detection.",
            ],
        }


def _run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def _json_cmd(cmd: list[str], timeout: int) -> Any:
    result = _run(cmd, timeout)
    if result.returncode != 0 or result.stderr.strip():
        raise ValueError(f"{cmd[0]} exit={result.returncode}: {result.stderr[-1200:]}")
    return json.loads(result.stdout)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _frac(value: Any) -> Fraction | None:
    try:
        return Fraction(str(value)) if value not in (None, "N/A", "0/0") else None
    except (ValueError, ZeroDivisionError):
        return None


def _intervals(log: str, prefix: str, duration: float) -> list[dict[str, float]]:
    """FFmpeg emits paired starts/ends, sometimes no end at EOF."""
    starts: list[float] = []
    intervals = []
    regex = re.compile(rf"\b{prefix}_(start|end):\s*({NUMBER})")
    for match in regex.finditer(log):
        kind, value = match.group(1), float(match.group(2))
        if kind == "start":
            starts.append(value)
        elif starts:
            start = starts.pop(0)
            intervals.append({"start": start, "end": value, "duration": max(0.0, value - start)})
    for start in starts:
        intervals.append({"start": start, "end": duration, "duration": max(0.0, duration - start)})
    return intervals


def _video_frames(path: Path, stream: dict[str, Any], config: Config) -> dict[str, Any]:
    # Decode frames, not packet counts or nominal container metadata. Preserve
    # integer timestamps and derive rational duration rather than fps*frames.
    data = _json_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_frames",
            "-show_entries",
            "frame=best_effort_timestamp,duration,pkt_duration",
            "-of",
            "json",
            str(path),
        ],
        config.timeout,
    )
    frames = data.get("frames", [])
    timebase = _frac(stream.get("time_base"))
    if not frames or not timebase or timebase <= 0:
        raise ValueError("No decoded frames or valid video time base")
    timestamps = [_frac(f.get("best_effort_timestamp")) for f in frames]
    if any(t is None for t in timestamps):
        raise ValueError("Decoded frames missing presentation timestamps")
    assert all(t is not None for t in timestamps)
    first, last = timestamps[0], timestamps[-1]
    if any(b <= a for a, b in zip(timestamps, timestamps[1:])):
        raise ValueError("Decoded presentation timestamps are not strictly increasing")
    last_duration = _frac(frames[-1].get("duration")) or _frac(frames[-1].get("pkt_duration"))
    basis = "last decoded frame duration"
    if last_duration is None or last_duration <= 0:
        stream_duration = _frac(stream.get("duration_ts"))
        start_pts = _frac(stream.get("start_pts"))
        if stream_duration is not None and start_pts is not None:
            last_duration = start_pts + stream_duration - last
            basis = "container end timestamp minus last decoded PTS"
    if last_duration is None or last_duration <= 0:
        raise ValueError("Final frame duration unavailable; cannot establish exact video interval")
    duration = (last - first + last_duration) * timebase
    if duration <= 0:
        raise ValueError("Non-positive decoded video duration")
    timing = hashlib.sha256(
        "\n".join(str((t - first) * timebase) for t in timestamps).encode()
    ).hexdigest()
    return {
        "decoded_frame_count": len(frames),
        "exact_duration": str(duration),
        "duration_seconds": float(duration),
        "duration_basis": basis,
        "time_base": str(timebase),
        "first_pts": str(first),
        "last_pts": str(last),
        "last_duration_ticks": str(last_duration),
        "first_frame_seconds": float(
            (timestamps[1] - first if len(timestamps) > 1 else last_duration) * timebase
        ),
        "normalized_pts_sha256": timing,
        "distinct_frame_intervals": len(set(b - a for a, b in zip(timestamps, timestamps[1:]))),
    }


def _overall_audio(log: str) -> dict[str, Any]:
    overall = re.split(r"\bOverall\b", log)[-1]

    def metric(label: str) -> float | None:
        m = re.search(rf"{re.escape(label)}:\s*({NUMBER}|-inf|inf|nan)", overall, re.IGNORECASE)
        if not m:
            return None
        value = float(m.group(1))
        return value if math.isfinite(value) else None

    return {
        "peak_dbfs": metric("Peak level dB"),
        "rms_dbfs": metric("RMS level dB"),
        "peak_count": metric("Peak count"),
        "sample_count": metric("Number of samples"),
        "silence_only": bool(re.search(r"Peak level dB:\s*-inf", overall)),
    }


def _srt_time(s: str) -> float:
    match = re.fullmatch(r"(\d{1,3}):(\d{2}):(\d{2})[,.](\d{3})", s.strip())
    if not match:
        raise ValueError(f"Invalid SRT timestamp: {s!r}")
    h, m, sec, ms = map(int, match.groups())
    if m > 59 or sec > 59:
        raise ValueError("Invalid SRT minute/second")
    return 3600 * h + 60 * m + sec + ms / 1000


def _ass_time(s: str) -> float:
    match = re.fullmatch(r"(\d+):(\d{2}):(\d{2})\.(\d{2})", s.strip())
    if not match:
        raise ValueError(f"Invalid ASS timestamp: {s!r}")
    h, m, sec, cs = map(int, match.groups())
    if m > 59 or sec > 59:
        raise ValueError("Invalid ASS minute/second")
    return 3600 * h + 60 * m + sec + cs / 100


def _captions(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    content = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".srt":
        cues = []
        for block in re.split(r"\n\s*\n", content.strip()):
            lines = block.splitlines()
            candidate = [i for i, line in enumerate(lines) if "-->" in line]
            if len(candidate) != 1:
                raise ValueError("SRT cue must contain exactly one timing arrow")
            i = candidate[0]
            start, end = lines[i].split("-->", 1)
            # SRT optional position metadata is not standardized; only timing.
            text = "\n".join(lines[i + 1 :]).strip()
            cues.append(
                {
                    "start": _srt_time(start.strip()),
                    "end": _srt_time(end.strip().split()[0]),
                    "text": text,
                }
            )
        return cues, {"kind": "srt"}
    if path.suffix.lower() != ".ass":
        raise ValueError("Supported external captions are SRT and ASS")
    cues: list[dict[str, Any]] = []
    info: dict[str, Any] = {"kind": "ass", "styles": {}}
    section = ""
    fmt: list[str] | None = None
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].lower()
            fmt = None
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        if section == "script info" and key in ("playresx", "playresy"):
            info[key] = int(value)
        elif section in ("v4+ styles", "events") and key == "format":
            fmt = [v.strip().lower() for v in value.split(",")]
        elif section in ("v4+ styles", "events") and key in ("style", "dialogue"):
            if not fmt:
                raise ValueError("ASS style/event has no Format declaration")
            fields = value.split(",", len(fmt) - 1)
            if len(fields) != len(fmt):
                raise ValueError("Malformed ASS style/event")
            vals = dict(zip(fmt, fields))
            if key == "style":
                info["styles"][vals["name"].strip()] = vals
            else:
                cues.append(
                    {
                        "start": _ass_time(vals["start"]),
                        "end": _ass_time(vals["end"]),
                        "text": vals["text"].strip(),
                        "style": vals.get("style", "").strip(),
                    }
                )
    return cues, info


def _caption_checks(report: Report, path: Path | None, cfg: Config, duration: float | None) -> None:
    if path is None:
        state = FAIL if cfg.require_captions else WARN
        report.add(
            "caption_timing",
            state,
            "External captions not supplied; burned-in timing unverified",
        )
        report.add("caption_safe_zone", state, "No caption geometry supplied")
        return
    if not _file(path):
        report.add("caption_timing", FAIL, "Supplied caption file missing or empty")
        report.add("caption_safe_zone", FAIL, "Supplied caption file missing or empty")
        return
    try:
        cues, info = _captions(path)
        if not cues:
            raise ValueError("No caption cues")
        if duration is None:
            raise ValueError("Video duration unavailable; cannot compare cue boundaries")
        problems = []
        overlaps = 0
        previous_start, max_end = -1.0, -1.0
        for n, cue in enumerate(cues, 1):
            start, end, text = cue["start"], cue["end"], cue["text"]
            if start < 0 or end <= start or end > duration + cfg.duration_tolerance or not text.strip():
                problems.append(n)
            if start < previous_start:
                problems.append(n)
            if start < max_end:
                overlaps += 1
            previous_start, max_end = start, max(max_end, end)
        report.add(
            "caption_timing",
            FAIL if problems else WARN if overlaps else PASS,
            "Parsed external cue timing; not a speech alignment test",
            cues=len(cues),
            invalid_cue_indices=sorted(set(problems)),
            overlaps=overlaps,
            caption_sha256=sha256(path),
            first_start_s=cues[0]["start"],
            last_end_s=max(c["end"] for c in cues),
        )
        if info["kind"] == "srt":
            report.add(
                "caption_safe_zone",
                WARN,
                "SRT has no reliable rendered caption positions",
            )
            return
        w, h = info.get("playresx", 0), info.get("playresy", 0)
        if w <= 0 or h <= 0:
            report.add("caption_safe_zone", WARN, "ASS missing valid PlayResX/PlayResY")
            return
        x1, y1, x2, y2 = cfg.safe_zone
        bad, unaudited = [], []
        for n, cue in enumerate(cues, 1):
            # Deliberately conservative: ASS style margins do not establish
            # a reliable text box; only explicit static anchors are checked.
            tags = re.findall(r"\{([^{}]*)\}", cue["text"])
            override = "".join(tags)
            positions = re.findall(rf"\\pos\(\s*({NUMBER})\s*,\s*({NUMBER})\s*\)", override)
            if len(positions) != 1 or re.search(r"\\(?:move|t|clip|iclip|org)\(", override):
                unaudited.append(n)
                continue
            x, y = map(float, positions[0])
            if not (x1 <= x / w <= x2 and y1 <= y / h <= y2):
                bad.append(n)
        report.add(
            "caption_safe_zone",
            FAIL if bad else WARN if unaudited else PASS,
            "Static ASS anchor check only; glyph bounds, styles, occlusion and burned-in captions require visual review",
            safe_zone=list(cfg.safe_zone),
            explicit_anchors=len(cues) - len(unaudited),
            out_of_zone_cue_indices=bad,
            unaudited_cue_indices=unaudited,
        )
    except (OSError, UnicodeError, KeyError, ValueError, IndexError) as e:
        report.add("caption_timing", FAIL, f"Caption parse/validation failed: {e}")
        report.add("caption_safe_zone", FAIL, "Caption geometry not validated")


def _collision_check(
    report: Report,
    path: Path | None,
    cfg: Config,
    video_hash: str | None,
    frame_count: int | None,
) -> None:
    if path is None:
        report.add(
            "collision_provenance",
            FAIL if cfg.require_collision_report else WARN,
            "No render-bound collision evidence supplied; geometry not checked",
        )
        return
    if not _file(path):
        report.add(
            "collision_provenance",
            FAIL,
            "Supplied collision report is missing or empty",
        )
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != "plotroar-collision-evidence-v1":
            raise ValueError("Unsupported or unbound collision report schema")
        if not video_hash or data.get("video_sha256") != video_hash:
            raise ValueError("Collision report does not match rendered video's SHA-256")
        if not isinstance(data.get("checker"), str) or not data["checker"].strip():
            raise ValueError("Missing checker identity/version")
        if not isinstance(data.get("scope"), str) or not data["scope"].strip():
            raise ValueError("Missing explicit collision scope and limitations")
        if (
            type(data.get("frames_checked")) is not int
            or data["frames_checked"] != frame_count
            or not frame_count
        ):
            raise ValueError("Collision evidence frame coverage does not match decoded video")
        if type(data.get("unexpected_crossings")) is not int or data["unexpected_crossings"] < 0:
            raise ValueError("Missing/invalid unexpected crossing count")
        source_hash = data.get("source_sha256")
        if not isinstance(source_hash, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", source_hash):
            raise ValueError("Missing source SHA-256 provenance")
        evidence = data.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            raise ValueError("No underlying collision evidence references")
        evidence_hashes = set()
        for item in evidence:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                raise ValueError("Invalid collision evidence reference")
            rel = Path(item["path"])
            resolved = (path.parent / rel).resolve()
            if rel.is_absolute() or not resolved.is_relative_to(path.parent.resolve()):
                raise ValueError("Collision evidence must be a relative file within report directory")
            if not _file(resolved) or sha256(resolved) != item.get("sha256"):
                raise ValueError(f"Missing or altered underlying collision evidence: {rel}")
            evidence_hashes.add(item["sha256"])
        if source_hash not in evidence_hashes:
            raise ValueError("Source SHA-256 must match one independently verified evidence file")
        count = data["unexpected_crossings"]
        report.add(
            "collision_provenance",
            FAIL if count else PASS,
            "Validated declared render-bound evidence, not independent geometry or visual analysis",
            checker=data["checker"],
            scope=data["scope"],
            frames_checked=data["frames_checked"],
            unexpected_crossings=count,
            source_sha256=source_hash,
            report_sha256=sha256(path),
            verified_evidence_files=len(evidence),
        )
    except (OSError, UnicodeError, ValueError, TypeError) as e:
        report.add("collision_provenance", FAIL, f"Collision evidence invalid: {e}")


def _vmaf(report: Report, path: Path, reference: Path | None, cfg: Config) -> None:
    if reference is None:
        return
    if not _file(reference):
        report.add("reference_vmaf", FAIL, "Supplied reference file missing or empty")
        return
    try:
        filters = _run(["ffmpeg", "-hide_banner", "-filters"], cfg.timeout)
        if filters.returncode or not re.search(r"\blibvmaf\b", filters.stdout):
            report.add(
                "reference_vmaf",
                WARN,
                "Installed FFmpeg has no libvmaf; metric not computed",
            )
            return
        probe = _json_cmd(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(reference)],
            cfg.timeout,
        )
        videos = [s for s in probe.get("streams", []) if s.get("codec_type") == "video"]
        if len(videos) != 1 or videos[0].get("disposition", {}).get("attached_pic"):
            raise ValueError("VMAF reference must contain exactly one actual video stream")
        ref = videos[0]
        timings = _video_frames(reference, ref, cfg)
        if (ref.get("width"), ref.get("height")) != (
            report.metadata.get("width"),
            report.metadata.get("height"),
        ):
            raise ValueError("VMAF reference dimensions do not match master")
        if any(
            timings[k] != report.metadata.get(k)
            for k in ("decoded_frame_count", "exact_duration", "normalized_pts_sha256")
        ):
            raise ValueError(
                "VMAF requires matching decoded frame count and normalized presentation timing"
            )
        result = _run(
            [
                "ffmpeg",
                "-hide_banner",
                "-nostdin",
                "-v",
                "info",
                "-xerror",
                "-i",
                str(path),
                "-i",
                str(reference),
                "-lavfi",
                "[0:v:0]setpts=PTS-STARTPTS[dist];[1:v:0]setpts=PTS-STARTPTS[ref];[dist][ref]libvmaf",
                "-an",
                "-f",
                "null",
                "-",
            ],
            cfg.timeout,
        )
        m = re.search(rf"VMAF score:\s*({NUMBER})", result.stderr)
        if result.returncode or not m:
            raise ValueError(f"VMAF execution failed: {result.stderr[-1000:]}")
        score = float(m.group(1))
        report.add(
            "reference_vmaf",
            WARN if score < cfg.vmaf_warn else PASS,
            "Full-reference similarity; not a measure of animation quality",
            score=score,
            reference_sha256=sha256(reference),
        )
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        report.add("reference_vmaf", FAIL, str(e))


def assess(
    video: str | Path,
    *,
    captions: str | Path | None = None,
    collision_report: str | Path | None = None,
    reference: str | Path | None = None,
    config: Config | None = None,
) -> dict[str, Any]:
    """Run all available independent checks; supplied missing assets fail closed."""
    cfg = config or Config()
    path = Path(video).resolve()
    report = Report(str(path))
    duration = None
    frame_count = None
    video_hash = None
    available = shutil.which("ffmpeg") and shutil.which("ffprobe")
    if not _file(path):
        report.add("media_asset", FAIL, "Video missing or empty")
    elif not available:
        report.add(
            "media_asset",
            FAIL,
            "Required local FFmpeg and ffprobe executables unavailable",
        )
    else:
        try:
            video_hash = sha256(path)
            report.add(
                "media_asset",
                PASS,
                "Nonempty readable local video",
                sha256=video_hash,
                bytes=path.stat().st_size,
            )
            data = _json_cmd(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_streams",
                    "-show_format",
                    "-of",
                    "json",
                    str(path),
                ],
                cfg.timeout,
            )
            video_streams = [
                s
                for s in data.get("streams", [])
                if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
            ]
            audio_streams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
            if len(video_streams) != 1:
                raise ValueError(f"Expected exactly one video stream, found {len(video_streams)}")
            # ffprobe v:0 and FFmpeg filters target the first video stream;
            # reject alternate attached cover streams rather than misidentify.
            if len([s for s in data["streams"] if s.get("codec_type") == "video"]) != 1:
                raise ValueError("Attached or alternate video streams not supported")
            s = video_streams[0]
            report.metadata.update(
                video_codec=s.get("codec_name"),
                width=s.get("width"),
                height=s.get("height"),
                nominal_fps=s.get("avg_frame_rate"),
                audio_stream_count=len(audio_streams),
                container_duration=data.get("format", {}).get("duration"),
            )
            frames = _video_frames(path, s, cfg)
            duration, frame_count = (
                frames["duration_seconds"],
                frames["decoded_frame_count"],
            )
            report.metadata.update(frames)
            expected_count_ok = cfg.expected_frames is None or frame_count == cfg.expected_frames
            expected_duration_ok = (
                cfg.expected_duration is None
                or abs(duration - cfg.expected_duration) <= cfg.duration_tolerance
            )
            report.add(
                "frame_count",
                PASS if expected_count_ok else FAIL,
                "Decoded presentation frame count",
                actual=frame_count,
                expected=cfg.expected_frames,
            )
            report.add(
                "duration",
                PASS if expected_duration_ok else FAIL,
                "Video presentation interval on rational timestamps",
                actual_seconds=duration,
                exact=frames["exact_duration"],
                expected_seconds=cfg.expected_duration,
                tolerance_seconds=cfg.duration_tolerance,
                basis=frames["duration_basis"],
            )
            actual_size = (s.get("width"), s.get("height"))
            rotations = [
                side.get("rotation") for side in s.get("side_data_list", []) if "rotation" in side
            ]
            if s.get("tags", {}).get("rotate") is not None:
                rotations.append(s["tags"]["rotate"])
            bad_rotation = any(float(rot) % 360 != 0 for rot in rotations)
            sar = s.get("sample_aspect_ratio")
            geometry_ok = (
                (cfg.expected_size is None or actual_size == cfg.expected_size)
                and not bad_rotation
                and sar in (None, "N/A", "1:1", "0:1")
            )
            report.add(
                "frame_size",
                PASS if geometry_ok else FAIL,
                "Encoded dimensions, rotation and pixel aspect ratio (not UI-safe-zone proof)",
                actual=list(actual_size),
                expected=cfg.expected_size,
                sample_aspect_ratio=sar,
                rotation_metadata=rotations,
            )
            decode = _run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-nostdin",
                    "-v",
                    "error",
                    "-xerror",
                    "-err_detect",
                    "explode",
                    "-i",
                    str(path),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a?",
                    "-f",
                    "null",
                    "-",
                ],
                cfg.timeout,
            )
            report.add(
                "full_decode",
                PASS if decode.returncode == 0 and not decode.stderr.strip() else FAIL,
                "Full video and audio decode to null sink",
                returncode=decode.returncode,
                error=decode.stderr[-1200:],
            )
            vf = (
                f"setpts=PTS-STARTPTS,blackdetect=d={cfg.black_min}:pix_th=0.10:pic_th=0.98,"
                f"freezedetect=n=-60dB:d={cfg.freeze_min}"
            )
            sig = _run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-nostdin",
                    "-v",
                    "info",
                    "-xerror",
                    "-i",
                    str(path),
                    "-map",
                    "0:v:0",
                    "-vf",
                    vf,
                    "-an",
                    "-f",
                    "null",
                    "-",
                ],
                cfg.timeout,
            )
            if sig.returncode:
                report.add(
                    "black_frames",
                    FAIL,
                    "Signal detection failed",
                    error=sig.stderr[-1200:],
                )
                report.add(
                    "frozen_frames",
                    FAIL,
                    "Signal detection failed",
                    error=sig.stderr[-1200:],
                )
            else:
                black = [
                    i
                    for i in _intervals(sig.stderr, "black", duration)
                    if i["duration"] + 1e-6 >= cfg.black_min
                ]
                freeze = [
                    i
                    for i in _intervals(sig.stderr, "freeze", duration)
                    if i["duration"] + 1e-6 >= cfg.freeze_min
                ]
                report.add(
                    "black_frames",
                    FAIL if black else PASS,
                    "Near-black intervals above threshold",
                    intervals=black,
                )
                report.add(
                    "frozen_frames",
                    FAIL
                    if any(i["duration"] >= cfg.freeze_fail for i in freeze)
                    else WARN
                    if freeze
                    else PASS,
                    "Near-static video intervals (creative holds can trigger this signal)",
                    intervals=freeze,
                )
            if not audio_streams:
                state = FAIL if cfg.require_audio else WARN
                report.add("audio_stream", state, "No audio stream")
                report.add("audio_levels", state, "No audio to analyze")
                report.add("audio_silence", state, "No audio to analyze")
                report.add("audio_opening", state, "No audio to analyze")
                report.add("audio_dead_air", state, "No audio to analyze")
                report.add(
                    "audio_video_alignment",
                    state,
                    "No audio to compare against video timeline",
                )
            elif len(audio_streams) > 1:
                report.add(
                    "audio_stream",
                    FAIL,
                    "Multiple audio streams require separate QC and explicit selection",
                )
                report.add("audio_levels", FAIL, "Ambiguous audio stream selection")
                report.add("audio_silence", FAIL, "Ambiguous audio stream selection")
                report.add("audio_video_alignment", FAIL, "Ambiguous audio stream selection")
            else:
                a = audio_streams[0]
                report.add(
                    "audio_stream",
                    PASS,
                    "Exactly one audio stream",
                    codec=a.get("codec_name"),
                    channels=a.get("channels"),
                    sample_rate=a.get("sample_rate"),
                )
                metrics = measure_opening(
                    path,
                    Fraction(frames["first_pts"]) * Fraction(frames["time_base"]),
                    Fraction(frames["exact_duration"]),
                    a.get("channels"),
                    cfg.timeout,
                )
                opening, dead_air = evaluate_opening(
                    metrics,
                    frames["first_frame_seconds"],
                    video_hash,
                    cfg.opening_quiet_override,
                )
                report.checks["audio_opening"] = opening
                report.checks["audio_dead_air"] = dead_air
                af = f"asetpts=PTS-STARTPTS,silencedetect=n={cfg.silence_noise_db}dB:d={cfg.silence_min},astats=metadata=0:reset=0"
                snd = _run(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-nostdin",
                        "-v",
                        "info",
                        "-xerror",
                        "-i",
                        str(path),
                        "-map",
                        "0:a:0",
                        "-af",
                        af,
                        "-vn",
                        "-f",
                        "null",
                        "-",
                    ],
                    cfg.timeout,
                )
                if snd.returncode:
                    report.add(
                        "audio_levels",
                        FAIL,
                        "Audio signal analysis failed",
                        error=snd.stderr[-1200:],
                    )
                    report.add(
                        "audio_silence",
                        FAIL,
                        "Audio signal analysis failed",
                        error=snd.stderr[-1200:],
                    )
                    report.add("audio_video_alignment", FAIL, "Audio signal analysis failed")
                else:
                    levels = _overall_audio(snd.stderr)
                    peak, rms = levels["peak_dbfs"], levels["rms_dbfs"]
                    if levels["silence_only"] or peak is None or rms is None:
                        status = FAIL
                    elif peak >= 0 and (levels["peak_count"] or 0) >= 2:
                        status = FAIL
                    elif peak >= cfg.peak_warn_db or rms < cfg.rms_warn_db:
                        status = WARN
                    else:
                        status = PASS
                    report.add(
                        "audio_levels",
                        status,
                        "Sample peak/RMS and full-scale clipping risk; not LUFS or true-peak proof",
                        **levels,
                    )
                    audio_duration = _frac(a.get("duration"))
                    ad = float(audio_duration) if audio_duration is not None else duration
                    silent = _intervals(snd.stderr, "silence", ad)
                    silence_fail = levels["silence_only"] or any(
                        i["duration"] >= cfg.silence_fail for i in silent
                    )
                    report.add(
                        "audio_silence",
                        FAIL if silence_fail else WARN if silent else PASS,
                        "Silent intervals below configured signal level",
                        intervals=silent,
                        noise_db=cfg.silence_noise_db,
                    )
                    sample_count = levels.get("sample_count")
                    rate = _frac(a.get("sample_rate"))
                    audio_start = _frac(a.get("start_time"))
                    aud_tb = _frac(a.get("time_base"))
                    aud_pts = _frac(a.get("start_pts"))
                    if aud_tb is not None and aud_pts is not None:
                        audio_start = aud_tb * aud_pts
                    video_start = Fraction(frames["first_pts"]) * Fraction(frames["time_base"])
                    if sample_count is None or not rate or audio_start is None:
                        report.add(
                            "audio_video_alignment",
                            WARN,
                            "Cannot verify audio extent or stream start timestamps",
                        )
                    else:
                        decoded_audio_duration = float(Fraction(str(sample_count)) / rate)
                        offset = float(audio_start - video_start)
                        end_delta = offset + decoded_audio_duration - duration
                        tolerated = cfg.audio_alignment_tolerance
                        aligned = abs(offset) <= tolerated and abs(end_delta) <= tolerated
                        report.add(
                            "audio_video_alignment",
                            PASS if aligned else FAIL,
                            "Decoded audio sample extent relative to video start/end; not phoneme or lip-sync validation",
                            audio_start_offset_seconds=offset,
                            audio_end_delta_seconds=end_delta,
                            decoded_audio_duration_seconds=decoded_audio_duration,
                            tolerance_seconds=tolerated,
                        )
            _vmaf(
                report,
                path,
                Path(reference).resolve() if reference is not None else None,
                cfg,
            )
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            subprocess.TimeoutExpired,
        ) as e:
            report.add("media_analysis", FAIL, f"Media analysis could not complete: {e}")
    for name in (
        "frame_count",
        "duration",
        "frame_size",
        "full_decode",
        "black_frames",
        "frozen_frames",
        "audio_stream",
        "audio_levels",
        "audio_silence",
        "audio_opening",
        "audio_dead_air",
        "audio_video_alignment",
    ):
        if name not in report.checks:
            report.add(name, FAIL, "Check could not run because media verification failed")
    if reference is not None and "reference_vmaf" not in report.checks:
        report.add("reference_vmaf", FAIL, "Reference comparison could not run")
    _caption_checks(report, Path(captions) if captions is not None else None, cfg, duration)
    _collision_check(
        report,
        Path(collision_report) if collision_report is not None else None,
        cfg,
        video_hash,
        frame_count,
    )
    return report.as_dict()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", help="Rendered local master")
    parser.add_argument("--captions", help="External SRT/ASS")
    parser.add_argument("--collision-report", help="Render-bound collision evidence JSON")
    parser.add_argument("--reference", help="Matching local reference master (optional VMAF)")
    parser.add_argument("--expected-duration", type=float)
    parser.add_argument("--expected-frames", type=int)
    parser.add_argument("--size", nargs=2, type=int, default=[1080, 1920], metavar=("WIDTH", "HEIGHT"))
    parser.add_argument("--any-size", action="store_true")
    parser.add_argument("--require-captions", action="store_true")
    parser.add_argument("--require-collision-report", action="store_true")
    parser.add_argument("--allow-no-audio", action="store_true")
    parser.add_argument("--opening-quiet-sha256")
    parser.add_argument("--opening-quiet-reason")
    parser.add_argument("--opening-quiet-until", type=float)
    parser.add_argument("--fail-on-warn", action="store_true")
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional report JSON path; also emits JSON to stdout",
    )
    args = parser.parse_args(argv)
    try:
        override_values = (
            args.opening_quiet_sha256,
            args.opening_quiet_reason,
            args.opening_quiet_until,
        )
        override = None
        if any(v is not None for v in override_values):
            if not all(v is not None for v in override_values):
                raise ValueError("opening quiet exception needs SHA-256, reason, and time limit")
            override = QuietOverride(*override_values)
        cfg = Config(
            opening_quiet_override=override,
            expected_duration=args.expected_duration,
            expected_frames=args.expected_frames,
            expected_size=None if args.any_size else tuple(args.size),
            require_audio=not args.allow_no_audio,
            require_captions=args.require_captions,
            require_collision_report=args.require_collision_report,
        )
    except ValueError as e:
        parser.error(str(e))
    result = assess(
        args.video,
        captions=args.captions,
        collision_report=args.collision_report,
        reference=args.reference,
        config=cfg,
    )
    output = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    print(output, end="")
    return 1 if result["status"] == FAIL or (args.fail_on_warn and result["status"] == WARN) else 0


if __name__ == "__main__":
    raise SystemExit(main())
