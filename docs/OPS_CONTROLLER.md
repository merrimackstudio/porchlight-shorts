# PlotRoar distributed render controller

The central controller is an additive Python/SQLite control plane. It does not
run Blender, contact AWS/SSH, copy credentials, send posts, or alter the existing
worker. It is deliberately fail-closed, local only. All changes to the DB are
explicit CLI actions; status/list is read-only. It can be safely staged before
any live dispatcher is enabled.

## Deploy

On the authorized VPS, copy this package into a **private** directory, use the
same Python environment as Porchlight (Python 3.10+, stdlib only), and ensure
only the trusted controller service account can read/write the DB directory:

    install -d -m 0700 /home/ubuntu/.local/state/plotroar-controller
    cd /private/plotroar-operations
    python -m porchlight.ops.controller --db /home/ubuntu/.local/state/plotroar-controller/controller.sqlite3 init

No package install or daemon is launched by this module. Keep the SQLite DB
and WAL/SHM local to the VPS, not on NFS or a shared public directory.
Use SQLite's backup API for a live backup, not a raw copy of a changing WAL DB.

A service may poll status and perform explicitly authorized adapter actions;
the dispatcher must not automatically dispatch or publish at startup. Run
the service as the private controller user, not root. Bind any status API only
to an already authorized private interface/loopback and never expose tokens or
actual source paths, Wi-Fi credentials, cloud credentials or personal data.
Workers remain the PS4, VPS, and cloud render nodes; one active/uncertain
allocation per worker, not two Blender processes competing on the PS4.

## Worker capabilities

Create a capabilities JSON **from fresh observed worker metrics**, not guesses:

    {
      "blender_versions": ["4.0.2"],
      "engines": ["BLENDER_EEVEE"],
      "ready": true,
      "requires_temperature": true,
      "temperature_c": 68.5,
      "max_start_temperature_c": 71,
      "budget_mode": "local",
      "credit_remaining": null,
      "min_credit_headroom": 0
    }

Example values are illustrative, not evidence of current worker readiness.
PS4 requires a known temperature below 71 C; its native argv supplies a 78 C
stop threshold. Never overclock. Unknown, stale, too-hot, incompatible, not-ready,
or insufficient-credit workers cannot receive a lease.

A cloud or credit-metered VPS uses budget_mode "credits", actual observed
credit_remaining, and a non-negative min_credit_headroom. Unknown credit is
null, which prevents new claims. Register freshly observed telemetry before
claiming. Credit estimation/reservation is per offered job/claim; only one
allocation active per worker. Refresh actual credit telemetry before another
claim; this is not billing software. Local non-metered workers use null credits
and zero headroom. If access is lost, mark ready false or let telemetry expire.

    ctl="python -m porchlight.ops.controller --db /home/ubuntu/.local/state/plotroar-controller/controller.sqlite3"
    $ctl register --worker ps4 --capabilities /private/ps4-capabilities.json

All clock values are Unix UTC seconds. Default telemetry age is 60 seconds and
lease TTL is 120 seconds; choose measured-safe TTLs up to 3600 seconds and renew
while native processes are running.

## Native manifest contract

Obtain inspection JSON on an idle worker, using the existing native entry point:

    /usr/local/bin/plotroar-render-worker --inspect /private/input/master.blend

It returns input_sha256 plus settings. Build the same exact manifest JSON for
every worker. The controller requires schema 1 and never overrides scene
settings. Example below is a historical V7 *preflight only*, not a new production
offer; do not actually dispatch completed frame ranges.

    {
      "schema": 1,
      "job_id": "example-immutable-v7-preflight",
      "input_sha256": "1b04d8323c24b05ec1e5cd51aabf7eab18226ce5bb58dde63a68b23f51f98089",
      "settings": {
        "blender": "4.0.2", "engine": "BLENDER_EEVEE", "width": 576,
        "height": 1024, "resolution_percent": 100, "fps": 24,
        "fps_base": 1.0, "frame_start": 1, "frame_end": 1440, "frame_step": 1,
        "format": "PNG", "color_mode": "RGBA", "color_depth": "8",
        "view_transform": "AgX", "camera": "P2 SHOT six booking cards",
        "cycles_device": null, "samples": 8
      },
      "segments": [
        {"worker": "vps", "start": 1249, "end": 1344},
        {"worker": "ps4", "start": 1345, "end": 1440}
      ]
    }

