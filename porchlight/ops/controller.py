"""Local, fail-closed distributed render allocation ledger.

No network, subprocess dispatch, credentials, or publishing actions. Explicit
commands write SQLite only. The native render worker remains authoritative.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import struct
import sys
import time
import uuid
import zlib
from contextlib import contextmanager
from pathlib import Path

SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
SHA256 = re.compile(r"^[a-f0-9]{64}$")
SETTINGS = {
    "blender",
    "engine",
    "width",
    "height",
    "resolution_percent",
    "fps",
    "fps_base",
    "frame_start",
    "frame_end",
    "frame_step",
    "format",
    "color_mode",
    "color_depth",
    "view_transform",
    "camera",
    "cycles_device",
    "samples",
}
ENGINES = {"CYCLES", "BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"}
PLATFORMS = {"youtube", "tiktok", "instagram"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS workers (
 name TEXT PRIMARY KEY, capabilities TEXT NOT NULL, observed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
 job_id TEXT PRIMARY KEY, manifest TEXT NOT NULL, manifest_sha TEXT NOT NULL,
 input_sha TEXT NOT NULL, required_credit REAL NOT NULL, offered_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS allocations (
 id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(job_id),
 worker TEXT NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL,
 state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN
 ('queued','leased','running','uncertain','validated','failed','not_started')),
 attempt INTEGER NOT NULL DEFAULT 0, token TEXT UNIQUE, expires_at REAL,
 started_at REAL, updated_at REAL NOT NULL, receipt TEXT, receipt_sha TEXT,
 artifact_path TEXT, evidence TEXT, external_execution_id TEXT,
 UNIQUE(job_id, first, last), UNIQUE(worker, external_execution_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_per_worker
 ON allocations(worker) WHERE state IN ('leased','running','uncertain');
CREATE TABLE IF NOT EXISTS executions (
 worker TEXT NOT NULL, external_execution_id TEXT NOT NULL,
 allocation_id INTEGER NOT NULL REFERENCES allocations(id), attempt INTEGER NOT NULL,
 observed_at REAL NOT NULL, PRIMARY KEY(worker, external_execution_id)
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, allocation_id INTEGER REFERENCES allocations(id),
 event TEXT NOT NULL, detail TEXT NOT NULL, observed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS publications (
 id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(job_id),
 platform TEXT NOT NULL, content_sha TEXT NOT NULL, approval TEXT NOT NULL,
 token TEXT NOT NULL UNIQUE, state TEXT NOT NULL DEFAULT 'reserved'
 CHECK(state IN ('reserved','confirmed')), external_id TEXT, external_url TEXT,
 created_at REAL NOT NULL, confirmed_at REAL,
 UNIQUE(platform, content_sha), UNIQUE(platform, job_id), UNIQUE(platform, external_id)
);
"""


class ControllerError(ValueError):
    """Invalid input, unsafe state change, or missing evidence."""


