"""Private shot/version tracker and exact-frame review ledger. No render/publish side effects."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import time
import uuid
from pathlib import Path, PurePosixPath

from .controller import content_sha, require, validate_manifest

STAGES = ("script", "storyboard", "layout", "animation", "lighting", "composite", "qc")
SEVERITIES = ("note", "minor", "major", "blocker")
SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
MAX_FILE = 20 * 1024**3
SCHEMA = """
CREATE TABLE revision(id INTEGER PRIMARY KEY CHECK(id=1),value INTEGER NOT NULL);
INSERT INTO revision VALUES(1,0);
CREATE TABLE episodes(id TEXT PRIMARY KEY,title TEXT NOT NULL,fps INTEGER NOT NULL);
CREATE TABLE sequences(id TEXT PRIMARY KEY,episode_id TEXT NOT NULL REFERENCES episodes(id),first INTEGER NOT NULL,last INTEGER NOT NULL);
CREATE TABLE shots(id TEXT PRIMARY KEY,sequence_id TEXT NOT NULL REFERENCES sequences(id),first INTEGER NOT NULL,last INTEGER NOT NULL);
CREATE TABLE assets(id TEXT NOT NULL,version INTEGER NOT NULL,kind TEXT NOT NULL,sha256 TEXT NOT NULL,artifact_ref TEXT NOT NULL,PRIMARY KEY(id,version));
CREATE TABLE versions(id TEXT PRIMARY KEY,shot_id TEXT NOT NULL REFERENCES shots(id),stage TEXT NOT NULL,number INTEGER NOT NULL,
 source_sha256 TEXT NOT NULL,artifact_sha256 TEXT NOT NULL,artifact_ref TEXT NOT NULL,state TEXT NOT NULL,
 superseded_by TEXT REFERENCES versions(id),created_revision INTEGER NOT NULL,UNIQUE(shot_id,stage,number));
