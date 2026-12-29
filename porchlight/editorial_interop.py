"""Optional local editorial interchange: Rhubarb cues and scene-cut audit."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

VISEMES = tuple("ABCDEFGHX")
REST = "X"


def numeric(value, name: str, *, positive=False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric")
    result = float(value)
    if not math.isfinite(result) or result < 0 or (positive and result == 0):
        raise ValueError(f"{name} has invalid bounds")
    return result


def integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer between {low} and {high}")
    return value


def keys(data, required, optional=()):
    if (
        not isinstance(data, dict)
        or not set(required).issubset(data)
        or set(data) - set(required) - set(optional)
    ):
        raise ValueError("Unexpected or missing input fields")


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    value: str


def rhubarb(record: dict) -> tuple[float, tuple[Cue, ...]]:
    """Validate Rhubarb JSON in its own relative sound timeline; gaps are rest."""
    keys(record, ("metadata", "mouthCues"))
    keys(record["metadata"], ("duration",), ("soundFile",))
    duration = numeric(record["metadata"]["duration"], "Rhubarb duration", positive=True)
    if duration > 900:
        raise ValueError("Audio duration exceeds 900 seconds")
    parsed = []
    prev = 0.0
    if not isinstance(record["mouthCues"], list) or len(record["mouthCues"]) > 100000:
        raise ValueError("mouthCues must be a bounded list")
    for row in record["mouthCues"]:
        keys(row, ("start", "end", "value"))
        start, end = numeric(row["start"], "start"), numeric(row["end"], "end")
        if start < prev or end <= start or end > duration:
            raise ValueError("Rhubarb cues must be ordered, nonoverlapping and within duration")
        if row["value"] not in VISEMES:
            raise ValueError("Rhubarb mouth value must be A–H or X")
        parsed.append(Cue(start, end, row["value"]))
        prev = end
    return duration, tuple(parsed)


def windows(data, length, *, label):
    if not isinstance(data, list) or not data:
        raise ValueError(f"{label} requires explicit speaking windows")
    result = []
    previous = 0.0
    for pair in data:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Speaking windows must be [start, end] pairs")
        a, b = numeric(pair[0], "window start"), numeric(pair[1], "window end")
        if not previous <= a < b <= length:
            raise ValueError("Speaking windows must be ordered, disjoint, and within timeline")
        result.append((a, b))
        previous = b
    return result


def weights(fps: int, frames: int, timeline: dict[str, list[Cue]]) -> dict:
    """Frame occupancy weights, including rest for uncovered gaps and partial windows."""
    roles = {}
    for actor, cues in sorted(timeline.items()):
        values = []
        index = 0
        for f in range(frames):
            start, end = f / fps, (f + 1) / fps
            w = dict.fromkeys(VISEMES, 0.0)
            while index < len(cues) and cues[index].end <= start:
                index += 1
            k = index
            while k < len(cues) and cues[k].start < end:
                cue = cues[k]
                w[cue.value] += max(0.0, min(end, cue.end) - max(start, cue.start)) * fps
                k += 1
            # Round to 6 digits and infer rest from non-rest amounts;
            # explicit X and all gaps naturally merge into the same silent state.
            for shape in VISEMES[:-1]:
                w[shape] = round(min(1.0, w[shape]), 6)
            active = sum(w[shape] for shape in VISEMES[:-1])
            if active > 1:  # Numerical rounding of mixed frames.
                for shape in VISEMES[:-1]:
                    w[shape] /= active
                active = 1.0
            w[REST] = max(0.0, 1.0 - active)
            values.append([w[v] for v in VISEMES])
        roles[actor] = values
    return {
        "format": "porchlight-viseme-weights/1",
        "fps": fps,
        "frames": frames,
        "visemes": list(VISEMES),
        "role_weights": roles,
        "timing": "frame interval occupancy; X is silence/rest; no inferred speech",
        "note": "Acoustic cue interchange only. Verify actual pronunciation/contact and render.",
    }


def lip_manifest(record: dict, folder: Path) -> dict:
    """Apply absolute track offsets and declared role masks; never animate the narrator."""
    keys(record, ("fps", "frames", "roles", "tracks"))
    fps = integer(record["fps"], "fps", 12, 120)
    frames = integer(record["frames"], "frames", 1, 180 * fps)
    duration = frames / fps
    roles = record["roles"]
    if (
        not isinstance(roles, list)
        or not 1 <= len(roles) <= 24
        or any(not isinstance(r, str) or not r.strip() or r.casefold() == "narrator" for r in roles)
        or len(set(roles)) != len(roles)
    ):
        raise ValueError("Declare unique on-screen roles; narrator cannot drive mouth animation")
    if len(roles) * frames > 250000:
        raise ValueError("Role/frame product exceeds the bounded export budget")
    timeline = {r: [] for r in roles}
    speaking = {r: [] for r in roles}
    tracks = record["tracks"]
    if not isinstance(tracks, list) or len(tracks) > 500:
        raise ValueError("tracks must be a bounded list")
    for track in tracks:
        keys(track, ("role", "offset_seconds", "file", "speaking_windows"))
        role = track["role"]
        if not isinstance(role, str) or role not in timeline:
            raise ValueError("Track role is not in visible cast")
        offset = numeric(track["offset_seconds"], "offset")
        if not isinstance(track["file"], str) or not track["file"].strip():
            raise ValueError("Cue file must be a local path")
        path = folder / track["file"]
        length, cues = rhubarb(json.loads(path.read_text(encoding="utf-8")))
        if offset + length > duration + 1e-8:
            raise ValueError("Audio cue span exceeds the episode")
        mask = windows(track["speaking_windows"], duration, label=role)
        for a, b in mask:
            if a < offset - 1e-8 or b > offset + length + 1e-8:
                raise ValueError("Speaking window must fit the track's absolute span")
        speaking[role].extend(mask)
        for cue in cues:
            for a, b in mask:
                start, end = max(a, cue.start + offset), min(b, cue.end + offset)
                if start < end:
                    timeline[role].append(Cue(start, end, cue.value))
    for role in roles:
        intervals = sorted(speaking[role])
        if any(b > c + 1e-8 for (_, b), (c, _) in zip(intervals, intervals[1:])):
            raise ValueError("Tracks have overlapping speaking windows for " + role)
        timeline[role].sort(key=lambda c: c.start)
    return weights(fps, frames, timeline)


@dataclass(frozen=True)
class Shot:
    id: str
    start: int
    end: int


def shot_plan(record):
    keys(record, ("fps", "frames", "shots"))
    fps = integer(record["fps"], "fps", 12, 120)
    frames = integer(record["frames"], "frames", 1, fps * 900)
    shots = record["shots"]
    if not isinstance(shots, list) or not 1 <= len(shots) <= 400:
        raise ValueError("Plan must have 1–400 shots")
    result = []
    position = 0
    for row in shots:
        keys(row, ("id", "start_frame", "end_frame"))
        if not isinstance(row["id"], str) or not row["id"].strip():
            raise ValueError("Shot ID must be a nonempty string")
        a = integer(row["start_frame"], "start frame", 0, frames)
        b = integer(row["end_frame"], "end frame", 0, frames)
        if a != position or b <= a:
            raise ValueError("Plan must be ordered, contiguous, zero-based half-open intervals")
        position = b
        result.append(Shot(row["id"], a, b))
    if position != frames or len({s.id for s in result}) != len(result):
        raise ValueError("Plan must cover exact frame count and have unique IDs")
    return fps, frames, result


def detected_csv(path: Path, frames: int) -> list[Shot]:
    """Read PySceneDetect list-scenes CSV (one-based inclusive frame numbers)."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = csv.reader(file)
        header = next(rows, [])
        if header and header[0] == "Timecode List:":
            header = next(rows, [])
        if len(set(header)) != len(header) or not {"Start Frame", "End Frame"}.issubset(header):
            raise ValueError("Missing or duplicate PySceneDetect frame columns")
        result = []
        position = 0
        for i, row in enumerate(rows, 1):
            if not row or all(not v.strip() for v in row):
                continue
            if len(row) != len(header) or i > 400:
                raise ValueError("Invalid or oversized detection CSV")
            a, b = int(row[header.index("Start Frame")]) - 1, int(row[header.index("End Frame")])
            if a != position or b <= a or b > frames:
                raise ValueError("Detected cuts must be ordered and contiguous")
            result.append(Shot(f"cut-{i}", a, b))
            position = b
        if position != frames:
            raise ValueError("Detected cuts do not cover supplied frame count")
        return result


