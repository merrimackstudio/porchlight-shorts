import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.recovery_finance import DAY, EvidenceError, FinanceLedger, plan_recovery


class RecoveryFinanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "finance.sqlite3"
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.now = [40 * DAY + 1000]
        self.clock = lambda: self.now[0]
        FinanceLedger.init(self.db)
        self.ledger = FinanceLedger(self.db, clock=self.clock)

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def record(
        self,
        provider,
        kind,
        id,
        data,
        source="verified_provider_statement",
        verified=True,
        observed=None,
    ):
        name = f"{provider}-{kind}-{id}.json"
        content = json.dumps(
            {"fixture_only": True, "provider": provider, "data": data}, sort_keys=True
        ).encode()
        f = self.evidence / name
        f.write_bytes(content)
        return {
            "provider": provider,
            "kind": kind,
            "external_id": id,
            "source": source,
            "observed_at": self.clock() if observed is None else observed,
            "verified": verified,
            "evidence_ref": name,
            "evidence_sha256": hashlib.sha256(content).hexdigest(),
            "data": data,
        }

    def add(self, *records):
        return self.ledger.import_bundle({"schema": 1, "records": list(records)}, self.evidence)

    def money(self, provider, kind, id, amount, state="actual", occurred=None, observed=None):
        return self.record(
            provider,
            kind,
            id,
            {
                "amount": amount,
                "currency": "USD",
                "state": state,
                "occurred_at": self.clock() - 100 if occurred is None else occurred,
                "description": "synthetic test only",
            },
            observed=observed,
        )

    def coverage(self, p, k, id, start=None, end=None):
        return self.record(
            p,
            "coverage",
            id,
            {
                "category": k,
                "period_start": self.clock() - 30 * DAY if start is None else start,
                "period_end": self.clock() if end is None else end,
                "complete": True,
            },
        )

    def policy(self, cap="10", no_spend=False):
        return self.ledger.set_budget(
            {
                "cap_usd": cap,
                "no_spend": no_spend,
                "cost_providers": ["aws"],
                "revenue_providers": ["youtube"],
                "effective_at": self.clock() - DAY,
                "expires_at": self.clock() + DAY,
                "approval_ref": "synthetic operator approval",
            }
        )

    def test_unknown_not_zero_default_no_spend(self):
        r = self.ledger.report()
        self.assertIsNone(r["actual_cost_usd"])
        self.assertIsNone(r["actual_revenue_usd"])
        self.assertIsNone(r["actual_profit_usd"])
        self.assertFalse(self.ledger.assess_spend("aws", "0.01")["can_consider_spend"])

    def test_verified_hash_and_no_unverified(self):
        r = self.money("aws", "cost", "1", "0.20")
        bad = dict(r, verified=False)
        with self.assertRaises(EvidenceError):
            self.add(bad)
        bad = dict(r, evidence_sha256="0" * 64)
        with self.assertRaises(EvidenceError):
            self.add(bad)
        self.assertEqual(self.ledger.report()["event_counts"]["cost"]["actual"], 0)
        self.assertEqual(self.add(r)["inserted"], 1)
        self.assertEqual(self.add(r)["duplicates"], 1)
        self.assertEqual(self.ledger.report()["actual_recorded_cost_usd"], "0.200000")
        self.assertIsNone(self.ledger.report()["actual_cost_usd"])

    def test_immutable_actual_and_pending_transition(self):
        occurred = self.clock() - 100
        a = self.money("aws", "cost", "x", "1.2", "pending", occurred, observed=self.clock() - 20)
        self.add(a)
        b = self.money("aws", "cost", "x", "1.3", "actual", occurred)
        self.assertEqual(self.add(b)["updated"], 1)
        self.assertEqual(self.ledger.report()["recorded_usd_subtotals"]["cost"]["pending"], "0.000000")
        self.assertEqual(self.ledger.report()["actual_recorded_cost_usd"], "1.300000")
        self.assertEqual(
            self.ledger.report(as_of=self.clock() - 10)["recorded_usd_subtotals"]["cost"]["pending"],
            "1.200000",
        )
        self.now[0] += 10
        wrong = self.money("aws", "cost", "x", "2.0", "actual", occurred)
        with self.assertRaises(EvidenceError):
            self.add(wrong)

    def test_coverage_required_profit_and_actual_zero(self):
        self.policy()
        self.add(
            self.money("aws", "cost", "c", "3.25"),
            self.money("youtube", "revenue", "r", "8.50"),
            self.coverage("aws", "cost", "c1"),
            self.coverage("youtube", "revenue", "r1"),
        )
        r = self.ledger.report()
        self.assertEqual(r["actual_profit_usd"], "5.250000")
        self.assertEqual(r["actual_cost_usd"], "3.250000")
        self.assertEqual(r["actual_revenue_usd"], "8.500000")
        self.assertTrue(self.ledger.assess_spend("aws", "2")["can_consider_spend"])
        self.assertFalse(self.ledger.assess_spend("aws", "7")["can_consider_spend"])

    def test_untracked_provider_and_partial_coverage_fail_closed(self):
        self.policy()
        self.add(self.coverage("aws", "cost", "c", start=self.clock() - 20 * DAY))
        self.assertFalse(self.ledger.assess_spend("aws", "1")["can_consider_spend"])
        self.add(self.coverage("aws", "cost", "c2"))
        self.add(self.money("other", "cost", "c", "1"))
        self.assertIn(
            "actual_cost_coverage_incomplete", self.ledger.assess_spend("aws", "1")["reasons"]
        )

    def test_pending_estimates_reserved_and_no_spend(self):
        self.policy()
        self.add(
            self.coverage("aws", "cost", "c"),
            self.money("aws", "cost", "p", "9", "pending"),
            self.money("aws", "cost", "e", "0.75", "estimate"),
        )
        self.assertFalse(self.ledger.assess_spend("aws", "0.30")["can_consider_spend"])
        self.policy("0", True)
        self.assertIn("no_spend_policy", self.ledger.assess_spend("aws", "0.01")["reasons"])

    def test_cpu_credits_and_eligibility_are_not_revenue(self):
        r = self.record(
            "aws",
            "cpu_credit",
            "sample",
            {"unit": "cpu_credits", "value": 2304},
            "aws_cloudwatch_cpu_credit_balance",
        )
        e = self.record(
            "youtube",
            "eligibility",
            "e",
            {"programme": "ypp", "status": "not_eligible", "reason": "verified fixture"},
        )
        self.add(r, e)
        report = self.ledger.report()
        self.assertEqual(report["cpu_credits"][0]["value"], 2304)
        self.assertIsNone(report["actual_revenue_usd"])
        self.assertEqual(report["eligibility"][0]["current_verified_status"], "not_eligible")
        self.now[0] += 8 * DAY
        report = self.ledger.report()
        self.assertTrue(report["cpu_credits"][0]["stale"])
        self.assertIsNone(report["eligibility"][0]["current_verified_status"])
        bad = self.money("aws", "cost", "bad", "2304")
        bad["data"]["currency"] = "cpu_credits"
        with self.assertRaises(EvidenceError):
            self.add(bad)

    def status(self, state="uncertain", started=None, execution=None, temperature=68, ready=True):
        return {
            "schema": 1,
            "generated_at": self.clock(),
            "allocations": [
                {
                    "id": 1,
                    "job_id": "j",
                    "worker": "ps4",
                    "attempt": 1,
                    "state": state,
                    "effective_state": state,
                    "expires_at": self.clock() - 10,
                    "started_at": started,
                    "external_execution_id": execution,
                }
            ],
            "jobs": [{"job_id": "j", "required_credit": 0}],
            "workers": [
                {
                    "name": "ps4",
                    "observed_at": self.clock(),
                    "capabilities": {
                        "ready": ready,
                        "requires_temperature": True,
                        "temperature_c": temperature,
                        "max_start_temperature_c": 71,
                        "budget_mode": "local",
                    },
                }
            ],
        }

    def recover_record(self, **overrides):
        d = {
            "allocation": 1,
            "attempt": 1,
            "worker": "ps4",
            "external_execution_id": None,
            "process_state": "idle",
            "native_state": "missing",
            "identity_verified": True,
            "receipt_sha256": None,
            "output_state": "none",
            "verified_no_start": False,
            "new_attempt_root": False,
        }
        d.update(overrides)
        return self.record("ps4", "recovery", "test", d, "verified_worker_reconciliation")

    def plan(self, status, *records):
        return plan_recovery(
            status, {"schema": 1, "records": list(records)}, self.evidence, now=self.clock()
        )["plans"][0]

    def test_no_evidence_unknown_active_and_stale_status(self):
        self.assertEqual(self.plan(self.status())["action"], "HOLD_REFRESH_EVIDENCE")
        r = self.recover_record(process_state="active")
        self.assertEqual(self.plan(self.status(), r)["action"], "WAIT_FOR_ACTIVE_PROCESS")
        s = self.status()
        s["generated_at"] -= 121
        self.assertEqual(self.plan(s, r)["action"], "HOLD_REFRESH_CONTROLLER_STATUS")

    def test_actual_terminal_completion_recovery_only_plan(self):
        r = self.recover_record(
            native_state="validated", output_state="validated", receipt_sha256="a" * 64
        )
        out = self.plan(self.status(), r)
        self.assertEqual(out["action"], "IMPORT_VERIFY_AND_RECONCILE_COMPLETION")
        self.assertFalse(out["automatic_retry"])

    def test_verified_unstarted_retry_candidate_requires_new_root_and_gate(self):
        r = self.recover_record(verified_no_start=True, new_attempt_root=True)
        self.assertEqual(self.plan(self.status(), r)["action"], "RECONCILE_VERIFIED_NO_START")
        self.assertEqual(
            self.plan(self.status("not_started"), r)["action"],
            "OPERATOR_RETRY_CANDIDATE_NEW_IMMUTABLE_ROOT",
        )
        hot = self.plan(self.status("not_started", temperature=74), r)
        self.assertEqual(hot["action"], "RECONCILE_VERIFIED_NO_START")
        self.assertEqual(hot["worker_gate"], "thermal_headroom_insufficient")
        self.assertNotEqual(
            self.plan(self.status("not_started", started=123), r)["action"],
            "OPERATOR_RETRY_CANDIDATE_NEW_IMMUTABLE_ROOT",
        )

    def test_failed_or_mismatched_execution_no_auto_retry(self):
        r = self.recover_record(
            native_state="failed",
            receipt_sha256="a" * 64,
            output_state="partial",
            new_attempt_root=True,
            external_execution_id="exec",
        )
        self.assertEqual(
            self.plan(self.status(execution="other"), r)["action"], "HOLD_REFRESH_EVIDENCE"
        )
        q = self.plan(self.status("failed", started=123, execution="exec"), r)
        self.assertEqual(q["action"], "OPERATOR_RETRY_CANDIDATE_NEW_IMMUTABLE_ROOT")
        self.assertTrue(q["preserve_existing_output"])
        self.assertFalse(q["automatic_retry"])

    def test_cli_readonly_entrypoint_and_unrelated_db(self):
        db = self.root / "cli.sqlite"

        def cli(*args):
            x = subprocess.run(
                [sys.executable, "-B", "-m", "porchlight.ops.recovery_finance", *args],
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(x.stdout)

        self.assertTrue(cli("init", "--db", str(db))["created"])
        self.assertIsNone(cli("report", "--db", str(db))["actual_profit_usd"])
        f = self.root / "unrelated.sqlite"
        f.touch()
        with self.assertRaises(EvidenceError):
            FinanceLedger.init(f)


if __name__ == "__main__":
    unittest.main()