CREATE UNIQUE INDEX current_version ON versions(shot_id,stage) WHERE superseded_by IS NULL;
CREATE TABLE version_deps(version_id TEXT REFERENCES versions(id),dependency_id TEXT REFERENCES versions(id),PRIMARY KEY(version_id,dependency_id));
CREATE TABLE version_assets(version_id TEXT REFERENCES versions(id),asset_id TEXT,asset_version INTEGER,PRIMARY KEY(version_id,asset_id,asset_version),FOREIGN KEY(asset_id,asset_version) REFERENCES assets(id,version));
CREATE TABLE annotations(id TEXT PRIMARY KEY,version_id TEXT NOT NULL REFERENCES versions(id),artifact_sha256 TEXT NOT NULL,frame INTEGER NOT NULL,severity TEXT NOT NULL,note TEXT NOT NULL,actor TEXT NOT NULL,revision INTEGER NOT NULL);
CREATE TABLE corrections(id TEXT PRIMARY KEY,version_id TEXT NOT NULL REFERENCES versions(id),artifact_sha256 TEXT NOT NULL,frame INTEGER NOT NULL,note TEXT NOT NULL,annotation_ids TEXT NOT NULL,actor TEXT NOT NULL,revision INTEGER NOT NULL);
CREATE TABLE manifests(version_id TEXT PRIMARY KEY REFERENCES versions(id),manifest_sha256 TEXT NOT NULL,raw_sha256 TEXT NOT NULL,artifact_ref TEXT NOT NULL,frame_first INTEGER NOT NULL,frame_last INTEGER NOT NULL);
CREATE TABLE audit(request_id TEXT PRIMARY KEY,revision INTEGER UNIQUE NOT NULL,actor TEXT NOT NULL,action TEXT NOT NULL,request_sha256 TEXT NOT NULL,payload TEXT NOT NULL,result TEXT NOT NULL,observed_at REAL NOT NULL);
CREATE TRIGGER audit_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER audit_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER version_identity BEFORE UPDATE ON versions WHEN OLD.id!=NEW.id OR OLD.shot_id!=NEW.shot_id OR OLD.stage!=NEW.stage OR OLD.number!=NEW.number OR OLD.source_sha256!=NEW.source_sha256 OR OLD.artifact_sha256!=NEW.artifact_sha256 OR OLD.artifact_ref!=NEW.artifact_ref OR OLD.created_revision!=NEW.created_revision BEGIN SELECT RAISE(ABORT,'immutable version identity'); END;
CREATE TRIGGER versions_delete BEFORE DELETE ON versions BEGIN SELECT RAISE(ABORT,'immutable version'); END;
CREATE TRIGGER annotations_update BEFORE UPDATE ON annotations BEGIN SELECT RAISE(ABORT,'immutable annotation'); END;
CREATE TRIGGER annotations_delete BEFORE DELETE ON annotations BEGIN SELECT RAISE(ABORT,'immutable annotation'); END;
CREATE TRIGGER corrections_update BEFORE UPDATE ON corrections BEGIN SELECT RAISE(ABORT,'immutable correction'); END;
CREATE TRIGGER corrections_delete BEFORE DELETE ON corrections BEGIN SELECT RAISE(ABORT,'immutable correction'); END;
CREATE TRIGGER assets_update BEFORE UPDATE ON assets BEGIN SELECT RAISE(ABORT,'immutable asset version'); END;
CREATE TRIGGER assets_delete BEFORE DELETE ON assets BEGIN SELECT RAISE(ABORT,'immutable asset version'); END;
CREATE TRIGGER manifests_update BEFORE UPDATE ON manifests BEGIN SELECT RAISE(ABORT,'immutable manifest link'); END;
CREATE TRIGGER manifests_delete BEFORE DELETE ON manifests BEGIN SELECT RAISE(ABORT,'immutable manifest link'); END;
CREATE TRIGGER deps_update BEFORE UPDATE ON version_deps BEGIN SELECT RAISE(ABORT,'immutable dependency'); END;
CREATE TRIGGER deps_delete BEFORE DELETE ON version_deps BEGIN SELECT RAISE(ABORT,'immutable dependency'); END;
CREATE TRIGGER version_assets_update BEFORE UPDATE ON version_assets BEGIN SELECT RAISE(ABORT,'immutable asset dependency'); END;
CREATE TRIGGER version_assets_delete BEFORE DELETE ON version_assets BEGIN SELECT RAISE(ABORT,'immutable asset dependency'); END;
"""


class Conflict(ValueError):
    pass


def keys(x, expected):
    require(isinstance(x, dict) and set(x) == set(expected), "exact typed payload required")
    return x


def ident(x):
    require(isinstance(x, str) and SAFE.fullmatch(x), "invalid stable identifier")
    return x


def sha(x):
    require(isinstance(x, str) and SHA.fullmatch(x), "exact SHA256 required")
    return x


def note(x, max_len=1000):
    require(
        isinstance(x, str)
        and 0 < len(x.strip())
        and len(x) <= max_len
        and not any(ord(c) < 32 and c not in "\n\t" for c in x),
        "invalid nonempty note/title",
    )
    return x.strip()


def integer(x, lo=1, hi=9999):
    require(type(x) is int and lo <= x <= hi, "invalid integer")
    return x


def bounds(a, b):
    return integer(a), integer(b, a)


def ref(x):
    require(
        isinstance(x, str) and 0 < len(x) <= 1024 and "\\" not in x and not any(ord(c) < 32 for c in x),
        "invalid relative artifact ref",
    )
    p = PurePosixPath(x)
    require(
        p.parts and not p.is_absolute() and str(p) == x and all(y not in (".", "..") for y in p.parts),
        "invalid relative artifact ref",
    )
    return p


def json_unique(data):
    def pairs(xs):
        d = {}
        for k, v in xs:
            require(k not in d, "duplicate JSON key")
            d[k] = v
        return d

    return json.loads(data, object_pairs_hook=pairs)


def verify_file(root, relative, expected, limit=MAX_FILE, read_json=False):
    p = ref(relative)
    sha(expected)
    base = Path(root).absolute()
    require(base.resolve(strict=True) == base and base.is_dir(), "real private artifact root required")
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in p.parts[:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        leaf = os.open(p.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(leaf, "rb") as f:
            before = os.fstat(f.fileno())
            require(
                stat.S_ISREG(before.st_mode) and 0 < before.st_size <= limit,
                "artifact absent/oversized/not regular",
            )
            h = hashlib.sha256()
            data = bytearray()
            n = 0
            while True:
                b = f.read(1024 * 1024)
                if not b:
                    break
                n += len(b)
                require(n <= limit, "artifact limit exceeded")
                h.update(b)
                if read_json:
                    data.extend(b)
            after = os.fstat(f.fileno())
            require(
                (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                and n == before.st_size,
                "artifact changed while reading",
            )
            require(h.hexdigest() == expected, "artifact SHA256 mismatch")
        return (n, json_unique(data)) if read_json else n
    finally:
        os.close(fd)


def _private(path):
    p = Path(path).absolute()
    require(
        p.parent.resolve(strict=True) == p.parent
        and p.parent.is_dir()
        and p.parent.stat().st_uid == os.geteuid()
        and stat.S_IMODE(p.parent.stat().st_mode) == 0o700,
        "private owner-only ledger directory required",
    )
    return p


def init(path):
    p = _private(path)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    c = sqlite3.connect(p)
    try:
        with c:
            c.executescript(SCHEMA)
            c.execute("PRAGMA user_version=1")
    finally:
        c.close()


def open_db(path, ro=False):
    p = _private(path)
    require(
        p.resolve(strict=True) == p and p.is_file() and not p.is_symlink(), "private ledger required"
    )
    st = p.stat()
    require(
        st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o600 and st.st_nlink == 1,
        "private ledger permissions required",
    )
    c = sqlite3.connect(
        p.as_uri() + ("?mode=ro" if ro else "?mode=rw"), uri=True, isolation_level=None, timeout=10
    )
    c.row_factory = sqlite3.Row
    try:
        require(c.execute("PRAGMA user_version").fetchone()[0] == 1, "wrong shot review schema")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA trusted_schema=OFF")
    except BaseException:
        c.close()
        raise
    return c


def row(c, table, key):
    # Table names are fixed internal literals, never taken from an HTTP/CLI payload.
    r = c.execute(f"SELECT * FROM {table} WHERE id=?", (ident(key),)).fetchone()
    require(r is not None, f"unknown {table} identifier")
    return r


def current(c, shot, stage):
    return c.execute(
        "SELECT * FROM versions WHERE shot_id=? AND stage=? AND superseded_by IS NULL", (shot, stage)
    ).fetchone()


def shot_context(c, shot):
    sh = row(c, "shots", shot)
    seq = row(c, "sequences", sh["sequence_id"])
    ep = row(c, "episodes", seq["episode_id"])
    return sh, seq, ep


def exact_version(c, p, states):
    v = row(c, "versions", p["version_id"])
    sha(p["artifact_sha256"])
    require(v["artifact_sha256"] == p["artifact_sha256"], "version artifact hash mismatch")
    require(
        v["superseded_by"] is None and v["state"] in states,
        "version is not current or in required stage",
    )
    return v


def frame(c, v, n):
    sh, _, _ = shot_context(c, v["shot_id"])
    return integer(n, sh["first"], sh["last"])


def dependencies(c, v):
    return [
        x["dependency_id"]
        for x in c.execute(
            "SELECT dependency_id FROM version_deps WHERE version_id=? ORDER BY dependency_id",
            (v["id"],),
        )
    ]


def effective(c, v, seen=None, memo=None):
    seen = set() if seen is None else seen
    memo = {} if memo is None else memo
    require(
        v["id"] not in seen and len(seen) < 128 and len(memo) < 10000,
        "invalid or oversized dependency graph",
    )
    if v["id"] in memo:
        return memo[v["id"]]
    if v["superseded_by"] is not None:
        result = "superseded"
    elif v["state"] == "changes_requested":
        result = "changes_requested"
    elif any(
        effective(c, row(c, "versions", key), seen | {v["id"]}, memo) != "approved"
        for key in dependencies(c, v)
    ):
        result = "stale_dependency"
    else:
        result = v["state"]
    memo[v["id"]] = result
    return result


def evidence(c, v, root):
    require(root is not None, "private artifact root required for version evidence")
    total = 0
    visited = set()
    assets_seen = set()

    def inspect(x):
        nonlocal total
        if x["id"] in visited:
            return
        visited.add(x["id"])
        require(len(visited) <= 1000, "dependency evidence bound exceeded")
        total += verify_file(root, x["artifact_ref"], x["artifact_sha256"], MAX_FILE - total)
        for a in c.execute(
            "SELECT a.* FROM version_assets va JOIN assets a ON va.asset_id=a.id AND va.asset_version=a.version WHERE va.version_id=?",
            (x["id"],),
        ):
            k = (a["id"], a["version"])
            if k not in assets_seen:
                assets_seen.add(k)
                require(len(assets_seen) <= 1000, "asset evidence bound exceeded")
                total += verify_file(root, a["artifact_ref"], a["sha256"], MAX_FILE - total)
        for key in dependencies(c, x):
            d = row(c, "versions", key)
            require(effective(c, d) == "approved", "required dependency not current approved")
            inspect(d)

    inspect(v)
    # Manifest evidence is optional, but once attached must stay byte-identical.
    for key in visited:
        m = c.execute("SELECT * FROM manifests WHERE version_id=?", (key,)).fetchone()
        if m:
            total += verify_file(
                root, m["artifact_ref"], m["raw_sha256"], min(1024**2, MAX_FILE - total)
            )
    return total


def do_action(c, r, actor, rev, root):
    a, p = r["action"], r["payload"]
    out = {}
    if a == "episode_create":
        keys(p, ("episode_id", "title", "fps"))
        c.execute(
            "INSERT INTO episodes VALUES(?,?,?)",
            (ident(p["episode_id"]), note(p["title"], 160), integer(p["fps"], 1, 120)),
        )
    elif a == "sequence_create":
        keys(p, ("sequence_id", "episode_id", "first", "last"))
        ep = row(c, "episodes", p["episode_id"])
        first, last = bounds(p["first"], p["last"])
        require(
            not c.execute(
                "SELECT 1 FROM sequences WHERE episode_id=? AND first<=? AND last>=?",
                (ep["id"], last, first),
            ).fetchone(),
            "overlapping sequence frame range",
        )
        c.execute(
            "INSERT INTO sequences VALUES(?,?,?,?)", (ident(p["sequence_id"]), ep["id"], first, last)
        )
    elif a == "shot_create":
        keys(p, ("shot_id", "sequence_id", "first", "last"))
        seq = row(c, "sequences", p["sequence_id"])
        first, last = bounds(p["first"], p["last"])
        require(seq["first"] <= first <= last <= seq["last"], "shot outside sequence")
        require(
            not c.execute(
                "SELECT 1 FROM shots WHERE sequence_id=? AND first<=? AND last>=?",
                (seq["id"], last, first),
            ).fetchone(),
            "overlapping shot frame range",
        )
        c.execute("INSERT INTO shots VALUES(?,?,?,?)", (ident(p["shot_id"]), seq["id"], first, last))
    elif a == "asset_register":
        keys(p, ("asset_id", "version", "kind", "sha256", "artifact_ref"))
        aid = ident(p["asset_id"])
        num = integer(p["version"])
        kind = ident(p["kind"])
        require(root is not None, "private artifact root required")
        verify_file(root, p["artifact_ref"], p["sha256"])
        last = c.execute("SELECT MAX(version) FROM assets WHERE id=?", (aid,)).fetchone()[0] or 0
        require(num == last + 1, "asset version must increment")
        c.execute(
            "INSERT INTO assets VALUES(?,?,?,?,?)",
            (aid, num, kind, sha(p["sha256"]), str(ref(p["artifact_ref"]))),
        )
    elif a == "version_create":
        keys(
            p,
            (
                "version_id",
                "shot_id",
                "stage",
                "number",
                "source_sha256",
                "artifact_sha256",
                "artifact_ref",
                "dependencies",
                "assets",
                "supersedes",
                "reason",
            ),
        )
        vid = ident(p["version_id"])
        sh, _, _ = shot_context(c, p["shot_id"])
        stage = p["stage"]
        require(stage in STAGES, "invalid stage")
        num = integer(p["number"])
        old = current(c, sh["id"], stage)
        if old:
            require(
                p["supersedes"] == old["id"] and num == old["number"] + 1,
                "explicit exact supersession required",
            )
            note(p["reason"])
        else:
            require(
                p["supersedes"] is None and num == 1 and p["reason"] is None,
                "first version must have number 1 and no supersession",
            )
        require(root is not None, "private artifact root required")
        verify_file(root, p["artifact_ref"], p["artifact_sha256"])
        src = sha(p["source_sha256"])
        deps = p["dependencies"]
        require(
            isinstance(deps, list)
            and len(deps) <= 100
            and all(isinstance(x, str) for x in deps)
            and len(set(deps)) == len(deps),
            "invalid dependencies",
        )
        for key in deps:
            dep = row(c, "versions", key)
            require(effective(c, dep) == "approved", "dependency not current approved")
            require(
                dep["shot_id"] != sh["id"] or STAGES.index(dep["stage"]) < STAGES.index(stage),
                "same-shot dependency must precede stage",
            )
        if stage != "script":
            prev = current(c, sh["id"], STAGES[STAGES.index(stage) - 1])
            require(
                prev is not None and prev["id"] in deps and effective(c, prev) == "approved",
                "immediate prior stage approval dependency required",
            )
        assets = p["assets"]
        require(isinstance(assets, list) and len(assets) <= 100, "invalid asset dependencies")
        asset_rows = []
        for x in assets:
            keys(x, ("asset_id", "version", "sha256"))
            ar = c.execute(
                "SELECT * FROM assets WHERE id=? AND version=?",
                (ident(x["asset_id"]), integer(x["version"])),
            ).fetchone()
            require(ar is not None and ar["sha256"] == sha(x["sha256"]), "asset version/hash missing")
            asset_rows.append((ar["id"], ar["version"]))
        require(len(set(asset_rows)) == len(asset_rows), "duplicate asset dependency")
        # Temporarily mark old as superseded by itself to release the unique current index;
        # replace with actual successor immediately in the same atomic transaction.
        if old:
            c.execute(
                "UPDATE versions SET state='superseded',superseded_by=id WHERE id=?", (old["id"],)
            )
        c.execute(
            "INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                vid,
                sh["id"],
                stage,
                num,
                src,
                sha(p["artifact_sha256"]),
                str(ref(p["artifact_ref"])),
                "draft",
                None,
                rev,
            ),
        )
        if old:
            c.execute("UPDATE versions SET superseded_by=? WHERE id=?", (vid, old["id"]))
        c.executemany("INSERT INTO version_deps VALUES(?,?)", ((vid, x) for x in deps))
        c.executemany("INSERT INTO version_assets VALUES(?,?,?)", ((vid, *x) for x in asset_rows))
        out = {"version_id": vid, "state": "draft"}
    elif a in ("submit", "approve"):
        keys(p, ("version_id", "artifact_sha256"))
        v = exact_version(c, p, ("draft",) if a == "submit" else ("in_review",))
        verified = evidence(c, v, root)
        require(effective(c, v) == v["state"], "upstream dependency stale")
        if a == "approve":
            require(
                not c.execute(
                    "SELECT 1 FROM annotations WHERE version_id=? AND severity IN('major','blocker')",
                    (v["id"],),
                ).fetchone(),
                "blocking annotation requires corrected new version",
            )
        state = "in_review" if a == "submit" else "approved"
        c.execute("UPDATE versions SET state=? WHERE id=?", (state, v["id"]))
        out = {"version_id": v["id"], "state": state, "verified_bytes": verified}
    elif a == "annotate":
        keys(p, ("version_id", "artifact_sha256", "frame", "severity", "note"))
        v = exact_version(c, p, ("in_review",))
        require(root is not None, "private artifact root required")
        verify_file(root, v["artifact_ref"], v["artifact_sha256"])
        n = frame(c, v, p["frame"])
        require(p["severity"] in SEVERITIES, "invalid severity")
        c.execute(
            "INSERT INTO annotations VALUES(?,?,?,?,?,?,?,?)",
            (
                r["request_id"],
                v["id"],
                v["artifact_sha256"],
                n,
                p["severity"],
                note(p["note"]),
                actor,
                rev,
            ),
        )
        out = {"annotation_id": r["request_id"], "version_id": v["id"], "frame": n}
    elif a == "request_correction":
        keys(p, ("version_id", "artifact_sha256", "frame", "note", "annotation_ids"))
        v = exact_version(c, p, ("in_review", "approved"))
        require(root is not None, "private artifact root required")
        verify_file(root, v["artifact_ref"], v["artifact_sha256"])
        n = frame(c, v, p["frame"])
        ids = p["annotation_ids"]
        require(
            isinstance(ids, list)
            and len(ids) <= 100
            and all(isinstance(x, str) for x in ids)
            and len(set(ids)) == len(ids),
            "invalid annotation references",
        )
        for key in ids:
            x = c.execute("SELECT version_id FROM annotations WHERE id=?", (key,)).fetchone()
            require(
                x is not None and x["version_id"] == v["id"], "annotation belongs to another version"
            )
        c.execute(
            "INSERT INTO corrections VALUES(?,?,?,?,?,?,?,?)",
            (
                r["request_id"],
                v["id"],
                v["artifact_sha256"],
                n,
                note(p["note"]),
                json.dumps(ids),
                actor,
                rev,
            ),
        )
        c.execute("UPDATE versions SET state='changes_requested' WHERE id=?", (v["id"],))
        out = {"correction_id": r["request_id"], "state": "changes_requested"}
    elif a == "reopen":
        keys(p, ("version_id", "artifact_sha256", "reason"))
        v = exact_version(c, p, ("approved",))
        note(p["reason"])
        c.execute("UPDATE versions SET state='changes_requested' WHERE id=?", (v["id"],))
        out = {"state": "changes_requested", "version_id": v["id"]}
    elif a == "manifest_link":
        keys(p, ("version_id", "artifact_sha256", "manifest_ref", "manifest_raw_sha256"))
        v = exact_version(c, p, ("draft", "in_review"))
        require(
            v["stage"] in ("animation", "lighting", "composite", "qc"),
            "native manifest requires visual stage",
        )
        require(root is not None, "private artifact root required")
        _, m = verify_file(root, p["manifest_ref"], p["manifest_raw_sha256"], 1024**2, True)
        ranges = validate_manifest(m)
        sh, _, ep = shot_context(c, v["shot_id"])
        s = m["settings"]
        require(
            m["input_sha256"] == v["source_sha256"]
            and s["fps"] / s["fps_base"] == ep["fps"]
            and s["frame_start"] <= sh["first"] <= sh["last"] <= s["frame_end"],
            "manifest source/fps/range mismatch",
        )
        covered = {
            n
            for first, last, _ in ranges
            for n in range(max(first, sh["first"]), min(last, sh["last"]) + 1)
        }
        require(len(covered) == sh["last"] - sh["first"] + 1, "manifest does not cover full shot range")
        digest = content_sha(m)
        c.execute(
            "INSERT INTO manifests VALUES(?,?,?,?,?,?)",
            (
                v["id"],
                digest,
                p["manifest_raw_sha256"],
                str(ref(p["manifest_ref"])),
                sh["first"],
                sh["last"],
            ),
        )
        out = {"manifest_sha256": digest, "shot_first": sh["first"], "shot_last": sh["last"]}
    else:
        raise ValueError("unknown typed action")
    return out


def apply(path, actor, request, artifact_root=None, now=None, dry_run=False):
    r = keys(request, ("request_id", "revision", "action", "payload"))
    rid = r["request_id"]
    require(isinstance(rid, str) and str(uuid.UUID(rid)) == rid, "canonical request UUID required")
    integer(r["revision"], 0, 2**63 - 2)
    actor = note(actor, 160)
    require(isinstance(r["action"], str) and isinstance(r["payload"], dict), "typed action required")
    require(len(json.dumps(r, allow_nan=False).encode()) <= 65536, "request too large")
    digest = content_sha(r)
    c = open_db(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        old = c.execute("SELECT * FROM audit WHERE request_id=?", (rid,)).fetchone()
        if old:
            if old["actor"] != actor or old["request_sha256"] != digest:
                raise Conflict("request ID already used for another action")
            out = json.loads(old["result"])
            c.execute("ROLLBACK" if dry_run else "COMMIT")
            return out | {"idempotent_replay": True, "dry_run": dry_run}
        rev = c.execute("SELECT value FROM revision WHERE id=1").fetchone()[0]
        require(type(rev) is int and rev >= 0, "invalid ledger revision")
        if r["revision"] != rev:
            raise Conflict("stale revision; refresh status")
        result = do_action(c, r, actor, rev + 1, artifact_root) | {
            "revision": rev + 1,
            "request_id": rid,
            "idempotent_replay": False,
        }
        if dry_run:
            c.execute("ROLLBACK")
            return result | {"dry_run": True, "committed": False}
        c.execute("UPDATE revision SET value=? WHERE id=1", (rev + 1,))
        c.execute(
            "INSERT INTO audit VALUES(?,?,?,?,?,?,?,?)",
            (
                rid,
                rev + 1,
                actor,
                r["action"],
                digest,
                json.dumps(r["payload"], sort_keys=True),
                json.dumps(result, sort_keys=True),
                time.time() if now is None else now,
            ),
        )
        c.execute("COMMIT")
        return result
    except BaseException:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    finally:
        c.close()


def status(path):
    c = open_db(path, True)
    try:
        c.execute("BEGIN")
        out = {
            "schema": 1,
            "revision": c.execute("SELECT value FROM revision WHERE id=1").fetchone()[0],
            "stages": list(STAGES),
            "artifact_bytes_verified_on_actions_only": True,
            "publication_authorized": False,
            "render_authorized": False,
        }
        for table in (
            "episodes",
            "sequences",
            "shots",
            "assets",
            "versions",
            "annotations",
            "corrections",
            "manifests",
            "version_assets",
            "version_deps",
        ):
            records = [dict(x) for x in c.execute(f"SELECT * FROM {table} LIMIT 10001")]
            require(len(records) <= 10000, "status row limit exceeded")
            out[table] = records
        memo = {}
        for v in out["versions"]:
            v["effective_state"] = effective(c, v, memo=memo)
        progress = []
        for sh in out["shots"]:
            _, _, ep = shot_context(c, sh["id"])
            stages = []
            for stage in STAGES:
                v = current(c, sh["id"], stage)
                stages.append(
                    {
                        "stage": stage,
                        "version_id": v["id"] if v else None,
                        "state": effective(c, v, memo=memo) if v else "not_started",
                    }
                )
            progress.append(
                {
                    "shot_id": sh["id"],
                    "first": sh["first"],
                    "last": sh["last"],
                    "fps": ep["fps"],
                    "approved_stages": sum(x["state"] == "approved" for x in stages),
                    "stages": stages,
                }
            )
        out["shot_progress"] = progress
        for table in ("annotations", "corrections"):
            for annotation in out[table]:
                v = row(c, "versions", annotation["version_id"])
                sh, _, ep = shot_context(c, v["shot_id"])
                n = annotation["frame"] - 1
                fps = ep["fps"]
                seconds, ff = divmod(n, fps)
                minutes, ss = divmod(seconds, 60)
                hh, mm = divmod(minutes, 60)
                annotation["episode_timecode"] = f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"
                annotation["shot_relative_frame"] = annotation["frame"] - sh["first"] + 1
        out["audit"] = [
            {k: x[k] for k in ("request_id", "revision", "actor", "action", "observed_at")}
            for x in c.execute("SELECT * FROM audit ORDER BY revision DESC LIMIT 100")
        ]
        return out
    finally:
        c.close()


def verify_version(path, version_id, root):
    c = open_db(path, True)
    try:
        c.execute("BEGIN")
        v = row(c, "versions", version_id)
        verified = evidence(c, v, root)
        return {
            "version_id": v["id"],
            "artifact_sha256": v["artifact_sha256"],
            "effective_state": effective(c, v),
            "verified_bytes": verified,
            "render_authorized": False,
            "publication_authorized": False,
        }
    finally:
        c.close()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    x = sub.add_parser("init")
    x.add_argument("--apply", action="store_true")
    sub.add_parser("status")
    x = sub.add_parser("verify")
    x.add_argument("--version", required=True)
    x.add_argument("--artifact-root", required=True)
    x = sub.add_parser("apply")
    x.add_argument("--actor", required=True)
    x.add_argument("--request", required=True)
    x.add_argument("--artifact-root")
    x.add_argument("--commit", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.command == "init":
            if a.apply:
                init(a.db)
            out = {"dry_run": not a.apply, "initialized": a.apply}
        elif a.command == "status":
            out = status(a.db)
        elif a.command == "verify":
            out = verify_version(a.db, a.version, a.artifact_root)
        else:
            with open(a.request, "rb") as f:
                raw = f.read(65537)
            require(len(raw) <= 65536, "request too large")
            r = json_unique(raw)
            out = apply(a.db, a.actor, r, a.artifact_root, dry_run=not a.commit)
        print(json.dumps(out, sort_keys=True, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, sqlite3.Error, TypeError, KeyError) as e:
        p.exit(2, f"error: {e}\n")


if __name__ == "__main__":
    raise SystemExit(main())
