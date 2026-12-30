"""Prompt Studio persistent priority queue and creative-text validator.

Manual prompts always take priority over autonomously generated stories.
Prompts are strictly validated as creative text and never executed as shell input.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

from .controller import require

MODES = frozenset({"complete_video", "script_only", "storyboard_only"})
ASPECT_RATIOS = frozenset({"9:16", "16:9", "1:1"})
SERIES_MODES = frozenset({"single", "multi_part"})
SOURCES = frozenset({"manual", "autonomous"})
STATES = frozenset({"queued", "paused", "running", "completed", "failed", "canceled"})
QUALITIES = frozenset({"review", "production"})
PROMPT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,64}\Z")

# Patterns that indicate shell-command injection attempts rather than creative prose.
SHELL_DANGER_RE = re.compile(
    r"(\$\([^)]+\)|\x60[^\x60]+\x60|;\s*(rm|sh|bash|curl|wget|python|nc|chmod|chown)\b"
    r"|\|\s*(sh|bash)\b|&&\s*(rm|sh|bash|curl|wget)\b|>\s*/etc/|/bin/sh\b)",
    re.IGNORECASE,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS prompts (
    prompt_id TEXT PRIMARY KEY,
    source TEXT NOT NULL CHECK(source IN ('manual','autonomous')),
    priority INTEGER NOT NULL CHECK(priority BETWEEN 1 AND 100),
    sort_order INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued'
        CHECK(state IN ('queued','paused','running','completed','failed','canceled')),
    prompt_text TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'complete_video'
        CHECK(mode IN ('complete_video','script_only','storyboard_only')),
    duration_s INTEGER NOT NULL DEFAULT 60 CHECK(duration_s BETWEEN 15 AND 180),
    genre TEXT NOT NULL DEFAULT 'suspense',
    style TEXT NOT NULL DEFAULT 'cinematic-3d',
    aspect_ratio TEXT NOT NULL DEFAULT '9:16' CHECK(aspect_ratio IN ('9:16','16:9','1:1')),
    characters TEXT NOT NULL DEFAULT '',
    environment TEXT NOT NULL DEFAULT '',
    voice TEXT NOT NULL DEFAULT 'natural',
    series_mode TEXT NOT NULL DEFAULT 'single' CHECK(series_mode IN ('single','multi_part')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    last_error TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    autonomous_enabled INTEGER NOT NULL DEFAULT 0 CHECK(autonomous_enabled IN (0,1)),
    render_paused INTEGER NOT NULL DEFAULT 0 CHECK(render_paused IN (0,1)),
    quality TEXT NOT NULL DEFAULT 'production' CHECK(quality IN ('review','production')),
    preferred_genres TEXT NOT NULL DEFAULT 'suspense,mystery,drama',
    daily_target INTEGER NOT NULL DEFAULT 3 CHECK(daily_target BETWEEN 1 AND 24),
    max_concurrent INTEGER NOT NULL DEFAULT 1 CHECK(max_concurrent BETWEEN 1 AND 4),
    min_disk_free_gb REAL NOT NULL DEFAULT 10.5 CHECK(min_disk_free_gb >= 10.0),
    api_budget_usd REAL NOT NULL DEFAULT 0.0 CHECK(api_budget_usd >= 0.0),
    allow_paid_apis INTEGER NOT NULL DEFAULT 0 CHECK(allow_paid_apis IN (0,1)),
    publishing_mode TEXT NOT NULL DEFAULT 'manual_approval_only'
        CHECK(publishing_mode = 'manual_approval_only'),
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS prompt_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_id TEXT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    observed_at REAL NOT NULL
);
"""


def connect(db_path: str | Path, *, read_only: bool = False) -> sqlite3.Connection:
    p = Path(db_path)
    if not read_only:
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(p), timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT OR IGNORE INTO settings (id, updated_at) VALUES (1, ?)",
            (time.time(),),
        )
        conn.commit()
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    else:
        conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def validate_prompt_text(text: Any) -> str:
    """Validate creative prompt text; reject control bytes and shell payloads."""
    require(isinstance(text, str), "prompt_text must be a string")
    cleaned = text.strip()
    require(10 <= len(cleaned) <= 4000, "prompt_text must be 10..4000 characters")
    require("\x00" not in cleaned, "null bytes forbidden")
    require(
        not any(ord(c) < 32 and c not in "\n\t\r" for c in cleaned),
        "control characters forbidden",
    )
    require(
        SHELL_DANGER_RE.search(cleaned) is None,
        "prompt must be creative text, not shell commands",
    )
    return cleaned


def _clean_short(val: Any, default: str, max_len: int = 120) -> str:
    if val is None:
        return default
    require(isinstance(val, str), "field must be a string")
    s = val.strip()
    require(len(s) <= max_len, "field too long")
    require(not any(ord(c) < 32 for c in s), "control characters forbidden")
    require(SHELL_DANGER_RE.search(s) is None, "shell syntax forbidden")
    return s or default


