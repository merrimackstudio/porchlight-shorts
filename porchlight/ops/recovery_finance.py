"""Evidence-only cost/revenue ledger and fail-closed recovery recommendations.

No network calls, spending, rendering, publishing, or worker mutation.
Financial amounts are integer USD micros. CPU credits are a distinct unit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHA = re.compile(r"^[a-f0-9]{64}$")
MICROS = Decimal("1000000")
DAY = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence_records(
 provider TEXT NOT NULL, kind TEXT NOT NULL, external_id TEXT NOT NULL,
 record TEXT NOT NULL, record_sha TEXT NOT NULL, observed_at REAL NOT NULL,
 PRIMARY KEY(provider,kind,external_id)
);
CREATE TABLE IF NOT EXISTS evidence_history(
 id INTEGER PRIMARY KEY, provider TEXT NOT NULL, kind TEXT NOT NULL,
 external_id TEXT NOT NULL, record TEXT NOT NULL, record_sha TEXT NOT NULL,
 imported_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS budgets(
 id INTEGER PRIMARY KEY, cap_micros INTEGER NOT NULL, no_spend INTEGER NOT NULL,
 cost_providers TEXT NOT NULL, revenue_providers TEXT NOT NULL,
 effective_at REAL NOT NULL, expires_at REAL NOT NULL,
 approval_ref TEXT NOT NULL, created_at REAL NOT NULL
);
"""


class EvidenceError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise EvidenceError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def timestamp(v):
    if type(v) in (int, float) and math.isfinite(v):
        return float(v)
    require(isinstance(v, str), "timestamp required")
    try:
        x = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as e:
        raise EvidenceError("invalid timestamp") from e
    require(x.tzinfo is not None, "timezone required")
    return x.timestamp()


def amount(v):
    require(isinstance(v, str), "monetary amounts must be decimal strings")
    try:
        d = Decimal(v)
    except InvalidOperation as e:
        raise EvidenceError("invalid USD amount") from e
    require(d.is_finite() and d >= 0 and d <= Decimal("1000000000"), "invalid USD amount")
    n = d * MICROS
    require(n == n.to_integral_value(), "USD supports at most six decimal places")
    return int(n)


def dollars(n):
    if n is None:
        return None
    return format(Decimal(n) / MICROS, ".6f")


def read_json(path, limit=16 * 1024 * 1024):
    p = Path(path)
    require(
        p.is_file() and not p.is_symlink() and p.stat().st_size <= limit,
        "missing, symlinked or oversized JSON",
    )
    return json.loads(p.read_text())


def evidence_file(rec, root):
    ref = rec.get("evidence_ref")
    require(isinstance(ref, str) and SAFE.fullmatch(ref), "evidence_ref must be a safe local basename")
    require(
        isinstance(rec.get("evidence_sha256"), str) and SHA.fullmatch(rec["evidence_sha256"]),
        "evidence SHA256 required",
    )
    base = Path(root)
    require(base.is_dir() and not base.is_symlink(), "private evidence directory required")
    f = base / ref
    require(
        f.is_file() and not f.is_symlink() and f.stat().st_size <= 64 * 1024 * 1024,
        "missing, unsafe, or oversized evidence file",
    )
    require(file_digest(f) == rec["evidence_sha256"], "evidence file SHA mismatch")


def check_common(rec, root, now):
    require(
        isinstance(rec, dict)
        and set(rec)
        == {
            "provider",
            "kind",
            "external_id",
            "source",
            "observed_at",
            "verified",
            "evidence_ref",
            "evidence_sha256",
            "data",
        },
        "evidence schema mismatch",
    )
    for k in ("provider", "external_id", "source"):
        require(isinstance(rec[k], str) and SAFE.fullmatch(rec[k]), f"invalid {k}")
    require(rec["verified"] is True, "unverified evidence rejected")
    require(timestamp(rec["observed_at"]) <= now + 5, "future evidence timestamp")
    require(isinstance(rec["data"], dict), "evidence data object required")
    evidence_file(rec, root)


