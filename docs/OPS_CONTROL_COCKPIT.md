# Authenticated PlotRoar operator cockpit

The original dashboard stays read-only by default. This separate opt-in cockpit
adds **real** reversible dispatch controls plus separate planning requests. It
has no shell, account changes, restart/kill, deletion, purchasing, remote
file serving, arbitrary commands or actual publishing. Native preflight, mutex,
thermal, credit, verified manifest, allocation and publication guards remain.

## Deployment prerequisites — do not assume identity

Per [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve), Serve
strips client-supplied identity headers and sets identity for the authenticated
user; tagged devices don't carry user-identity headers. The app trusts that
boundary **only** after a local operator verifies the exact private HTTPS Serve
origin, the actual allowed user login on an untagged device, ACL access, that
Serve proxies exclusively to localhost, and that Funnel/public exposure is
not enabled. The localhost host and its processes are trusted: direct local
processes can send headers. Do not run untrusted services on this same host.
Do not expose the backend directly or add another reverse proxy that can forward
untrusted identity headers. If identity, exact Host forwarding, or the user
login cannot be verified, leave the feature disabled. No default allowlist is
provided, and nothing is auto-enabled or deployed by this source change.

The cockpit MUST run as the unprivileged verified operator (never root). Keep
the control DB in a dedicated operator-owned 0700 directory and all configs/DB
files 0600. A root dispatcher derives the expected nonroot UID/GID exclusively
from its immutable worker `workers.vps.run_as` config using the system passwd
database; unknown/missing/root owner fails closed while existing children are
monitored. Cross-owner state access is read-only, query-only and validates the
fixed DB owner, mode, link count, parent and inode. Only the root dispatcher
needs its existing SSH credentials; the cockpit has no access to them. The
root dispatcher writes an atomic, owner-chowned 0600 marker to the fixed control
DB parent, never exposes its private root execution directory. The two programs
must share a Linux PID namespace for runtime marker verification; /proc denial
results in an unverified gate display, not fabricated enforcement. Ensure the
operator can read the existing authorized dashboard/controller status sources;
otherwise those fields remain unavailable and typed job plans fail closed. Example private config (placeholders only, intentionally **disabled**):

```json
{
  "schema": 1,
  "enabled": false,
  "verified_serve_identity": false,
  "origin": "https://verified-host.example-tailnet.ts.net:4430",
  "operators": [],
  "control_db": "/private/control/control.sqlite",
  "dashboard_state": "/private/operations",
  "controller_db": "/private/operations/controller.sqlite",
  "dispatcher_gate_status": "/private/control/control-gate-status.json"
}
```

Only set both booleans true and populate the exact verified tailnet login(s)
with the owner's authorized allowlist after the prerequisites above are met.
Use the true existing `https://host.ts.net[:port]` origin, **no trailing slash**;
HTTP `Host` must match that exact host/port forwarded by Serve. No direct LAN
binding, fallback auth, tagged identity, URL token, or query parameter auth.

```sh
# Initialization plan; actual creation only with local authorization:
python -m porchlight.ops.control --db /private/control/control.sqlite init
python -m porchlight.ops.control --db /private/control/control.sqlite init --apply
python -m porchlight.ops.control --db /private/control/control.sqlite status
python -m porchlight.ops.cockpit --config /private/cockpit.json --port 11222
# Only at an idle deployment window, keep existing verified dispatcher config:
python -m porchlight.ops.dispatcher --config /private/dispatcher.json \
  --enable --daemon --reload-queue --control-state /private/control/control.sqlite
```

