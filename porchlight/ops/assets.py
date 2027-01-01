"""Private asset catalog, searchable metadata and reproducible scene manifests.

Run with python -m porchlight.ops.assets --db PRIVATE_DB --root PRIVATE_ASSETS ...
The root is never written to the database or output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

KINDS = {"character", "prop", "environment", "rig", "animation", "vfx"}
RIGHTS = {"approved", "unknown", "restricted", "rejected"}
STATUSES = {"active", "review", "retired"}
TOKENS = re.compile(r"[\w]+", re.UNICODE)
ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    asset_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    variant TEXT NOT NULL,
    version TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL,
    private_relpath TEXT NOT NULL,
    metadata TEXT NOT NULL,
    UNIQUE(name COLLATE NOCASE, kind, variant COLLATE NOCASE, version)
);
CREATE INDEX IF NOT EXISTS assets_kind ON assets(kind);
"""


def _hash(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fp:
        while block := fp.read(1024 * 1024):
            size += len(block)
            h.update(block)
    return h.hexdigest(), size


def _key(value: str, field: str) -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError(f"{field} requires a safe stable identifier")
    return value


def _text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValueError(f"{field} requires nonempty descriptive text (max 512 chars)")
    if any(ch in value for ch in ("\x00", "\n", "\r")):
        raise ValueError(f"{field} requires single-line text")
    return value.strip()


def _labels(values: list[str] | tuple[str, ...], field: str) -> list[str]:
    if not isinstance(values, (list, tuple)) or len(values) > 128:
        raise ValueError(f"{field} must be an array of at most 128 labels")
    return sorted({_text(v, field) for v in values}, key=str.casefold)


def _source(value: str) -> str:
    """A provenance label, or credential-free public HTTPS URL, never a file path."""
    source = _text(value, "source")
    if source.startswith("https://"):
        url = urlsplit(source)
        if not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("source URL must not contain credentials, query or fragment")
    elif "/" in source or "\\" in source or ":" in source:
        raise ValueError("source must be a descriptive label or public HTTPS URL, not a private path")
    return source


def _scale(value: list[float] | tuple[float, ...] | None) -> list[float] | None:
    if value is None:
        return None
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError("scale_m requires three positive meter dimensions")
    if any(
        isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0
        for v in value
    ):
        raise ValueError("scale_m requires three positive finite meter dimensions")
    return [float(v) for v in value]


def _terms(value: str) -> set[str]:
    # Search across case, hyphenation and underscore-separated Blender identifiers.
    terms = TOKENS.findall(value.casefold().replace("_", " "))
    return {term for term in terms if term}


class Catalog:
    def __init__(self, db: str | Path, root: str | Path):
        self.root = Path(root).expanduser().resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("asset root must be a private directory")
        db = Path(db).expanduser()
        db.parent.mkdir(parents=True, exist_ok=True)
        # Create the private database with restrictive permissions. Do not place
        # the DB or root in a tracked/public workspace.
        if not db.exists():
            try:
                fd = os.open(db, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
            except FileExistsError:
                pass
        self.conn = sqlite3.connect(db)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()

    def _path(self, value: str | Path) -> Path:
        given = Path(value)
        path = (given if given.is_absolute() else self.root / given).resolve(strict=False)
        if not path.is_relative_to(self.root):
            raise ValueError("asset file must resolve inside the configured private root")
        return path

    def register(
        self,
        path: str | Path,
        *,
        asset_id: str,
        name: str,
        kind: str,
        variant: str = "default",
        version: str = "1",
        labels: list[str] = (),
        scale_m: list[float] | None = None,
        contacts: list[str] = (),
        rig_compatibility: list[str] = (),
        source: str = "unknown",
        license: str = "unknown",
        rights: str = "unknown",
        status: str = "review",
    ) -> dict:
        asset_id, variant, version = (
            _key(v, f) for v, f in [(asset_id, "asset_id"), (variant, "variant"), (version, "version")]
        )
        name = _text(name, "name")
        kind = kind.casefold()
        if kind not in KINDS or rights not in RIGHTS or status not in STATUSES:
            raise ValueError("invalid kind, rights or status")
        license = _text(license, "license")
        source = _source(source)
        if rights == "approved" and (source.casefold() == "unknown" or license.casefold() == "unknown"):
            raise ValueError("approved rights require known source and license")
        metadata = {
            "labels": _labels(labels, "labels"),
            "scale_m": _scale(scale_m),
            "contacts": _labels(contacts, "contacts"),
            "rig_compatibility": _labels(rig_compatibility, "rig_compatibility"),
            "source": source,
            "license": license,
            "rights": rights,
            "status": status,
        }
        asset_path = self._path(path)
        if not asset_path.is_file():
            raise ValueError("asset file missing or not a regular file")
        try:
            digest, size = _hash(asset_path)
        except OSError:
            raise ValueError("asset file cannot be read") from None
        if not size:
            raise ValueError("asset file is empty")
        stored = json.dumps(metadata, sort_keys=True)
        relpath = asset_path.relative_to(self.root).as_posix()
        row = (asset_id, name, kind, variant, version, digest, size, relpath, stored)
        # The transaction serializes conflicting inserts from concurrent workers.
        with self.conn:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                existing = self.conn.execute(
                    "SELECT * FROM assets WHERE sha256 = ? OR asset_id = ? OR (name = ? COLLATE NOCASE AND kind = ? AND variant = ? COLLATE NOCASE AND version = ?)",
                    (digest, asset_id, name, kind, variant, version),
                ).fetchall()
                if existing:
                    if len(existing) == 1 and tuple(existing[0]) == row:
                        return self._public(existing[0])
                    if any(r["sha256"] == digest for r in existing):
                        raise ValueError("duplicate content already registered; reuse its asset ID")
                    raise ValueError(
                        "asset ID or name/variant/version already registered; use a new version"
                    )
                self.conn.execute("INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?)", row)
            except sqlite3.IntegrityError:
                raise ValueError("asset conflicts with existing catalog record") from None
        return self.get(asset_id)

    @staticmethod
    def _public(row: sqlite3.Row) -> dict:
        public = {k: row[k] for k in row.keys() if k not in {"private_relpath", "metadata"}}
        return public | json.loads(row["metadata"])

    def _row(self, asset_id: str) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM assets WHERE asset_id=?", (asset_id,)).fetchone()
        if row is None:
            raise ValueError(f"unknown asset ID: {asset_id}")
        return row

    def get(self, asset_id: str) -> dict:
        return self._public(self._row(asset_id))

    def review(self, asset_id: str, *, source: str, license: str, rights: str, status: str) -> dict:
        """Explicit human/operator-provided review metadata; never infer rights."""
        if rights not in RIGHTS or status not in STATUSES:
            raise ValueError("invalid rights or status")
        source, license = _source(source), _text(license, "license")
        if rights == "approved" and (source.casefold() == "unknown" or license.casefold() == "unknown"):
            raise ValueError("approved rights require known source and license")
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self._row(asset_id)
            if rights == "approved" and self._integrity(row) is not None:
                raise ValueError("cannot approve asset with missing or changed file")
            metadata = json.loads(row["metadata"])
            metadata.update(source=source, license=license, rights=rights, status=status)
            self.conn.execute(
                "UPDATE assets SET metadata=? WHERE asset_id=?",
                (json.dumps(metadata, sort_keys=True), asset_id),
            )
        return self.get(asset_id)

    def search(
        self,
        query: str = "",
        *,
        kind: str | None = None,
        labels: list[str] = (),
        rig: str | None = None,
        approved_only: bool = False,
        license_filter: str | None = None,
        source_filter: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        if kind is not None and kind.casefold() not in KINDS:
            raise ValueError("invalid asset kind")
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        license_filter = _text(license_filter, "license") if license_filter is not None else None
        source_filter = _source(source_filter) if source_filter is not None else None
        rows = self.conn.execute(
            "SELECT * FROM assets" + (" WHERE kind=?" if kind else ""),
            (kind.casefold(),) if kind else (),
        ).fetchall()
        results = []
        query_terms = _terms(query)
        required_labels = {s.casefold() for s in labels}
        for row in rows:
            item = self._public(row)
            if approved_only and (item["rights"] != "approved" or item["status"] != "active"):
                continue
            if license_filter is not None and item["license"].casefold() != license_filter.casefold():
                continue
            if source_filter is not None and item["source"] != source_filter:
                continue
            if not required_labels.issubset({s.casefold() for s in item["labels"]}):
                continue
            if rig is not None and rig.casefold() not in {
                s.casefold() for s in item["rig_compatibility"]
            }:
                continue
            fields = [
                (8, [item["name"]]),
                (6, item["labels"]),
                (5, [item["asset_id"]]),
                (4, [item["kind"], item["variant"]]),
                (3, item["contacts"]),
                (2, item["rig_compatibility"]),
                (1, [item["source"], item["license"]]),
            ]
            scores = {term: 0 for term in query_terms}
            for weight, values in fields:
                match = set().union(*(_terms(v) for v in values)) if values else set()
                for term in query_terms & match:
                    scores[term] += weight
            if query_terms and not all(scores.values()):
                continue
            score = sum(scores.values())
            if query.strip() and query.strip().casefold() == item["name"].casefold():
                score += 20
            results.append((score, item))
        results.sort(key=lambda pair: (-pair[0], pair[1]["asset_id"]))
        return [item | {"score": score} for score, item in results[:limit]]

    def _integrity(self, row: sqlite3.Row) -> str | None:
        try:
            path = self._path(row["private_relpath"])
            if not path.is_file():
                return "missing_file"
            if not re.fullmatch(r"[a-f0-9]{64}", row["sha256"]):
                return "missing_or_invalid_hash"
            if _hash(path) != (row["sha256"], row["size_bytes"]):
                return "content_changed"
        except (OSError, ValueError, RuntimeError):
            return "unreadable_or_unsafe_path"
        return None

    def audit(self) -> dict:
        issues = []
        rows = self.conn.execute("SELECT * FROM assets ORDER BY asset_id").fetchall()
        for row in rows:
            item = self._public(row)
            checks = [self._integrity(row)]
            if item["rights"] != "approved":
                checks.append("rights_" + item["rights"])
            if item["license"].casefold() == "unknown" or item["source"].casefold() == "unknown":
                checks.append("provenance_unknown")
            if item["status"] != "active":
                checks.append("status_" + item["status"])
            issues.extend({"asset_id": item["asset_id"], "issue": check} for check in checks if check)
        return {"assets_checked": len(rows), "ready": not issues, "issues": issues}

    def manifest(self, scene_id: str, asset_ids: list[str]) -> dict:
        _key(scene_id, "scene_id")
        if not asset_ids or len(set(asset_ids)) != len(asset_ids):
            raise ValueError("manifest requires nonempty unique asset IDs")
        items = []
        for asset_id in asset_ids:
            row = self._row(asset_id)
            item = self._public(row)
            if item["rights"] != "approved" or item["status"] != "active":
                raise ValueError(f"asset {asset_id} is not active with approved rights")
            issue = self._integrity(row)
            if issue:
                raise ValueError(f"asset {asset_id}: {issue}")
            items.append(item)
        return {"schema_version": 1, "scene_id": scene_id, "assets": items}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="private SQLite file")
    parser.add_argument("--root", required=True, help="private root directory")
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register")
    reg.add_argument("path")
    reg.add_argument("--asset-id", required=True)
    reg.add_argument("--name", required=True)
    reg.add_argument("--kind", choices=sorted(KINDS), required=True)
    reg.add_argument("--variant", default="default")
    reg.add_argument("--version", default="1")
    for arg in ("label", "contact", "rig"):
        reg.add_argument("--" + arg, action="append", default=[])
    reg.add_argument("--scale-m", nargs=3, type=float)
    rev = sub.add_parser("review")
    rev.add_argument("asset_id")
    for p in (reg, rev):
        p.add_argument("--source", required=p is rev, default="unknown")
        p.add_argument("--license", required=p is rev, default="unknown")
        p.add_argument("--rights", choices=sorted(RIGHTS), required=p is rev, default="unknown")
        p.add_argument("--status", choices=sorted(STATUSES), required=p is rev, default="review")
    search = sub.add_parser("search")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--kind", choices=sorted(KINDS))
    search.add_argument("--label", action="append", default=[])
    search.add_argument("--rig")
    search.add_argument("--approved-only", action="store_true")
    search.add_argument("--license", help="Exact reviewed license label")
    search.add_argument("--source", help="Exact provenance label or public HTTPS URL")
    search.add_argument("--limit", type=int, default=50)
    sub.add_parser("audit")
    manifest = sub.add_parser("manifest")
    manifest.add_argument("scene_id")
    manifest.add_argument("asset_ids", nargs="+")
    args = parser.parse_args(argv)
    try:
        with Catalog(args.db, args.root) as cat:
            if args.command == "register":
                result = cat.register(
                    args.path,
                    asset_id=args.asset_id,
                    name=args.name,
                    kind=args.kind,
                    variant=args.variant,
                    version=args.version,
                    labels=args.label,
                    contacts=args.contact,
                    rig_compatibility=args.rig,
                    scale_m=args.scale_m,
                    source=args.source,
                    license=args.license,
                    rights=args.rights,
                    status=args.status,
                )
            elif args.command == "review":
                result = cat.review(
                    args.asset_id,
                    source=args.source,
                    license=args.license,
                    rights=args.rights,
                    status=args.status,
                )
            elif args.command == "search":
                result = cat.search(
                    args.query,
                    kind=args.kind,
                    labels=args.label,
                    rig=args.rig,
                    approved_only=args.approved_only,
                    license_filter=args.license,
                    source_filter=args.source,
                    limit=args.limit,
                )
            elif args.command == "manifest":
                result = cat.manifest(args.scene_id, args.asset_ids)
            else:
                result = cat.audit()
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 2 if args.command == "audit" and not result["ready"] else 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        # OS and database exceptions can include private paths or a local username.
        parser.exit(
            2, f"error: {exc if isinstance(exc, ValueError) else 'private catalog operation failed'}\n"
        )


if __name__ == "__main__":
    raise SystemExit(main())
