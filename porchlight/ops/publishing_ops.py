"""Local SQLite publishing ledger, not a platform writer."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
UTC = timezone.utc
SLOT_HOURS = (9, 13, 18)
PLATFORMS = ("youtube", "tiktok")
ACTIVE = {"scheduled", "published", "unknown"}
STATES = ACTIVE | {"cancelled", "failed"}
GATES = (
    "creator_approved",
    "rights_confirmed",
    "ai_label_required",
    "ai_label_approved",
    "made_for_kids",
    "audience_approved",
)


class PublishingError(ValueError):
    """Fail-closed validation error; no external action occurred."""


def required(v, key):
    if not isinstance(v, str) or not v.strip():
        raise PublishingError(f"{key} required")
    return v.strip()


def sha256(v, optional=False):
    if optional and v is None:
        return None
    if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v):
        raise PublishingError("exact lowercase SHA-256 required")
    return v


def media_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def aware(v):
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00")) if isinstance(v, str) else v
        if not isinstance(dt, datetime) or dt.utcoffset() is None:
            raise ValueError()
        return dt.astimezone(UTC)
    except (ValueError, TypeError, OverflowError, AttributeError) as ex:
        raise PublishingError("ISO timestamp with explicit timezone required") from ex


def stamp(v):
    return aware(v).isoformat(timespec="seconds")


def day(v):
    return aware(v).astimezone(ET).date()


def is_slot(v):
    local = aware(v).astimezone(ET)
    return local.hour in SLOT_HOURS and not (local.minute or local.second or local.microsecond)


def story_part(story, part):
    if (story is None) != (part is None) or (
        part is not None and (type(part) is not int or part not in (1, 2))
    ):
        raise PublishingError("story_id and part (1 or 2) must occur together")
    return (required(story, "story_id"), part) if story is not None else (None, None)


def caption_next(v):
    local = aware(v).astimezone(ET)
    return (
        f"Part 2 drops {local:%A, %B} {local.day} at {local:%I:%M %p}".replace("at 0", "at ")
        + " ET. Follow so you don’t miss it!"
    )


def slots(start, days, now=None):
    start = date.fromisoformat(start) if isinstance(start, str) else start
    if (
        not isinstance(start, date)
        or isinstance(start, datetime)
        or type(days) is not int
        or not 1 <= days <= 365
    ):
        raise PublishingError("date and days 1..365 required")
    cutoff = aware(now) if now is not None else datetime.now(UTC)
    return [
        slot.astimezone(UTC)
        for n in range(days)
        for h in SLOT_HOURS
        if (slot := datetime.combine(start + timedelta(days=n), time(h), ET)).astimezone(UTC) > cutoff
    ]


class PublishingStore:
    """Local recommendations only. An exact hash binds decisions to bytes."""

    def __init__(self, path):
        self.conn = sqlite3.connect(path, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS publishing_assets(
          media_sha256 TEXT PRIMARY KEY,title TEXT NOT NULL,story_id TEXT,part INTEGER,
          creator_approved INTEGER,rights_confirmed INTEGER,ai_label_required INTEGER,
          ai_label_approved INTEGER,made_for_kids INTEGER,audience_approved INTEGER);
        CREATE TABLE IF NOT EXISTS publishing_receipts(
          platform TEXT NOT NULL,account_id TEXT NOT NULL,receipt_id TEXT NOT NULL,
          scheduled_at TEXT,title TEXT NOT NULL,status TEXT NOT NULL,media_sha256 TEXT,
          story_id TEXT,part INTEGER,source TEXT NOT NULL,receipt_seen_at TEXT NOT NULL,
          platform_post_id TEXT,post_id TEXT,
          PRIMARY KEY(platform,account_id,receipt_id));
        CREATE INDEX IF NOT EXISTS publishing_hash ON publishing_receipts(platform,account_id,media_sha256);
        CREATE TABLE IF NOT EXISTS publishing_drafts(
          platform TEXT NOT NULL,account_id TEXT NOT NULL,media_sha256 TEXT NOT NULL REFERENCES publishing_assets,
          scheduled_at TEXT NOT NULL,PRIMARY KEY(platform,account_id,media_sha256),UNIQUE(platform,account_id,scheduled_at));
        CREATE TABLE IF NOT EXISTS publishing_snapshots(
          platform TEXT NOT NULL,account_id TEXT NOT NULL,observed_at TEXT NOT NULL,complete INTEGER NOT NULL,
          PRIMARY KEY(platform,account_id));
        CREATE TABLE IF NOT EXISTS publishing_drift(
          platform TEXT NOT NULL,account_id TEXT NOT NULL,code TEXT NOT NULL,detail TEXT NOT NULL,
          observed_at TEXT NOT NULL,PRIMARY KEY(platform,account_id,code,detail));
        """)

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def rows(self, q, args=()):
        return [dict(r) for r in self.conn.execute(q, args)]

    def upsert_asset(self, media_sha256, title, story_id=None, part=None, **decisions):
        sha, title = sha256(media_sha256), required(title, "title")
        story_id, part = story_part(story_id, part)
        if set(decisions) - set(GATES) or any(
            type(v) is not bool and v is not None for v in decisions.values()
        ):
            raise PublishingError("approval fields must be known Boolean or null values")
        previous = self.conn.execute(
            "SELECT * FROM publishing_assets WHERE media_sha256=?", (sha,)
        ).fetchone()
        if previous and (previous["story_id"], previous["part"]) != (story_id, part):
            raise PublishingError("exact asset identity cannot change")
        vals = (sha, title, story_id, part, *(decisions.get(k) for k in GATES))
        with self.conn:
            self.conn.execute(
                """INSERT INTO publishing_assets VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(media_sha256) DO UPDATE SET
                title=excluded.title,creator_approved=excluded.creator_approved,rights_confirmed=excluded.rights_confirmed,
                ai_label_required=excluded.ai_label_required,ai_label_approved=excluded.ai_label_approved,made_for_kids=excluded.made_for_kids,
                audience_approved=excluded.audience_approved""",
                vals,
            )
        return self.asset(sha)

    def asset(self, sha):
        r = self.conn.execute(
            "SELECT * FROM publishing_assets WHERE media_sha256=?", (sha256(sha),)
        ).fetchone()
        if r is None:
            raise PublishingError("unknown media hash")
        return dict(r)

    @staticmethod
    def approval_issues(asset):
        issues = [
            key
            for key in ("creator_approved", "rights_confirmed", "audience_approved")
            if asset[key] != 1
        ]
        if asset["ai_label_required"] is None or asset["ai_label_approved"] != 1:
            issues.append("ai_disclosure")
        if asset["made_for_kids"] is None:
            issues.append("coppa_audience")
        return issues

    def account(self, platform, account_id):
        if platform not in PLATFORMS:
            raise PublishingError("unsupported platform")
        return platform, required(account_id, "account_id")

    def receipts(self, platform, account_id):
        return self.rows(
            "SELECT * FROM publishing_receipts WHERE platform=? AND account_id=? ORDER BY scheduled_at,receipt_id",
            self.account(platform, account_id),
        )

    def drafts(self, platform, account_id):
        rows = self.rows(
            """SELECT d.*,a.title,a.story_id,a.part,a.creator_approved,a.rights_confirmed,
          a.ai_label_required,a.ai_label_approved,a.made_for_kids,a.audience_approved
          FROM publishing_drafts d JOIN publishing_assets a USING(media_sha256)
          WHERE platform=? AND account_id=? ORDER BY scheduled_at""",
            self.account(platform, account_id),
        )
        for row in rows:
            row["approval_issues"] = self.approval_issues(row)
            row["state"] = "blocked" if row["approval_issues"] else "draft"
        return rows

    def drift(self, platform, account_id):
        return self.rows(
            "SELECT code,detail,observed_at FROM publishing_drift WHERE platform=? AND account_id=? ORDER BY code,detail",
            self.account(platform, account_id),
        )

    def import_receipts(self, platform, account_id, rows, *, observed_at, complete=False):
        """Import real receipt evidence; never infer hash, release approval or free slot from absence."""
        platform, account_id = self.account(platform, account_id)
        scope = (platform, account_id)
        observed_at = stamp(observed_at)
        if type(complete) is not bool:
            raise PublishingError("complete must be a Boolean")
        parsed = {}
        for r in rows:
            if (r.get("platform"), r.get("account_id")) != scope:
                raise PublishingError("receipt platform/account mismatch")
            vid = required(r.get("receipt_id", r.get("video_id")), "receipt_id")
            if r.get("receipt_id") and r.get("video_id") and r["receipt_id"] != r["video_id"]:
                raise PublishingError("conflicting receipt_id and video_id aliases")
            native_id = r.get("platform_post_id")
            if platform == "youtube":
                if native_id is not None and native_id != vid:
                    raise PublishingError("YouTube receipt ID must be native video ID")
                native_id = vid
            if native_id is not None:
                native_id = required(native_id, "platform_post_id")
            post_id = r.get("post_id")
            if post_id is not None:
                post_id = required(post_id, "post_id")
            if vid in parsed:
                raise PublishingError("duplicate receipt_id in source snapshot")
            status = r.get("status", "unknown")
            when = None if r.get("scheduled_at") is None else stamp(r["scheduled_at"])
            if status not in STATES or (status == "scheduled" and when is None):
                raise PublishingError("invalid receipt status/timestamp")
            story, part = story_part(r.get("story_id"), r.get("part"))
            parsed[vid] = dict(
                platform=platform,
                account_id=account_id,
                receipt_id=vid,
                scheduled_at=when,
                title=required(r.get("title"), "title"),
                status=status,
                media_sha256=sha256(r.get("media_sha256"), True),
                story_id=story,
                part=part,
                source=required(r.get("source"), "source"),
                receipt_seen_at=observed_at,
                platform_post_id=native_id,
                post_id=post_id,
            )
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            snap = self.conn.execute(
                "SELECT * FROM publishing_snapshots WHERE platform=? AND account_id=?", scope
            ).fetchone()
            if snap and observed_at < snap["observed_at"]:
                raise PublishingError("stale snapshot")
            old = {r["receipt_id"]: r for r in self.receipts(*scope)}
            findings = []
            if complete:
                findings.extend(
                    ("missing_receipt", key)
                    for key, row in old.items()
                    if key not in parsed and row["status"] in ACTIVE
                )
            for key, row in parsed.items():
                previous = old.get(key)
                if previous:
                    for field in ("media_sha256", "story_id", "part", "platform_post_id", "post_id"):
                        if previous[field] is not None:
                            if row[field] is not None and row[field] != previous[field]:
                                raise PublishingError(f"conflicting identity for existing video {key}")
                            row[field] = previous[field]
                    if row["status"] == "published" and row["scheduled_at"] is None:
                        row["scheduled_at"] = previous["scheduled_at"]
                    if (
                        previous["status"] == "scheduled"
                        and previous["scheduled_at"] != row["scheduled_at"]
                    ):
                        findings.append(("schedule_changed", key))
                    if previous["status"] in ACTIVE and row["status"] in {
                        "unknown",
                        "cancelled",
                        "failed",
                    }:
                        findings.append(("status_changed", key))
                self.conn.execute(
                    """INSERT OR REPLACE INTO publishing_receipts VALUES(:platform,:account_id,:receipt_id,
                    :scheduled_at,:title,:status,:media_sha256,:story_id,:part,:source,:receipt_seen_at,:platform_post_id,:post_id)""",
                    row,
                )
            self.conn.execute(
                "INSERT OR REPLACE INTO publishing_snapshots VALUES (?,?,?,?)",
                (*scope, observed_at, int(complete)),
            )
            if complete:
                self.conn.execute(
                    "DELETE FROM publishing_drift WHERE platform=? AND account_id=?", scope
                )
            self._compare(scope, findings, observed_at)
        return {
            "added": len(set(parsed) - set(old)),
            "observed": len(parsed),
            "complete": complete,
            "drift": self.drift(*scope),
        }

    def reconcile(self, *args, **kwargs):
        return self.import_receipts(*args, **kwargs)

    def _compare(self, scope, findings, observed_at):
        by_hash, by_time, by_day, by_story, by_native, by_connector_post = {}, {}, {}, {}, {}, {}
        for row in self.receipts(*scope):
            sha, when, vid, state = (
                row[k] for k in ("media_sha256", "scheduled_at", "receipt_id", "status")
            )
            if state == "unknown":
                findings.append(("unknown_status", vid))
            if row["platform_post_id"]:
                by_native.setdefault(row["platform_post_id"], []).append(vid)
            if row["post_id"]:
                by_connector_post.setdefault(row["post_id"], []).append(vid)
            if sha:
                by_hash.setdefault(sha, []).append(row)
            if state in ACTIVE and when:
                by_time.setdefault(when, []).append(vid)
                by_day.setdefault(day(when), []).append(vid)
                if row["story_id"]:
                    by_story.setdefault(row["story_id"], []).append(row)
            if state == "scheduled" and not is_slot(when):
                findings.append(("outside_policy_slot", vid))
        findings.extend(("duplicate_native_id", k) for k, v in by_native.items() if len(v) > 1)
        findings.extend(
            ("duplicate_connector_post_id", k) for k, v in by_connector_post.items() if len(v) > 1
        )
        findings.extend(("duplicate_media_receipt", k) for k, v in by_hash.items() if len(v) > 1)
        findings.extend(("duplicate_schedule_slot", k) for k, v in by_time.items() if len(v) > 1)
        findings.extend(("daily_limit_exceeded", str(k)) for k, v in by_day.items() if len(v) > 3)
        for story, group in by_story.items():
            p1 = [r for r in group if r["part"] == 1]
            p2 = [r for r in group if r["part"] == 2]
            if (
                len(p1) > 1
                or len(p2) > 1
                or (p1 and p2 and p1[0]["scheduled_at"] >= p2[0]["scheduled_at"])
            ):
                findings.append(("part_order_violation", story))
        for draft in self.drafts(*scope):
            sha, when = draft["media_sha256"], draft["scheduled_at"]
            versions = by_hash.get(sha, [])
            if versions:
                if (
                    len(versions) == 1
                    and versions[0]["status"] in {"scheduled", "published"}
                    and versions[0]["scheduled_at"] == when
                ):
                    self.conn.execute(
                        "DELETE FROM publishing_drafts WHERE platform=? AND account_id=? AND media_sha256=?",
                        (*scope, sha),
                    )
                else:
                    findings.append(("draft_receipt_mismatch", sha))
            elif when in by_time:
                findings.append(("unbound_slot_collision", when))
        for code, detail in sorted(set(findings)):
            self.conn.execute(
                "INSERT OR IGNORE INTO publishing_drift VALUES (?,?,?,?,?)",
                (*scope, code, detail, observed_at),
            )

    def _ready(self, scope):
        snap = self.conn.execute(
            "SELECT complete FROM publishing_snapshots WHERE platform=? AND account_id=?", scope
        ).fetchone()
        if snap is None or not snap["complete"]:
            raise PublishingError("complete authoritative account snapshot required")
        blocking = [r["code"] for r in self.drift(*scope) if r["code"] != "outside_policy_slot"]
        if blocking:
            raise PublishingError("unresolved account drift: " + ", ".join(sorted(set(blocking))))

    def _occupied(self, scope):
        return [
            r for r in self.receipts(*scope) if r["status"] in ACTIVE and r["scheduled_at"]
        ] + self.drafts(*scope)

    def _available(self, scope, when):
        occupied = self._occupied(scope)
        return (
            not any(r["scheduled_at"] == when for r in occupied)
            and sum(day(r["scheduled_at"]) == day(when) for r in occupied) < 3
        )

    def reserve(self, platform, account_id, media_sha256, scheduled_at, *, now=None):
        scope = self.account(platform, account_id)
        when = stamp(scheduled_at)
        if not is_slot(scheduled_at) or aware(scheduled_at) <= (
            aware(now) if now is not None else datetime.now(UTC)
        ):
            raise PublishingError("future 9AM/1PM/6PM ET slot required")
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            asset = self.asset(media_sha256)
            issues = self.approval_issues(asset)
            if issues:
                raise PublishingError("missing approvals: " + ", ".join(issues))
            self._ready(scope)
            receipts = self.receipts(*scope)
            if any(r["media_sha256"] == media_sha256 for r in receipts):
                raise PublishingError("exact media already has authoritative account receipt")
            if any(
                r["media_sha256"] is None
                and r["title"].strip().casefold() == asset["title"].strip().casefold()
                for r in receipts
            ):
                raise PublishingError("unbound existing title requires exact identity reconciliation")
            existing = [r for r in self.drafts(*scope) if r["media_sha256"] == media_sha256]
            if existing:
                if existing[0]["scheduled_at"] != when:
                    raise PublishingError("media already reserved in another slot")
                return existing[0]
            if not self._available(scope, when):
                raise PublishingError("slot occupied or daily limit reached")
            if asset["story_id"]:
                other = [r for r in self._occupied(scope) if r["story_id"] == asset["story_id"]]
                if any(r["part"] == asset["part"] for r in other):
                    raise PublishingError("story part already occupies account")
                if asset["part"] == 2 and not any(
                    r["part"] == 1 and r["scheduled_at"] < when for r in other
                ):
                    raise PublishingError("Part 1 must have an earlier slot")
                if asset["part"] == 1 and any(
                    r["part"] == 2 and r["scheduled_at"] <= when for r in other
                ):
                    raise PublishingError("Part 1 must precede Part 2")
            self.conn.execute(
                "INSERT INTO publishing_drafts VALUES (?,?,?,?)", (*scope, media_sha256, when)
            )
        return next(r for r in self.drafts(*scope) if r["media_sha256"] == media_sha256)

    def recommend(self, platform, account_id, *, start, days=90, now=None):
        scope = self.account(platform, account_id)
        self._ready(scope)
        return [stamp(dt) for dt in slots(start, days, now) if self._available(scope, stamp(dt))]

    def part1_caption(self, platform, account_id, story_id):
        """Only promise a Part 2 slot when a matching exact-media receipt exists."""
        scope = self.account(platform, account_id)
        self._ready(scope)
        rows = [
            r
            for r in self.receipts(*scope)
            if r["story_id"] == story_id
            and r["part"] == 2
            and r["status"] == "scheduled"
            and r["media_sha256"]
        ]
        if len(rows) != 1:
            raise PublishingError("Part 2 needs one bound verified scheduled receipt")
        p1 = [
            r
            for r in self._occupied(scope)
            if r["story_id"] == story_id and r["part"] == 1 and r.get("state") != "blocked"
        ]
        if len(p1) != 1 or p1[0]["scheduled_at"] >= rows[0]["scheduled_at"]:
            raise PublishingError("Part 1 must have a unique earlier slot")
        return caption_next(rows[0]["scheduled_at"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("import", "reconcile", "status", "recommend", "reserve", "caption"):
        p = sub.add_parser(name)
        p.add_argument("platform", choices=PLATFORMS)
        p.add_argument("account_id")
        if name in ("import", "reconcile"):
            p.add_argument("receipts_json", type=Path)
            p.add_argument("--observed-at", required=True)
            p.add_argument("--complete", action="store_true")
        elif name == "recommend":
            p.add_argument("--start", required=True)
            p.add_argument("--days", type=int, default=90)
            p.add_argument("--now")
        elif name == "reserve":
            p.add_argument("media_sha256")
            p.add_argument("scheduled_at")
            p.add_argument("--now")
        elif name == "caption":
            p.add_argument("story_id")
    sub.add_parser("asset").add_argument("asset_json", type=Path)
    a = parser.parse_args(argv)
    try:
        with PublishingStore(a.db) as db:
            if a.cmd == "asset":
                result = db.upsert_asset(**json.loads(a.asset_json.read_text()))
            elif a.cmd in ("import", "reconcile"):
                result = db.import_receipts(
                    a.platform,
                    a.account_id,
                    json.loads(a.receipts_json.read_text()),
                    observed_at=a.observed_at,
                    complete=a.complete,
                )
            elif a.cmd == "status":
                result = {
                    "receipts": db.receipts(a.platform, a.account_id),
                    "drafts": db.drafts(a.platform, a.account_id),
                    "drift": db.drift(a.platform, a.account_id),
                }
            elif a.cmd == "recommend":
                result = db.recommend(a.platform, a.account_id, start=a.start, days=a.days, now=a.now)
            elif a.cmd == "caption":
                result = db.part1_caption(a.platform, a.account_id, a.story_id)
            else:
                result = db.reserve(a.platform, a.account_id, a.media_sha256, a.scheduled_at, now=a.now)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (PublishingError, OSError, sqlite3.Error, TypeError, ValueError) as exc:
        parser.exit(2, f"publishing operations: {exc}\n")


if __name__ == "__main__":
    main()