def validate_record(rec, root, now):
    check_common(rec, root, now)
    k = rec["kind"]
    d = rec["data"]
    observed = timestamp(rec["observed_at"])
    if k in ("cost", "revenue"):
        require(
            set(d) == {"amount", "currency", "state", "occurred_at", "description"},
            "financial event fields mismatch",
        )
        require(d["currency"] == "USD", "USD ledger rejects other currencies/CPU credits")
        amount(d["amount"])
        require(d["state"] in ("actual", "pending", "estimate"), "invalid financial event state")
        require(timestamp(d["occurred_at"]) <= observed + 5, "future financial event")
        require(
            isinstance(d["description"], str) and len(d["description"]) <= 300, "invalid description"
        )
    elif k == "coverage":
        require(
            set(d) == {"category", "period_start", "period_end", "complete"}
            and d["category"] in ("cost", "revenue")
            and d["complete"] is True,
            "coverage must be explicitly verified complete",
        )
        start, end = timestamp(d["period_start"]), timestamp(d["period_end"])
        require(start < end <= observed + 5, "invalid coverage period")
    elif k == "eligibility":
        require(
            set(d) == {"programme", "status", "reason"}
            and isinstance(d["programme"], str)
            and SAFE.fullmatch(d["programme"])
            and d["status"] in ("eligible", "not_eligible", "unknown")
            and isinstance(d["reason"], str)
            and len(d["reason"]) <= 500,
            "invalid eligibility evidence",
        )
    elif k == "cpu_credit":
        require(
            set(d) == {"unit", "value"}
            and d["unit"] == "cpu_credits"
            and type(d["value"]) in (int, float)
            and math.isfinite(d["value"])
            and d["value"] >= 0,
            "CPU credit evidence uses cpu_credits only",
        )
        require(
            rec["source"] == "aws_cloudwatch_cpu_credit_balance",
            "CPU credit source must be verified CloudWatch balance",
        )
    else:
        raise EvidenceError("unknown evidence kind")
    canonical(rec)
    return rec