Every allocation must match one exact segment in the immutable manifest. Ranges
are inclusive and cannot overlap, even if assigned to different nodes.
Offering an identical job is idempotent; replacing its source/settings/range
with the same job ID is rejected. An already-offered source SHA/range cannot
be silently reoffered under a different job ID. A revised scene must have its
own exact source hash and job ID. Partial/revision manifests are allowed, but
cannot directly reserve publication.

    $ctl offer --manifest /private/manifest.json --required-credit 0
    $ctl claim --worker ps4 --ttl 180 --telemetry-max-age 60

The returned claim is a private capability: it contains the lease token,
allocation, worker, exact ranges, manifest and canonical JSON SHA256.
Keep tokens only in the trusted adapter, never in a status API or public log.

## Dispatch adapter (not included)

Use the validated argv generator:

    from porchlight.ops.controller import Controller, dispatch_argv

    with Controller("/private/controller.sqlite3") as c:
        claim = c.claim("ps4", ttl=180)
    if claim["claimed"]:
        argv = dispatch_argv(claim, "/home/plotroar/private/manifest.json",
                             "/home/plotroar/private/master.blend",
                             "/home/plotroar/plotroar-worker/jobs")

Expected argv begins with /usr/local/bin/plotroar-render-worker and includes
--manifest, --blend, --worker, --first, --last and --root. PS4 adds
--thermal-limit 78. Never concatenate untrusted string arguments into an SSH
shell command. Use argv if possible, or robustly quote each argument in the
trusted transport adapter. The path parameters must be absolute and non-traversing.
Adapter duties:

1. Explicitly claim one segment from the private database. Re-check physical
   node temperature, available credits, connectivity, no competing renderer, and
   the exact source SHA256 and canonical manifest SHA on the receiving worker.
   Check the native worker's own output mutex and dry-run first. Use existing
   authenticated AWS SSM / strict known-host SSH; no public server or key copying.
2. Heartbeat with --started immediately before dispatch so an interrupted
   send is **uncertain**, never silently treated as unstarted. Use a unique
   native job path and preserve existing output; no image settings changes.
3. After the transport returns an actual execution/command ID, bind it via
   heartbeat --external-execution-id. It is immutable for that attempt, and
   the executions table preserves prior IDs after retries.
4. While active, renew the lease and refresh observed telemetry (never invent
   temperature/credits). On a hot PS4, native 78 C guard owns and stops only its
   process group. Heartbeat does not kill existing processes.
5. Wait for actual terminal native/transport status. A successful command string
   alone is insufficient. Copy exact local output files and status.json into
   a private central spool. Verify transfer hashes. Pass the native status JSON
   and imported artifact directory to complete, after observing the real
   execution result.

    $ctl heartbeat --token TOKEN --started --ttl 180
    $ctl heartbeat --token TOKEN --external-execution-id ACTUAL-SSM-ID --ttl 180
    $ctl complete --token TOKEN --receipt /private/transferred/status.json \
      --artifact-dir /private/transferred/frames-0001-0096

complete verifies exact job ID, worker, source SHA, manifest SHA, settings,
frame bounds, state=validated, worker frame count, native ffprobe codec/dimensions/
count, and exact output names, sizes, SHA256 and actual local PNG signature,
IHDR, chunk CRC, zlib scanline length and row filters. The native worker itself
also runs FFmpeg full decode. If receipt or bytes are wrong, missing, stale,
or inconsistent, nothing is committed. Do not assemble from an unvalidated range.
At assembly time revalidate imported files against the ledger's recorded receipts
to detect subsequent external mutations. Keep spool private and immutable.

## Lease expiry and reconciliation

Queued -> leased -> running -> validated is the normal path. An expired lease
becomes **uncertain** (on a subsequent claim), and read-only status reports its
effective_state uncertain even before that mutation. An uncertain allocation
blocks that worker: remote Blender may still be running. Never issue a second
remote launch to "recover" an ambiguous response.

    $ctl reconcile --token TOKEN --outcome unknown --evidence "transport outcome unknown; investigate"
    $ctl reconcile --token TOKEN --outcome validated \
      --evidence "Actual SSM ID succeeded; retrieved native status and exact frame hashes" \
      --receipt /private/status.json --artifact-dir /private/frames

