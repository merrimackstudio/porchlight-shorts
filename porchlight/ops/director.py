"""Persistent PlotRoar Autonomous Production Director.

Turns queued manual prompts (priority) or locally generated original story ideas
into dispatcher jobs, manages assembly/QC/library filing, and enforces disk,
thermal, quarantine and zero-spend defaults.

DRY-RUN is the default mode: without explicit --live AND config live_enabled=true,
no files in live dispatcher.json or controller.sqlite are modified.
Never publishes videos automatically.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from . import prompt_studio, reliability, story_intelligence, video_library
from .controller import require

# Local zero-cost original story seeds used when no manual prompt is pending.
LOCAL_STORY_SEEDS: tuple[dict[str, Any], ...] = (
    {
        "slug": "lantern-bus-last-stop",
        "title": "The Last Bus on Lantern Lane",
        "genre": "suspense",
        "prompt_text": (
            "A night-shift commuter boards the final bus home and notices the route map "
            "lists one extra stop that does not exist on any town map, with every passenger "
            "quietly holding an identical brass ticket."
        ),
        "characters": "Maya (commuter), Driver Hal, Quiet Passenger",
        "environment": "Rainy suburban bus stop and dimly lit transit cabin at midnight",
    },
    {
        "slug": "clocktower-key-under-floorboard",
        "title": "The Key Under the Porch Step",
        "genre": "mystery",
        "prompt_text": (
            "While repairing a loose porch step before a storm, a teenager uncovers a sealed "
            "tin containing a brass clocktower key and a dated receipt for a locker across town."
        ),
        "characters": "Leo (teenager), Aunt Clara, Station Clerk",
        "environment": "Old wooden front porch at dusk and quiet train-station locker hall",
    },
    {
        "slug": "garage-radio-frequency",
        "title": "Channel 19 in the Empty Garage",
        "genre": "suspense",
        "prompt_text": (
            "An unplugged workbench radio in a locked family garage clicks on every evening "
            "at 6:14 PM, reading out coordinates that lead to a forgotten storage shed."
        ),
        "characters": "Sam (mechanic apprentice), Older Sister Nia",
        "environment": "Cluttered home garage with warm workbench lamp and rain outside",
    },
    {
        "slug": "lighthouse-notebook-page",
        "title": "The Missing Page in the Harbor Log",
        "genre": "drama",
        "prompt_text": (
            "A harbor caretaker finds a neatly torn ledger page tucked inside a life preserver "
            "that explains why the foghorn sounded twice on a clear summer morning."
        ),
        "characters": "Owen (harbor caretaker), Boatbuilder Tessa",
        "environment": "Timber pier, foggy lighthouse stairs and wooden boat shed",
    },
)


def _read_json(path: Path) -> Any | None:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return None


def _existing_slugs(state_dir: Path, prompt_db: Path | None) -> set[str]:
    slugs: set[str] = set()
    if state_dir.is_dir():
        for entry in state_dir.iterdir():
            slugs.add(entry.name.lower())
    if prompt_db is not None and prompt_db.is_file():
        for p in prompt_studio.list_prompts(prompt_db):
            slugs.add(p["prompt_id"].lower())
            slugs.add(re.sub(r"[^a-z0-9]+", "-", p["prompt_text"][:48].lower()).strip("-"))
    return slugs


def generate_local_story_idea(
    state_dir: Path,
    prompt_db: Path | None = None,
    *,
    preferred_genres: str = "suspense,mystery,drama",
) -> dict[str, Any]:
    """Select an original, non-duplicate local story concept without calling paid APIs."""
    existing = _existing_slugs(state_dir, prompt_db)
    prefs = [g.strip().lower() for g in preferred_genres.split(",") if g.strip()]
    ordered = sorted(
        LOCAL_STORY_SEEDS,
        key=lambda s: (0 if s["genre"] in prefs else 1, s["slug"]),
    )
    for seed in ordered:
        if not any(seed["slug"] in ex for ex in existing):
            return dict(seed)
    # Deterministic fresh variant if all base seeds have been used
    idx = len(existing) + 1
    base = ordered[idx % len(ordered)]
    return {
        **base,
        "slug": f"{base['slug']}-ep{idx}",
        "title": f"{base['title']} (Episode {idx})",
    }


def build_creative_package(item: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
    """Develop a structured script, storyboard and frame-split plan from a prompt."""
    ts = int(time.time() if now is None else now)
    prompt_text = item["prompt_text"]
    duration_s = int(item.get("duration_s", 60))
    fps = 24
    total_frames = duration_s * fps
    slug_base = re.sub(r"[^a-z0-9]+", "-", (item.get("slug") or prompt_text[:36]).lower()).strip("-")
    job_prefix = f"dir-{slug_base[:28]}-{ts % 100000}"

    beats = [
        {
            "beat": 1,
            "name": "hook",
            "frame_start": 1,
            "frame_end": max(24, total_frames // 6),
            "camera": "tight establishing push-in, immediate audible hook",
            "action": f"Immediate visual & vocal hook introducing: {prompt_text[:110]}",
        },
        {
            "beat": 2,
            "name": "discovery",
            "frame_start": max(24, total_frames // 6) + 1,
            "frame_end": total_frames // 2,
            "camera": "over-the-shoulder tracking shot with motivated key light",
            "action": "Protagonist inspects the central clue with expressive hand/face acting.",
        },
        {
            "beat": 3,
            "name": "escalation",
            "frame_start": (total_frames // 2) + 1,
            "frame_end": int(total_frames * 0.82),
            "camera": "dynamic low-angle counter-shot with rising tension",
            "action": "Confrontation or twist raises the stakes with natural dialogue pacing.",
        },
        {
            "beat": 4,
            "name": "cliffhanger",
            "frame_start": int(total_frames * 0.82) + 1,
            "frame_end": total_frames,
            "camera": "slow dolly-in to expressive reaction and final reveal",
            "action": "Sharp cliffhanger beat leaving room for a sequel.",
        },
    ]

    fingerprint = story_intelligence.plot_fingerprint(
        {"premise": prompt_text, "beats": [b["action"] for b in beats]}
    )

    return {
        "job_prefix": job_prefix,
        "source": item.get("source", "autonomous"),
        "prompt_id": item.get("prompt_id"),
        "mode": item.get("mode", "complete_video"),
        "duration_s": duration_s,
        "fps": fps,
        "total_frames": total_frames,
        "aspect_ratio": item.get("aspect_ratio", "9:16"),
        "genre": item.get("genre", "suspense"),
        "style": item.get("style", "cinematic-3d"),
        "prompt_text": prompt_text,
        "plot_fingerprint": fingerprint,
        "beats": beats,
        "paid_api_used": False,
        "publish_allowed": False,
    }


def plan_worker_split(
    total_frames: int, eligible_workers: list[str], *, ps4_share: float = 0.8
) -> list[dict[str, Any]]:
    """Split frames across eligible workers (PS4 takes primary load, VPS assists)."""
    require(total_frames > 0, "total_frames must be positive")
    if not eligible_workers:
        return []
    if len(eligible_workers) == 1:
        return [{"worker": eligible_workers[0], "frame_start": 1, "frame_end": total_frames}]
    if "ps4" in eligible_workers and "vps" in eligible_workers:
        vps_frames = max(12, min(total_frames - 12, int(round(total_frames * (1.0 - ps4_share)))))
        return [
            {"worker": "vps", "frame_start": 1, "frame_end": vps_frames},
            {"worker": "ps4", "frame_start": vps_frames + 1, "frame_end": total_frames},
        ]
    mid = total_frames // 2
    return [
        {"worker": eligible_workers[0], "frame_start": 1, "frame_end": mid},
        {"worker": eligible_workers[1], "frame_start": mid + 1, "frame_end": total_frames},
    ]


def build_dispatcher_job_mapping(
    package: dict[str, Any],
    splits: list[dict[str, Any]],
    *,
    vps_root: str = "/home/ubuntu/porchlight-render-lane/jobs",
    ps4_root: str = "/home/plotroar/plotroar-worker/jobs",
) -> dict[str, Any]:
    """Build dispatcher.json-compatible append-only job mappings (one per worker)."""
    prefix = package["job_prefix"]
    mappings: dict[str, Any] = {}
    for sp in splits:
        w = sp["worker"]
        root = vps_root if w == "vps" else ps4_root
        job_id = f"{prefix}-{w}"
        mappings[job_id] = {
            w: {
                "manifest": f"{root}/{prefix}-source/{w}-manifest.json",
                "blend": f"{root}/{prefix}-source/{prefix}.blend",
                "root": root,
                "frame_start": sp["frame_start"],
                "frame_end": sp["frame_end"],
                "engine": "BLENDER_EEVEE",
                "blender": "4.0.2",
            }
        }
    return mappings


def run_tick(
    config: dict[str, Any],
    *,
    live: bool = False,
    now: float | None = None,
) -> dict[str, Any]:
    """Execute one director tick. Default is dry-run (strictly read-only on live state)."""
    ts = time.time() if now is None else float(now)
    state_dir = Path(config["state_dir"])
    op_dir = Path(config.get("operator_dir", state_dir / "operator-control"))
    prompt_db = Path(config.get("prompt_db", op_dir / "prompt-studio.sqlite"))
    rel_db = Path(config.get("reliability_db", op_dir / "reliability.sqlite"))
    Path(config.get("library_db", op_dir / "library.sqlite"))
    status_path = Path(config.get("worker_status", state_dir / "worker-status.json"))
    gate_path = Path(config.get("control_gate", op_dir / "control-gate-status.json"))
    credit_path = Path(config.get("credit_sample", state_dir / "aws-credit.json"))

    effective_live = bool(live and config.get("live_enabled") is True)
    min_disk_gb = float(config.get("min_disk_free_gb", 10.5))
    ps4_max_temp = float(config.get("ps4_max_temp_c", 71.0))

    worker_status = _read_json(status_path)
    gate = _read_json(gate_path) or {}
    credit = _read_json(credit_path) or {}

    disk_free_bytes = None
    if state_dir.exists():
        disk_free_bytes = shutil.disk_usage(state_dir).free

    guards = reliability.evaluate_guards(
        worker_status,
        disk_free_bytes=disk_free_bytes,
        min_disk_free_bytes=int(min_disk_gb * reliability.GIB),
        ps4_max_temp_c=ps4_max_temp,
        reliability_db=rel_db if rel_db.exists() else None,
        record_alerts=effective_live,
        now=ts,
    )

    if gate.get("paused") is True:
        guards["ok"] = False
        guards["blockers"].append("operator control gate is paused")

    settings = (
        prompt_studio.get_settings(prompt_db)
        if prompt_db.exists()
        else {
            "autonomous_enabled": False,
            "render_paused": False,
            "quality": "production",
            "preferred_genres": "suspense,mystery,drama",
            "daily_target": 3,
            "min_disk_free_gb": min_disk_gb,
            "api_budget_usd": 0.0,
            "allow_paid_apis": False,
            "publishing_mode": "manual_approval_only",
        }
    )

    if settings.get("render_paused"):
        guards["ok"] = False
        guards["blockers"].append("prompt studio render_paused is enabled")

    # Select next work: manual prompt queue first, else local autonomous story idea
    selected: dict[str, Any] | None = None
    selection_reason = "idle"
    if prompt_db.exists():
        selected = prompt_studio.next_eligible(prompt_db)
        if selected is not None:
            selection_reason = f"queued_{selected['source']}_prompt"

    if selected is None:
        idea = generate_local_story_idea(
            state_dir,
            prompt_db if prompt_db.exists() else None,
            preferred_genres=settings.get("preferred_genres", "suspense,mystery,drama"),
        )
        selected = {
            "prompt_id": None,
            "source": "autonomous",
            "mode": "complete_video",
            "duration_s": 60,
            "aspect_ratio": "9:16",
            "style": "cinematic-3d",
            **idea,
        }
        selection_reason = (
            "autonomous_local_story"
            if settings.get("autonomous_enabled")
            else "dry_run_preview_autonomous_local_story"
        )

    package = build_creative_package(selected, now=ts)
    splits = plan_worker_split(package["total_frames"], guards["eligible_workers"])
    job_mappings = build_dispatcher_job_mapping(package, splits)
    discovered_videos = len(video_library.discover_videos(state_dir))

    report: dict[str, Any] = {
        "mode": "live" if effective_live else "dry_run",
        "observed_at": ts,
        "guards": guards,
        "aws_credit_remaining": credit.get("credit_remaining"),
        "spending_policy": {
            "allow_paid_apis": False,
            "api_budget_usd": settings.get("api_budget_usd", 0.0),
            "publishing_mode": "manual_approval_only",
        },
        "library_videos_on_disk": discovered_videos,
        "selection_reason": selection_reason,
        "planned_production": {
            "job_prefix": package["job_prefix"],
            "source": package["source"],
            "prompt_id": package["prompt_id"],
            "title": selected.get("title") or package["prompt_text"][:60],
            "genre": package["genre"],
            "mode": package["mode"],
            "duration_s": package["duration_s"],
            "total_frames": package["total_frames"],
            "plot_fingerprint": package["plot_fingerprint"],
            "beats": package["beats"],
            "worker_splits": splits,
            "would_append_dispatcher_jobs": job_mappings,
        },
        "writes_performed": [],
    }

    if not effective_live:
        return report

    # Live path: only reached with explicit --live AND live_enabled=true AND guards.ok
    if not guards["ok"]:
        report["status"] = "held_by_guards"
        return report
    if selected["source"] == "autonomous" and not settings.get("autonomous_enabled"):
        report["status"] = "idle_autonomous_disabled"
        return report

    # Persist prompt if autonomously generated, mark running with checkpoint, write staging bundle
    if selected["prompt_id"] is None:
        created = prompt_studio.submit_prompt(
            prompt_db,
            "director",
            {
                "prompt_text": selected["prompt_text"],
                "genre": selected["genre"],
                "characters": selected.get("characters", ""),
                "environment": selected.get("environment", ""),
                "mode": selected["mode"],
                "duration_s": selected["duration_s"],
            },
            source="autonomous",
            now=ts,
        )
        selected["prompt_id"] = created["prompt_id"]
        report["writes_performed"].append(f"prompt:{created['prompt_id']}")

    prompt_studio.transition(prompt_db, selected["prompt_id"], "director", "start", now=ts)
    stage_dir = Path(config.get("staging_dir", state_dir / "director-staging")) / package["job_prefix"]
    stage_dir.mkdir(parents=True, exist_ok=True)
    plan_file = stage_dir / "director-plan.json"
    plan_file.write_text(json.dumps(package, indent=2, sort_keys=True), encoding="utf-8")
    os.chmod(plan_file, 0o600)
    prompt_studio.transition(
        prompt_db,
        selected["prompt_id"],
        "director",
        "checkpoint",
        checkpoint={"stage": "planned", "plan_file": str(plan_file), "splits": splits},
        now=ts,
    )
    report["writes_performed"].append(str(plan_file))
    report["status"] = "staged_for_render"
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", required=True, help="Path to director JSON config")
    p.add_argument(
        "--live",
        action="store_true",
        help="Enable live writes (also requires live_enabled=true in config). Default is dry-run.",
    )
    p.add_argument("--daemon", action="store_true", help="Run continuously on interval_seconds")
    p.add_argument("--once", action="store_true", help="Run a single tick and exit (default)")
    a = p.parse_args(argv)
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    interval = max(10, int(cfg.get("interval_seconds", 60)))
    while True:
        result = run_tick(cfg, live=a.live)
        print(json.dumps(result, indent=2, sort_keys=True), flush=True)
        if not a.daemon:
            break
        time.sleep(interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
