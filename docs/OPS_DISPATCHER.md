# PlotRoar private worker dispatcher

The dispatcher adds automatic distribution to the render controller. It never
publishes videos or calls an external billing API. By default, it only reads
the private worker status snapshot and controller DB. An explicit --enable
flag AND enabled=true in private runtime configuration are both required
before it can register, claim or launch anything.

## Runtime prerequisites

- The same native /usr/local/bin/plotroar-render-worker is already installed
  and verified on the VPS and PS4.
- A private local controller ledger has been initialized, and the exact
  manifest has been explicitly offered to it.
- Each worker has the **identical** staged manifest and source .blend, placed
  inside the worker's fixed allowed prefix. The manifest includes exact source
  SHA, Blender settings, and disjoint worker-specific frame ranges. A revision
  must be offered as a new source/immutable job ID, never overwrite prior work.
- Worker status collector writes a fresh schema-1 snapshot (render_status.py).
  This is telemetry only; direct process/host/thermal preflight is also required.
- A trusted operator/collector supplies verified CloudWatch CPU credit
  balance and a separate billing guard. If unavailable/stale, VPS claims
  stop; PS4 local work may continue if otherwise eligible.
- All currently manually launched native/legacy render and encoder jobs
  must finish first. Do not launch the daemon against an occupied worker.
  Native worker mutex still applies; this dispatcher never bypasses it.

## Private runtime configuration

Save as a local mode-0600 JSON file, NOT in the repository. The example
paths and user names are placeholders. Keep key/known-hosts paths private,
and do not copy the actual SSH credentials. Use actual observed hosts,
authorized private staging directories, a non-root native render user, and
the existing strict loopback tunnel.

    {
      "schema": 1,
      "enabled": false,
      "database": "/private/controller/controller.sqlite3",
      "state_dir": "/private/controller/dispatcher-state",
      "artifact_dir": "/private/controller/imported-frames",
      "status_snapshot": "/private/controller/worker-status.json",
      "credit_sample": "/private/controller/aws-credit.json",
      "ps4_ssh": {
        "host": "127.0.0.1",
        "port": 2222,
        "user": "render-worker",
        "identity_file": "/private/ssh/identity",
        "known_hosts_file": "/private/ssh/known-hosts"
      },
      "workers": {
        "vps": {
          "prefix": "/private-vps-stage",
          "host": "verified-vps-hostname",
          "run_as": "native-render-user",
          "blender_versions": ["4.0.2"],
          "engines": ["BLENDER_EEVEE"],
          "min_credit_headroom": 200
        },
        "ps4": {
          "prefix": "/private-ps4-stage",
          "host": "plotroar-ps4",
          "blender_versions": ["4.0.2"],
          "engines": ["BLENDER_EEVEE"],
          "min_credit_headroom": 0
        }
      },
      "jobs": {
        "approved-new-job": {
          "vps": {
            "manifest": "/private-vps-stage/source/manifest.json",
            "blend": "/private-vps-stage/source/master.blend",
            "root": "/private-vps-stage/jobs"
          },
          "ps4": {
            "manifest": "/private-ps4-stage/source/manifest.json",
            "blend": "/private-ps4-stage/source/master.blend",
            "root": "/private-ps4-stage/jobs"
          }
        }
      },
      "max_transfer_bytes": 1073741824,
      "min_disk_free_bytes": 2147483648,
      "snapshot_max_age": 60,
      "credit_max_age": 300,
      "interval_seconds": 5,
      "lease_ttl": 180,
      "max_runtime_seconds": 21600
    }

Only workers vps and ps4 are supported in this version; the controller remains
cloud-capable, but a cloud transport must be implemented separately rather
than accepting arbitrary commands in config. If PS4 is not configured,
ps4_ssh must be null. If the dispatcher is run by root to access the existing
private tunnel credentials, all local native worker commands, including
preflight and probe subprocesses, run under the configured **non-root** account
using /usr/sbin/runuser. If started unprivileged, the service identity must
match run_as. Native output therefore retains the existing render user ownership.

Path mapping is explicit by job ID and worker. All paths are absolute and
lexically below the allowed prefix. Worker-side verification also rejects
symlinked paths and resolved paths outside that prefix. Jobs missing a mapping
are left queued; no guessing filenames or searching arbitrary directories.
The config cannot specify an executable, shell command, arbitrary SSH flags,
untrusted remote host or proxy. SSH is loopback-only, strict known-host
verification, identities-only, batch mode; each native argv is individually
quoted for the remote shell. No credentials or config paths are logged or
returned in public status.

## Credit sample: CPU units, not dollars

