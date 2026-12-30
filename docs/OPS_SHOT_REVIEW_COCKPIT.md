# Optional authenticated shot-review panel

Adds a separate iPhone-friendly `/shot-review` panel and `/api/shot-review` API to
the existing private operator cockpit. This is **disabled by default**. Existing
control center routes, private publishing calendar, worker gates, controller,
production request planning and the append-only queue remain unchanged. No live
service edits or media/public posting were performed by this source change.

## Enable only after private deployment verification

Use the existing non-root authenticated cockpit configuration and deployment
rules in `OPS_CONTROL_COCKPIT.md`. The existing Tailscale Serve ownership,
exact private HTTPS origin/Host, no-Funnel, loopback-only and trusted-local-host
requirements remain mandatory. No public host, fallback auth, or tagged identity
is introduced. By omitting `shot_review` or setting it to null, the existing
cockpit behaves as before; the new routes return 404 and no navigation link is
shown.

To opt in, extend the **private** existing cockpit config with this exact optional
object (illustrative placeholders, not real user details):

```json
"shot_review": {
  "enabled": true,
  "database": "/private/review/ledger.sqlite",
  "artifact_root": "/private/review-artifacts",
  "owners": ["verified-owner@example.invalid"]
}
```

`owners` is an explicit nonempty subset of the existing authenticated
`operators` allowlist. Normal authenticated non-owner operators still have the
original cockpit but receive 403 at shot-review routes. Do not add identities
without actual authorization. Database must be the fixed exact local path,
initialized by `porchlight.ops.shot_review` as the cockpit's non-root owner, with
0700 owner-only parent and 0600 single-link database; ledger enforces these on
every action/read. Artifact root must be a real, 0700 owner-owned directory;
verify permissions and use authorized local files only. The API accepts no
paths, arbitrary filenames, upload content, shell commands or arbitrary jobs.
An unavailable or unsafe artifact root leaves ledger metadata readable and
blocks all browser writes; unsafe/missing ledger returns 503 only for the
optional feature. Existing cockpit remains functional.

The existing private configuration file remains 0600. Deploy matching versions
of `cockpit.py`, `shot_review_web.py`, and `shot_review.py` together. Use an
approved idle deployment window; no need to alter or restart the dispatcher to
add the panel. The owner must still verify actual authenticated Tailscale
access, exact host/headers, and private artifact root before opt-in. Source code
and tests use no real deployment credentials, account details, names or paths.

## Review interface

The owner selects an episode, shot and **exact stage version**. The seven-stage
matrix shows current effective approvals and stale dependencies; version details
show exact artifact/source SHA256 and pinned prior version/asset identities,
absolute frame bounds, FPS and progress. Version-specific notes include severity,
absolute frame, 1-indexed shot-relative frame and episode timecode. Historical
superseded versions remain visible but cannot be changed.

Supported actions:

- Submit an exact draft version for review.
- Add a bounded, severity-tagged annotation at an exact in-range frame of the
  current in-review version.
- Request a targeted correction with optional same-version annotation references.
- Approve the current exact version (UI requires an explicit checkbox confirming
  the user reviewed that exact artifact privately; underlying ledger independently
  rehashes all evidence and blocks stale dependencies or major/blocker notes).
- Reopen an approved version with a reason, invalidating downstream approvals.

The local production workflow must still register episodes, frame ranges, assets,
new/superseding versions and linked native manifests via the CLI; the web panel
intentionally cannot create arbitrary paths or new versions. Review artifacts
must be opened in an existing **private authorized player**: the panel never
serves media, embeds files, fetches external video, generates frames, publishes
or dispatches a render. Approval here is local review only, not a release gate.
No automatic artistic quality claim or correction closure is made.

Mobile layout uses the existing visual system, large touch targets, stacked
forms at <=600px, wrap-safe hashes, explicit active version selection and
accessible live feedback. Changing the version clears note fields/confirmation,
so notes don't silently carry over to a different version. Refresh is explicit
to avoid wiping typed phone notes. A failed or unknown request keeps its exact
request ID/payload for retry; stale revision requires refresh and new explicit
review action, never silent resubmission to a newer version.

## API contract and security

GET `/api/shot-review` returns the owner identity, same-origin CSRF challenge and
sanitized current review projection. It contains no artifact references, local
paths, controller lease or execution tokens, credentials, or raw request audit
payloads. Source/frame notes are private owner-supplied text; don't place secrets
in notes. Bounds: at most 300 shots, 3000 versions, and 2 MiB projection; use local
CLI for larger ledgers. The response contains exact IDs/digests, stage progress,
notes, corrections, and minimal revision/action/timestamp audit metadata.

POST `/api/shot-review` uses the existing cockpit auth and body parser: verified
loopback Tailscale identity, exact Host and HTTPS Origin, same-origin fetch,
15-minute actor-bound HMAC CSRF token, JSON only, <=8192 bytes, no duplicate
headers or JSON keys, no CORS. GET writes nothing. Body is the existing shot
review request envelope, for example:

```json
{
  "request_id": "<canonical UUID>",
  "revision": 4,
  "action": "annotate",
  "payload": {
    "version_id": "shot01-animation-v1",
    "artifact_sha256": "<exact SHA256>",
    "frame": 25,
    "severity": "major",
    "note": "Hand clips through cup"
  }
}
```

Allowed actions only: `submit`, `approve`, `annotate`, `request_correction`,
`reopen`; all exact payload schemas and validation are the same as
`OPS_SHOT_REVIEW.md`. Revision is the separate shot ledger revision, not the
operator-control revision. Exact replay returns one committed result; stale
revision or reused ID with changed actor/payload is 409. Invalid action/frame/
hash/evidence/blocked review is rejected without state change. No external
communication, queued publish action, resource-cost change or arbitrary
execution can be invoked through this API.

## Verification boundary

Isolated local real HTTP socket tests exercised disabled defaults, owner subset,
missing/tagged/foreign identities, origin/CSRF/Host, unsupported methods,
malformed/oversize/duplicate body, exact frame/severity/hash, idempotency and
stale revision, correction and blocker rejection, approval/reopen/downstream
stale state, fixed path injection rejection, tampered artifact and private mode,
no direct file serving, structural path exclusion, and nonce CSP. The full
existing controller/dispatcher/cockpit and shot ledger regression suite passed.
Both original and new panel JS passed Node syntax checks and HTML includes
responsive rules. Actual iPhone visual rendering, Tailscale proxy behavior and
live production deployment are not claimed; those require separate authorized
verification.
