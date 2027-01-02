"""Private revisioned operator controls; no renderer or publishing side effects."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import secrets
import sqlite3
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .controller import content_sha, require

WORKERS = ("ps4", "vps", "dell")
SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
SCHEMA = """
CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
 paused INTEGER NOT NULL CHECK(paused IN (0,1)), ps4 INTEGER NOT NULL CHECK(ps4 IN (0,1)),
 vps INTEGER NOT NULL CHECK(vps IN (0,1)));
CREATE TABLE audit(request_id TEXT PRIMARY KEY, revision INTEGER NOT NULL UNIQUE,
 actor TEXT NOT NULL, action TEXT NOT NULL, payload TEXT NOT NULL, request_sha TEXT NOT NULL,
 result TEXT NOT NULL, observed_at REAL NOT NULL);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TABLE plans(request_id TEXT PRIMARY KEY REFERENCES audit(request_id),
 kind TEXT NOT NULL,payload TEXT NOT NULL,created_at REAL NOT NULL);
CREATE TRIGGER plans_no_update BEFORE UPDATE ON plans BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER plans_no_delete BEFORE DELETE ON plans BEGIN SELECT RAISE(ABORT,'append only'); END;
"""


class Conflict(ValueError):
    """Duplicate request mismatch or stale revision."""


def _owner(expected_uid=None):
    uid = os.geteuid() if expected_uid is None else expected_uid
    require(
        type(uid) is int and uid >= 0 and (uid == os.geteuid() or (os.geteuid() == 0 and uid > 0)),
        "invalid expected control owner",
    )
    return uid


def private_db(path, expected_uid=None):
    uid = _owner(expected_uid)
    p = Path(path).absolute()
    require(
        p.resolve(strict=True) == p and p.is_file() and not p.is_symlink(),
        "private control DB required",
    )
    parent = p.parent.stat()
    require(
        parent.st_uid == uid and stat.S_IMODE(parent.st_mode) == 0o700,
        "private control directory required",
    )
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        require(
            stat.S_ISREG(st.st_mode)
            and st.st_uid == uid
            and stat.S_IMODE(st.st_mode) == 0o600
            and st.st_nlink == 1,
            "control DB must be private and owned by expected operator",
        )
    finally:
        os.close(fd)
    return p


def write_gate_status(path, value, expected_uid, expected_gid):
    """Root dispatcher writes only a fixed marker in the operator's private DB directory."""
    uid = _owner(expected_uid)
    require(type(expected_gid) is int and expected_gid >= 0, "invalid expected group")
    p = Path(path).absolute()
    parent = p.parent
    require(parent.resolve(strict=True) == parent, "private control directory required")
    d = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = ".control-status-" + secrets.token_hex(16)
    fd = None
    try:
        st = os.fstat(d)
        require(
            st.st_uid == uid and stat.S_IMODE(st.st_mode) == 0o700, "private control directory required"
        )
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=d)
        # Only privileged dispatcher needs to hand ownership to the fixed operator.
        if os.geteuid() == 0:
            os.fchown(fd, uid, expected_gid)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            fd = None
            stream.write(json.dumps(value, sort_keys=True, allow_nan=False).encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, "control-gate-status.json", src_dir_fd=d, dst_dir_fd=d)
        os.fsync(d)
        end = parent.stat()
        require(
            (end.st_dev, end.st_ino) == (st.st_dev, st.st_ino),
            "control directory changed while writing",
        )
    finally:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(temp, dir_fd=d)
        except FileNotFoundError:
            pass
        os.close(d)


def init(path):
    p = Path(path).absolute()
    parent = p.parent
    require(
        parent.resolve(strict=True) == parent
        and parent.is_dir()
        and parent.stat().st_uid == os.geteuid()
        and stat.S_IMODE(parent.stat().st_mode) & 0o077 == 0,
        "private control directory required",
    )
    fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    c = sqlite3.connect(p)
    try:
        with c:
            c.execute("PRAGMA journal_mode=DELETE")
            c.executescript(SCHEMA)
            # Fail closed when the dispatcher is first opted in. Owner resumes via cockpit.
            c.execute("INSERT INTO state VALUES (1,0,1,0,0)")
            c.execute("PRAGMA user_version=1")
    finally:
        c.close()
    return {"revision": 0, "paused": True, "workers": {"ps4": False, "vps": False}}


