"""Private immutable local archive and exact/heuristic media duplicate advisor."""

from __future__ import annotations

import argparse
import ctypes
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .controller import Controller, content_sha, require, validate_manifest

SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
KINDS = {
    "blend",
    "frame",
    "media",
    "asset",
    "manifest",
    "receipt",
    "audio",
    "subtitle",
    "frame_sample",
    "document",
}
MAX_JSON = 16 * 1024 * 1024


def _json(data):
    def pairs(xs):
        result = {}
        for k, v in xs:
            require(k not in result, "duplicate JSON key")
            result[k] = v
        return result

    return json.loads(data, object_pairs_hook=pairs)


def _canon(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _rel(value):
    require(
        isinstance(value, str)
        and value
        and len(value) <= 1024
        and not any(ord(c) < 32 or ord(c) == 127 for c in value),
        "unsafe archive path",
    )
    p = PurePosixPath(value)
    require(
        not p.is_absolute()
        and bool(p.parts)
        and str(p) == value
        and all(x not in {".", ".."} for x in p.parts)
        and len(p.parts) <= 32
        and "\\" not in value,
        "unsafe archive path",
    )
    return p


def _directory(path, private=False):
    p = Path(path).absolute()
    require(
        p.resolve(strict=True) == p and p.is_dir() and not p.is_symlink(),
        "real directory required; symlink ancestors forbidden",
    )
    if private:
        st = p.stat()
        require(
            st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) & 0o077 == 0,
            "archive and destination parent must be private and owned by operator",
        )
    return p