def submit_prompt(
    db_path: str | Path,
    actor: str,
    payload: dict[str, Any],
    *,
    source: str = "manual",
    now: float | None = None,
) -> dict[str, Any]:
    require(isinstance(payload, dict), "payload must be an object")
    require(source in SOURCES, "invalid source")
    text = validate_prompt_text(payload.get("prompt_text"))
    mode = payload.get("mode", "complete_video")
    require(mode in MODES, "invalid mode")
    duration_s = payload.get("duration_s", 60)
    require(type(duration_s) is int and 15 <= duration_s <= 180, "duration_s must be 15..180")
    aspect = payload.get("aspect_ratio", "9:16")
    require(aspect in ASPECT_RATIOS, "invalid aspect_ratio")
    series = payload.get("series_mode", "single")
    require(series in SERIES_MODES, "invalid series_mode")
    default_prio = 80 if source == "manual" else 30
    priority = payload.get("priority", default_prio)
    require(type(priority) is int and 1 <= priority <= 100, "priority must be 1..100")

    genre = _clean_short(payload.get("genre"), "suspense", 60)
    style = _clean_short(payload.get("style"), "cinematic-3d", 60)
    characters = _clean_short(payload.get("characters"), "", 300)
    environment = _clean_short(payload.get("environment"), "", 300)
    voice = _clean_short(payload.get("voice"), "natural", 100)

    ts = time.time() if now is None else float(now)
    pid = payload.get("prompt_id")
    if pid is None:
        pid = f"pr-{int(ts)}-{secrets.token_hex(4)}"
    require(isinstance(pid, str) and bool(PROMPT_ID_RE.fullmatch(pid)), "invalid prompt_id")

    with connect(db_path) as conn:
        max_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM prompts").fetchone()[0]
        conn.execute(
            """
            INSERT INTO prompts (
                prompt_id, source, priority, sort_order, state, prompt_text,
                mode, duration_s, genre, style, aspect_ratio, characters,
                environment, voice, series_mode, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid,
                source,
                priority,
                max_order + 1,
                text,
                mode,
                duration_s,
                genre,
                style,
                aspect,
                characters,
                environment,
                voice,
                series,
                actor,
                ts,
                ts,
            ),
        )
        conn.execute(
            "INSERT INTO prompt_audit (prompt_id, actor, action, detail_json, observed_at) VALUES (?, ?, 'submit', ?, ?)",
            (pid, actor, json.dumps({"source": source, "priority": priority, "mode": mode}), ts),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM prompts WHERE prompt_id = ?", (pid,)).fetchone()
    return _row_to_dict(row)


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["checkpoint"] = json.loads(d.pop("checkpoint_json") or "{}")
    return d


PRIORITY_ORDER_SQL = """
ORDER BY
    CASE WHEN source = 'manual' THEN 0 ELSE 1 END ASC,
    priority DESC,
    sort_order ASC,
    created_at ASC
"""


def list_prompts(db_path: str | Path, *, state: str | None = None) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        if state is not None:
            require(state in STATES, "invalid state")
            rows = conn.execute(
                f"SELECT * FROM prompts WHERE state = ? {PRIORITY_ORDER_SQL}", (state,)
            ).fetchall()
        else:
            rows = conn.execute(f"SELECT * FROM prompts {PRIORITY_ORDER_SQL}").fetchall()
    return [_row_to_dict(r) for r in rows]


def next_eligible(db_path: str | Path) -> dict[str, Any] | None:
    """Return the highest-priority queued prompt (manual prompts always before autonomous)."""
    with connect(db_path) as conn:
        row = conn.execute(
            f"SELECT * FROM prompts WHERE state = 'queued' {PRIORITY_ORDER_SQL} LIMIT 1"
        ).fetchone()
    return _row_to_dict(row) if row else None


def transition(
    db_path: str | Path,
    prompt_id: str,
    actor: str,
    action: str,
    *,
    priority: int | None = None,
    sort_order: int | None = None,
    checkpoint: dict[str, Any] | None = None,
    error: str = "",
    now: float | None = None,
) -> dict[str, Any]:
    require(isinstance(prompt_id, str) and bool(PROMPT_ID_RE.fullmatch(prompt_id)), "invalid prompt_id")
    ts = time.time() if now is None else float(now)
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM prompts WHERE prompt_id = ?", (prompt_id,)).fetchone()
        require(row is not None, "unknown prompt_id")
        cur = row["state"]
        new_state = cur
        attempts = row["attempts"]
        last_error = row["last_error"]
        new_prio = row["priority"]
        new_order = row["sort_order"]
        new_cp = row["checkpoint_json"]

        if action == "pause":
            require(cur in ("queued", "running"), "cannot pause in current state")
            new_state = "paused"
        elif action == "resume":
            require(cur == "paused", "only paused prompts can resume")
            new_state = "queued"
        elif action == "cancel":
            require(cur in ("queued", "paused", "failed"), "cannot cancel in current state")
            new_state = "canceled"
        elif action == "retry":
            require(cur in ("failed", "canceled"), "only failed or canceled prompts can retry")
            require(attempts < row["max_attempts"] or actor != "director", "max attempts reached")
            new_state = "queued"
            last_error = ""
        elif action == "reorder":
            require(cur in ("queued", "paused"), "only queued/paused prompts can reorder")
            if priority is not None:
                require(type(priority) is int and 1 <= priority <= 100, "invalid priority")
                new_prio = priority
            if sort_order is not None:
                require(type(sort_order) is int and sort_order >= 0, "invalid sort_order")
                new_order = sort_order
        elif action == "start":
            require(cur == "queued", "only queued prompts can start")
            new_state = "running"
            attempts += 1
        elif action == "checkpoint":
            require(cur == "running", "only running prompts accept checkpoints")
            require(isinstance(checkpoint, dict), "checkpoint must be dict")
            new_cp = json.dumps(checkpoint, sort_keys=True)
        elif action == "complete":
            require(cur == "running", "only running prompts can complete")
            new_state = "completed"
            if checkpoint is not None:
                new_cp = json.dumps(checkpoint, sort_keys=True)
        elif action == "fail":
            require(cur in ("running", "queued"), "cannot fail in current state")
            new_state = "failed"
            last_error = str(error)[:1000]
        else:
            raise ValueError("unknown action")

        conn.execute(
            """
            UPDATE prompts
            SET state = ?, priority = ?, sort_order = ?, attempts = ?,
                checkpoint_json = ?, last_error = ?, updated_at = ?
            WHERE prompt_id = ?
            """,
            (new_state, new_prio, new_order, attempts, new_cp, last_error, ts, prompt_id),
        )
        conn.execute(
            "INSERT INTO prompt_audit (prompt_id, actor, action, detail_json, observed_at) VALUES (?, ?, ?, ?, ?)",
            (
                prompt_id,
                actor,
                action,
                json.dumps({"from": cur, "to": new_state, "priority": new_prio}),
                ts,
            ),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM prompts WHERE prompt_id = ?", (prompt_id,)).fetchone()
    return _row_to_dict(updated)


def get_settings(db_path: str | Path) -> dict[str, Any]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    d = dict(row)
    d["autonomous_enabled"] = bool(d["autonomous_enabled"])
    d["render_paused"] = bool(d["render_paused"])
    d["allow_paid_apis"] = bool(d["allow_paid_apis"])
    return d


def update_settings(
    db_path: str | Path, actor: str, updates: dict[str, Any], *, now: float | None = None
) -> dict[str, Any]:
    require(isinstance(updates, dict), "updates must be dict")
    ts = time.time() if now is None else float(now)
    cur = get_settings(db_path)

    autonomous = updates.get("autonomous_enabled", cur["autonomous_enabled"])
    require(isinstance(autonomous, bool), "autonomous_enabled must be bool")
    paused = updates.get("render_paused", cur["render_paused"])
    require(isinstance(paused, bool), "render_paused must be bool")
    quality = updates.get("quality", cur["quality"])
    require(quality in QUALITIES, "invalid quality")
    genres = _clean_short(updates.get("preferred_genres"), cur["preferred_genres"], 200)
    daily = updates.get("daily_target", cur["daily_target"])
    require(type(daily) is int and 1 <= daily <= 24, "daily_target must be 1..24")
    max_conc = updates.get("max_concurrent", cur["max_concurrent"])
    require(type(max_conc) is int and 1 <= max_conc <= 4, "max_concurrent must be 1..4")
    min_disk = float(updates.get("min_disk_free_gb", cur["min_disk_free_gb"]))
    require(10.0 <= min_disk <= 500.0, "min_disk_free_gb must be >= 10.0")
    budget = float(updates.get("api_budget_usd", cur["api_budget_usd"]))
    require(0.0 <= budget <= 1000.0, "invalid api_budget_usd")
    allow_paid = updates.get("allow_paid_apis", cur["allow_paid_apis"])
    require(isinstance(allow_paid, bool), "allow_paid_apis must be bool")

    with connect(db_path) as conn:
        conn.execute(
            """
            UPDATE settings
            SET autonomous_enabled = ?, render_paused = ?, quality = ?,
                preferred_genres = ?, daily_target = ?, max_concurrent = ?,
                min_disk_free_gb = ?, api_budget_usd = ?, allow_paid_apis = ?,
                publishing_mode = 'manual_approval_only', updated_at = ?
            WHERE id = 1
            """,
            (
                int(autonomous),
                int(paused),
                quality,
                genres,
                daily,
                max_conc,
                min_disk,
                budget,
                int(allow_paid),
                ts,
            ),
        )
        conn.execute(
            "INSERT INTO prompt_audit (prompt_id, actor, action, detail_json, observed_at) VALUES (NULL, ?, 'settings', ?, ?)",
            (actor, json.dumps(updates, sort_keys=True), ts),
        )
        conn.commit()
    return get_settings(db_path)
