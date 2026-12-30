# PlotRoar cost/revenue evidence and safe recovery plans

This module is additive and uses only Python's standard library. It never
calls AWS or another provider, changes EC2 credit mode, buys anything, creates
an upload, runs a worker, modifies render output, or retries a job. Finance
uses a separate private SQLite ledger, and recovery plans consume a read-only
snapshot of the existing controller. No source credentials or raw provider
exports are copied into the database.

## Initialize and import real evidence

Use a private directory owned by the service/operator account:

    install -d -m 0700 /private/plotroar-finance
    python -m porchlight.ops.recovery_finance init --db /private/plotroar-finance/ledger.sqlite3

The ledger starts with an implicit zero-dollar, no-spend policy. With no
verified cost/revenue records it reports unknown (null), not zero revenue,
zero cost, profitability, or monetization eligibility.

An authorized connector/operator obtains **actual** provider exports or verified
provider account observations, saves those original evidence files locally, and
normalizes them into a separate schema-1 bundle. This module checks the
evidence file's actual SHA256, verification marker, strict field schema and
timestamp but cannot independently prove a local file came from a provider.
Only trusted, authorized provider collectors may assert verified=true and
normalize the data. Do not manufacture receipt IDs, revenue, eligibility, cost
coverage, or source amounts. Use the actual provider event/transaction ID;
when a provider uses period aggregates, import each nonoverlapping period
once and never combine a duplicate aggregate with its underlying line items.

Example structure (placeholders only, never a production financial record):

    {
      "schema": 1,
      "records": [{
        "provider": "aws",
        "kind": "cost",
        "external_id": "actual-provider-event-id",
        "source": "verified_provider_statement",
        "observed_at": "2027-01-01T12:00:00Z",
        "verified": true,
        "evidence_ref": "provider-receipt.json",
        "evidence_sha256": "ACTUAL-SHA256-OF-ORIGINAL-EVIDENCE",
        "data": {
          "amount": "ACTUAL-USD-DECIMAL",
          "currency": "USD",
          "state": "actual",
          "occurred_at": "2026-12-31T12:00:00Z",
          "description": "Actual provider charge description"
        }
      }]
    }

The evidence_ref is a safe basename in the expressly authorized evidence
directory. Symlinks and oversized files are rejected. Keep source exports in
a private directory; never place them in this repository. Actual ID strings
must be sanitized to safe stable tokens, not secret account numbers. If a
normalizer has an opaque ID, it can use a stable SHA256 of that ID instead.
Timestamps require timezone-qualified ISO strings or Unix seconds. All
monetary values are exact nonnegative decimal strings in USD, maximum six
fractional decimal places, stored/reported in integer micros. The record
kind is cost or revenue, and state is actual, pending, or estimate.
Do not label forecasts or potential RPM as realized revenue.
A negative/refund/correction is not supported in this V1 ledger; do not
silently net it into an unrelated event. Report incomplete evidence and
handle provider adjustments explicitly before asserting a complete balance.

    python -m porchlight.ops.recovery_finance import --db /private/plotroar-finance/ledger.sqlite3 \
      --bundle /private/verified-provider-bundle.json --evidence-dir /private/provider-evidence

Identical events are idempotent. An estimated/pending event can transition to
a newer observed actual event only under the same provider/kind/external_id
and occurrence timestamp. Actual settled events cannot be overwritten.
History is preserved for retrospective reports.

## Evidence kinds separated from money

For observed eligibility status use kind eligibility and data:

    {"programme":"ypp","status":"eligible","reason":"actual platform account evidence"}

Allowed statuses are eligible, not_eligible, unknown. A dated observation is
not permission to monetize; a sample older than seven days is marked stale
and current_verified_status becomes null. Never fabricate YPP, TikTok Creator
Rewards, or other account eligibility from follower/view estimates.

For verified AWS CloudWatch CPUCreditBalance use kind cpu_credit, source
aws_cloudwatch_cpu_credit_balance, and data:

    {"unit":"cpu_credits","value":2304}

The number is illustrative only; actual current evidence is required. CPU
credits are not dollars. Credit samples appear separately and become stale
after 300 seconds. For the actual dispatcher launch guard use its required
fresh CPU-credit sample plus independently verified billing policy; this
finance ledger is not a substitute.

For provider-confirmed complete coverage over a period, use kind coverage
and data:

    {"category":"cost","period_start":"2026-12-02T00:00:00Z",
     "period_end":"2027-01-01T00:00:00Z","complete":true}

Coverage must correspond to an actual provider export with no missing or
overlapping/double-counted entries for that category. Coverage intervals are
merged; a gap leaves the audit incomplete. A complete period without events
can establish a genuine zero; absence of records alone cannot.

## 30-day cost cap / no-spend report

An explicit budget policy is an operator-recorded user authorization, not a
provider record. Keep the approval reference private and specific.

    {
      "cap_usd": "0.00",
      "no_spend": true,
      "cost_providers": ["aws","elevenlabs"],
      "revenue_providers": ["youtube","tiktok"],
      "effective_at": "ACTUAL-APPROVAL-UTC",
      "expires_at": "ACTUAL-END-UTC",
      "approval_ref": "actual user approval reference"
    }