def connect(path, read_only=False, expected_uid=None):
    require(
        read_only or expected_uid is None or expected_uid == os.geteuid(),
        "cross-owner state is read-only",
    )
    p = private_db(path, expected_uid)
    before = p.stat()
    c = sqlite3.connect(
        p.as_uri() + ("?mode=ro" if read_only else "?mode=rw"),
        uri=True,
        timeout=5,
        isolation_level=None,
    )
    c.row_factory = sqlite3.Row
    try:
        current = private_db(p, expected_uid).stat()
        require(
            (before.st_dev, before.st_ino) == (current.st_dev, current.st_ino),
            "control database changed while opening",
        )
        c.execute("PRAGMA trusted_schema=OFF")
        if read_only:
            c.execute("PRAGMA query_only=ON")
        require(
            c.execute("PRAGMA user_version").fetchone()[0] == 1
            and c.execute("PRAGMA journal_mode").fetchone()[0] == "delete",
            "invalid control database/schema or journal mode",
        )
        c.execute("PRAGMA foreign_keys=ON")
        if not read_only:
            c.execute("PRAGMA synchronous=FULL")
    except BaseException:
        c.close()
        raise
    return c


def _state(c):
    r = c.execute("SELECT revision,paused,ps4,vps FROM state WHERE id=1").fetchone()
    require(
        r is not None
        and type(r["revision"]) is int
        and r["revision"] >= 0
        and all(r[k] in (0, 1) for k in ("paused", "ps4", "vps")),
        "invalid control state",
    )
    workers = {w: bool(r[w]) for w in ("ps4", "vps")}
    # A separate additive table preserves existing databases. Until an operator
    # explicitly controls Dell, it stays held and the legacy state shape remains.
    if c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dell_control'"
    ).fetchone():
        d = c.execute("SELECT enabled FROM dell_control WHERE id=1").fetchone()
        require(d is not None and d["enabled"] in (0, 1), "invalid Dell control state")
        workers["dell"] = bool(d["enabled"])
    return {
        "revision": r["revision"],
        "paused": bool(r["paused"]),
        "workers": workers,
    }


@contextmanager
def claim_gate(path, worker, expected_uid=None):
    """A short read transaction blocks a concurrent pause commit until claim completes.

    Never hold across preflight, rendering, monitoring, or process termination.
    """
    require(worker in WORKERS, "unknown worker")
    c = connect(path, True, expected_uid)
    try:
        c.execute("BEGIN")
        state = _state(c)
        yield not state["paused"] and state["workers"].get(worker, False), state["revision"]
    finally:
        if c.in_transaction:
            c.execute("ROLLBACK")
        c.close()


def process_identity(pid):
    """Private Linux identity; detect stale/reused process IDs without exposing argv."""
    require(type(pid) is int and 1 <= pid < 2**31, "invalid process identity")
    stat_text = Path(f"/proc/{pid}/stat").read_text()
    return {
        "pid": pid,
        "start_ticks": stat_text.rsplit(")", 1)[1].split()[19],
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
    }


def state_binding(path):
    return content_sha(str(Path(path).absolute()))


def read_state(path, expected_uid=None):
    c = connect(path, True, expected_uid)
    try:
        return _state(c)
    finally:
        c.close()


def view(path):
    c = connect(path, True)
    try:
        c.execute("BEGIN")
        s = _state(c)
        s["audit"] = [
            {
                "request_id": r["request_id"],
                "revision": r["revision"],
                "actor": r["actor"],
                "action": r["action"],
                "payload": json.loads(r["payload"]),
                "observed_at": r["observed_at"],
            }
            for r in c.execute("SELECT * FROM audit ORDER BY revision DESC LIMIT 40")
        ]
        s["plans"] = [
            {
                "request_id": r["request_id"],
                "kind": r["kind"],
                "payload": json.loads(r["payload"]),
                "created_at": r["created_at"],
                "state": "operator_review_required_not_executed",
            }
            for r in c.execute("SELECT * FROM plans ORDER BY created_at DESC,rowid DESC LIMIT 100")
        ]
        return s
    finally:
        c.close()


def _id(value):
    require(isinstance(value, str) and SAFE.fullmatch(value), "invalid job ID")
    return value


def _sha(value):
    require(isinstance(value, str) and SHA.fullmatch(value), "exact SHA256 required")
    return value