class FinanceLedger:
    def __init__(self, path, clock=time.time, readonly=False):
        self.path = Path(path).resolve()
        self.clock = clock
        self.readonly = readonly
        require(self.path.is_file(), "initialize separate finance ledger first")
        self.db = sqlite3.connect(
            self.path.as_uri() + "?mode=" + ("ro" if readonly else "rw"),
            uri=True,
            timeout=10,
            isolation_level=None,
        )
        self.db.row_factory = sqlite3.Row
        require(
            self.db.execute("PRAGMA user_version").fetchone()[0] == 1
            and self.db.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='evidence_records'"
            ).fetchone()[0]
            == 1,
            "not a finance ledger",
        )
        self.db.execute("PRAGMA busy_timeout=10000")

    @classmethod
    def init(cls, path):
        p = Path(path).resolve()
        require(p.parent.is_dir(), "ledger parent must already exist")
        try:
            f = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(f)
            created = True
        except FileExistsError:
            created = False
        con = sqlite3.connect(p)
        try:
            if not created:
                require(
                    con.execute("PRAGMA user_version").fetchone()[0] == 1
                    and con.execute(
                        "SELECT count(*) FROM sqlite_master WHERE name='evidence_records'"
                    ).fetchone()[0]
                    == 1,
                    "refusing to alter unrelated existing SQLite file",
                )
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA)
            con.execute("PRAGMA user_version=1")
            con.commit()
        finally:
            con.close()
        return {"created": created}

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @contextmanager
    def tx(self):
        require(not self.readonly, "read-only ledger")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def import_bundle(self, bundle, evidence_dir):
        require(
            isinstance(bundle, dict)
            and set(bundle) == {"schema", "records"}
            and bundle["schema"] == 1
            and isinstance(bundle["records"], list)
            and len(bundle["records"]) <= 10000,
            "invalid evidence bundle",
        )
        now = self.clock()
        records = [validate_record(r, evidence_dir, now) for r in bundle["records"]]
        inserted = updated = duplicates = 0
        with self.tx():
            for r in records:
                key = (r["provider"], r["kind"], r["external_id"])
                sha = digest(r)
                raw = canonical(r).decode()
                old = self.db.execute(
                    "SELECT * FROM evidence_records WHERE provider=? AND kind=? AND external_id=?", key
                ).fetchone()
                if old:
                    if old["record_sha"] == sha:
                        duplicates += 1
                        continue
                    prior = json.loads(old["record"])
                    require(
                        timestamp(r["observed_at"]) > old["observed_at"],
                        "conflicting or stale provider record",
                    )
                    # Idempotent pending/estimate -> actual transition for same provider event.
                    allowed = {
                        "estimate": {"estimate", "pending", "actual"},
                        "pending": {"pending", "actual"},
                        "actual": set(),
                    }
                    if r["kind"] in ("cost", "revenue"):
                        require(
                            r["data"]["state"] in allowed[prior["data"]["state"]],
                            "cannot rewrite an actual settled provider event",
                        )
                        require(
                            timestamp(r["data"]["occurred_at"])
                            == timestamp(prior["data"]["occurred_at"]),
                            "event occurrence date changed",
                        )
                    else:
                        # Coverage and eligibility/sample IDs are immutable; a new
                        # observation uses the actual new provider observation ID.
                        raise EvidenceError("conflicting immutable provider observation")
                    self.db.execute(
                        "UPDATE evidence_records SET record=?,record_sha=?,observed_at=? WHERE provider=? AND kind=? AND external_id=?",
                        (raw, sha, timestamp(r["observed_at"]), *key),
                    )
                    updated += 1
                else:
                    self.db.execute(
                        "INSERT INTO evidence_records VALUES(?,?,?,?,?,?)",
                        (*key, raw, sha, timestamp(r["observed_at"])),
                    )
                    inserted += 1
                self.db.execute(
                    "INSERT INTO evidence_history(provider,kind,external_id,record,record_sha,imported_at) VALUES(?,?,?,?,?,?)",
                    (*key, raw, sha, now),
                )
        return {"inserted": inserted, "updated": updated, "duplicates": duplicates}

    def set_budget(self, policy):
        require(
            isinstance(policy, dict)
            and set(policy)
            == {
                "cap_usd",
                "no_spend",
                "cost_providers",
                "revenue_providers",
                "effective_at",
                "expires_at",
                "approval_ref",
            },
            "budget policy fields mismatch",
        )
        n = amount(policy["cap_usd"])
        require(type(policy["no_spend"]) is bool, "no_spend boolean required")
        require(not policy["no_spend"] or n == 0, "no-spend policy must have zero cap")
        for k in ("cost_providers", "revenue_providers"):
            values = policy[k]
            require(
                isinstance(values, list)
                and all(isinstance(v, str) and SAFE.fullmatch(v) for v in values)
                and len(values) == len(set(values)),
                "provider coverage set invalid",
            )
        require(policy["cost_providers"], "explicit cost provider coverage required")
        a, b = timestamp(policy["effective_at"]), timestamp(policy["expires_at"])
        require(a < b and b - a <= 366 * DAY, "budget term invalid")
        require(
            isinstance(policy["approval_ref"], str) and policy["approval_ref"].strip(),
            "explicit approval reference required",
        )
        with self.tx():
            self.db.execute(
                "INSERT INTO budgets(cap_micros,no_spend,cost_providers,revenue_providers,effective_at,expires_at,approval_ref,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (
                    n,
                    int(policy["no_spend"]),
                    canonical(policy["cost_providers"]).decode(),
                    canonical(policy["revenue_providers"]).decode(),
                    a,
                    b,
                    policy["approval_ref"],
                    self.clock(),
                ),
            )
        return {"cap_usd": dollars(n), "no_spend": policy["no_spend"]}

    def active_budget(self, now):
        r = self.db.execute(
            "SELECT * FROM budgets WHERE effective_at<=? AND expires_at>? ORDER BY id DESC LIMIT 1",
            (now, now),
        ).fetchone()
        if not r:
            return {
                "id": None,
                "cap_micros": 0,
                "no_spend": True,
                "cost_providers": [],
                "revenue_providers": [],
            }
        x = dict(r)
        for k in ("cost_providers", "revenue_providers"):
            x[k] = json.loads(x[k])
        x["no_spend"] = bool(x["no_spend"])
        return x

    def records(self, as_of=None):
        if as_of is None:
            rows = self.db.execute(
                "SELECT record FROM evidence_records ORDER BY provider,kind,external_id"
            )
            return [json.loads(r["record"]) for r in rows]
        latest = {}
        for row in self.db.execute("SELECT record FROM evidence_history ORDER BY id"):
            item = json.loads(row["record"])
            at = timestamp(item["observed_at"])
            if at > as_of + 5:
                continue
            k = (item["provider"], item["kind"], item["external_id"])
            if k not in latest or at > timestamp(latest[k]["observed_at"]):
                latest[k] = item
        return list(latest.values())

    @staticmethod
    def covers(records, provider, category, start, end):
        spans = []
        for r in records:
            d = r["data"]
            if r["provider"] == provider and r["kind"] == "coverage" and d["category"] == category:
                spans.append((timestamp(d["period_start"]), timestamp(d["period_end"])))
        cursor = start
        for a, b in sorted(spans):
            if b <= cursor:
                continue
            if a > cursor:
                break
            cursor = max(cursor, b)
            if cursor >= end:
                return True
        return cursor >= end

    def report(self, days=30, as_of=None):
        require(type(days) is int and 1 <= days <= 365, "audit days outside 1..365")
        now = self.clock() if as_of is None else timestamp(as_of)
        require(now <= self.clock() + 5, "future audit")
        start = now - days * DAY
        allr = self.records(now)
        policy = self.active_budget(now)
        totals = {k: {s: 0 for s in ("actual", "pending", "estimate")} for k in ("cost", "revenue")}
        counts = {k: {s: 0 for s in ("actual", "pending", "estimate")} for k in ("cost", "revenue")}
        providers = {}
        for r in allr:
            if r["kind"] not in totals:
                continue
            d = r["data"]
            at = timestamp(d["occurred_at"])
            if not start <= at <= now:
                continue
            k, s = r["kind"], d["state"]
            n = amount(d["amount"])
            totals[k][s] += n
            counts[k][s] += 1
            providers.setdefault(
                r["provider"],
                {"cost": {v: 0 for v in totals["cost"]}, "revenue": {v: 0 for v in totals["revenue"]}},
            )
            providers[r["provider"]][k][s] += n
        coverage = {}
        for k, providers_key in (("cost", "cost_providers"), ("revenue", "revenue_providers")):
            names = policy[providers_key]
            observed = {
                r["provider"]
                for r in allr
                if r["kind"] == k and start <= timestamp(r["data"]["occurred_at"]) <= now
            }
            missing = set(observed) - set(names)
            coverage[k] = {
                "complete": bool(names)
                and not missing
                and all(self.covers(allr, p, k, start, now) for p in names),
                "providers": {p: self.covers(allr, p, k, start, now) for p in names},
                "untracked_observed_providers": sorted(missing),
            }
        latest = {}
        for r in allr:
            if r["kind"] == "eligibility":
                key = (r["provider"], r["data"]["programme"])
            elif r["kind"] == "cpu_credit":
                key = (r["provider"], "cpu_credits")
            else:
                continue
            if key not in latest or timestamp(r["observed_at"]) > timestamp(latest[key]["observed_at"]):
                latest[key] = r

        def serialize(t):
            return {k: {s: dollars(n) for s, n in v.items()} for k, v in t.items()}

        actual = {k: dollars(totals[k]["actual"]) if coverage[k]["complete"] else None for k in totals}
        recorded = {
            k: dollars(totals[k]["actual"]) if counts[k]["actual"] or coverage[k]["complete"] else None
            for k in totals
        }
        both = coverage["cost"]["complete"] and coverage["revenue"]["complete"]
        return {
            "schema": 1,
            "window_days": days,
            "start": start,
            "end": now,
            "recorded_usd_subtotals": serialize(totals),
            "event_counts": counts,
            "actual_cost_usd": actual["cost"],
            "actual_revenue_usd": actual["revenue"],
            "actual_recorded_cost_usd": recorded["cost"],
            "actual_recorded_revenue_usd": recorded["revenue"],
            "actual_profit_usd": dollars(totals["revenue"]["actual"] - totals["cost"]["actual"])
            if both
            else None,
            "coverage": coverage,
            "by_provider_recorded_usd": {p: serialize(t) for p, t in sorted(providers.items())},
            "eligibility": [
                {
                    "provider": r["provider"],
                    "observed_at": r["observed_at"],
                    **r["data"],
                    "stale": now - timestamp(r["observed_at"]) > 7 * DAY,
                    "current_verified_status": r["data"]["status"]
                    if now - timestamp(r["observed_at"]) <= 7 * DAY
                    else None,
                }
                for r in latest.values()
                if r["kind"] == "eligibility"
            ],
            "cpu_credits": [
                {
                    "provider": r["provider"],
                    "observed_at": r["observed_at"],
                    **r["data"],
                    "stale": now - timestamp(r["observed_at"]) > 300,
                }
                for r in latest.values()
                if r["kind"] == "cpu_credit"
            ],
            "budget": {
                "configured": policy["id"] is not None,
                "no_spend": policy["no_spend"],
                "rolling_30d_cap_usd": dollars(policy["cap_micros"]),
                "cost_providers": policy["cost_providers"],
            },
        }

    def assess_spend(self, provider, planned_usd):
        require(isinstance(provider, str) and SAFE.fullmatch(provider), "invalid provider")
        planned = amount(planned_usd)
        now = self.clock()
        budget = self.active_budget(now)
        report = self.report(30, now)
        reasons = []
        if budget["no_spend"] and planned > 0:
            reasons.append("no_spend_policy")
        if budget["id"] is None and planned > 0:
            reasons.append("no_active_budget_approval")
        if provider not in budget["cost_providers"] and planned > 0:
            reasons.append("provider_not_approved")
        if planned > 0 and not report["coverage"]["cost"]["complete"]:
            reasons.append("actual_cost_coverage_incomplete")
        costs = report["recorded_usd_subtotals"]["cost"]
        reserved = amount(costs["actual"]) + amount(costs["pending"]) + amount(costs["estimate"])
        if planned > 0 and reserved + planned > budget["cap_micros"]:
            reasons.append("rolling_30d_cap_exceeded")
        return {
            "advisory_only": True,
            "can_consider_spend": not reasons,
            "planned_usd": dollars(planned),
            "recorded_actual_pending_estimate_usd": dollars(reserved),
            "remaining_usd": dollars(max(0, budget["cap_micros"] - reserved)),
            "reasons": reasons,
            "note": "No spending action performed; external approval and current provider checkout verification remain required.",
        }