@contextmanager
def _read(root, name):
    """Relative openat descent with no symlinks, regular files, and stable fd."""
    path = _rel(name)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        leaf = os.open(path.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(leaf, "rb") as f:
            before = os.fstat(f.fileno())
            require(stat.S_ISREG(before.st_mode), "archive entries must be regular files")
            yield f, before.st_size
            after = os.fstat(f.fileno())
            require(
                (before.st_ino, before.st_dev, before.st_mtime_ns, before.st_ctime_ns, before.st_size)
                == (after.st_ino, after.st_dev, after.st_mtime_ns, after.st_ctime_ns, after.st_size),
                "source changed during read",
            )
    finally:
        os.close(fd)


def _digest(root, name, limit, output=None):
    h = hashlib.sha256()
    n = 0
    with _read(root, name) as (f, size):
        require(size <= limit, "file exceeds byte limit")
        while True:
            block = f.read(1024 * 1024)
            if not block:
                break
            n += len(block)
            require(n <= limit, "byte limit exceeded")
            h.update(block)
            if output is not None:
                output.write(block)
        require(n == size, "file length changed")
    return h.hexdigest(), n


def _bounded_json(root, name):
    with _read(root, name) as (f, size):
        require(size <= MAX_JSON, "JSON too large")
        raw = f.read(MAX_JSON + 1)
        require(len(raw) == size, "JSON size changed")
        return _json(raw)


def _safe_name(value):
    require(isinstance(value, str) and SAFE.fullmatch(value), "invalid identity label")
    return value


def _digest_value(value):
    require(isinstance(value, str) and SHA.fullmatch(value), "invalid SHA256")
    return value


def _limit(limit, reserve):
    require(
        type(limit) is int and type(reserve) is int and 0 < limit <= 2**40 and reserve >= 0,
        "invalid byte/reserve limits",
    )


def _dhash(root, name):
    # Exact precomputed 9x8 8-bit grayscale, not a decoded arbitrary media file.
    with _read(root, name) as (f, size):
        require(size <= 256, "sample must be small PGM")
        data = f.read(257)
    m = re.fullmatch(rb"P5\s+9\s+8\s+255[ \t\r\n]([\s\S]{72})", data)
    require(m is not None, "sample must be binary P5 9x8 grayscale PGM without comments")
    a = m.group(1)
    value = 0
    for y in range(8):
        for x in range(8):
            value = (value << 1) | (a[y * 9 + x] > a[y * 9 + x + 1])
    return f"{value:016x}"


def make_manifest(source_root, spec, limit, *, now=None):
    _limit(limit, 0)
    root = _directory(source_root)
    require(
        isinstance(spec, dict)
        and set(spec) == {"schema", "source_id", "version", "entries"}
        and spec["schema"] == 1,
        "invalid snapshot specification",
    )
    _safe_name(spec["source_id"])
    _safe_name(spec["version"])
    entries = spec["entries"]
    require(isinstance(entries, list) and 0 < len(entries) <= 10000, "invalid entry count")
    seen = set()
    rows = []
    total = 0
    for item in entries:
        require(
            isinstance(item, dict) and set(item) == {"path", "kind", "source_identity"},
            "invalid archive entry",
        )
        path = str(_rel(item["path"]))
        require(path not in seen, "duplicate entry path")
        seen.add(path)
        require(item["kind"] in KINDS, "invalid entry kind")
        _safe_name(item["source_identity"])
        sha, size = _digest(root, path, limit - total)
        total += size
        require(total <= limit, "snapshot exceeds byte budget")
        row = dict(item, sha256=sha, bytes=size)
        if item["kind"] == "frame_sample":
            row["dhash64"] = _dhash(root, path)
        rows.append(row)
    # Reject file/ancestor collisions even for malicious restored manifests.
    require(
        not any(str(p) in seen for x in seen for p in PurePosixPath(x).parents if str(p) != "."),
        "entry path collision",
    )
    return {
        "schema": 1,
        "source_id": spec["source_id"],
        "version": spec["version"],
        "created_at": int(time.time() if now is None else now),
        "entries": sorted(rows, key=lambda r: r["path"]),
        "total_bytes": total,
    }


def validate_snapshot(m, limit):
    require(
        isinstance(m, dict)
        and set(m) == {"schema", "source_id", "version", "created_at", "entries", "total_bytes"}
        and m["schema"] == 1,
        "invalid snapshot manifest",
    )
    _safe_name(m["source_id"])
    _safe_name(m["version"])
    require(type(m["created_at"]) is int and m["created_at"] >= 0, "invalid timestamp")
    require(
        isinstance(m["entries"], list) and 0 < len(m["entries"]) <= 10000, "invalid manifest entries"
    )
    seen = set()
    total = 0
    for r in m["entries"]:
        require(
            isinstance(r, dict)
            and set(r)
            == {"path", "kind", "source_identity", "sha256", "bytes"}
            | ({"dhash64"} if r.get("kind") == "frame_sample" else set()),
            "invalid manifest entry",
        )
        p = str(_rel(r["path"]))
        require(p not in seen, "duplicate path")
        seen.add(p)
        require(r["kind"] in KINDS, "invalid kind")
        _safe_name(r["source_identity"])
        _digest_value(r["sha256"])
        require(type(r["bytes"]) is int and r["bytes"] >= 0, "invalid size")
        total += r["bytes"]
        require(total <= limit, "archive byte limit exceeded")
        if "dhash64" in r:
            require(
                isinstance(r["dhash64"], str) and re.fullmatch("[a-f0-9]{16}", r["dhash64"]),
                "invalid sample hash",
            )
    require(
        not any(str(p) in seen for x in seen for p in PurePosixPath(x).parents if str(p) != "."),
        "entry path collision",
    )
    require(type(m["total_bytes"]) is int and m["total_bytes"] == total, "manifest size mismatch")
    return m


def init_archive(path):
    p = Path(path).absolute()
    _directory(p.parent, True)
    p.mkdir(mode=0o700)
    (p / "objects").mkdir(mode=0o700)
    (p / "manifests").mkdir(mode=0o700)
    return str(p)


def archive_root(path):
    p = _directory(path, True)
    for d in ("objects", "manifests"):
        _directory(p / d, True)
    return p


def _obj(sha):
    return "objects/" + _digest_value(sha)


def _verified_object(root, row):
    return _digest(root, _obj(row["sha256"]), row["bytes"]) == (row["sha256"], row["bytes"])


def snapshot_plan(archive, source, spec, limit, reserve, *, now=None):
    _limit(limit, reserve)
    root = archive_root(archive)
    source = _directory(source)
    require(
        root != source and root not in source.parents and source not in root.parents,
        "source and archive directories must not contain one another",
    )
    m = make_manifest(source, spec, limit, now=now)
    validate_snapshot(m, limit)
    for _, old in list_snapshots(root, limit):
        if (old["source_id"], old["version"]) == (m["source_id"], m["version"]):
            require(
                old["entries"] == m["entries"], "snapshot version is immutable; choose a new version"
            )
            m = old
            break
    unique = {r["sha256"]: r for r in m["entries"]}
    new = 0
    for sha, row in unique.items():
        p = root / _obj(sha)
        if p.exists() or p.is_symlink():
            require(_verified_object(root, row), "existing archive object corrupted")
        else:
            new += row["bytes"]
    needed = new + len(_canon(m))
    free = shutil.disk_usage(root).free
    require(free - needed >= reserve, "insufficient archive disk headroom")
    return {
        "schema": 1,
        "dry_run": True,
        "snapshot_sha256": content_sha(m),
        "manifest": m,
        "new_object_bytes": new,
        "free_bytes": free,
        "reserved_bytes": reserve,
    }


@contextmanager
def _lock(root):
    fd = os.open(root / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a+b") as f:
        st = os.fstat(f.fileno())
        require(
            stat.S_ISREG(st.st_mode)
            and st.st_uid == os.geteuid()
            and stat.S_IMODE(st.st_mode) & 0o077 == 0,
            "unsafe archive lock",
        )
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _immutable_file(target, writer):
    fd, temp = tempfile.mkstemp(prefix=".staging-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            writer(f)
            f.flush()
            os.fsync(f.fileno())
        os.link(temp, target, follow_symlinks=False)  # atomic no replace
        _fsync_dir(target.parent)
    finally:
        Path(temp).unlink(missing_ok=True)


def snapshot(archive, source, spec, limit, reserve, apply=False):
    if not apply:
        return snapshot_plan(archive, source, spec, limit, reserve)
    root = archive_root(archive)
    source = _directory(source)
    with _lock(root):
        result = snapshot_plan(root, source, spec, limit, reserve)
        m = result["manifest"]
        ident = result["snapshot_sha256"]
        for row in m["entries"]:
            target = root / _obj(row["sha256"])
            if target.exists():
                require(_verified_object(root, row), "archive object changed")
                continue
            require(shutil.disk_usage(root).free - row["bytes"] >= reserve, "disk headroom lost")

            def writer(f, row=row):
                require(
                    _digest(source, row["path"], row["bytes"], f) == (row["sha256"], row["bytes"]),
                    "planned source changed",
                )

            _immutable_file(target, writer)
            require(_verified_object(root, row), "new archive object verification failed")
        target = root / "manifests" / (ident + ".json")
        require(shutil.disk_usage(root).free - len(_canon(m)) >= reserve, "manifest disk headroom lost")
        if not target.exists():
            _immutable_file(target, lambda f: f.write(_canon(m)))
        require(
            content_sha(_bounded_json(root, "manifests/" + ident + ".json")) == ident,
            "manifest verification failed",
        )
        return result | {"dry_run": False, "state": "verified_snapshot"}


def load_snapshot(archive, ident, limit):
    root = archive_root(archive)
    _digest_value(ident)
    m = _bounded_json(root, "manifests/" + ident + ".json")
    require(content_sha(m) == ident, "manifest digest mismatch")
    return validate_snapshot(m, limit)


def _rename_noreplace(source, dest):
    # Linux renameat2 is atomic even if another process creates destination.
    libc = ctypes.CDLL(None, use_errno=True)
    fn = getattr(libc, "renameat2", None)
    require(fn is not None, "atomic no-replace restore unsupported")
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    if fn(-100, os.fsencode(source), -100, os.fsencode(dest), 1) != 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))


def restore(archive, ident, destination, limit, reserve, apply=False):
    _limit(limit, reserve)
    root = archive_root(archive)
    m = load_snapshot(root, ident, limit)
    dest = Path(destination).absolute()
    parent = _directory(dest.parent, True)
    require(
        not dest.exists() and not dest.is_symlink() and dest.name not in {".", ".."},
        "restore destination must be new",
    )
    require(root not in dest.parents, "restore may not write inside archive")
    for row in m["entries"]:
        require(_verified_object(root, row), "archive object missing/corrupt")
    require(
        shutil.disk_usage(parent).free - m["total_bytes"] >= reserve,
        "insufficient restore disk headroom",
    )
    report = {
        "schema": 1,
        "dry_run": not apply,
        "snapshot_sha256": ident,
        "files": len(m["entries"]),
        "bytes": m["total_bytes"],
        "state": "verified_restore_plan",
    }
    if not apply:
        return report
    with _lock(root):
        stage = Path(tempfile.mkdtemp(prefix=".restore-", dir=parent))
        try:
            for row in m["entries"]:
                target = stage / row["path"]
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                require(
                    shutil.disk_usage(parent).free - row["bytes"] >= reserve,
                    "restore disk headroom lost",
                )
                with target.open("xb") as f:
                    os.fchmod(f.fileno(), 0o600)
                    require(
                        _digest(root, _obj(row["sha256"]), row["bytes"], f)
                        == (row["sha256"], row["bytes"]),
                        "archive changed during restore",
                    )
                    f.flush()
                    os.fsync(f.fileno())
                require(
                    _digest(stage, row["path"], row["bytes"]) == (row["sha256"], row["bytes"]),
                    "restored file verification failed",
                )
            for directory, _, _ in os.walk(stage, topdown=False):
                _fsync_dir(directory)
            _rename_noreplace(stage, dest)
            _fsync_dir(parent)
            return report | {"state": "verified_restored_new_destination"}
        finally:
            if stage.exists():
                shutil.rmtree(stage)  # only this private new staging directory


def list_snapshots(root, limit):
    folder = root / "manifests"
    paths = sorted(folder.glob("*.json"))
    require(len(paths) <= 1000, "manifest count exceeds audit bound")
    rows = []
    for path in paths:
        ident = path.stem
        _digest_value(ident)
        m = load_snapshot(root, ident, limit)
        rows.append((ident, m))
    return rows


def retention(archive, limit, keep_latest=3, days=30, now=None):
    require(
        type(keep_latest) is int
        and 1 <= keep_latest <= 1000
        and type(days) is int
        and 1 <= days <= 3650,
        "invalid retention policy",
    )
    root = archive_root(archive)
    now = int(time.time() if now is None else now)
    groups = {}
    for ident, m in list_snapshots(root, limit):
        groups.setdefault(m["source_id"], []).append((ident, m))
    keep = []
    older = []
    for rows in groups.values():
        for i, (ident, m) in enumerate(
            sorted(rows, key=lambda x: (x[1]["created_at"], x[0]), reverse=True)
        ):
            (keep if i < keep_latest or m["created_at"] >= now - days * 86400 else older).append(ident)
    return {
        "schema": 1,
        "dry_run": True,
        "keep": sorted(keep),
        "older_review_only": sorted(older),
        "deletion_authorized": False,
        "note": "No files or objects deleted; shared content cannot be removed based on this advice.",
    }


def _db(path):
    p = Path(path).absolute()
    require(
        p.resolve(strict=True) == p and p.is_file() and not p.is_symlink(),
        "regular database path required",
    )
    con = sqlite3.connect(p.as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def audit(archive, limit, asset_db=None, controller_db=None, publishing_db=None):
    _limit(limit, 0)
    root = archive_root(archive)
    all_rows = []
    objects = {}
    source_refs = {}
    verified = []
    problems = []
    audit_bytes = 0
    for ident, m in list_snapshots(root, limit):
        for row in m["entries"]:
            all_rows.append(
                row | {"snapshot_sha256": ident, "source_id": m["source_id"], "version": m["version"]}
            )
            require(len(all_rows) <= 100000, "audit entry limit exceeded")
            sha = row["sha256"]
            if sha not in objects:
                audit_bytes += row["bytes"]
                require(audit_bytes <= limit, "audit total object byte budget exceeded")
                try:
                    objects[sha] = _verified_object(root, row)
                except (ValueError, OSError):
                    objects[sha] = False
            elif objects[sha] and row["bytes"] != (root / _obj(sha)).stat().st_size:
                objects[sha] = False
    sizes = {r["sha256"]: r["bytes"] for r in all_rows}
    require(sum(sizes.values()) <= limit, "audit total object byte budget exceeded")
    for r in all_rows:
        sha = r["sha256"]
        if not objects[sha]:
            problems.append(
                {
                    "sha256": sha,
                    "snapshot_sha256": r["snapshot_sha256"],
                    "reason": "missing/corrupt object",
                }
            )
            continue
        if r["kind"] == "frame_sample":
            try:
                require(_dhash(root, _obj(sha)) == r["dhash64"], "sample fingerprint mismatch")
            except (ValueError, OSError):
                problems.append({"sha256": sha, "reason": "sample fingerprint mismatch"})
                continue
        verified.append(r)
        if r["kind"] in {"media", "frame", "frame_sample"}:
            source_refs.setdefault(sha, set()).add(r["source_identity"])
    exact = [
        {"sha256": sha, "source_identities": sorted(ids), "cross_identity_duplicate": len(ids) > 1}
        for sha, ids in sorted(source_refs.items())
        if len(ids) > 1
    ]
    samples = {
        (r["sha256"], r["source_identity"]): r["dhash64"]
        for r in verified
        if r["kind"] == "frame_sample"
    }
    require(len(samples) <= 500, "near-duplicate sample limit exceeded")
    near = []
    pairs = list(samples.items())
    for i, ((sha_a, id_a), h_a) in enumerate(pairs):
        for (sha_b, id_b), h_b in pairs[i + 1 :]:
            if id_a == id_b or sha_a == sha_b:
                continue
            dist = (int(h_a, 16) ^ int(h_b, 16)).bit_count()
            if dist <= 6:
                near.append(
                    {
                        "left_sha256": sha_a,
                        "right_sha256": sha_b,
                        "left_source_identity": id_a,
                        "right_source_identity": id_b,
                        "hamming_distance": dist,
                        "heuristic_only": True,
                    }
                )
                if len(near) >= 1000:
                    break
        if len(near) >= 1000:
            break
    hashes = {r["sha256"] for r in verified}
    asset_matches = []
    frame_matches = []
    published = []
    if asset_db:
        con = _db(asset_db)
        try:
            for r in con.execute("SELECT asset_id,sha256,size_bytes FROM assets"):
                if r["sha256"] in hashes and sizes[r["sha256"]] == r["size_bytes"]:
                    asset_matches.append(
                        {
                            "asset_id": r["asset_id"],
                            "sha256": r["sha256"],
                            "catalog_identity_only": True,
                        }
                    )
        finally:
            con.close()
    if controller_db:
        with Controller(controller_db, read_only=True) as c:
            for r in c.conn.execute(
                "SELECT a.*,j.manifest,j.manifest_sha,j.input_sha FROM allocations a JOIN jobs j USING(job_id) WHERE a.state='validated'"
            ):
                receipt = json.loads(r["receipt"])
                matches = [x for x in receipt.get("outputs", []) if x.get("sha256") in hashes]
                if not matches:
                    continue
                try:
                    manifest = json.loads(r["manifest"])
                    validate_manifest(manifest)
                    require(
                        content_sha(manifest) == r["manifest_sha"]
                        and content_sha(receipt) == r["receipt_sha"],
                        "controller digest mismatch",
                    )
                    Controller._verify_receipt(r, receipt, r["artifact_path"])
                    frame_matches.extend(
                        {
                            "allocation": r["id"],
                            "job_id": r["job_id"],
                            "frame": x["frame"],
                            "sha256": x["sha256"],
                        }
                        for x in matches
                        if x["bytes"] == sizes[x["sha256"]]
                    )
                except (ValueError, OSError, TypeError, KeyError):
                    problems.append(
                        {
                            "allocation": r["id"],
                            "reason": "controller receipt/artifact revalidation failed",
                        }
                    )
            for r in c.conn.execute("SELECT platform,content_sha,state,job_id FROM publications"):
                if r["content_sha"] in hashes:
                    published.append(
                        dict(r) | {"source": "controller_publications", "hold_duplicate": True}
                    )
    if publishing_db:
        con = _db(publishing_db)
        try:
            for t in ("publishing_receipts", "publishing_drafts"):
                query = (
                    "SELECT platform,account_id,media_sha256"
                    + (",status" if t == "publishing_receipts" else "")
                    + " FROM "
                    + t
                )
                for r in con.execute(query):
                    if r["media_sha256"] in hashes:
                        published.append(dict(r) | {"source": t, "hold_duplicate": True})
        finally:
            con.close()
    return {
        "schema": 1,
        "dry_run": True,
        "archive_object_count": len(objects),
        "verified_objects": sum(objects.values()),
        "problems": problems,
        "exact_cross_identity_duplicates": exact,
        "near_duplicate_frame_samples": near,
        "near_duplicate_limit_reached": len(near) >= 1000,
        "asset_catalog_hash_matches": asset_matches,
        "revalidated_controller_frame_matches": frame_matches,
        "publication_duplicate_holds": published,
        "publication_checks_supplied": {
            "controller": bool(controller_db),
            "publishing": bool(publishing_db),
        },
        "publication_authorized": False,
        "originality_claim": False,
        "notes": [
            "Exact hash means identical bytes only, not infringement or originality.",
            "Near-duplicate dHash is a review cue susceptible to flat images and cropping; it is not a plagiarism determination.",
            "Missing provider receipts are unknown and do not authorize upload.",
        ],
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", required=True)
    p.add_argument("--max-bytes", type=int, default=20 * 1024**3)
    p.add_argument("--reserve-bytes", type=int, default=1024**3)
    sp = p.add_subparsers(dest="command", required=True)
    q = sp.add_parser("init")
    q.add_argument("--apply", action="store_true")
    q = sp.add_parser("snapshot")
    q.add_argument("--source", required=True)
    q.add_argument("--spec", required=True)
    q.add_argument("--apply", action="store_true")
    q = sp.add_parser("restore")
    q.add_argument("--snapshot", required=True)
    q.add_argument("--destination", required=True)
    q.add_argument("--apply", action="store_true")
    q = sp.add_parser("retention")
    q.add_argument("--keep-latest", type=int, default=3)
    q.add_argument("--days", type=int, default=30)
    q = sp.add_parser("audit")
    q.add_argument("--asset-db")
    q.add_argument("--controller-db")
    q.add_argument("--publishing-db")
    a = p.parse_args(argv)
    try:
        if a.command == "init":
            result = {
                "dry_run": not a.apply,
                "archive": init_archive(a.archive) if a.apply else str(Path(a.archive).absolute()),
            }
        elif a.command == "snapshot":
            path = Path(a.spec).absolute()
            result = snapshot(
                a.archive,
                a.source,
                _bounded_json(path.parent, path.name),
                a.max_bytes,
                a.reserve_bytes,
                a.apply,
            )
        elif a.command == "restore":
            result = restore(
                a.archive, a.snapshot, a.destination, a.max_bytes, a.reserve_bytes, a.apply
            )
        elif a.command == "retention":
            result = retention(a.archive, a.max_bytes, a.keep_latest, a.days)
        else:
            result = audit(a.archive, a.max_bytes, a.asset_db, a.controller_db, a.publishing_db)
        print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, TypeError, KeyError, sqlite3.Error) as e:
        p.exit(2, f"error: {e}\n")


if __name__ == "__main__":
    raise SystemExit(main())