CloudWatch EC2 CPUCreditBalance uses **CPU credits**, not USD. Write a fresh
local JSON file from an actual verified CloudWatch sample. The number below
is only illustrative, not a live measurement.

    {
      "schema": 1,
      "source": "aws_cloudwatch_cpu_credit_balance",
      "verified": true,
      "observed_at": "2027-01-01T12:00:00Z",
      "unit": "cpu_credits",
      "credit_remaining": 2304,
      "billing_guard": {
        "policy": "standard_no_surplus",
        "source": "aws_ec2_credit_specification",
        "verified": true,
        "observed_at": "2027-01-01T12:00:00Z",
        "cpu_credit_mode": "standard"
      }
    }

The standard_no_surplus guard must be based on actual EC2 credit-specification
readback, not a claim merely made by the dispatcher. If the instance is not
verified to use Standard CPU credit mode, a separate independently verified
USD guard can instead be supplied:

    {
      "policy": "usd_budget",
      "source": "verified_aws_billing_credit_balance",
      "verified": true,
      "observed_at": "2027-01-01T12:00:00Z",
      "currency": "USD",
      "remaining_usd": 25,
      "reserve_usd": 20
    }

A trusted budget operator must set a reserve that includes the anticipated
extra spend and confirm that spending is authorized. The dispatcher never
changes EC2 credit mode or purchases/buys credits. A missing, stale, unverified
or insufficient billing guard blocks VPS dispatch. It is not an AWS spending
guarantee or a substitute for AWS budgets/alerts.

For the VPS, set controller offer --required-credit to an estimated CPU
credit consumption **per native chunk**, not a dollar amount. The controller
requires fresh CPU balance >= min_credit_headroom + estimate, and the
dispatcher rechecks this immediately before launch. No balance is invented,
and each new allocation requires fresh actual telemetry. PS4 local work does
not consume the VPS renderer's burst CPU allocation; the existing private
tunnel remains required.

## Start in observe mode

    python -m porchlight.ops.dispatcher --config /private/dispatcher.json

This is a genuinely read-only tick: no dispatch database mutations, new
directories, worker SSH connections, or subprocess launches. It returns the
controller status and snapshot-eligibility reasons, explicitly marking that
no live probe was performed.

Only after the existing queues complete and an operator validates the fresh
config/manifest/source/staging, set enabled=true and launch:

    python -m porchlight.ops.dispatcher --config /private/dispatcher.json --enable --daemon

A single --enable invocation without --daemon runs a tick and continues
observing its children, rather than exiting immediately after Popen. Daemon
mode runs regular scheduled ticks. Do not run two instances; an exclusive
private state-directory flock prevents simultaneous dispatch daemons.
A service may use Restart=on-failure and a private stdout log. Configure
systemd shutdown carefully: stopping a service with default KillMode=control-group
could interrupt child render processes. Prefer stop-new-dispatch/drain and
verify there are no active children before terminating the service. Do not
modify tunnel, render user, clock, thermal protections or worker service.

## Actual flow per tick

1. Poll known children and exact-native status receipts before new claims.
   An unknown/missing receipt is not a completed job. On restart, persisted
   private execution records let the dispatcher recover an actual verified
   terminal receipt; a lost SSH/PID is not proof of success or failure.
2. Read worker snapshot schema=1, fresh node/global checked_at, online true,
   and explicit active_chunks list. Any listed active native job blocks
   launch. Direct live probe checks exact configured hostname, real /proc
   Blender/FFmpeg/FFprobe activity and actual installed commands. PS4 requires
   both snapshot and live known temperature <71 C; native thermal stop is 78 C.
3. Register fresh worker readiness/credit and atomically claim one exact queued
   controller range. Check the fixed staged worker-local manifest canonical SHA
   and source .blend SHA via bounded verification, then native --dry-run must
   return the same manifest SHA, exact settings, worker, range and destination.
   This validates native mutex, source, engine/version, and output non-overlap.
4. Probe again and recheck fresh credits and temperature. Mark the claim
   started in the controller **before** real launch; persist dispatch ownership.
   Start native worker argv locally or through fixed strict SSH. Record the
   real local native-launch or SSH-client process identity (boot ID, PID,
   start time), not a fabricated remote SSM ID. Heartbeat while the actual
   child process remains active.
5. Accept only exact terminal status.json identity with actual frame outputs.
   For a validated receipt, check total transfer bytes and preserve disk
   headroom. Copy precisely the declared PNGs to a new private staging
   directory: VPS files directly, PS4 via strict SSH streamed bounded tar.
   Reject unexpected names, symlinks, duplicates, path traversal, oversized
   archives, missing frames, sizes or SHA mismatches. Extract only declared
   regular entries; never tar extractall. The controller then independently
   checks each imported PNG's CRC, SHA, dimensions and decompressed scanlines.
   Mark validated only after all checks pass.
