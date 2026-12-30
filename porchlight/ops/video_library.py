"""Private video library index, review ledger and authenticated Range streaming.

Indexes finished review videos from PlotRoar assembly/final output directories
under the private state root. Review actions (approve, reject, request_revision)
are strictly review-only and never trigger publishing.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

from .controller import require

REVIEW_STATES = frozenset({"pending", "approved", "rejected", "revision_requested"})
VIDEO_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,120}\Z")
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)\Z")
ASSEMBLY_DIR_RE = re.compile(r"(assembly|final)", re.IGNORECASE)
MAX_RANGE_CHUNK = 4 * 1024 * 1024  # 4 MiB per HTTP Range response

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    video_id TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    mtime REAL NOT NULL,
    sha256 TEXT NOT NULL,
    duration_s REAL,
    width INTEGER,
    height INTEGER,
    video_codec TEXT,
    audio_codec TEXT,
    metadata_json TEXT NOT NULL,
    review_state TEXT NOT NULL DEFAULT 'pending'
        CHECK(review_state IN ('pending','approved','rejected','revision_requested')),
    review_notes TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at REAL,
    indexed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS review_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL REFERENCES videos(video_id),
    actor TEXT NOT NULL,
    decision TEXT NOT NULL
        CHECK(decision IN ('pending','approved','rejected','revision_requested')),
    notes TEXT NOT NULL,
    observed_at REAL NOT NULL
);
"""


def connect(db_path: str | Path, *, read_only: bool = False) -> sqlite3.Connection:
    p = Path(db_path)
    if not read_only:
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(p), timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    else:
        conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def slugify_video_id(rel_path: str) -> str:
    stem = rel_path[:-4] if rel_path.lower().endswith(".mp4") else rel_path
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    if len(slug) > 100:
        digest = hashlib.sha256(rel_path.encode()).hexdigest()[:12]
        slug = slug[:87].rstrip("-") + "-" + digest
    return slug or "video"