def worker_gate(status, w, job, now, max_age):
    found = next((x for x in status.get("workers", []) if x.get("name") == w), None)
    if not found:
        return "worker_unregistered"
    if not -5 <= now - timestamp(found["observed_at"]) <= max_age:
        return "worker_telemetry_stale"
    c = found.get("capabilities", {})
    if c.get("ready") is not True:
        return "worker_not_ready"
    if w == "ps4" or c.get("requires_temperature") is True:
        t, lim = c.get("temperature_c"), c.get("max_start_temperature_c")
        if (
            type(t) not in (int, float)
            or type(lim) not in (int, float)
            or not math.isfinite(t)
            or not math.isfinite(lim)
        ):
            return "thermal_unknown"
        if w == "ps4":
            lim = min(lim, 71)
        if t >= lim:
            return "thermal_headroom_insufficient"
    if (
        c.get("budget_mode") not in ("local", "credits")
        or w == "vps"
        and c.get("budget_mode") != "credits"
    ):
        return "worker_budget_mode_unknown"
    if c.get("budget_mode") == "credits":
        bal, reserve = c.get("credit_remaining"), c.get("min_credit_headroom")
        required = job.get("required_credit")
        if any(
            type(v) not in (int, float) or not math.isfinite(v) or v < 0
            for v in (bal, reserve, required)
        ):
            return "cpu_credit_headroom_unknown"
        if bal < reserve + required:
            return "cpu_credit_headroom_insufficient"
    return None