Only change no_spend or raise the cap when the user has explicitly authorized
the relevant spending. A no-spend policy must have cap zero. An expired,
missing, or unsupported policy falls back to zero-dollar no-spend.

    python -m porchlight.ops.recovery_finance budget --db /private/plotroar-finance/ledger.sqlite3 \
      --policy /private/approved-budget.json
    python -m porchlight.ops.recovery_finance report --db /private/plotroar-finance/ledger.sqlite3
    python -m porchlight.ops.recovery_finance report --db /private/plotroar-finance/ledger.sqlite3 \
      --days 30 --as-of 2027-01-01T00:00:00Z

The default audit is the rolling 30-day window. Recorded actual, pending and
estimate subtotals are kept separate for cost/revenue and provider. Overall
actual_cost_usd and actual_revenue_usd are null unless every explicitly
tracked provider gives verified complete coverage of that window. The
actual_recorded_*_usd fields report known actual subtotals even while
overall coverage is missing. Overall profit appears only if both cost and
revenue coverage are complete. Pending and estimated revenue are never
treated as actual earnings. Costs pending or estimated conservatively reserve
headroom to avoid accidental overspend. Untracked observed cost providers
block paid-spend advice until their coverage is configured and verified.

    python -m porchlight.ops.recovery_finance assess-spend --db /private/plotroar-finance/ledger.sqlite3 \
      --provider aws --usd 0.01

This is advice only. It rejects positive spend if no-spend is active, no
active policy/approval exists, provider is unapproved, coverage is incomplete,
or the rolling cap (including pending/estimated costs) would be exceeded.
An advisory true is not approval, a completed purchase, or a live provider
billing guarantee. The caller must independently enforce private budget
approval and verify actual checkout/provider pricing and risks. No spend
is performed by this tool.

## Recovery plan: no remote mutations

Use the real controller's status JSON, which includes schema, generated_at,
jobs, workers, allocations, and executions. Store it privately. Collect
verified native/transport/process evidence of a specific current attempt;
record source artifact + SHA and observed timestamp just like a provider
record, using kind recovery and a source such as verified_worker_reconciliation,
native_worker_status, verified_transport_receipt, dispatcher_local_records,
or verified_process_inspection.

    {
      "allocation": 12,
      "attempt": 1,
      "worker": "ps4",
      "external_execution_id": null,
      "process_state": "idle",
      "native_state": "missing",
      "identity_verified": true,
      "receipt_sha256": null,
      "output_state": "none",
      "verified_no_start": false,
      "new_attempt_root": false
    }

This is an illustrative data shape, not proof a job has never started.
Only mark verified_no_start true if the actual durable dispatcher/transport
record and process/output inspection prove no launch occurred. A missing
SSH process or absent status file is insufficient. Exact verified terminal
native receipts include their actual SHA256; the controller separately
validates receipt identity and imported PNGs. Mark new_attempt_root true
only after the operator has established an unused isolated immutable root
without overwriting old outputs. The planner never creates such a root.

    python -m porchlight.ops.recovery_finance recovery-plan \
      --controller-status /private/controller-status.json \
      --bundle /private/verified-recovery-evidence.json \
      --evidence-dir /private/recovery-evidence

Actions are explicit recommendations, not remote commands:

- Stale controller/worker telemetry, unknown process, mismatched execution or
  missing/old evidence: hold and refresh; never launch a second worker job.
- Actual active child: wait; do not kill or interfere with production.
- Exact terminal validated receipt and validated output: import/verify and
  reconcile completion using the existing controller. No rerender.
- Exact failed receipt: reconcile failure, retain partial/native output.
- Verified never-started attempt (no start or execution ID recorded,
  idle process, missing native receipt, no output): reconcile not_started.
- Only an already reconciled failed/not_started allocation with a verified
  new immutable root, fresh worker readiness and sufficient thermal/CPU-credit
  headroom becomes an operator retry candidate. No automatic retry is
  performed even in that case. The trusted dispatcher must recheck its own
  thermal, billing/CPU-credit and native mutex gates before launch.

Recovery output explicitly includes native_mutations=0, automatic_retries=0,
evidence digest, worker_gate, current allocation/state, and preserve_existing_output.
It deliberately does not contain lease tokens or remote credentials. An
operator must verify actual controller state, process identity and receipt
again before using controller reconcile/retry with the private lease token.

## Tests

    python -B -m unittest discover -s tests -p test_ops_recovery_finance.py -v

Tests use only synthetic provider evidence, exact local SHA256 imports,
temporary SQLite files, and synthetic controller statuses. They exercise
no invented zero/profit, pending-to-actual dedup, historical audit,
coverage and no-spend gates, CPU/dollar separation, eligibility staleness,
uncertain/active/terminal/no-start recovery and thermal retry hold.
No live provider, VPS, PS4, publication, purchase or credit action is tested.