A confirmed failure or truly never-started job can be reconciled and retried:

    $ctl reconcile --token TOKEN --outcome failed --evidence "Verified actual SSM nonzero exit and child terminated"
    $ctl retry --allocation 1 --evidence "Prior failed output preserved; isolated new attempt directory"

"not_started" requires no recorded start and proof that the remote never ran.
Retry is allowed **only** from failed or not_started, never from queued/live/
uncertain/validated. Preserve old partial outputs; a retry must use a fresh,
isolated attempt output root. Do not overwrite previous failed or validated
native jobs. Retry keeps the exact original manifest and ranges.

Historical work already physically rendered outside this controller can be
adopted only after the exact original manifest is offered unchanged, its
native verified status.json and frames are imported and the real execution
ID/evidence is known. No fabricated lease or historical claim is necessary:

    $ctl adopt-completed --job-id NAME --worker ps4 --first 49 --last 144 \
      --external-execution-id ACTUAL-SSM-ID \
      --evidence "Read verified native status, actual SSM receipt and transferred frame hashes" \
      --receipt /private/status.json --artifact-dir /private/frames

If native manifest/receipt cannot be reconstructed exactly from actual
records, leave the historical job outside this controller; don't invent status.
Adoption only works for untouched queued allocations (attempt 0).

## Publication deduplication (ledger only)

No uploads or schedule actions are performed by this module. Full, contiguous
scene coverage with every allocation validated is necessary to reserve a
publication intent. The actual creator-approved assembled master SHA and a
specific approval reference are mandatory. The ledger rejects duplicate
platform/content-SHA and duplicate platform/job combinations. One reserved
intent with an unknown remote result remains reserved until independently
verified; do not resend, retry through another uploader, or use another job ID
to evade the ledger.

    $ctl reserve-publish --job-id NAME --platform youtube --master-sha SHA \
      --approval "specific creator-approved release reference"
    $ctl confirm-publish --token TOKEN --external-id ACTUAL-ID \
      --external-url https://www.youtube.com/watch?v=ACTUAL-ID

The actual uploader must still obtain the appropriate release rights, audience,
disclosures, visibility, timing and metadata approval, verify the target
account/channel and check the real platform for duplicates before posting.
A reservation is not a platform post, and a confirmation must reflect an actual
verified receipt. Partial manifest jobs can't reserve a post by themselves.

## Status JSON / integration

    $ctl status
    $ctl list

Both are aliases and open SQLite in read-only mode. The stable schema-1 JSON
object has fields:

- schema: 1
- generated_at: Unix timestamp, for freshness indicators
- workers: name, observed_at, capabilities (the exact capabilities above)
- jobs: job_id, manifest_sha, input_sha, required_credit, offered_at
- allocations: id, job_id, worker, first, last, state, effective_state,
  attempt, expires_at, started_at, updated_at, receipt_sha, evidence,
  external_execution_id
- executions: worker, external_execution_id, allocation_id, attempt, observed_at
- publications: id, job_id, platform, content_sha, state, external_id,
  external_url, created_at, confirmed_at

Do not put credentials or personal data in operator evidence strings.
The ledger is private even though status omits tokens. Python integration:
Controller(path, read_only=True).status(), close after use. For SQL consumers,
schema uses workers, jobs, allocations, executions, events, publications.
Controller init uses SQLite WAL, schema user_version=1, foreign keys and
BEGIN IMMEDIATE for mutation. Existing unrelated databases are refused rather
than silently migrated. A partial unique index enforces at most one active or
uncertain allocation per worker across concurrent controller processes.

## Verification

    python -B -m unittest discover -s tests -p test_ops_controller.py -v

Tests exercise concurrent claims in separate SQLite connections, immutable
manifests/range overlap including same-source duplicate work, stale leases,
worker compatibility, thermal and credit gates, actual valid and corrupted
PNG fixture hashes, execution ID history, historical verified adoption,
read-only status, exact CLI and publication dedup logic.

Testing is local fake data; it does not establish remote transport execution
or publication capability. Root's deployment/dispatcher is separately verified.