def recovery_evidence(rec, root, now):
    check_common(rec, root, now)
    require(rec["kind"] == "recovery", "recovery evidence expected")
    require(
        rec["source"]
        in {
            "native_worker_status",
            "verified_transport_receipt",
            "dispatcher_local_records",
            "verified_process_inspection",
            "verified_worker_reconciliation",
        },
        "unrecognized recovery evidence source",
    )
    d = rec["data"]
    require(
        set(d)
        == {
            "allocation",
            "attempt",
            "worker",
            "external_execution_id",
            "process_state",
            "native_state",
            "identity_verified",
            "receipt_sha256",
            "output_state",
            "verified_no_start",
            "new_attempt_root",
        },
        "recovery evidence fields mismatch",
    )
    require(
        type(d["allocation"]) is int
        and d["allocation"] > 0
        and type(d["attempt"]) is int
        and d["attempt"] > 0,
        "invalid allocation/attempt",
    )
    require(isinstance(d["worker"], str) and SAFE.fullmatch(d["worker"]), "invalid worker")
    require(
        d["process_state"] in ("active", "idle", "unknown")
        and d["native_state"] in ("validated", "failed", "missing", "unknown")
        and d["output_state"] in ("none", "partial", "validated", "unknown"),
        "invalid remote evidence state",
    )
    require(
        d["external_execution_id"] is None
        or isinstance(d["external_execution_id"], str)
        and 0 < len(d["external_execution_id"]) <= 256,
        "invalid execution identity",
    )
    require(
        type(d["identity_verified"]) is bool
        and type(d["verified_no_start"]) is bool
        and type(d["new_attempt_root"]) is bool,
        "evidence booleans required",
    )
    if d["native_state"] in ("validated", "failed"):
        require(
            isinstance(d["receipt_sha256"], str) and SHA.fullmatch(d["receipt_sha256"]),
            "terminal native receipt SHA required",
        )
    return rec