def title_from_path(rel_path: str) -> str:
    name = Path(rel_path).stem
    for suffix in (
        "-Final-Private-Review",
        "-Private-Review-v1",
        "-Private-Review",
        "-Audio-Fixed-v2",
    ):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name.replace("-", " ").replace("_", " ").strip() or Path(rel_path).stem


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_mp4(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {
        "duration_s": None,
        "width": None,
        "height": None,
        "video_codec": None,
        "audio_codec": None,
    }
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            return out
        data = json.loads(proc.stdout)
        dur = data.get("format", {}).get("duration")
        if dur is not None:
            out["duration_s"] = round(float(dur), 3)
        for s in data.get("streams", []):
            ctype = s.get("codec_type")
            if ctype == "video" and out["video_codec"] is None:
                out["video_codec"] = s.get("codec_name")
                out["width"] = s.get("width")
                out["height"] = s.get("height")
            elif ctype == "audio" and out["audio_codec"] is None:
                out["audio_codec"] = s.get("codec_name")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass
    return out


def _read_small_json(path: Path, max_bytes: int = 512_000) -> Any | None:
    try:
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= max_bytes:
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return None


def collect_sidecar_metadata(video_path: Path) -> dict[str, Any]:
    """Read optional prompt, script, storyboard and QC sidecars next to a video."""
    folder = video_path.parent
    meta: dict[str, Any] = {
        "directory": folder.name,
        "prompt": None,
        "script": None,
        "storyboard": None,
        "qc_status": None,
        "qc_summary": None,
        "frame_count": None,
        "publish_allowed": False,
    }
    prod = _read_small_json(folder / "production-meta.json")
    if isinstance(prod, dict):
        meta["prompt"] = prod.get("prompt")
        meta["script"] = prod.get("script")
        meta["storyboard"] = prod.get("storyboard")
    qc = _read_small_json(folder / "qc-report.json")
    if isinstance(qc, dict):
        meta["qc_status"] = qc.get("status") or qc.get("verdict")
        meta["qc_summary"] = qc.get("summary")
    ledger = _read_small_json(folder / "verified-frame-ledger.json", max_bytes=2_000_000)
    if isinstance(ledger, dict):
        meta["frame_count"] = ledger.get("frame_count")
        if meta["qc_status"] is None and ledger.get("frame_count"):
            meta["qc_status"] = "verified-ledger"
    return meta


def discover_videos(state_dir: str | Path) -> list[Path]:
    """Find finished review MP4s under state/*assembly* and state/*final* folders."""
    root = Path(state_dir).resolve()
    if not root.is_dir():
        return []
    found: list[Path] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or entry.is_symlink():
            continue
        if not ASSEMBLY_DIR_RE.search(entry.name):
            continue
        for mp4 in sorted(entry.glob("*.mp4")):
            if mp4.is_symlink() or not mp4.is_file():
                continue
            if mp4.name.lower() == "preview.mp4":
                continue
            try:
                resolved = mp4.resolve()
                resolved.relative_to(root)
            except ValueError:
                continue
            found.append(resolved)
    return found


def sync_index(
    state_dir: str | Path, db_path: str | Path, *, now: float | None = None
) -> list[dict[str, Any]]:
    """Index finished videos under state_dir into db_path, preserving review decisions."""
    root = Path(state_dir).resolve()
    ts = time.time() if now is None else float(now)
    videos = discover_videos(root)
    with connect(db_path) as conn:
        existing = {
            row["rel_path"]: dict(row) for row in conn.execute("SELECT * FROM videos").fetchall()
        }
        seen_rel: set[str] = set()
        for path in videos:
            rel = path.relative_to(root).as_posix()
            seen_rel.add(rel)
            st = path.stat()
            prev = existing.get(rel)
            if (
                prev is not None
                and prev["size_bytes"] == st.st_size
                and abs(prev["mtime"] - st.st_mtime) < 1e-6
            ):
                continue
            vid = prev["video_id"] if prev else slugify_video_id(rel)
            digest = sha256_file(path)
            probe = probe_mp4(path)
            meta = collect_sidecar_metadata(path)
            conn.execute(
                """
                INSERT INTO videos (
                    video_id, rel_path, title, size_bytes, mtime, sha256,
                    duration_s, width, height, video_codec, audio_codec,
                    metadata_json, indexed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    title=excluded.title,
                    size_bytes=excluded.size_bytes,
                    mtime=excluded.mtime,
                    sha256=excluded.sha256,
                    duration_s=excluded.duration_s,
                    width=excluded.width,
                    height=excluded.height,
                    video_codec=excluded.video_codec,
                    audio_codec=excluded.audio_codec,
                    metadata_json=excluded.metadata_json,
                    indexed_at=excluded.indexed_at
                """,
                (
                    vid,
                    rel,
                    title_from_path(rel),
                    st.st_size,
                    st.st_mtime,
                    digest,
                    probe["duration_s"],
                    probe["width"],
                    probe["height"],
                    probe["video_codec"],
                    probe["audio_codec"],
                    json.dumps(meta, sort_keys=True),
                    ts,
                ),
            )
        conn.commit()
        rows = conn.execute("SELECT * FROM videos ORDER BY mtime DESC, video_id ASC").fetchall()
    return [_row_to_dict(r, exists=r["rel_path"] in seen_rel) for r in rows]


def _row_to_dict(row: sqlite3.Row, *, exists: bool = True) -> dict[str, Any]:
    meta = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
    return {
        "video_id": row["video_id"],
        "rel_path": row["rel_path"],
        "title": row["title"],
        "size_bytes": row["size_bytes"],
        "mtime": row["mtime"],
        "sha256": row["sha256"],
        "duration_s": row["duration_s"],
        "width": row["width"],
        "height": row["height"],
        "video_codec": row["video_codec"],
        "audio_codec": row["audio_codec"],
        "metadata": meta,
        "review_state": row["review_state"],
        "review_notes": row["review_notes"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_at": row["reviewed_at"],
        "available_on_disk": exists,
        "publish_allowed": False,
    }


def record_review(
    db_path: str | Path,
    video_id: str,
    actor: str,
    decision: str,
    notes: str = "",
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Record a review-only decision (approve, reject, revision_requested). Never publishes."""
    require(isinstance(video_id, str) and bool(VIDEO_ID_RE.fullmatch(video_id)), "invalid video_id")
    require(decision in REVIEW_STATES, "invalid review decision")
    require(isinstance(notes, str) and len(notes) <= 2000, "invalid review notes")
    require(not any(ord(c) < 32 and c not in "\n\t" for c in notes), "control chars forbidden")
    ts = time.time() if now is None else float(now)
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM videos WHERE video_id = ?", (video_id,)).fetchone()
        require(row is not None, "unknown video_id")
        conn.execute(
            """
            UPDATE videos
            SET review_state = ?, review_notes = ?, reviewed_by = ?, reviewed_at = ?
            WHERE video_id = ?
            """,
            (decision, notes.strip(), actor, ts, video_id),
        )
        conn.execute(
            """
            INSERT INTO review_audit (video_id, actor, decision, notes, observed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (video_id, actor, decision, notes.strip(), ts),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM videos WHERE video_id = ?", (video_id,)).fetchone()
    return _row_to_dict(updated)


def resolve_video_path(state_dir: str | Path, db_path: str | Path, video_id: str) -> Path | None:
    """Resolve video_id to a verified regular file strictly inside state_dir."""
    if not isinstance(video_id, str) or not VIDEO_ID_RE.fullmatch(video_id):
        return None
    root = Path(state_dir).resolve()
    with connect(db_path) as conn:
        row = conn.execute("SELECT rel_path FROM videos WHERE video_id = ?", (video_id,)).fetchone()
    if row is None:
        return None
    candidate = (root / row["rel_path"]).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    if not candidate.is_file() or candidate.is_symlink():
        return None
    return candidate


def parse_range(header: str | None, total_size: int) -> tuple[int, int] | None:
    """Parse single HTTP Range header into inclusive (start, end) byte bounds."""
    if not header or total_size <= 0:
        return None
    m = RANGE_RE.fullmatch(header.strip())
    if not m:
        raise ValueError("invalid range")
    s_raw, e_raw = m.group(1), m.group(2)
    if not s_raw and not e_raw:
        raise ValueError("empty range")
    if not s_raw:
        suffix = int(e_raw)
        if suffix <= 0:
            raise ValueError("invalid suffix range")
        start = max(0, total_size - suffix)
        end = total_size - 1
    else:
        start = int(s_raw)
        end = int(e_raw) if e_raw else min(total_size - 1, start + MAX_RANGE_CHUNK - 1)
    if start >= total_size or start > end:
        raise ValueError("unsatisfiable range")
    end = min(end, total_size - 1, start + MAX_RANGE_CHUNK - 1)
    return start, end
