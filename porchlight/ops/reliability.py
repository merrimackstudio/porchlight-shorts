"""Bounded chunk retries, worker quarantine and resource/thermal/disk alerts."""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .controller import require

GIB = 1024**3
DEFAULT_MIN_DISK_FREE_BYTES = int(10.5 * GIB)
DEFAULT_PS4_MAX_TEMP_C = 71.0
DEFAULT_MAX_CHUNK_RETRIES = 2
DEFAULT_QUARANTINE_THRESHOLD = 3
DEFAULT_QUARANTINE_SECONDS = 900.0
DEFAULT_SNAPSHOT_MAX_AGE = 120.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS chunk_retries (
    job_id TEXT NOT NULL,
    chunk_key TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 2,
    last_worker TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'retrying'
        CHECK(state IN ('retrying','exhausted','recovered')),
    updated_at REAL NOT NULL,
    PRIMARY KEY(job_id, chunk_key)
);
CREATE TABLE IF NOT EXISTS worker_health (
    worker TEXT PRIMARY KEY,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    total_failures INTEGER NOT NULL DEFAULT 0,
    total_successes INTEGER NOT NULL DEFAULT 0,
    quarantined_until REAL NOT NULL DEFAULT 0.0,
    quarantine_reason TEXT NOT NULL DEFAULT '',
    last_seen_at REAL,
    last_temp_c REAL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    severity TEXT NOT NULL CHECK(severity IN ('info','warning','critical')),
    code TEXT NOT NULL,
    message TEXT NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0 CHECK(acknowledged IN (0,1)),
    created_at REAL NOT NULL
);
"""


def connect(db_path: str | Path, *, read_only: bool = False) -> sqlite3.Connection:
    p = Path(db_path)
    if not read_only:
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(p), timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    else:
        conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def raise_alert(
    db_path: str | Path,
    severity: str,
    code: str,
    message: str,
    *,
    dedupe_seconds: float = 300.0,
    now: float | None = None,
) -> dict[str, Any]:
    require(severity in ("info", "warning", "critical"), "invalid severity")
    ts = time.time() if now is None else float(now)
    with connect(db_path) as conn:
        recent = conn.execute(
            """
            SELECT * FROM alerts
            WHERE code = ? AND acknowledged = 0 AND created_at >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (code, ts - dedupe_seconds),
        ).fetchone()
        if recent is not None:
            return dict(recent)
        cur = conn.execute(
            "INSERT INTO alerts (severity, code, message, created_at) VALUES (?, ?, ?, ?)",
            (severity, code, message[:500], ts),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM alerts WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_alerts(
    db_path: str | Path, *, include_acked: bool = False, limit: int = 50
) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        if include_acked:
            rows = conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM alerts WHERE acknowledged = 0 ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(r) for r in rows]


