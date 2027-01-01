"""Deterministic production preset and character-performance review bundles.

Builds planning evidence from the existing asset and performance catalog.
Never queues, renders footage, publishes, changes a worker, or approves rights.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import sqlite3
from pathlib import Path

from .assets import Catalog
from .performance_library import ACTIONS, authored_clip, retarget, standard_rig

SCHEMA = "plotroar-production-review-v1"
PRESETS = {
    "town-review": {
        "width": 720,
        "height": 1280,
        "fps": 24,
        "episode_seconds": 60,
        "style": "native-3d-town",
    },
    "town-master": {
        "width": 1080,
        "height": 1920,
        "fps": 24,
        "episode_seconds": 60,
        "style": "native-3d-town",
    },
}
ARTIFACTS = ("performance.json", "performance-contact-sheet.svg")


def canonical(value):
    """Canonical UTF-8 JSON, with finite numbers only."""
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def preset(name):
    if name not in PRESETS:
        raise ValueError("Unknown production preset")
    p = PRESETS[name].copy()
    return {"id": name, "schema_version": 1, **p, "episode_frames": p["fps"] * p["episode_seconds"]}


def contact_sheet(report):
    """Orthographic sketches of evaluated analytic joint coordinates, NOT rendered assets."""
    if report.get("evidence_kind") != "authored_pose_plan" or not report.get("frames"):
        raise ValueError("Expected an authored performance trace")
    frames = report["frames"]
    n = len(frames)
    samples = sorted({round((n - 1) * i / 4) for i in range(5)})
    pts = [
        point
        for sample in frames
        for chain in sample["chains"].values()
        for point in (chain["root_m"], chain["joint_m"], chain["end_m"])
    ]
    extent = max(1.0, *(abs(c) for point in pts for c in point))
    scale = 72 / extent
    colors = {
        "left_arm": "#c47aff",
        "right_arm": "#ffbf47",
        "left_leg": "#4de2e0",
        "right_leg": "#7de38d",
    }
    width = 220 * len(samples)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="450" '
        f'viewBox="0 0 {width} 450">',
        '<rect width="100%" height="100%" fill="#17213a"/>',
        '<g fill="#ffffff" font-family="sans-serif" font-size="13">',
        '<text x="12" y="20">Character performance plan — analytic joint sketches, '
        "not rendered geometry</text>",
        f'<text x="12" y="40">{html.escape(str(report["action"]))} | {report["fps"]} fps | '
        f"{len(report['failures'])} planned failures | {html.escape(str(report['status']))}</text>",
    ]
    for i, index in enumerate(samples):
        frame = frames[index]
        cx = 110 + i * 220
        svg.append(f'<text x="{cx - 92}" y="66">Frame {frame["frame"]} · {frame["time_s"]:.3f}s</text>')
        for axis, baseline, label in ((0, 238, "Front X/Z"), (1, 425, "Side Y/Z")):
            svg.append(f'<text x="{cx - 92}" y="{baseline - 150}">{label}</text>')
            svg.append(
                f'<line x1="{cx - 98}" y1="{baseline}" x2="{cx + 98}" y2="{baseline}" stroke="#64748b"/>'
            )
            for chain_name, chain in frame["chains"].items():
                coords = [
                    (cx + scale * point[axis], baseline - scale * point[2])
                    for point in (chain["root_m"], chain["joint_m"], chain["end_m"])
                ]
                color = colors.get(chain_name, "#ffffff")
                points = " ".join(f"{x:.2f},{y:.2f}" for x, y in coords)
                svg.append(
                    f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="4"/>'
                )
                for x, y in coords:
                    svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3" fill="{color}"/>')
                if chain["status"] == "FAIL":
                    x, y = coords[-1]
                    svg.append(
                        f'<circle cx="{x:.2f}" cy="{y:.2f}" r="7" fill="none" stroke="#ff4949"/>'
                    )
    svg.append("</g></svg>")
    return ("\n".join(svg) + "\n").encode()


def build_bundle(catalog, scene_id, asset_ids, preset_id, action, *, duration=1.5, scale=1.0):
    """Return immutable bytes; catalog validates local file integrity and rights."""
    p = preset(preset_id)
    assets = catalog.manifest(scene_id, asset_ids)
    source = authored_clip(action, duration, p["fps"])
    rig = standard_rig(scale)
    report = retarget(source, rig)
    art = {
        "performance.json": canonical(report),
        "performance-contact-sheet.svg": contact_sheet(report),
    }
    payload = {
        "schema": SCHEMA,
        "preset": p,
        "assets": assets,
        "performance_request": {"action": action, "duration_seconds": duration, "scale": scale},
        "performance_input_sha256": digest(canonical({"clip": source, "rig": rig})),
        "performance_status": report["status"],
        "performance_sample_count": len(report["frames"]),
        "evidence_kind": "authored_pose_plan",
        "artistic_approval": False,
        "release_authorized": False,
        "artifacts": {name: digest(data) for name, data in art.items()},
    }
    manifest = payload | {"manifest_sha256": digest(canonical(payload))}
    return {"manifest.json": canonical(manifest), **art}


def verify_bundle(catalog, files):
    """Rebuild against the current private catalog and compare all exact artifacts."""
    if set(files) != {"manifest.json", *ARTIFACTS}:
        raise ValueError("Unexpected or missing review artifacts")
    manifest = json.loads(files["manifest.json"])
    if manifest.get("schema") != SCHEMA:
        raise ValueError("Unsupported review schema")
    request = manifest["performance_request"]
    if set(request) != {"action", "duration_seconds", "scale"}:
        raise ValueError("Unexpected performance settings")
    expected = build_bundle(
        catalog,
        manifest["assets"]["scene_id"],
        [item["asset_id"] for item in manifest["assets"]["assets"]],
        manifest["preset"]["id"],
        request["action"],
        duration=request["duration_seconds"],
        scale=request["scale"],
    )
    if expected != files:
        raise ValueError("Bundle differs from verified current catalog/preset/performance")
    return manifest


def write_bundle(output, files):
    # New directory only, restrictive permissions; never overwrite existing work.
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    for name, data in files.items():
        with (output / name).open("xb") as fp:
            fp.write(data)


def read_bundle(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Expected a local review directory")
    expected = {"manifest.json", *ARTIFACTS}
    paths = list(root.iterdir())
    if {path.name for path in paths} != expected:
        raise ValueError("Unexpected or missing review artifacts")
    files = {}
    for path in paths:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 32_000_000:
            raise ValueError("Invalid or oversized review artifact")
        files[path.name] = path.read_bytes()
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    for cmd in ("build", "verify"):
        p = sub.add_parser(cmd)
        p.add_argument("--db", required=True)
        p.add_argument("--root", required=True)
        p.add_argument("--output", type=Path, required=True)
        if cmd == "build":
            p.add_argument("--scene", required=True)
            p.add_argument("--asset", action="append", required=True)
            p.add_argument("--preset", choices=sorted(PRESETS), required=True)
            p.add_argument("--action", choices=ACTIONS, required=True)
            p.add_argument("--duration", type=float, default=1.5)
            p.add_argument("--scale", type=float, default=1.0)
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            print(json.dumps([preset(name) for name in sorted(PRESETS)], indent=2))
            return 0
        with Catalog(args.db, args.root) as cat:
            if args.command == "build":
                files = build_bundle(
                    cat,
                    args.scene,
                    args.asset,
                    args.preset,
                    args.action,
                    duration=args.duration,
                    scale=args.scale,
                )
                manifest = verify_bundle(cat, files)
                write_bundle(args.output, files)
            else:
                manifest = verify_bundle(cat, read_bundle(args.output))
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
        return 0 if manifest["performance_status"] == "PASS" else 2
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error):
        parser.exit(2, "error: invalid, changed or unavailable private review input\n")


if __name__ == "__main__":
    raise SystemExit(main())