def plan_recovery(status, bundle, evidence_dir, now=None, max_age=120):
    now = time.time() if now is None else now
    require(
        isinstance(status, dict)
        and status.get("schema") == 1
        and isinstance(status.get("allocations"), list),
        "controller schema-1 status required",
    )
    require(
        isinstance(bundle, dict)
        and bundle.get("schema") == 1
        and isinstance(bundle.get("records"), list),
        "recovery evidence bundle required",
    )
    require(type(max_age) is int and 10 <= max_age <= 600, "invalid evidence age")
    records = [recovery_evidence(r, evidence_dir, now) for r in bundle["records"]]
    status_stale = not -5 <= now - timestamp(status.get("generated_at")) <= max_age
    jobs = {j["job_id"]: j for j in status.get("jobs", [])}
    plans = []
    for a in status["allocations"]:
        state = a.get("effective_state", a.get("state"))
        if state not in ("leased", "running", "uncertain", "failed", "not_started"):
            continue
        stale = state == "uncertain" or (
            state in ("leased", "running") and (a.get("expires_at") is None or a["expires_at"] <= now)
        )
        matches = [
            r
            for r in records
            if r["data"]["allocation"] == a["id"]
            and r["data"]["attempt"] == a["attempt"]
            and r["data"]["worker"] == a["worker"]
            and r["data"]["external_execution_id"] == a.get("external_execution_id")
            and -5 <= now - timestamp(r["observed_at"]) <= max_age
        ]
        latest = max(matches, key=lambda r: timestamp(r["observed_at"]), default=None)
        d = latest["data"] if latest else {}
        gate = worker_gate(status, a["worker"], jobs.get(a["job_id"], {}), now, max_age)
        base = {
            "allocation": a["id"],
            "job_id": a["job_id"],
            "worker": a["worker"],
            "attempt": a["attempt"],
            "state": state,
            "lease_stale": stale,
            "evidence_sha256": latest["evidence_sha256"] if latest else None,
            "worker_gate": gate,
            "automatic_retry": False,
            "preserve_existing_output": True,
        }
        if status_stale:
            action = "HOLD_REFRESH_CONTROLLER_STATUS"
        elif not latest:
            action = (
                "HOLD_REFRESH_EVIDENCE"
                if stale or state in ("failed", "not_started")
                else "MONITOR_ACTIVE_LEASE"
            )
        elif d["process_state"] == "active":
            action = "WAIT_FOR_ACTIVE_PROCESS"
        elif not d["identity_verified"] or d["process_state"] != "idle":
            action = "HOLD_VERIFY_EXACT_REMOTE_IDENTITY_AND_PROCESS"
        elif d["native_state"] == "validated" and d["output_state"] == "validated":
            action = "IMPORT_VERIFY_AND_RECONCILE_COMPLETION"
        elif d["native_state"] == "failed":
            action = "RECONCILE_VERIFIED_FAILURE_PRESERVE_OUTPUT"
            if (
                state == "failed"
                and d["new_attempt_root"]
                and d["output_state"] in ("none", "partial")
                and gate is None
            ):
                action = "OPERATOR_RETRY_CANDIDATE_NEW_IMMUTABLE_ROOT"
        elif (
            d["verified_no_start"]
            and d["native_state"] == "missing"
            and d["output_state"] == "none"
            and a.get("started_at") is None
            and a.get("external_execution_id") is None
        ):
            action = "RECONCILE_VERIFIED_NO_START"
            if state == "not_started" and d["new_attempt_root"] and gate is None:
                action = "OPERATOR_RETRY_CANDIDATE_NEW_IMMUTABLE_ROOT"
        else:
            action = "HOLD_UNCERTAIN_NO_AUTOMATIC_RETRY"
        base["action"] = action
        base["note"] = (
            "Operator plan only. Verify native receipt/transfer and controller eligibility immediately before any authorized action."
        )
        plans.append(base)
    return {
        "schema": 1,
        "generated_at": now,
        "mode": "read_only_plan",
        "plans": plans,
        "controller_status_stale": status_stale,
        "native_mutations": 0,
        "automatic_retries": 0,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for cmd in ("init", "import", "budget", "report", "assess-spend"):
        x = sub.add_parser(cmd)
        x.add_argument("--db", required=True)
        if cmd == "import":
            x.add_argument("--bundle", required=True)
            x.add_argument("--evidence-dir", required=True)
        elif cmd == "budget":
            x.add_argument("--policy", required=True)
        elif cmd == "report":
            x.add_argument("--days", type=int, default=30)
            x.add_argument("--as-of")
        elif cmd == "assess-spend":
            x.add_argument("--provider", required=True)
            x.add_argument("--usd", required=True)
    x = sub.add_parser("recovery-plan")
    x.add_argument("--controller-status", required=True)
    x.add_argument("--bundle", required=True)
    x.add_argument("--evidence-dir", required=True)
    x.add_argument("--max-age", type=int, default=120)
    a = p.parse_args(argv)
    try:
        if a.action == "init":
            result = FinanceLedger.init(a.db)
        elif a.action == "recovery-plan":
            result = plan_recovery(
                read_json(a.controller_status), read_json(a.bundle), a.evidence_dir, max_age=a.max_age
            )
        else:
            with FinanceLedger(a.db, readonly=a.action in ("report", "assess-spend")) as f:
                if a.action == "import":
                    result = f.import_bundle(read_json(a.bundle), a.evidence_dir)
                elif a.action == "budget":
                    result = f.set_budget(read_json(a.policy))
                elif a.action == "report":
                    result = f.report(a.days, a.as_of)
                else:
                    result = f.assess_spend(a.provider, a.usd)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
        return 0
    except (EvidenceError, OSError, ValueError, TypeError, KeyError, sqlite3.Error) as e:
        print("ERROR:", str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