def acknowledge_alert(db_path: str | Path, alert_id: int) -> bool:
    with connect(db_path) as conn:
        cur = conn.execute("UPDATE alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))
        conn.commit()
    return cur.rowcount > 0


def record_chunk_failure(
    db_path: str | Path,
    job_id: str,
    chunk_key: str,
    worker: str,
    error: str,
    *,
    max_retries: int = DEFAULT_MAX_CHUNK_RETRIES,
    quarantine_threshold: int = DEFAULT_QUARANTINE_THRESHOLD,
    quarantine_seconds: float = DEFAULT_QUARANTINE_SECONDS,
    now: float | None = None,
) -> dict[str, Any]:
    """Record a failed chunk, decide bounded retry, and quarantine flaky workers."""
    ts = time.time() if now is None else float(now)
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM chunk_retries WHERE job_id = ? AND chunk_key = ?",
            (job_id, chunk_key),
        ).fetchone()
        attempts = (row["attempts"] if row else 0) + 1
        eff_max = row["max_retries"] if row else max_retries
        retry_allowed = attempts <= eff_max
        state = "retrying" if retry_allowed else "exhausted"
        conn.execute(
            """
            INSERT INTO chunk_retries (job_id, chunk_key, attempts, max_retries, last_worker, last_error, state, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id, chunk_key) DO UPDATE SET
                attempts=excluded.attempts,
                last_worker=excluded.last_worker,
                last_error=excluded.last_error,
                state=excluded.state,
                updated_at=excluded.updated_at
            """,
            (job_id, chunk_key, attempts, eff_max, worker, error[:500], state, ts),
        )

        wrow = conn.execute("SELECT * FROM worker_health WHERE worker = ?", (worker,)).fetchone()
        consec = (wrow["consecutive_failures"] if wrow else 0) + 1
        tot_fail = (wrow["total_failures"] if wrow else 0) + 1
        tot_ok = wrow["total_successes"] if wrow else 0
        q_until = wrow["quarantined_until"] if wrow else 0.0
        q_reason = wrow["quarantine_reason"] if wrow else ""
        quarantined_now = False
        if consec >= quarantine_threshold:
            q_until = max(q_until, ts + quarantine_seconds)
            q_reason = f"{consec} consecutive chunk failures (last: {error[:120]})"
            quarantined_now = True

        conn.execute(
            """
            INSERT INTO worker_health (
                worker, consecutive_failures, total_failures, total_successes,
                quarantined_until, quarantine_reason, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(worker) DO UPDATE SET
                consecutive_failures=excluded.consecutive_failures,
                total_failures=excluded.total_failures,
                quarantined_until=excluded.quarantined_until,
                quarantine_reason=excluded.quarantine_reason,
                updated_at=excluded.updated_at
            """,
            (worker, consec, tot_fail, tot_ok, q_until, q_reason, ts),
        )
        conn.commit()

    if not retry_allowed:
        raise_alert(
            db_path,
            "critical",
            f"CHUNK_EXHAUSTED:{job_id}:{chunk_key}",
            f"Chunk {chunk_key} of {job_id} exhausted {eff_max} retries on {worker}: {error[:160]}",
            now=ts,
        )
    if quarantined_now:
        raise_alert(
            db_path,
            "warning",
            f"WORKER_QUARANTINED:{worker}",
            f"Worker {worker} quarantined for {int(quarantine_seconds)}s after {consec} consecutive failures.",
            now=ts,
        )
    fallback_worker = "vps" if worker == "ps4" else "ps4"
    return {
        "job_id": job_id,
        "chunk_key": chunk_key,
        "attempts": attempts,
        "max_retries": eff_max,
        "retry_allowed": retry_allowed,
        "preferred_retry_worker": fallback_worker if retry_allowed else None,
        "worker_quarantined": quarantined_now,
        "quarantined_until": q_until if q_until > ts else 0.0,
    }


def record_chunk_success(
    db_path: str | Path,
    job_id: str,
    chunk_key: str,
    worker: str,
    *,
    now: float | None = None,
) -> None:
    ts = time.time() if now is None else float(now)
    with connect(db_path) as conn:
        conn.execute(
            """
            UPDATE chunk_retries SET state = 'recovered', last_worker = ?, updated_at = ?
            WHERE job_id = ? AND chunk_key = ?
            """,
            (worker, ts, job_id, chunk_key),
        )
        wrow = conn.execute("SELECT * FROM worker_health WHERE worker = ?", (worker,)).fetchone()
        tot_fail = wrow["total_failures"] if wrow else 0
        tot_ok = (wrow["total_successes"] if wrow else 0) + 1
        conn.execute(
            """
            INSERT INTO worker_health (
                worker, consecutive_failures, total_failures, total_successes,
                quarantined_until, quarantine_reason, last_seen_at, updated_at
            ) VALUES (?, 0, ?, ?, 0.0, '', ?, ?)
            ON CONFLICT(worker) DO UPDATE SET
                consecutive_failures=0,
                total_successes=excluded.total_successes,
                quarantined_until=0.0,
                quarantine_reason='',
                last_seen_at=excluded.last_seen_at,
                updated_at=excluded.updated_at
            """,
            (worker, tot_fail, tot_ok, ts, ts),
        )
        conn.commit()


def is_quarantined(db_path: str | Path, worker: str, *, now: float | None = None) -> tuple[bool, str]:
    ts = time.time() if now is None else float(now)
    if not Path(db_path).exists():
        return False, ""
    with connect(db_path, read_only=True) as conn:
        row = conn.execute(
            "SELECT quarantined_until, quarantine_reason FROM worker_health WHERE worker = ?",
            (worker,),
        ).fetchone()
    if row and row["quarantined_until"] > ts:
        return True, row["quarantine_reason"]
    return False, ""


