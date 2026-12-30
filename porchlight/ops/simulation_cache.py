"""Portable, verified world-space samples for small native Blender simulations."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

MAX_FRAMES = 120
MAX_BYTES = 32 * 1024 * 1024
MAX_VERTICES = 1024


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load(path: Path) -> Any:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("simulation JSON exceeds resource limit")
    return json.loads(path.read_text(), parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))


def _vec(value: Any, n: int) -> list[float]:
    if (
        not isinstance(value, list)
        or len(value) != n
        or any(
            isinstance(x, bool)
            or not isinstance(x, (int, float))
            or not math.isfinite(x)
            or abs(x) > 1000
            for x in value
        )
    ):
        raise ValueError("invalid bounded coordinate")
    return value


def fixture_spec(frames: int = 48, seed: int = 17) -> dict:
    if (
        type(frames) is not int
        or not 24 <= frames <= MAX_FRAMES
        or type(seed) is not int
        or not 0 <= seed <= 65535
    ):
        raise ValueError("frames must be 24–120, seed 0–65535")
    return {
        "schema": "plotroar.simulation.source.v1",
        "fps": 24,
        "start": 1,
        "end": frames,
        "seed": seed,
        "cloth": {
            "columns": 9,
            "rows": 9,
            "quality": 8,
            "size": 1.4,
            "pin_tolerance": 0.025,
            "ground_tolerance": 0.015,
        },
        "rigid": {
            "count": 3,
            "radius": 0.18,
            "steps": 10,
            "iterations": 30,
            "ground_tolerance": 0.025,
            "overlap_tolerance": 0.025,
        },
        "gravity": [0, 0, -9.81],
    }


def verify(source: Path, cache: Path, expected_native_sha: str | None = None) -> dict:
    spec, data = _load(source), _load(cache)
    if spec != fixture_spec(spec["end"], spec["seed"]):
        raise ValueError("unsupported or modified source settings")
    if data.get("schema") != "plotroar.simulation.samples.v1" or data.get("source_sha256") != digest(
        source
    ):
        raise ValueError("source identity mismatch")
    if data.get("native_tool_sha256") != expected_native_sha and expected_native_sha is not None:
        raise ValueError("native producer identity mismatch")
    if (
        not isinstance(data.get("native_tool_sha256"), str)
        or len(data["native_tool_sha256"]) != 64
        or any(c not in "0123456789abcdef" for c in data["native_tool_sha256"])
    ):
        raise ValueError("missing native producer identity")
    if not data.get("solver_version") or data.get("native_bakes") != {"cloth": True, "rigid": True}:
        raise ValueError("native bake not confirmed")
    if data.get("settings") != spec:
        raise ValueError("sample settings mismatch")
    topology, samples = data["topology"], data["samples"]
    cols, rows = spec["cloth"]["columns"], spec["cloth"]["rows"]
    n = cols * rows
    expected_faces = [
        [r * cols + c, r * cols + c + 1, (r + 1) * cols + c + 1, (r + 1) * cols + c]
        for r in range(rows - 1)
        for c in range(cols - 1)
    ]
    if n > MAX_VERTICES or topology != {
        "vertex_count": n,
        "faces": expected_faces,
        "pins": [r * cols for r in range(rows)],
    }:
        raise ValueError("unexpected cloth topology")
    if len(samples) != spec["end"] or [s["frame"] for s in samples] != list(range(1, spec["end"] + 1)):
        raise ValueError("missing, repeated or unordered frame")
    initial = samples[0]["cloth"]
    if len(initial) != n:
        raise ValueError("invalid initial cloth")
    pin_max = 0.0
    ground_min = math.inf
    rigid_floor_min = math.inf
    separation_min = math.inf
    cloth_motion = 0.0
    rigid_motion = 0.0
    radius = spec["rigid"]["radius"]
    initial_rigid = samples[0]["rigid"]
    if len(initial_rigid) != 3:
        raise ValueError("missing initial rigid bodies")
    for sample in samples:
        cloth = sample["cloth"]
        if len(cloth) != n:
            raise ValueError("cloth vertex count changed")
        for i, v in enumerate(cloth):
            _vec(v, 3)
            _vec(initial[i], 3)
            d = math.dist(v, initial[i])
            if i in topology["pins"]:
                pin_max = max(pin_max, d)
            else:
                cloth_motion = max(cloth_motion, d)
            ground_min = min(ground_min, v[2])
        rigid = sample["rigid"]
        if [r["name"] for r in rigid] != ["Debris0", "Debris1", "Debris2"]:
            raise ValueError("rigid identity mismatch")
        for i, r in enumerate(rigid):
            p = _vec(r["position"], 3)
            q = _vec(r["quaternion"], 4)
            if abs(sum(x * x for x in q) - 1) > 0.001:
                raise ValueError("non-unit rigid quaternion")
            rigid_floor_min = min(rigid_floor_min, p[2] - radius)
            rigid_motion = max(rigid_motion, math.dist(p, _vec(initial_rigid[i]["position"], 3)))
            for other in rigid[:i]:
                separation_min = min(separation_min, math.dist(p, other["position"]) - 2 * radius)
    if pin_max > spec["cloth"]["pin_tolerance"] or ground_min < -spec["cloth"]["ground_tolerance"]:
        raise ValueError("cloth pin/ground violation")
    if (
        rigid_floor_min < -spec["rigid"]["ground_tolerance"]
        or separation_min < -spec["rigid"]["overlap_tolerance"]
    ):
        raise ValueError("rigid floor/overlap violation")
    if cloth_motion < 0.05 or rigid_motion < 0.1 or rigid_floor_min > 0.05 or ground_min > 0.05:
        raise ValueError("fixture did not demonstrably simulate falling/contact")
    return {
        "status": "verified_sampled_local_constraints",
        "cache_sha256": digest(cache),
        "source_sha256": digest(source),
        "solver_version": data["solver_version"],
        "frames": len(samples),
        "cloth_vertices": n,
        "max_pin_drift": pin_max,
        "cloth_min_z": ground_min,
        "rigid_min_floor_clearance": rigid_floor_min,
        "rigid_min_pair_clearance": separation_min,
        "max_cloth_motion": cloth_motion,
        "max_rigid_motion": rigid_motion,
    }


def bake(source: Path, output: Path, native_tool: Path, blender: str = "blender") -> dict:
    spec = _load(source)
    if spec != fixture_spec(spec["end"], spec["seed"]):
        raise ValueError("unsupported source")
    if output.exists():
        raise FileExistsError(output)
    # Blender loads only a trusted project-local script and numeric, bounded JSON.
    # Failed validation leaves no published cache.
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        candidate = Path(temp) / "samples.json"
        _native(blender, native_tool, "bake", source, candidate)
        result = verify(source, candidate, digest(native_tool))
        os.link(candidate, output)
    return result


def _native(blender: str, native_tool: Path, action: str, source: Path, output: Path) -> None:
    subprocess.run(
        [
            blender,
            "-b",
            "-t",
            "2",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python",
            str(native_tool.resolve()),
            "--",
            action,
            str(source.resolve()),
            str(output.resolve()),
        ],
        check=True,
        timeout=180,
    )


def replay(source: Path, cache: Path, native_tool: Path, blender: str = "blender") -> dict:
    report = verify(source, cache, digest(native_tool))
    with tempfile.TemporaryDirectory() as temp:
        reconstructed = Path(temp) / "replay.json"
        _native(blender, native_tool, "replay", cache, reconstructed)
        if _load(reconstructed) != _load(cache)["samples"]:
            raise ValueError("solver-free reverse-order replay differs from original samples")
    return {**report, "replay": "exact_native_reverse_order_without_simulation"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("fixture")
    p.add_argument("source", type=Path)
    p.add_argument("--frames", type=int, default=48)
    p.add_argument("--seed", type=int, default=17)
    for command in ("bake", "verify", "replay"):
        p = sub.add_parser(command)
        p.add_argument("source", type=Path)
        p.add_argument("cache", type=Path)
        p.add_argument("--native-tool", type=Path, default=Path("tools/blender_simulation_cache.py"))
    args = parser.parse_args()
    if args.command == "fixture":
        with args.source.open("x") as f:
            json.dump(fixture_spec(args.frames, args.seed), f, sort_keys=True)
    else:
        result = (
            bake(args.source, args.cache, args.native_tool)
            if args.command == "bake"
            else replay(args.source, args.cache, args.native_tool)
            if args.command == "replay"
            else verify(args.source, args.cache, digest(args.native_tool))
        )
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