Never restart existing live render jobs merely to add these controls. The
operator DB starts paused with PS4 and VPS held. After verifying dispatcher
integration and authenticated device access, the owner can enable one/both
workers and separately resume new dispatch. The old static dispatcher remains
unchanged when `--control-state` is omitted. A missing, invalid, stale/unavailable
control state or status-write failure holds new claims; existing processes still
heartbeat and reconcile in every tick. Pause/resume and worker toggles do not
terminate or cancel anything already claimed. The controller's short claim is
serialized against the control SQLite commit using a read transaction in DELETE
journal mode: if a pause has committed, a later claim cannot bypass it. If a claim
was already made when the pause commits, that existing claim proceeds through
normal preflight. Control UI cannot override native worker/thermal/credit/hash
checks or force retries. Appends via `--reload-queue` remain optional and unchanged;
while paused, the dispatcher can defer processing new private mappings until
resume. Nothing is lost or executed because of a planning request.

## HTTP and state contract

Only loopback connections with exact configured Host and one allowed
`Tailscale-User-Login` are accepted. GET `/` and `/api/control` read state; all
writes use POST `/api/control` with `Content-Type: application/json`, exact
HTTPS `Origin`, no cross-site Fetch header, and an HMAC CSRF challenge from
GET tied to operator/origin/15-minute freshness. The HMAC key is generated
in-memory on startup, never exposed. Body <=8192 bytes; duplicate headers,
duplicate JSON keys, missing identity, invalid Origin and expired/wrong-user
CSRF are rejected. No CORS. Nonce CSP, no external scripts, no framing and
no-store responses. The local backend is HTTP; TLS termination is exclusively
verified Tailscale Serve. The API cannot take file paths or arbitrary shell args.

Request schema:

```json
{"request_id":"<canonical-UUID>","revision":0,"action":"worker","payload":{"worker":"ps4","enabled":true}}
```

Actions/payloads:

- `pause` / `resume`: `{}`; controls **new** claims globally.
- `worker`: exact `{worker: ps4|vps, enabled: boolean}`; independent holds.
- `priority_plan`: `{job_id, priority: normal|high|urgent}`; known ledger job;
  operator planning **only**, no allocation reordering.
- `qa_review`: `{job_id, source_sha256}`; exact existing ledger source digest.
- `media_review`: `{media_sha256}`; exact typed hash queued for private operator
  lookup/review; not a claim that a file exists and not delivered publicly.
- `publishing_plan`: `{media_sha256, platform: youtube|tiktok|instagram,
  planned_at: ISO-8601-with-timezone}`; proposal only. No reserve/submit/post.

Every committed request has unique UUID + revision + actor and append-only audit
row. Exact same authenticated request replay returns the original committed
result and creates no duplicate; another user or changed payload with same ID
is rejected. Concurrent writes to one revision allow one winner; stale requests
must refresh. Server does not accept arbitrary new operator identities or edits
to the allowlist. `control` carries current desired state, pending review-only
requests and recent audit; `actual` carries sanitized actual controller queue,
worker metrics, module health, and the existing read-only publishing calendar (only time, title, platform, and status). Dispatcher emits private gate observations
with revision and timestamp, bound to its actual Linux PID/start ticks/boot ID
and specific control DB path digest. Cockpit only shows observed gate projection
when freshness (<=120s), live process identity and binding verify. It never sends
paths, process metadata, lease tokens, credentials or local execution IDs to UI.
Revision mismatch means the desired action awaits dispatcher observation. Actual
worker telemetry remains based on read-only current/verified snapshots.

## Tested, limitations

Isolated stdlib tests exercised real HTTP socket auth/CSRF/Origin/no-CORS,
malformed requests, config allowlist disabled defaults, concurrent SQLite updates,
append-only audit, stale revision/idempotent replay, typed request validation,
real process-bound status marker and invalid binding, mixed root/nonroot owner regression (mock root on actual nonroot files), calendar projection, active mock renderer
heartbeat during pause, resume guards, no duplicate dispatch, existing dispatcher
and append-only reload regressions. Frontend JS passed `node --check`. No live
Tailscale device/UI behavior, VPS/PS4 render, provider access, service restart,
actual authentication of any real user or publishing was performed in this
source-only implementation. Actual phone rendering and HTTPS Host/header
forwarding verification are required before enabling deployment.
