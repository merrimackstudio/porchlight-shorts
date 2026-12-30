# Render efficiency (advisory only)

`porchlight.ops.render_efficiency` reads the native-controller SQLite ledger in
read-only mode, independently rechecks each selected receipt and actual imported
PNG (exact manifest identity, frame bounds, SHA256, PNG CRC/scanlines, dimensions,
codec and count), and reports measured render models and possible new contiguous
allocations. It does not change quality, dispatch, retry, copy cached files, alter
an existing manifest or controller state, or authorize a publication. No network
or cloud calls are made.

## Run

```sh
python -m porchlight.ops.render_efficiency \
  --db /private/controller.db --manifest /private/new-manifest.json \
  --timings /private/timings.json --resources /private/resource-observations.json
```

The manifest uses exactly the controller/native schema 1. It defines the exact
source and complete scene range; proposed output allocations are advisory and
must be separately vetted against current native/controller rules. The proposed
job ID must not already exist. Every existing ledger range with the same source
SHA is held unless independently eligible as a cache candidate. Existing active
or uncertain source jobs block competing allocation plans. The controller still
owns all execution and no-overlap decisions.

`timings.json` is an array of operator-collected actual native render wall-clock
measurements, e.g. structurally:

```json
[{"receipt_sha256":"<exact validated receipt SHA256>","worker":"ps4",
  "frame_start":1,"frame_end":96,"source":"native_wall_clock",
  "verified":true,"elapsed_seconds":123.45}]
```

The illustrative 123.45 is NOT a measurement. Provide actual measured elapsed
seconds from the native render execution, not queued/leased duration or transfer
latency. A sample must match receipt digest, worker, range, source hash, and all
render settings; the system trusts the authorized collector's `verified`
assertion for timing (it cannot reconstruct time from PNGs). Missing samples
stay unknown, wrong or tampered artifacts are rejected, and no timing is invented
from controller timestamps. The model considers only the same source and exact
settings, including Blender version, engine, frame bounds, samples, camera,
resolution, color and FPS. Same-size batches yield only an effective seconds per
frame, which includes startup. Distinct batch lengths permit median pairwise
slopes and intercepts, with residual and range reported; low-confidence rates
remain estimates and extrapolated sizes are not guaranteed. No claimed speedup.

Example resource-observation schema (numbers are placeholders, not telemetry):

```json
{
  "workers": {
    "ps4": {"verified": true, "observed_at": 0,
            "free_bytes": 0, "disk_reserve_bytes": 0},
    "vps": {"verified": true, "observed_at": 0,
            "free_bytes": 0, "disk_reserve_bytes": 0,
            "credit_unit": "cpu_credits", "estimated_cpu_credits": 0,
            "billing_policy": "verified_standard_no_surplus"}
  },
  "cache_provenance": {
    "verified": false,
    "input_sha256": "<exact source SHA256>",
    "settings_sha256": "<canonical controller settings SHA256>",
    "dependencies": "all_packed_or_content_addressed",
    "environment": "identical_verified"
  }
}
```

Only fresh (<=120s) operator-collected resource and controller observations are
used. Temperature must remain below the configured start threshold. CPU credit
balance/reserve are independent of monetary billing; require a verified actual
standard/no-surplus billing policy and conservative credit consumption estimate
for the whole possible allocation; this cannot replace dispatcher safeguards.
Disk planning uses the largest verified PNG from exact historical samples and
explicit free space/reserve. Actual future output sizes may exceed the sample;
dispatcher disk safety remains required. Missing size evidence prevents planning.

Cache eligibility requires both the controller-revalidated frame hash and trusted
operator evidence that the scene's external dependencies are packed/content-
addressed and environment identical; matching blend bytes alone are insufficient
for mutable textures, linked libraries, simulation caches, or differing GPU/driver
execution. Never mark that flag true without independent verification. Candidates
are not copied. Conflicting output hashes quarantine the frame. Reuse requires
another explicit workflow that checks bytes at consumption and reconciles the
existing ledger ranges; this module cannot manufacture a new receipt or bypass
controller no-overlap. Keep source files, artifact directories and observations
private; only share aggregate estimates.

## Queue reload

See `OPS_DISPATCHER_QUEUE_RELOAD.md` for the separate optional append-only dispatcher extension.