def matches(expected: list[int], detected: list[int], tolerance: int):
    """Order-preserving one-to-one alignment: maximize matched cuts, then minimize error."""
    n, m = len(expected), len(detected)
    table = [[(0, 0, "") for _ in range(m + 1)] for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            options = [
                (table[i + 1][j][0], table[i + 1][j][1], "skip_plan"),
                (table[i][j + 1][0], table[i][j + 1][1], "skip_actual"),
            ]
            delta = abs(expected[i] - detected[j])
            if delta <= tolerance:
                count, cost, _ = table[i + 1][j + 1]
                options.append((count + 1, cost + delta, "match"))
            table[i][j] = max(options, key=lambda item: (item[0], -item[1], item[2] == "match"))
    pairs = []
    i = j = 0
    while i < n and j < m:
        action = table[i][j][2]
        if action == "match":
            pairs.append((expected[i], detected[j]))
            i += 1
            j += 1
        elif action == "skip_plan":
            i += 1
        else:
            j += 1
    return pairs


def compare(fps, frames, plan, actual, tolerance=0):
    tolerance = integer(tolerance, "tolerance frames", 0, fps * 2)
    expected = [s.start for s in plan[1:]]
    detected = [s.start for s in actual[1:]]
    paired = matches(expected, detected, tolerance)
    durations = [(s.end - s.start) / fps for s in actual]
    return {
        "format": "porchlight-cut-audit/1",
        "fps": fps,
        "frames": frames,
        "duration_seconds": frames / fps,
        "planned_shots": len(plan),
        "detected_shots": len(actual),
        "tolerance_frames": tolerance,
        "matched": [{"planned": p, "actual": a, "offset_frames": a - p} for p, a in paired],
        "missing_planned": sorted(set(expected) - {p for p, _ in paired}),
        "additional_detected": sorted(set(detected) - {a for _, a in paired}),
        "median_shot_seconds": statistics.median(durations),
        "longest_shots": [
            {"start_frame": s.start, "end_frame": s.end, "duration_seconds": (s.end - s.start) / fps}
            for s in sorted(actual, key=lambda s: s.end - s.start, reverse=True)[:5]
        ],
        "note": "Detections are candidate cuts, not proof of correct motion, story quality or retention.",
    }


def export_otio(fps, frames, plan, actual, output: Path, media_name: str):
    """Create native OTIO without copying media; verified round-trip."""
    if not media_name or Path(media_name).name != media_name or ":" in media_name or "\\" in media_name:
        raise ValueError("Use a local media basename, not an absolute path or URL")
    if output.suffix.casefold() != ".otio" or media_name in {".", ".."}:
        raise ValueError("Choose a native .otio output and valid local media name")
    try:
        import opentimelineio as otio
    except ImportError:
        raise RuntimeError("Install optional OpenTimelineIO==0.18.1 to export OTIO") from None
    time, span = otio.opentime.RationalTime, otio.opentime.TimeRange
    timeline = otio.schema.Timeline(name="Porchlight detected cuts")
    track = otio.schema.Track(name="Detected video cuts", kind=otio.schema.TrackKind.Video)
    timeline.tracks.append(track)
    for s in actual:
        beat = next(p for p in plan if p.start <= s.start < p.end)
        clip = otio.schema.Clip(
            name=s.id,
            media_reference=otio.schema.ExternalReference(
                target_url=media_name, available_range=span(time(0, fps), time(frames, fps))
            ),
            source_range=span(time(s.start, fps), time(s.end - s.start, fps)),
        )
        clip.metadata["porchlight"] = {"plan_id": beat.id, "actual_start_frame": s.start}
        track.append(clip)
    otio.adapters.write_to_file(timeline, str(output))
    verify = otio.adapters.read_from_file(str(output))
    if verify.duration() != time(frames, fps) or len(verify.tracks[0]) != len(actual):
        raise RuntimeError("OTIO round-trip mismatch")
    for expected, clip in zip(actual, verify.tracks[0], strict=True):
        if clip.source_range != span(
            time(expected.start, fps), time(expected.end - expected.start, fps)
        ):
            raise RuntimeError("OTIO source-range mismatch")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    lip = sub.add_parser("lip", help="Build frame-aligned per-role viseme tracks")
    lip.add_argument("manifest", type=Path)
    cut = sub.add_parser("cuts", help="Compare PySceneDetect CSV to planned shot boundaries")
    cut.add_argument("plan", type=Path)
    cut.add_argument("csv", type=Path)
    cut.add_argument("--tolerance-frames", type=int, default=0)
    cut.add_argument("--otio", type=Path)
    cut.add_argument("--media-name")
    a = parser.parse_args(argv)
    try:
        if a.command == "lip":
            result = lip_manifest(json.loads(a.manifest.read_text(encoding="utf-8")), a.manifest.parent)
        else:
            fps, frames, planned = shot_plan(json.loads(a.plan.read_text(encoding="utf-8")))
            actual = detected_csv(a.csv, frames)
            result = compare(fps, frames, planned, actual, a.tolerance_frames)
            if bool(a.otio) != bool(a.media_name):
                raise ValueError("--otio and --media-name must be supplied together")
            if a.otio:
                export_otio(fps, frames, planned, actual, a.otio, a.media_name)
                result["otio_roundtrip"] = True
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