def worker_health_summary(db_path: str | Path, *, now: float | None = None) -> list[dict[str, Any]]:
    ts = time.time() if now is None else float(now)
    if not Path(db_path).exists():
        return []
    with connect(db_path, read_only=True) as conn:
        rows = conn.execute("SELECT * FROM worker_health ORDER BY worker ASC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["quarantined"] = d["quarantined_until"] > ts
        out.append(d)
    return out


def _parse_iso(ts_str: str | None) -> float | None:
    if not ts_str or not isinstance(ts_str, str):
        return None
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _max_temp_c(node: dict[str, Any]) -> float | None:
    temps = node.get("temperature") or []
    vals = [
        float(t["c"]) for t in temps if isinstance(t, dict) and isinstance(t.get("c"), (int, float))
    ]
    return max(vals) if vals else None


def evaluate_guards(
    worker_status: dict[str, Any] | None,
    *,
    disk_free_bytes: int | None = None,
    min_disk_free_bytes: int = DEFAULT_MIN_DISK_FREE_BYTES,
    ps4_max_temp_c: float = DEFAULT_PS4_MAX_TEMP_C,
    snapshot_max_age: float = DEFAULT_SNAPSHOT_MAX_AGE,
    reliability_db: str | Path | None = None,
    record_alerts: bool = False,
    now: float | None = None,
) -> dict[str, Any]:
    """Evaluate disk, thermal, freshness, online and quarantine guards."""
    ts = time.time() if now is None else float(now)
    blockers: list[str] = []
    warnings: list[str] = []
    eligible: list[str] = []
    worker_details: dict[str, Any] = {}
    ps4_temp_c: float | None = None

    nodes = {n.get("worker"): n for n in (worker_status or {}).get("nodes", []) if isinstance(n, dict)}
    snap_ts = _parse_iso((worker_status or {}).get("checked_at"))
    snap_age = (ts - snap_ts) if snap_ts is not None else None
    if snap_age is None or snap_age > snapshot_max_age:
        blockers.append("worker telemetry snapshot missing or stale")

    vps_node = nodes.get("vps")
    if disk_free_bytes is None and vps_node and isinstance(vps_node.get("disk"), dict):
        disk_free_bytes = int(vps_node["disk"].get("free", 0))

    disk_free_gb = round(disk_free_bytes / GIB, 2) if disk_free_bytes is not None else None
    min_disk_gb = round(min_disk_free_bytes / GIB, 2)
    if disk_free_bytes is None:
        blockers.append("disk free space unknown")
    elif disk_free_bytes < min_disk_free_bytes:
        msg = f"VPS free disk {disk_free_gb:.2f} GiB is below {min_disk_gb:.2f} GiB safety floor"
        blockers.append(msg)
        if record_alerts and reliability_db is not None:
            raise_alert(reliability_db, "critical", "DISK_LOW", msg, now=ts)

    for wname in ("ps4", "vps"):
        node = nodes.get(wname)
        if not node:
            worker_details[wname] = {"eligible": False, "reason": "missing from telemetry"}
            warnings.append(f"{wname} missing from telemetry")
            continue
        online = bool(node.get("online"))
        if not online:
            msg = f"Worker {wname} is offline/disconnected"
            worker_details[wname] = {"eligible": False, "reason": "offline"}
            warnings.append(msg)
            if record_alerts and reliability_db is not None:
                raise_alert(reliability_db, "warning", f"WORKER_DISCONNECTED:{wname}", msg, now=ts)
            continue

        q_flag, q_reason = (False, "")
        if reliability_db is not None:
            q_flag, q_reason = is_quarantined(reliability_db, wname, now=ts)
        if q_flag:
            worker_details[wname] = {"eligible": False, "reason": f"quarantined: {q_reason}"}
            warnings.append(f"{wname} quarantined")
            continue

        if wname == "ps4":
            temp = _max_temp_c(node)
            ps4_temp_c = temp
            if temp is None:
                worker_details[wname] = {"eligible": False, "reason": "temperature unavailable"}
                warnings.append("ps4 temperature unavailable")
                continue
            if temp > ps4_max_temp_c:
                msg = f"PS4 temperature {temp:.1f}C exceeds {ps4_max_temp_c:.1f}C limit"
                worker_details[wname] = {"eligible": False, "reason": msg, "temp_c": temp}
                warnings.append(msg)
                if record_alerts and reliability_db is not None:
                    raise_alert(reliability_db, "warning", "PS4_THERMAL", msg, now=ts)
                continue
            worker_details[wname] = {"eligible": True, "temp_c": temp}
        else:
            worker_details[wname] = {"eligible": True}
        eligible.append(wname)

    if not eligible:
        blockers.append("no eligible render workers available")

    return {
        "ok": len(blockers) == 0,
        "blockers": blockers,
        "warnings": warnings,
        "eligible_workers": eligible,
        "workers": worker_details,
        "disk_free_bytes": disk_free_bytes,
        "disk_free_gb": disk_free_gb,
        "min_disk_free_gb": min_disk_gb,
        "ps4_temp_c": ps4_temp_c,
        "ps4_max_temp_c": ps4_max_temp_c,
        "snapshot_age_s": round(snap_age, 1) if snap_age is not None else None,
    }