6. A verified exact native failed receipt may mark failed, but there is **no
   automatic retry**. Missing/invalid receipt, failed transfer, lost process
   or ambiguous exit stays uncertain. Preserve existing/partial native output
   and private execution record. An operator who verifies actual failure or
   nonstart may explicitly reconcile/retry in the controller, with a distinct
   output attempt root and updated private mapping. Never overwrite old files.

Native receipt verification is the release gate; this dispatcher cannot
publish or create external publication reservations. The existing publication
approval and dedup workflow is separate. Its renderer is the known installed
native tool; no arbitrary process launcher or general SSH interface is exposed.

## Tests and limitations

    python -B -m unittest discover -s tests -p test_ops_dispatcher.py -v

Synthetic tests exercise actual SQLite controller claims, local staged-source
subprocess hash verification and file copies, fake-worker launches and
heartbeats, actual valid/corrupt PNG fixtures, stale credit/snapshot and
thermal/activity gates, missing/invalid terminal receipt, restart recovery,
duplicate prevention, strict private SSH argument construction and root-to-
non-root native argv. No live launch or SSH media transfer is tested here.
A deployment smoke test must use an isolated synthetic .blend and private
fixture ledger before arming real queue jobs, while both nodes are idle and
within their actual thermal/credit constraints.

The dispatcher currently supports one active native render per node, sequential
controller lease renewal and bounded import. Long transfers can cause an
unrelated worker lease to expire; safe recovery is receipt-based, never auto
reissue. Choose a lease TTL that covers native preflight and expected import
time, and keep transfer chunks bounded. Source files/manifest staging and
creative content generation are separate authorized pipelines; this module
does not generate scripts, alter animations, auto-upload, or claim a physically
rendered historical job without actual imported receipts.


## Optional Dell worker

The Dell is a third fixed worker and is absent unless explicitly configured.
Existing VPS/PS4 configurations remain valid. No Dell address, hostname, or
machine-specific path is stored in the repository.

Copy the sections from [dell-worker.example.json](dell-worker.example.json) into
the existing private mode-0600 dispatcher configuration, stored outside the
repository. Merge the worker and job entries; do not replace the other workers.
Fill in every placeholder before enabling Dell. Unfilled template values are
rejected.

- <dell-ssh-target>: the Dell's private Tailscale DNS name. Use the host portion
  for dell_ssh.host and a non-root user for dell_ssh.user.
- <dell-os-hostname>: the Dell's actual operating-system hostname, used to
  verify probes, native execution, and receipts.
- <dell-host-key>: the independently verified SSH host public key. Store it only
  in the private known-hosts file referenced by dell_ssh.known_hosts_file.
- <dell-ssh-identity-file>: path to the Dell's existing separate SSH identity.
  It must differ from the PS4 identity-file path. Do not copy or share keys.
- <dell-paths>: absolute worker directory on the Dell. All runtime, source,
  input, and output paths must be inside this directory. runtime.blender is
  the existing Blender 4.3.2 executable, runtime.python_deps supplies
  PYTHONPATH, runtime.source is the source checkout used by the status
  collector, and runtime.jobs_root is the job output directory it scans.

The dispatcher passes only the required runtime paths and expected hostname to
the Dell's native worker. The native worker refuses Dell jobs without that
configuration or when its hostname does not match.

After owner review, install the matching native worker from
ops/worker/plotroar-render-worker on the Dell as a separately reviewed change,
and place job outputs in the configured runtime.jobs_root directory. Pass
--dell-dispatcher-config with the private config path to
porchlight.ops.render_status collect to collect its telemetry. The dispatcher
must run with --control-state; Dell remains held until an operator enables it
in the control cockpit. Legacy control databases remain unchanged until the
first Dell control action, which adds a separate Dell table.

The Dell starts and resumes only at or below 64 C. It uses two cores, drops to
one core for the rest of the chunk at 65 C, pauses at 68 C, and aborts at 70 C.
It requires AC power and at least 10.5 GiB free, samples every 0.25 seconds,
and cools for 0.5 seconds after each frame. Jobs remain immutable manifests
with disjoint worker-specific ranges; porchlight.ops.dell.split_chunks can
prepare 120-frame segments for a new job. This integration uses the existing
Blender dispatcher; it does not add ModernGL dispatch.

Rollback: hold the Dell in the control cockpit, reconcile any active Dell
allocation without automatically redispatching it, then restore the previous
dispatcher and worker software and remove the optional Dell configuration.
The additive Dell control table can remain unused.