def require(condition, message):
    if not condition:
        raise ControllerError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def content_sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def file_sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_png(path, width, height, settings):
    """Check CRC, exact dimensions, and decompressed scanline payload locally."""
    channels = {"BW": (0, 1), "RGB": (2, 3), "RGBA": (6, 4)}
    require(
        settings["color_mode"] in channels and settings["color_depth"] in ("8", "16"),
        "unsupported native PNG color mode/depth",
    )
    color_type, components = channels[settings["color_mode"]]
    depth = int(settings["color_depth"])
    rowbytes = width * components * (depth // 8) + 1
    expected = rowbytes * height
    require(expected <= 256 * 1024 * 1024, "decoded image exceeds safety limit")
    data = bytearray()
    decoder = zlib.decompressobj()
    ihdr = idat = ended = False
    with path.open("rb") as f:
        require(f.read(8) == b"\x89PNG\r\n\x1a\n", "invalid PNG signature")
        while not ended:
            header = f.read(8)
            require(len(header) == 8, "truncated PNG chunk header")
            size, kind = struct.unpack(">I4s", header)
            require(size <= 64 * 1024 * 1024, "oversized PNG chunk")
            payload, crc = f.read(size), f.read(4)
            require(len(payload) == size and len(crc) == 4, "truncated PNG chunk")
            require(
                zlib.crc32(kind + payload) & 0xFFFFFFFF == struct.unpack(">I", crc)[0],
                "PNG CRC mismatch",
            )
            if not ihdr:
                require(kind == b"IHDR" and size == 13, "PNG must start with IHDR")
                actual = struct.unpack(">IIBBBBB", payload)
                require(
                    actual == (width, height, depth, color_type, 0, 0, 0),
                    "PNG dimensions/color settings or interlace mismatch",
                )
                ihdr = True
            elif kind == b"IDAT":
                idat = True
                try:
                    data.extend(decoder.decompress(payload, expected - len(data) + 1))
                except zlib.error as exc:
                    raise ControllerError("PNG zlib payload invalid") from exc
                require(
                    len(data) <= expected and not decoder.unconsumed_tail and not decoder.unused_data,
                    "PNG decompressed data exceeds expected bounds",
                )
            elif kind == b"IEND":
                require(
                    size == 0 and idat and decoder.eof and len(data) == expected,
                    "PNG decompressed scanlines incomplete",
                )
                require(not f.read(1), "trailing PNG data")
                ended = True
            elif kind == b"IHDR":
                raise ControllerError("duplicate PNG IHDR")
    require(all(data[i] <= 4 for i in range(0, len(data), rowbytes)), "invalid PNG row filter")


def finite_number(x):
    return type(x) in (int, float) and math.isfinite(x)


def validate_manifest(m):
    require(
        isinstance(m, dict) and set(m) == {"schema", "job_id", "input_sha256", "settings", "segments"},
        "native manifest must have exact schema-1 keys",
    )
    require(type(m["schema"]) is int and m["schema"] == 1, "unsupported schema")
    require(isinstance(m["job_id"], str) and SAFE.fullmatch(m["job_id"]), "invalid job_id")
    require(
        isinstance(m["input_sha256"], str) and SHA256.fullmatch(m["input_sha256"]),
        "invalid input SHA256",
    )
    s = m["settings"]
    require(isinstance(s, dict) and set(s) == SETTINGS, "settings key mismatch")
    require(isinstance(s["blender"], str) and s["blender"], "Blender version required")
    require(s["engine"] in ENGINES and s["format"] == "PNG", "unsupported render format")
    require(
        type(s["frame_step"]) is int
        and s["frame_step"] == 1
        and isinstance(s["camera"], str)
        and s["camera"],
        "noncontiguous scene or no camera",
    )
    require(
        all(
            type(s[k]) is int and s[k] > 0
            for k in ("width", "height", "resolution_percent", "fps", "frame_start", "frame_end")
        ),
        "invalid dimensions, fps or scene frame range",
    )
    require(
        finite_number(s["fps_base"])
        and s["fps_base"] > 0
        and s["frame_start"] <= s["frame_end"] <= 9999,
        "invalid frame range/fps_base",
    )
    require(
        s["width"] * s["resolution_percent"] // 100 > 0
        and s["height"] * s["resolution_percent"] // 100 > 0,
        "zero rendered dimensions",
    )
    require(isinstance(m["segments"], list) and m["segments"], "missing segments")
    ranges = []
    for segment in m["segments"]:
        require(isinstance(segment, dict) and set(segment) == {"worker", "start", "end"}, "bad segment")
        name, first, last = segment["worker"], segment["start"], segment["end"]
        require(isinstance(name, str) and SAFE.fullmatch(name), "invalid worker")
        require(
            type(first) is int
            and type(last) is int
            and s["frame_start"] <= first <= last <= s["frame_end"],
            "segment outside scene",
        )
        ranges.append((first, last, name))
    ranges.sort()
    require(all(a[1] < b[0] for a, b in zip(ranges, ranges[1:])), "overlapping allocations")
    canonical(m)  # reject NaN and non-JSON data before accepting
    return ranges


CAPS = {
    "blender_versions",
    "engines",
    "ready",
    "requires_temperature",
    "temperature_c",
    "max_start_temperature_c",
    "budget_mode",
    "credit_remaining",
    "min_credit_headroom",
}


def validate_capabilities(name, c):
    require(isinstance(name, str) and SAFE.fullmatch(name), "invalid worker name")
    require(isinstance(c, dict) and set(c) == CAPS, "worker capability keys mismatch")
    for k in ("blender_versions", "engines"):
        require(
            isinstance(c[k], list) and c[k] and all(isinstance(v, str) and v for v in c[k]),
            f"{k} must be nonempty",
        )
    require(set(c["engines"]) <= ENGINES, "unknown render engine")
    require(
        type(c["ready"]) is bool and type(c["requires_temperature"]) is bool,
        "ready and requires_temperature must be booleans",
    )
    require(
        c["temperature_c"] is None
        or (finite_number(c["temperature_c"]) and -30 <= c["temperature_c"] <= 180),
        "invalid temperature",
    )
    require(
        c["max_start_temperature_c"] is None
        or (finite_number(c["max_start_temperature_c"]) and 40 <= c["max_start_temperature_c"] <= 80),
        "invalid temperature limit",
    )
    if c["requires_temperature"]:
        require(c["max_start_temperature_c"] is not None, "temperature limit required")
    if name == "ps4":
        require(
            c["requires_temperature"] and c["max_start_temperature_c"] <= 71,
            "PS4 must report temperature and use a start threshold <=71 C",
        )
    if name == "dell":
        require(
            c["requires_temperature"] and c["max_start_temperature_c"] <= 64.001,
            "Dell must report temperature and use a start threshold <=64 C",
        )
        require(c["budget_mode"] == "local", "Dell must use local budget mode")
    require(c["budget_mode"] in {"local", "credits"}, "invalid budget mode")
    require(
        c["credit_remaining"] is None
        or (finite_number(c["credit_remaining"]) and c["credit_remaining"] >= 0),
        "invalid credit headroom",
    )
    require(
        finite_number(c["min_credit_headroom"]) and c["min_credit_headroom"] >= 0,
        "invalid required headroom",
    )
    if c["budget_mode"] == "local":
        require(
            c["credit_remaining"] is None and c["min_credit_headroom"] == 0,
            "local worker must not imply a credit balance",
        )
    canonical(c)
    return c


def dispatch_argv(claim, manifest_path, blend_path, output_root):
    """Construct a native-worker argv; adapter must copy and verify files first."""
    require(isinstance(claim, dict) and claim.get("claimed") is True, "active claim required")
    manifest = claim.get("manifest")
    ranges = validate_manifest(manifest)
    worker, first, last = claim.get("worker"), claim.get("first"), claim.get("last")
    require(
        (first, last, worker) in ranges
        and claim.get("job_id") == manifest["job_id"]
        and claim.get("manifest_sha256") == content_sha(manifest),
        "claim/manifest mismatch",
    )
    require(
        isinstance(claim.get("token"), str) and re.fullmatch(r"[a-f0-9]{32}", claim["token"]),
        "invalid claim lease",
    )

    def remote_path(value, suffix=None):
        require(isinstance(value, (str, Path)), "remote path required")
        value = str(value)
        parts = value.split("/")
        require(
            value.startswith("/")
            and ".." not in parts
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value),
            "unsafe remote path",
        )
        require(suffix is None or value.lower().endswith(suffix), "unexpected file suffix")
        return value

    argv = [
        "/usr/local/bin/plotroar-render-worker",
        "--manifest",
        remote_path(manifest_path, ".json"),
        "--blend",
        remote_path(blend_path, ".blend"),
        "--worker",
        worker,
        "--first",
        str(first),
        "--last",
        str(last),
        "--root",
        remote_path(output_root),
    ]
    if worker == "ps4":
        argv += ["--thermal-limit", "78"]
    if worker == "dell":
        argv += ["--thermal-limit", "70"]
    return argv


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Controller:
    def __init__(self, database, clock=time.time, read_only=False):
        self.path = Path(database).resolve()
        self.clock = clock
        self.read_only = read_only
        require(self.path.is_file(), "database missing: initialize explicitly")
        mode = "ro" if read_only else "rw"
        self.conn = sqlite3.connect(
            self.path.as_uri() + "?mode=" + mode, uri=True, timeout=10, isolation_level=None
        )
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=10000")
        require(
            self.conn.execute("PRAGMA user_version").fetchone()[0] == 1,
            "not a schema-1 controller database",
        )
        if not read_only:
            self.conn.execute("PRAGMA synchronous=FULL")

    @classmethod
    def init(cls, database):
        path = Path(database).resolve()
        require(path.parent.is_dir(), "database parent must already exist")
        created = False
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            created = True
        require(path.is_file(), "database path must be a regular file")
        conn = sqlite3.connect(path, timeout=10)
        try:
            require(
                created or conn.execute("PRAGMA user_version").fetchone()[0] == 1,
                "refusing to initialize an unrelated existing SQLite file",
            )
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(SCHEMA)
            conn.execute("PRAGMA user_version=1")
            conn.commit()
        finally:
            conn.close()
        return {"database": str(path), "created": created}

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @contextmanager
    def transaction(self):
        require(not self.read_only, "read-only controller")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.rollback()
            raise
        else:
            self.conn.commit()

    def event(self, allocation, event, detail=""):
        self.conn.execute(
            "INSERT INTO events(allocation_id,event,detail,observed_at) VALUES(?,?,?,?)",
            (allocation, event, detail, self.clock()),
        )

    def register(self, name, capabilities):
        validate_capabilities(name, capabilities)
        with self.transaction():
            self.conn.execute(
                "INSERT INTO workers(name,capabilities,observed_at) VALUES(?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET capabilities=excluded.capabilities,"
                "observed_at=excluded.observed_at",
                (name, canonical(capabilities).decode(), self.clock()),
            )
        return {"worker": name, "observed_at": self.clock()}

    def offer(self, manifest, required_credit=0):
        ranges = validate_manifest(manifest)
        require(finite_number(required_credit) and required_credit >= 0, "invalid required credit")
        job_id = manifest["job_id"]
        digest = content_sha(manifest)
        with self.transaction():
            old = self.conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if old:
                require(
                    old["manifest_sha"] == digest and old["required_credit"] == required_credit,
                    "job_id already offered with different immutable manifest or credit requirement",
                )
            else:
                self.conn.execute(
                    "INSERT INTO jobs VALUES(?,?,?,?,?,?)",
                    (
                        job_id,
                        canonical(manifest).decode(),
                        digest,
                        manifest["input_sha256"],
                        required_credit,
                        self.clock(),
                    ),
                )
                for first, last, name in ranges:
                    conflict = self.conn.execute(
                        "SELECT a.job_id,a.first,a.last FROM allocations a JOIN jobs j USING(job_id) "
                        "WHERE j.input_sha=? AND a.job_id<>? AND a.first<=? AND a.last>=? LIMIT 1",
                        (manifest["input_sha256"], job_id, last, first),
                    ).fetchone()
                    require(
                        conflict is None,
                        f"same source SHA and overlapping range already offered: {dict(conflict) if conflict else ''}",
                    )
                    self.conn.execute(
                        "INSERT INTO allocations(job_id,worker,first,last,updated_at) VALUES(?,?,?,?,?)",
                        (job_id, name, first, last, self.clock()),
                    )
        return {
            "job_id": job_id,
            "manifest_sha256": digest,
            "allocations": len(ranges),
            "already_offered": bool(old),
        }

    def expire(self, now):
        # Even an unstarted lease may have been sent to the remote server before
        # acknowledgement. Never auto-requeue on mere lease expiration.
        stale = list(
            self.conn.execute(
                "SELECT id FROM allocations WHERE state IN ('leased','running') AND expires_at<=?",
                (now,),
            )
        )
        for row in stale:
            self.conn.execute(
                "UPDATE allocations SET state='uncertain',updated_at=? WHERE id=?", (now, row["id"])
            )
            self.event(row["id"], "lease_expired", "requires explicit remote reconciliation")
        return len(stale)

    def _eligibility(self, worker, settings, required_credit, now, telemetry_max_age):
        if worker is None:
            return "unregistered_worker"
        c = json.loads(worker["capabilities"])
        if now - worker["observed_at"] > telemetry_max_age:
            return "stale_telemetry"
        if not c["ready"]:
            return "worker_not_ready"
        if settings["engine"] not in c["engines"] or settings["blender"] not in c["blender_versions"]:
            return "renderer_unsupported"
        if c["requires_temperature"] and (
            c["temperature_c"] is None or c["temperature_c"] >= c["max_start_temperature_c"]
        ):
            return "thermal_headroom_unknown_or_insufficient"
        if c["budget_mode"] == "credits" and (
            c["credit_remaining"] is None
            or c["credit_remaining"] < c["min_credit_headroom"] + required_credit
        ):
            return "credit_headroom_unknown_or_insufficient"
        return None

    def claim(self, worker_name, ttl=120, telemetry_max_age=60):
        require(isinstance(worker_name, str) and SAFE.fullmatch(worker_name), "invalid worker")
        require(type(ttl) is int and 10 <= ttl <= 3600, "TTL outside 10..3600 seconds")
        require(
            type(telemetry_max_age) is int and 1 <= telemetry_max_age <= 600,
            "telemetry TTL outside 1..600 seconds",
        )
        now = self.clock()
        with self.transaction():
            self.expire(now)
            busy = self.conn.execute(
                "SELECT state FROM allocations WHERE worker=? AND state IN ('leased','running','uncertain')",
                (worker_name,),
            ).fetchone()
            if busy:
                return {"claimed": False, "reason": "worker_" + busy["state"]}
            worker = self.conn.execute("SELECT * FROM workers WHERE name=?", (worker_name,)).fetchone()
            rows = list(
                self.conn.execute(
                    "SELECT a.*,j.manifest,j.manifest_sha,j.required_credit FROM allocations a "
                    "JOIN jobs j USING(job_id) WHERE a.worker=? AND a.state='queued' ORDER BY a.id",
                    (worker_name,),
                )
            )
            reasons = []
            for row in rows:
                manifest = json.loads(row["manifest"])
                reason = self._eligibility(
                    worker, manifest["settings"], row["required_credit"], now, telemetry_max_age
                )
                if reason:
                    reasons.append(reason)
                    continue
                token = uuid.uuid4().hex
                self.conn.execute(
                    "UPDATE allocations SET state='leased',attempt=attempt+1,token=?,expires_at=?,"
                    "started_at=NULL,updated_at=? WHERE id=? AND state='queued'",
                    (token, now + ttl, now, row["id"]),
                )
                self.event(row["id"], "claimed")
                return {
                    "claimed": True,
                    "allocation": row["id"],
                    "worker": worker_name,
                    "job_id": row["job_id"],
                    "first": row["first"],
                    "last": row["last"],
                    "attempt": row["attempt"] + 1,
                    "token": token,
                    "expires_at": now + ttl,
                    "manifest_sha256": row["manifest_sha"],
                    "manifest": manifest,
                }
            return {"claimed": False, "reason": reasons[0] if reasons else "no_queued_allocation"}

    def _token_row(self, token):
        require(isinstance(token, str) and re.fullmatch(r"[a-f0-9]{32}", token), "invalid lease token")
        row = self.conn.execute(
            "SELECT a.*,j.manifest,j.manifest_sha,j.input_sha FROM allocations a "
            "JOIN jobs j USING(job_id) WHERE a.token=?",
            (token,),
        ).fetchone()
        require(row is not None, "lease token not found")
        return row

    def _bind_execution(self, row, execution_id):
        existing = self.conn.execute(
            "SELECT allocation_id,attempt FROM executions WHERE worker=? AND external_execution_id=?",
            (row["worker"], execution_id),
        ).fetchone()
        if existing:
            require(
                existing["allocation_id"] == row["id"] and existing["attempt"] == row["attempt"],
                "external execution id already used by another allocation/attempt",
            )
        else:
            self.conn.execute(
                "INSERT INTO executions VALUES(?,?,?,?,?)",
                (row["worker"], execution_id, row["id"], row["attempt"], self.clock()),
            )

    def heartbeat(self, token, ttl=120, started=False, telemetry=None, external_execution_id=None):
        require(type(ttl) is int and 10 <= ttl <= 3600, "TTL outside 10..3600 seconds")
        now = self.clock()
        with self.transaction():
            row = self._token_row(token)
            require(
                row["state"] in ("leased", "running") and row["expires_at"] > now,
                "expired or non-active lease; reconcile, never redispatch",
            )
            if telemetry is not None:
                require(
                    isinstance(telemetry, dict)
                    and set(telemetry) <= {"temperature_c", "credit_remaining", "ready"},
                    "invalid telemetry patch",
                )
                worker = self.conn.execute(
                    "SELECT capabilities FROM workers WHERE name=?", (row["worker"],)
                ).fetchone()
                require(worker is not None, "unregistered worker")
                c = json.loads(worker["capabilities"])
                c.update(telemetry)
                validate_capabilities(row["worker"], c)
                self.conn.execute(
                    "UPDATE workers SET capabilities=?,observed_at=? WHERE name=?",
                    (canonical(c).decode(), now, row["worker"]),
                )
            if external_execution_id is not None:
                require(
                    isinstance(external_execution_id, str)
                    and external_execution_id.strip()
                    and len(external_execution_id) <= 256,
                    "invalid external execution id",
                )
                require(
                    row["external_execution_id"] in (None, external_execution_id),
                    "external execution id cannot change",
                )
                try:
                    self._bind_execution(row, external_execution_id)
                    self.conn.execute(
                        "UPDATE allocations SET external_execution_id=? WHERE id=?",
                        (external_execution_id, row["id"]),
                    )
                except sqlite3.IntegrityError as exc:
                    raise ControllerError("external execution id already bound") from exc
            running = started or external_execution_id is not None or row["state"] == "running"
            self.conn.execute(
                "UPDATE allocations SET state=?,expires_at=?,started_at=?,updated_at=? WHERE id=?",
                (
                    "running" if running else "leased",
                    now + ttl,
                    (now if row["started_at"] is None else row["started_at"]) if running else None,
                    now,
                    row["id"],
                ),
            )
            self.event(row["id"], "heartbeat_started" if running else "heartbeat")
        return {
            "allocation": row["id"],
            "state": "running" if running else "leased",
            "expires_at": now + ttl,
        }

    @staticmethod
    def _verify_receipt(row, receipt, artifact_dir):
        m = json.loads(row["manifest"])
        s = m["settings"]
        required_equal = {
            "schema": 1,
            "job_id": row["job_id"],
            "worker": row["worker"],
            "manifest_sha256": row["manifest_sha"],
            "input_sha256": row["input_sha"],
            "settings": s,
            "frame_start": row["first"],
            "frame_end": row["last"],
            "state": "validated",
            "frames_present": row["last"] - row["first"] + 1,
        }
        require(
            isinstance(receipt, dict) and all(receipt.get(k) == v for k, v in required_equal.items()),
            "receipt identity/state mismatch",
        )
        require(isinstance(receipt.get("host"), str) and receipt["host"], "worker host missing")
        if row["worker"] == "ps4":
            require(receipt["host"] == "plotroar-ps4", "PS4 receipt host mismatch")
        info = receipt.get("ffprobe")
        width = s["width"] * s["resolution_percent"] // 100
        height = s["height"] * s["resolution_percent"] // 100
        count = row["last"] - row["first"] + 1
        require(
            isinstance(info, dict)
            and info.get("codec_name") == "png"
            and info.get("width") == width
            and info.get("height") == height
            and str(info.get("nb_read_frames")) == str(count),
            "ffprobe receipt mismatch",
        )
        outputs = receipt.get("outputs")
        require(isinstance(outputs, list) and len(outputs) == count, "incomplete output list")
        path = Path(artifact_dir)
        require(path.is_dir() and not path.is_symlink(), "local imported artifact directory required")
        path = path.resolve()
        names = {f"frame_{n:04d}.png" for n in range(row["first"], row["last"] + 1)}
        require(
            {p.name for p in path.glob("frame_*.png")} == names, "unexpected or missing frame files"
        )
        seen = set()
        for out in outputs:
            require(
                isinstance(out, dict) and set(("frame", "name", "bytes", "sha256")) <= out.keys(),
                "invalid frame receipt",
            )
            n = out["frame"]
            require(
                type(n) is int and row["first"] <= n <= row["last"] and n not in seen,
                "duplicate or out-of-range frame",
            )
            seen.add(n)
            name = f"frame_{n:04d}.png"
            require(out["name"] == name, "unexpected output name")
            require(
                isinstance(out["sha256"], str)
                and SHA256.fullmatch(out["sha256"])
                and type(out["bytes"]) is int
                and out["bytes"] > 24,
                "invalid output hash/size",
            )
            f = path / name
            require(
                f.is_file() and not f.is_symlink() and f.stat().st_size == out["bytes"],
                "artifact file/size mismatch",
            )
            with f.open("rb") as stream:
                h = stream.read(24)
            require(
                len(h) == 24
                and h[:8] == b"\x89PNG\r\n\x1a\n"
                and h[8:16] == b"\x00\x00\x00\rIHDR"
                and struct.unpack(">II", h[16:24]) == (width, height),
                "PNG signature/dimension mismatch",
            )
            require(file_sha(f) == out["sha256"], "imported output SHA256 mismatch")
            validate_png(f, width, height, s)
        return str(path), content_sha(receipt)

    def complete(self, token, receipt, artifact_dir, reconciled=False, evidence=None):
        # Copying files and independent decode occurs in the transport adapter
        # before calling complete. Local SHA/IHDR checks happen before commit.
        with self.transaction():
            row = self._token_row(token)
            now = self.clock()
            if row["state"] == "validated":
                require(
                    content_sha(receipt) == row["receipt_sha"],
                    "different receipt for completed allocation",
                )
                return {"allocation": row["id"], "state": "validated", "already_complete": True}
            if reconciled:
                require(
                    row["state"] in ("uncertain", "leased", "running")
                    and (row["state"] == "uncertain" or row["expires_at"] <= now),
                    "reconciled completion requires stale or uncertain lease",
                )
                require(
                    isinstance(evidence, str) and evidence.strip(), "reconciliation evidence required"
                )
            else:
                require(
                    row["state"] in ("leased", "running") and row["expires_at"] > now,
                    "inactive or expired lease; use reconciliation",
                )
            path, digest = self._verify_receipt(row, receipt, artifact_dir)
            self.conn.execute(
                "UPDATE allocations SET state='validated',receipt=?,receipt_sha=?,artifact_path=?,"
                "expires_at=NULL,evidence=?,updated_at=? WHERE id=?",
                (canonical(receipt).decode(), digest, path, evidence, now, row["id"]),
            )
            self.event(
                row["id"], "reconciled_validated" if reconciled else "validated", evidence or digest
            )
            return {
                "allocation": row["id"],
                "state": "validated",
                "receipt_sha256": digest,
                "already_complete": False,
            }

    def reconcile(self, token, outcome, evidence, receipt=None, artifact_dir=None):
        require(outcome in {"not_started", "failed", "validated", "unknown"}, "invalid outcome")
        require(
            isinstance(evidence, str) and evidence.strip(), "authoritative operator evidence required"
        )
        if outcome == "validated":
            require(
                receipt is not None and artifact_dir is not None,
                "completion reconciliation requires receipt and imported artifacts",
            )
            return self.complete(token, receipt, artifact_dir, reconciled=True, evidence=evidence)
        with self.transaction():
            row = self._token_row(token)
            require(
                row["state"] in ("leased", "running", "uncertain"),
                "allocation cannot be reconciled from current state",
            )
            if outcome == "not_started":
                require(row["started_at"] is None, "known-started job cannot be marked unstarted")
            if outcome == "unknown":
                state = "uncertain"
            else:
                state = outcome
            self.conn.execute(
                "UPDATE allocations SET state=?,expires_at=NULL,evidence=?,updated_at=? WHERE id=?",
                (state, evidence, self.clock(), row["id"]),
            )
            self.event(row["id"], "reconciled_" + state, evidence)
            return {"allocation": row["id"], "state": state}

    def adopt_completed(
        self, job_id, worker, first, last, receipt, artifact_dir, external_execution_id, evidence
    ):
        """Import independently verified historical work without a fabricated lease."""
        require(
            isinstance(external_execution_id, str)
            and external_execution_id.strip()
            and len(external_execution_id) <= 256,
            "verified external execution ID required",
        )
        require(isinstance(evidence, str) and evidence.strip(), "operator evidence required")
        with self.transaction():
            row = self.conn.execute(
                "SELECT a.*,j.manifest,j.manifest_sha,j.input_sha FROM allocations a "
                "JOIN jobs j USING(job_id) WHERE a.job_id=? AND a.worker=? AND a.first=? AND a.last=?",
                (job_id, worker, first, last),
            ).fetchone()
            require(row is not None, "no exact offered allocation")
            require(
                row["state"] == "queued" and row["attempt"] == 0,
                "only untouched offered allocations may adopt historical receipts",
            )
            path, digest = self._verify_receipt(row, receipt, artifact_dir)
            try:
                self._bind_execution(row, external_execution_id)
                self.conn.execute(
                    "UPDATE allocations SET state='validated',receipt=?,receipt_sha=?,artifact_path=?,"
                    "external_execution_id=?,evidence=?,updated_at=? WHERE id=?",
                    (
                        canonical(receipt).decode(),
                        digest,
                        path,
                        external_execution_id,
                        evidence,
                        self.clock(),
                        row["id"],
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ControllerError("external execution id already bound") from exc
            self.event(row["id"], "adopted_verified_receipt", evidence)
            return {"allocation": row["id"], "state": "validated", "receipt_sha256": digest}

    def retry(self, allocation, evidence):
        require(type(allocation) is int and allocation > 0, "allocation required")
        require(isinstance(evidence, str) and evidence.strip(), "retry evidence required")
        with self.transaction():
            row = self.conn.execute("SELECT * FROM allocations WHERE id=?", (allocation,)).fetchone()
            require(
                row is not None and row["state"] in ("failed", "not_started"),
                "only reconciled failed or confirmed unstarted allocations can retry",
            )
            # A native failed render folder is intentionally immutable. Adapter
            # must isolate/archive it under a unique attempt root, never overwrite.
            self.conn.execute(
                "UPDATE allocations SET state='queued',token=NULL,expires_at=NULL,started_at=NULL,"
                "evidence=?,external_execution_id=NULL,updated_at=? WHERE id=?",
                (evidence, self.clock(), allocation),
            )
            self.event(
                allocation,
                "retry_queued",
                evidence
                + (
                    "; prior execution: " + row["external_execution_id"]
                    if row["external_execution_id"]
                    else ""
                ),
            )
        return {"allocation": allocation, "state": "queued", "next_attempt": row["attempt"] + 1}

    def reserve_publish(self, job_id, platform, master_sha, approval):
        require(
            platform in PLATFORMS and isinstance(master_sha, str) and SHA256.fullmatch(master_sha),
            "invalid platform/master SHA",
        )
        require(
            isinstance(approval, str) and approval.strip(),
            "explicit creator approval reference required",
        )
        with self.transaction():
            job = self.conn.execute("SELECT manifest FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            require(job is not None, "unknown job")
            m = json.loads(job["manifest"])
            rows = list(
                self.conn.execute(
                    "SELECT first,last,state FROM allocations WHERE job_id=? ORDER BY first", (job_id,)
                )
            )
            require(rows and all(r["state"] == "validated" for r in rows), "job incomplete")
            require(
                rows[0]["first"] == m["settings"]["frame_start"]
                and rows[-1]["last"] == m["settings"]["frame_end"]
                and all(a["last"] + 1 == b["first"] for a, b in zip(rows, rows[1:])),
                "partial/revision manifest cannot directly reserve publication",
            )
            existing = self.conn.execute(
                "SELECT id,state FROM publications WHERE platform=? AND (content_sha=? OR job_id=?)",
                (platform, master_sha, job_id),
            ).fetchone()
            require(
                existing is None,
                "publication already reserved/confirmed; verify platform, never resend",
            )
            token = uuid.uuid4().hex
            self.conn.execute(
                "INSERT INTO publications(job_id,platform,content_sha,approval,token,created_at) VALUES(?,?,?,?,?,?)",
                (job_id, platform, master_sha, approval, token, self.clock()),
            )
        return {"state": "reserved", "token": token, "note": "ledger only; no publication performed"}

    def confirm_publish(self, token, external_id, external_url):
        require(
            isinstance(external_id, str) and external_id.strip() and len(external_id) <= 256,
            "verified platform ID required",
        )
        require(
            isinstance(external_url, str) and external_url.startswith("https://"),
            "verified platform URL required",
        )
        with self.transaction():
            row = self.conn.execute("SELECT * FROM publications WHERE token=?", (token,)).fetchone()
            require(
                row is not None and row["state"] == "reserved", "no pending publication reservation"
            )
            try:
                self.conn.execute(
                    "UPDATE publications SET state='confirmed',external_id=?,external_url=?,confirmed_at=? WHERE id=?",
                    (external_id, external_url, self.clock(), row["id"]),
                )
            except sqlite3.IntegrityError as e:
                raise ControllerError("platform ID already confirmed") from e
        return {"state": "confirmed", "platform": row["platform"], "external_id": external_id}

    def list(self):
        now = self.clock()
        workers = [
            {
                "name": r["name"],
                "observed_at": r["observed_at"],
                "capabilities": json.loads(r["capabilities"]),
            }
            for r in self.conn.execute("SELECT * FROM workers ORDER BY name")
        ]
        allocations = []
        for r in self.conn.execute(
            "SELECT id,job_id,worker,first,last,state,attempt,expires_at,started_at,"
            "updated_at,receipt_sha,evidence,external_execution_id FROM allocations ORDER BY id"
        ):
            x = dict(r)
            x["effective_state"] = (
                "uncertain"
                if x["state"] in ("leased", "running") and x["expires_at"] <= now
                else x["state"]
            )
            allocations.append(x)
        publications = [
            dict(r)
            for r in self.conn.execute(
                "SELECT id,job_id,platform,content_sha,state,external_id,external_url,created_at,confirmed_at "
                "FROM publications ORDER BY id"
            )
        ]
        jobs = [
            dict(r)
            for r in self.conn.execute(
                "SELECT job_id,manifest_sha,input_sha,required_credit,offered_at FROM jobs ORDER BY job_id"
            )
        ]
        executions = [
            dict(r)
            for r in self.conn.execute(
                "SELECT worker,external_execution_id,allocation_id,attempt,observed_at FROM executions "
                "ORDER BY observed_at,worker,external_execution_id"
            )
        ]
        return {
            "schema": 1,
            "generated_at": now,
            "workers": workers,
            "jobs": jobs,
            "allocations": allocations,
            "executions": executions,
            "publications": publications,
        }

    status = list


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True, help="private SQLite ledger path")
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("init")
    actions.add_parser("list")
    actions.add_parser("status")
    x = actions.add_parser("register")
    x.add_argument("--worker", required=True)
    x.add_argument("--capabilities", required=True)
    x = actions.add_parser("offer")
    x.add_argument("--manifest", required=True)
    x.add_argument("--required-credit", type=float, default=0)
    x = actions.add_parser("claim")
    x.add_argument("--worker", required=True)
    x.add_argument("--ttl", type=int, default=120)
    x.add_argument("--telemetry-max-age", type=int, default=60)
    x = actions.add_parser("heartbeat")
    x.add_argument("--token", required=True)
    x.add_argument("--ttl", type=int, default=120)
    x.add_argument("--started", action="store_true")
    x.add_argument("--telemetry")
    x.add_argument("--external-execution-id")
    x = actions.add_parser("complete")
    x.add_argument("--token", required=True)
    x.add_argument("--receipt", required=True)
    x.add_argument("--artifact-dir", required=True)
    x = actions.add_parser("reconcile")
    x.add_argument("--token", required=True)
    x.add_argument(
        "--outcome", choices=["failed", "not_started", "unknown", "validated"], required=True
    )
    x.add_argument("--evidence", required=True)
    x.add_argument("--receipt")
    x.add_argument("--artifact-dir")
    x = actions.add_parser("adopt-completed")
    x.add_argument("--job-id", required=True)
    x.add_argument("--worker", required=True)
    x.add_argument("--first", required=True, type=int)
    x.add_argument("--last", required=True, type=int)
    x.add_argument("--receipt", required=True)
    x.add_argument("--artifact-dir", required=True)
    x.add_argument("--external-execution-id", required=True)
    x.add_argument("--evidence", required=True)
    x = actions.add_parser("retry")
    x.add_argument("--allocation", required=True, type=int)
    x.add_argument("--evidence", required=True)
    x = actions.add_parser("reserve-publish")
    x.add_argument("--job-id", required=True)
    x.add_argument("--platform", required=True, choices=sorted(PLATFORMS))
    x.add_argument("--master-sha", required=True)
    x.add_argument("--approval", required=True)
    x = actions.add_parser("confirm-publish")
    x.add_argument("--token", required=True)
    x.add_argument("--external-id", required=True)
    x.add_argument("--external-url", required=True)
    a = p.parse_args(argv)
    try:
        if a.action == "init":
            result = Controller.init(a.db)
        else:
            with Controller(a.db, read_only=a.action in ("list", "status")) as c:
                if a.action in ("list", "status"):
                    result = c.list()
                elif a.action == "register":
                    result = c.register(a.worker, read_json(a.capabilities))
                elif a.action == "offer":
                    result = c.offer(read_json(a.manifest), a.required_credit)
                elif a.action == "claim":
                    result = c.claim(a.worker, a.ttl, a.telemetry_max_age)
                elif a.action == "heartbeat":
                    result = c.heartbeat(
                        a.token,
                        a.ttl,
                        a.started,
                        read_json(a.telemetry) if a.telemetry else None,
                        a.external_execution_id,
                    )
                elif a.action == "complete":
                    result = c.complete(a.token, read_json(a.receipt), a.artifact_dir)
                elif a.action == "reconcile":
                    result = c.reconcile(
                        a.token,
                        a.outcome,
                        a.evidence,
                        read_json(a.receipt) if a.receipt else None,
                        a.artifact_dir,
                    )
                elif a.action == "adopt-completed":
                    result = c.adopt_completed(
                        a.job_id,
                        a.worker,
                        a.first,
                        a.last,
                        read_json(a.receipt),
                        a.artifact_dir,
                        a.external_execution_id,
                        a.evidence,
                    )
                elif a.action == "retry":
                    result = c.retry(a.allocation, a.evidence)
                elif a.action == "reserve-publish":
                    result = c.reserve_publish(a.job_id, a.platform, a.master_sha, a.approval)
                else:
                    result = c.confirm_publish(a.token, a.external_id, a.external_url)
        print(json.dumps(result, indent=2, sort_keys=True))
    except (ControllerError, OSError, sqlite3.Error, ValueError, TypeError) as e:
        print("ERROR:", e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
