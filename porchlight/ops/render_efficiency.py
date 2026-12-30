"""Read-only frame cache and measured render allocation advisor.

Controller remains authoritative; this module never dispatches or copies frames.
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import time
from pathlib import Path

from .controller import Controller, ControllerError, content_sha, require, validate_manifest


def _number(x):
    return type(x) in (int, float) and math.isfinite(x)


def _fit(samples):
    """Robust median of pairwise slopes and residual intercepts, no extrapolation claim."""
    n = len(samples)
    if not n:
        return {
            "confidence": "unknown",
            "samples": 0,
            "startup_seconds": None,
            "seconds_per_frame": None,
        }
    slopes = [
        (b[1] - a[1]) / (b[0] - a[0])
        for i, a in enumerate(samples)
        for b in samples[i + 1 :]
        if a[0] != b[0]
    ]
    if not slopes:
        return {
            "confidence": "low",
            "samples": n,
            "startup_seconds": None,
            "seconds_per_frame": statistics.median(t / f for f, t in samples),
            "model": "effective_rate_includes_startup",
            "frame_count_range": [min(f for f, t in samples), max(f for f, t in samples)],
        }
    slope = statistics.median(slopes)
    startup = statistics.median(t - slope * f for f, t in samples)
    if slope <= 0 or startup < 0:
        return {
            "confidence": "low",
            "samples": n,
            "startup_seconds": None,
            "seconds_per_frame": statistics.median(t / f for f, t in samples),
            "model": "effective_rate_includes_startup",
            "frame_count_range": [min(f for f, t in samples), max(f for f, t in samples)],
        }
    errors = [abs(t - (startup + slope * f)) / t for f, t in samples]
    confidence = (
        "moderate" if n >= 3 and len(set(f for f, t in samples)) >= 2 and max(errors) <= 0.25 else "low"
    )
    return {
        "confidence": confidence,
        "samples": n,
        "startup_seconds": startup,
        "seconds_per_frame": slope,
        "model": "median_pairwise_linear",
        "max_relative_residual": max(errors),
        "frame_count_range": [min(f for f, t in samples), max(f for f, t in samples)],
    }


def _runs(frames):
    spans = []
    for n in sorted(frames):
        if spans and spans[-1][1] == n - 1:
            spans[-1][1] = n
        else:
            spans.append([n, n])
    return spans


def plan(db, manifest, timings, resources, *, now=None):
    validate_manifest(manifest)
    require(isinstance(timings, list), "timings must be an array")
    require(isinstance(resources, dict), "resources must be an object")
    now = time.time() if now is None else now
    s = manifest["settings"]
    sha = manifest["input_sha256"]
    frames = set(range(s["frame_start"], s["frame_end"] + 1))
    # An external timing record is considered only if it is linked to a receipt that is
    # genuinely validated by the actual native/controller verification path below.
    lookup = {}
    for t in timings:
        require(isinstance(t, dict), "invalid timing sample")
        key = t.get("receipt_sha256")
        require(
            isinstance(key, str)
            and len(key) == 64
            and all(c in "0123456789abcdef" for c in key)
            and key not in lookup,
            "invalid or duplicate timing receipt hash",
        )
        require(
            t.get("source") == "native_wall_clock"
            and t.get("verified") is True
            and _number(t.get("elapsed_seconds"))
            and t["elapsed_seconds"] > 0,
            "timing must be verified native wall-clock seconds",
        )
        lookup[key] = t
    cache = {}
    sample = {}
    received = set()
    used_timings = set()
    skipped = []
    conflicts = set()
    sizes = []
    blocked = []
    c = Controller(db, clock=lambda: now, read_only=True)
    try:
        state = c.status()
        active = {
            a["worker"]
            for a in state["allocations"]
            if a["effective_state"] in {"leased", "running", "uncertain"}
        }
        matching_jobs = {j["job_id"] for j in state["jobs"] if j["input_sha"] == sha}
        source_active = any(
            a["job_id"] in matching_jobs and a["effective_state"] in {"leased", "running", "uncertain"}
            for a in state["allocations"]
        )
        target_exists = any(j["job_id"] == manifest["job_id"] for j in state["jobs"])
        # Cache reuse only if caller's trusted manifest provenance explicitly confirms packed
        # or content-addressed external dependencies and same execution environment.
        cache_policy = resources.get("cache_provenance", {})
        provenance_ok = (
            isinstance(cache_policy, dict)
            and cache_policy.get("verified") is True
            and cache_policy.get("input_sha256") == sha
            and cache_policy.get("settings_sha256") == content_sha(s)
            and cache_policy.get("dependencies") == "all_packed_or_content_addressed"
            and cache_policy.get("environment") == "identical_verified"
        )
        for r in c.conn.execute(
            "SELECT a.*,j.manifest,j.manifest_sha,j.input_sha FROM allocations a JOIN jobs j USING(job_id) WHERE a.state='validated' AND j.input_sha=?",
            (sha,),
        ):
            try:
                original = json.loads(r["manifest"])
                receipt = json.loads(r["receipt"])
                validate_manifest(original)
                require(
                    content_sha(original) == r["manifest_sha"] and original["settings"] == s,
                    "render settings mismatch",
                )
                require(content_sha(receipt) == r["receipt_sha"], "stored receipt hash mismatch")
                require(r["artifact_path"] is not None, "missing artifact path")
                _, digest = Controller._verify_receipt(r, receipt, r["artifact_path"])
                require(digest == r["receipt_sha"], "receipt hash changed")
            except (ValueError, TypeError, KeyError, OSError) as e:
                skipped.append({"allocation": r["id"], "reason": str(e)})
                continue
            if digest in received:
                continue
            received.add(digest)
            match = lookup.get(digest)
            if (
                match is not None
                and match.get("worker") == r["worker"]
                and match.get("frame_start") == r["first"]
                and match.get("frame_end") == r["last"]
            ):
                sample.setdefault(r["worker"], []).append(
                    (r["last"] - r["first"] + 1, match["elapsed_seconds"])
                )
                used_timings.add(digest)
            for out in receipt["outputs"]:
                sizes.append(out["bytes"])
                n = out["frame"]
                if n not in frames:
                    continue
                entry = {
                    "frame": n,
                    "sha256": out["sha256"],
                    "bytes": out["bytes"],
                    "allocation": r["id"],
                    "receipt_sha256": digest,
                    "worker": r["worker"],
                }
                if n in cache and cache[n]["sha256"] != out["sha256"]:
                    conflicts.add(n)
                cache.setdefault(n, entry)
        models = {w["name"]: _fit(sample.get(w["name"], [])) for w in state["workers"]}
        eligible = []
        for row in state["workers"]:
            w = row["name"]
            cap = row["capabilities"]
            guard = resources.get("workers", {}).get(w, {})
            reasons = []
            if not _number(row["observed_at"]) or not 0 <= now - row["observed_at"] <= 120:
                reasons.append("stale worker telemetry")
            if w in active or source_active:
                reasons.append("active or uncertain worker/source allocation")
            if target_exists:
                reasons.append("target job already exists in controller; do not reallocate")
            if (
                not cap["ready"]
                or s["blender"] not in cap["blender_versions"]
                or s["engine"] not in cap["engines"]
            ):
                reasons.append("worker not ready/compatible")
            if cap["requires_temperature"] and (
                not _number(cap["temperature_c"])
                or cap["temperature_c"] >= cap["max_start_temperature_c"]
            ):
                reasons.append("thermal guard")
            if (
                not isinstance(guard, dict)
                or guard.get("verified") is not True
                or not _number(guard.get("observed_at"))
                or not 0 <= now - guard["observed_at"] <= 120
            ):
                reasons.append("missing/stale resource guard")
            else:
                if (
                    not _number(guard.get("free_bytes"))
                    or not _number(guard.get("disk_reserve_bytes"))
                    or guard["free_bytes"] <= guard["disk_reserve_bytes"]
                    or guard["disk_reserve_bytes"] < 0
                ):
                    reasons.append("disk headroom unknown/insufficient")
                if cap["budget_mode"] == "credits":
                    # Never mix CPU units and money. This is advisory and does not replace dispatcher guards.
                    est = guard.get("estimated_cpu_credits")
                    bal = cap.get("credit_remaining")
                    reserve = cap.get("min_credit_headroom")
                    if (
                        guard.get("credit_unit") != "cpu_credits"
                        or not all(_number(v) and v >= 0 for v in (est, bal, reserve))
                        or bal - est < reserve
                    ):
                        reasons.append("CPU credit reserve unknown/insufficient")
                    if guard.get("billing_policy") != "verified_standard_no_surplus":
                        reasons.append("no-spend billing evidence missing")
            if reasons:
                blocked.append({"worker": w, "reasons": reasons})
                continue
            if models[w]["seconds_per_frame"] is None:
                blocked.append({"worker": w, "reasons": ["no verified exact-scene elapsed samples"]})
                continue
            eligible.append(w)
        usable = (
            {n for n in cache if n not in conflicts}
            if provenance_ok and not source_active and not target_exists
            else set()
        )
        # Work only on missing contiguous spans. Estimates use exact quality/settings, not
        # transferable speedups; capacity is bounded by largest verified frame size.
        offered = {
            n
            for a in state["allocations"]
            if a["job_id"] in matching_jobs
            for n in range(a["first"], a["last"] + 1)
        }
        held = frames & offered - usable
        remaining = frames - usable - held
        allocations = []
        predicted = {w: 0.0 for w in eligible}
        capacity = {}
        max_size = max(sizes) if sizes else None
        for w in eligible:
            g = resources["workers"][w]
            capacity[w] = (
                int((g["free_bytes"] - g["disk_reserve_bytes"]) // max_size) if max_size else 0
            )
        # Greedy one-frame assignment with a startup penalty; contiguous run chunks are
        # retained, ties deterministic. Limit switches by choosing estimated completion.
        for first, last in _runs(remaining):
            n = first
            while n <= last:
                candidates = [w for w in eligible if capacity[w] > 0]
                if not candidates:
                    break
                count = last - n + 1
                w = (
                    min(
                        candidates,
                        key=lambda w: (
                            predicted[w]
                            + (models[w]["startup_seconds"] or 0)
                            + models[w]["seconds_per_frame"] * min(count, capacity[w]),
                            w,
                        ),
                    )
                    if len(candidates) == 1
                    else min(
                        candidates,
                        key=lambda w: (
                            predicted[w]
                            + (models[w]["startup_seconds"] or 0)
                            + models[w]["seconds_per_frame"],
                            w,
                        ),
                    )
                )
                rate = models[w]["seconds_per_frame"]
                start = models[w]["startup_seconds"] or 0
                # Allocate proportional to measured rates, at least one, without overlap.
                share = (
                    max(
                        1,
                        round(
                            count
                            * (1 / rate)
                            / sum(1 / models[v]["seconds_per_frame"] for v in candidates)
                        ),
                    )
                    if len(candidates) > 1
                    else count
                )
                take = min(count, share, capacity[w])
                end = n + take - 1
                if allocations and allocations[-1]["worker"] == w and allocations[-1]["last"] == n - 1:
                    allocations[-1]["last"] = end
                    allocations[-1]["predicted_seconds"] += rate * take
                    predicted[w] += rate * take
                else:
                    cost = start + rate * take
                    allocations.append(
                        {"worker": w, "first": n, "last": end, "predicted_seconds": cost}
                    )
                    predicted[w] += cost
                capacity[w] -= take
                n = end + 1
        assigned = {f for a in allocations for f in range(a["first"], a["last"] + 1)}
        return {
            "schema": 1,
            "advisory_only": True,
            "authorization": False,
            "input_sha256": sha,
            "settings_sha256": content_sha(s),
            "models": models,
            "revalidated_receipts": len(received),
            "unmatched_timing_samples": sorted(set(lookup) - used_timings),
            "rejected_receipts": skipped,
            "cache_provenance_verified": bool(provenance_ok),
            "cache_candidates": [cache[n] for n in sorted(usable)],
            "conflicting_frame_hashes": sorted(conflicts),
            "blocked_workers": blocked,
            "allocations": allocations,
            "unallocated_ranges": _runs((remaining - assigned) | held),
            "existing_ledger_ranges_held": _runs(held),
            "estimated_wall_seconds": max(predicted.values())
            if allocations and not remaining - assigned and not held
            else None,
            "observed_max_frame_bytes": max_size,
            "disk_estimate_is_not_guarantee": True,
            "notes": [
                "Estimates are measured on exact source and render settings only; no speedup guarantee.",
                "Cache candidates are advisory, no file copy or reuse authorized.",
                "No dispatch, retry, ledger mutation or active-job overlap authorized.",
            ],
        }
    finally:
        c.close()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True)
    p.add_argument("--manifest", required=True)
    p.add_argument("--timings", required=True)
    p.add_argument("--resources", required=True)
    a = p.parse_args(argv)
    try:

        def load(x):
            return json.loads(Path(x).read_text())

        print(
            json.dumps(
                plan(a.db, load(a.manifest), load(a.timings), load(a.resources)),
                sort_keys=True,
                indent=2,
                allow_nan=False,
            )
        )
    except (ControllerError, ValueError, TypeError, KeyError, OSError, sqlite3.Error) as e:
        p.exit(2, f"error: {e}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