def validate_request(r):
    require(
        isinstance(r, dict) and set(r) == {"request_id", "revision", "action", "payload"},
        "exact request fields required",
    )
    ident = r["request_id"]
    require(
        isinstance(ident, str) and len(ident) == 36 and str(uuid.UUID(ident)) == ident,
        "canonical UUID required",
    )
    require(type(r["revision"]) is int and r["revision"] >= 0, "invalid revision")
    a, p = r["action"], r["payload"]
    require(isinstance(p, dict), "payload must be object")
    if a in ("pause", "resume"):
        require(not p, "state action takes no payload")
    elif a == "worker":
        require(
            set(p) == {"worker", "enabled"} and p["worker"] in WORKERS and type(p["enabled"]) is bool,
            "invalid worker control",
        )
    elif a == "priority_plan":
        require(
            set(p) == {"job_id", "priority"} and p["priority"] in ("normal", "high", "urgent"),
            "invalid priority request",
        )
        _id(p["job_id"])
    elif a == "qa_review":
        require(set(p) == {"job_id", "source_sha256"}, "invalid QA request")
        _id(p["job_id"])
        _sha(p["source_sha256"])
    elif a == "media_review":
        require(set(p) == {"media_sha256"}, "invalid media review request")
        _sha(p["media_sha256"])
    elif a == "publishing_plan":
        require(
            set(p) == {"media_sha256", "platform", "planned_at"}
            and p["platform"] in ("youtube", "tiktok", "instagram"),
            "invalid publishing plan",
        )
        _sha(p["media_sha256"])
        require(isinstance(p["planned_at"], str) and len(p["planned_at"]) <= 40, "invalid planned time")
        t = dt.datetime.fromisoformat(p["planned_at"].replace("Z", "+00:00"))
        require(t.tzinfo is not None, "time zone required")
    else:
        raise ValueError("unknown action")
    return r


def apply(path, actor, request, *, now=None):
    r = validate_request(request)
    require(
        isinstance(actor, str)
        and len(actor) <= 254
        and "@" in actor
        and not any(ord(c) < 32 for c in actor),
        "invalid operator",
    )
    c = connect(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        old = c.execute(
            "SELECT actor,request_sha,result FROM audit WHERE request_id=?", (r["request_id"],)
        ).fetchone()
        digest = content_sha(r)
        if old:
            if old["actor"] != actor or old["request_sha"] != digest:
                raise Conflict("request ID already used for different action")
            result = json.loads(old["result"])
            c.execute("COMMIT")
            return result | {"idempotent_replay": True}
        s = _state(c)
        if r["revision"] != s["revision"]:
            raise Conflict("stale revision; refresh before submitting")
        a, p = r["action"], r["payload"]
        rev = s["revision"] + 1
        plan = a.endswith("_plan") or a.endswith("_review")
        if a == "pause":
            s["paused"] = True
        elif a == "resume":
            s["paused"] = False
        elif a == "worker":
            s["workers"][p["worker"]] = p["enabled"]
        s["revision"] = rev
        if "dell" in s["workers"]:
            c.execute(
                "CREATE TABLE IF NOT EXISTS dell_control("
                "id INTEGER PRIMARY KEY CHECK(id=1), "
                "enabled INTEGER NOT NULL CHECK(enabled IN (0,1)))"
            )
            c.execute(
                "INSERT INTO dell_control VALUES(1,?) "
                "ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled",
                (int(s["workers"]["dell"]),),
            )
        c.execute(
            "UPDATE state SET revision=?,paused=?,ps4=?,vps=? WHERE id=1",
            (rev, int(s["paused"]), int(s["workers"]["ps4"]), int(s["workers"]["vps"])),
        )
        timestamp = time.time() if now is None else now
        result = {
            "request_id": r["request_id"],
            "revision": rev,
            "state": "operator_review_required_not_executed"
            if plan
            else "control_saved_new_claims_only",
            "control": s,
            "idempotent_replay": False,
        }
        c.execute(
            "INSERT INTO audit VALUES (?,?,?,?,?,?,?,?)",
            (
                r["request_id"],
                rev,
                actor,
                a,
                json.dumps(p, sort_keys=True),
                digest,
                json.dumps(result, sort_keys=True),
                timestamp,
            ),
        )
        if plan:
            c.execute(
                "INSERT INTO plans VALUES (?,?,?,?)",
                (r["request_id"], a, json.dumps(p, sort_keys=True), timestamp),
            )
        c.execute("COMMIT")
        return result
    except BaseException:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    finally:
        c.close()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True)
    sp = p.add_subparsers(dest="command", required=True)
    x = sp.add_parser("init")
    x.add_argument("--apply", action="store_true")
    sp.add_parser("status")
    a = p.parse_args(argv)
    if a.command == "init":
        print(
            json.dumps(
                init(a.db)
                if a.apply
                else {"dry_run": True, "initial_state": "paused, both workers held"}
            )
        )
    else:
        print(json.dumps(view(a.db), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
