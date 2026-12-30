# Optional append-only dispatcher queue reload

Default dispatcher behavior remains static. When the current production worker
lane is idle and deployment is explicitly approved, an operator can start the
same enabled daemon with `--reload-queue` in addition to its existing options:

```sh
python -m porchlight.ops.dispatcher --config /private/dispatcher.json --enable --daemon --reload-queue
```

Do not restart live production merely to enable this option. The implementation
has been tested with local synthetic fixtures, not deployed to live PS4/VPS.

Before appending a job, use the controller's normal immutable offer workflow,
placing the exact source and matching native manifest under the existing private
worker prefixes at unique stable paths. Ensure all offered allocations are
untouched queued entries and include exactly the assigned workers. An authorized
operator may then atomically replace the config file with **all previous mappings
unchanged and only new job IDs appended**. Use existing `write_atomic()` or an
equivalent 0600 temp-file + fsync + atomic rename from the same dispatcher owner.
No other core key may change. Do not edit a live config in-place.

On each enabled tick the dispatcher first monitors and heartbeats existing native
children, then reads the private config from one bounded, regular, owner-verified
file descriptor (no symlinks, duplicate keys, unstable/partial reads, or oversized
objects). It validates the entire existing config schema; verifies that all core
fields and old mappings are unchanged; and checks new IDs, canonical immutable
manifest SHA, source SHA, exact allocations and workers from the controller DB.
There are no remote operations during the config reload check. Existing child
handles, native records, locks, SSH and guard settings remain unchanged.

A config with an invalid change is held without new launches; monitoring existing
children continues on the next tick. The status `queue_reload` reports `disabled`,
`accepted` (with new IDs and generation SHA), or `held` (generic reason, no private
config values logged). Restore the last accepted config including all prior job
mappings to resume. This monotonic comparison is in-memory for a running daemon;
normal cold-start validation remains the operator's responsibility.

Accepting a mapping is **not** permission to render: actual claim still uses all
normal dispatcher checks, exact worker-side manifest/source hashes, native dry
run, live worker readiness, CPU credit/billing and thermal guards. A staged hash
mismatch cannot launch and is reconciled by the existing not-started path. This
change does not bypass native mutex, retry uncertain attempts, interrupt existing
workers, overwrite frames, or publish. Staging different files at an existing
path is prohibited; the immutable private input policy still applies.

Tests exercise append while VPS child persists and PS4 becomes free, duplicate
prevention, wrong staged hash, changed SSH credentials, existing mapping removal
or replacement, unknown jobs, wrong worker assignment, partial/duplicate JSON,
non-private files, symlinks, and the unchanged default static mode.
