# Shot production and exact-frame review ledger

Studio-inspired local workflow, based on the common episode/sequence/shot/task
structure and versioned review used by production trackers. This is a standalone
stdlib SQLite implementation, **not** an integration with or copy of Kitsu or
Blender Studio. No external service, plugin, media fetching, network, renderer,
publisher, live cockpit or dispatcher mutation is required. It does not claim
artistic quality automatically.

## Entry point

Use a dedicated, private, operator-owned 0700 directory for the database. The
operator is the trusted local user invoking the CLI; there is no web auth or
public listener. Keep all artifacts in an explicitly authorized local root; no
secrets or unrelated personal material. Each reference is relative to that root,
opened with no-follow directory descriptors. Actual byte hashes are checked
against exact SHA256, bounded (20 GiB total dependency verification, 1 MiB native
manifest), and symlinks/traversal/nonregular files fail closed.

```sh
python -m porchlight.ops.shot_review --db /private/review/ledger.sqlite init
python -m porchlight.ops.shot_review --db /private/review/ledger.sqlite init --apply
python -m porchlight.ops.shot_review --db /private/review/ledger.sqlite status
python -m porchlight.ops.shot_review --db /private/review/ledger.sqlite apply \
  --actor operator --request /private/review/request.json --artifact-root /private/artifacts
# Only after reviewing the exact request; normal local write is explicit:
python -m porchlight.ops.shot_review --db /private/review/ledger.sqlite apply \
  --actor operator --request /private/review/request.json --artifact-root /private/artifacts --commit
python -m porchlight.ops.shot_review --db /private/review/ledger.sqlite verify \
  --version shot01-animation-v2 --artifact-root /private/artifacts
```

`apply` defaults to a **real transaction dry-run**: validate action, dependencies,
files and constraints, then roll back without changing the database. `--commit`
commits once. `verify` is read-only and rehashes the exact version and all pinned
upstream assets/files/linked manifests, refusing stale dependencies. `status`
reports metadata and effective dependency state; it does NOT imply that every
file is still available or newly decoded. No approval here authorizes rendering
or publishing; existing production and creator/publishing gates still apply.

All requests have this exact envelope:

```json
{
  "request_id": "<canonical UUID, unique per intended action>",
  "revision": 0,
  "action": "episode_create",
  "payload": {"episode_id":"story01", "title":"Original story", "fps":24}
}
```

Use the latest revision from `status`; the initial revision is 0. A stale
revision fails; exact same actor/request-ID/payload replay returns the previous
result without adding a second audit event. A changed payload or actor with the
same ID conflicts. Concurrent updates allow only one commitment per revision.
The audit and annotations/correction records are append-only, and versions,
asset versions, linked manifests and dependency identities are immutable in
normal use. The owner/host is trusted; a malicious owner rewriting the database
is outside this local integrity threat model.

## Episode/sequence/shot setup

Actions and exact payloads:

- `episode_create`: `{episode_id, title, fps}`; integer FPS (24 recommended).
- `sequence_create`: `{sequence_id, episode_id, first, last}`; 1-indexed
  inclusive episode frame range, no overlap with another sequence.
- `shot_create`: `{shot_id, sequence_id, first, last}`; inside the sequence,
  no overlap with another shot. At 24 FPS, 1–1440 covers a 60-second episode.
- `asset_register`: `{asset_id, version, kind, sha256, artifact_ref}`; exact
  local asset bytes, monotonic versions beginning at 1. A downstream shot can
  deliberately pin an older unchanged asset version; new asset versions never
  silently replace its dependency.

Stable IDs use 1–80 letters/digits/dot/underscore/hyphen, beginning with an
alphanumeric character. Changes to frozen episode/sequence/shot timing need a
new plan rather than silently shifting frame notes or previously approved work.

## Versioned stages and review

The seven strict stage order is **script, storyboard, layout, animation,
lighting, composite, qc**. Every stage after script must explicitly depend on
the current approved immediately preceding stage for that shot. Additional
approved cross-shot dependencies may be pinned, with immutable version IDs and
acyclic historical dependencies. A version is created as draft, submitted for
review, then approved or sent back for a new version.

`version_create` exact payload:

```json
{
  "version_id":"shot01-animation-v1", "shot_id":"shot01",
  "stage":"animation", "number":1,
  "source_sha256":"<exact source identity SHA256>",
  "artifact_sha256":"<actual local review artifact SHA256>",
  "artifact_ref":"shots/shot01/animation-v1.mp4",
  "dependencies":["shot01-layout-v1"],
  "assets":[{"asset_id":"chair", "version":1, "sha256":"<exact asset SHA256>"}],
  "supersedes":null, "reason":null
}
```

The artifact SHA is checked against real bytes. The source SHA is an explicit
operator-supplied source identity (do not treat the digest alone as a verified
render). First version number is 1; later versions must name the exact current
version in `supersedes`, increment the number, and include a meaningful `reason`.
The old version becomes superseded atomically, with its notes and approval
history preserved. Any downstream version depending on a reopened or superseded
version becomes `stale_dependency`, including formerly approved stages, and must
be rebuilt against correct approved dependencies; no silent substitution.

Other actions:

- `submit`: `{version_id, artifact_sha256}`; current draft only, rehashes exact
  file and full dependency graph. Moves to `in_review`.
- `annotate`: `{version_id, artifact_sha256, frame, severity, note}`;
  current in-review version only, exact bytes rechecked and frame within shot.
  Severity=`note|minor|major|blocker`. `status` includes absolute episode frame,
  1-indexed shot-relative frame and fixed-fps `HH:MM:SS:FF` (episode frame 1 = 0).
  Notes bind to the exact artifact version, not a generic story or mutable path.
- `request_correction`: `{version_id, artifact_sha256, frame, note, annotation_ids}`;
  current in-review or approved version, exact bytes and frame checked; linked
  annotation IDs must belong to this same version. Moves to `changes_requested`.
- `approve`: `{version_id, artifact_sha256}`; exact current in-review version;
  rehashes artifact, approved upstream version files, pinned asset bytes and
  attached manifest bytes. Blocks unresolved major/blocker notes or stale
  dependencies. A genuine correction requires a reviewed successor version;
  old notes are never erased or quietly marked fixed. Notes/minor do not block
  explicit operator approval; no automatic approval occurs.
- `reopen`: `{version_id, artifact_sha256, reason}`; explicit administrative
  reopen of an approved current version, invalidates downstream dependents;
  next correction must use a separately verified new version.
- `manifest_link`: `{version_id, artifact_sha256, manifest_ref, manifest_raw_sha256}`;
  optional draft/in-review visual stage (`animation|lighting|composite|qc`).
  Validates the exact local JSON bytes and native controller schema 1, canonical
  manifest hash, source SHA identity, FPS matching episode, full shot frame
  coverage by nonoverlapping segments, and stores immutable provenance.
  The attachment must remain byte-identical during evidence checks. This is
  manifest compatibility, not a claim of completed rendering or visual QC.

## Review limitations

This tool tracks precise frame references and human review decisions; it does
not provide a video player, decode individual images, detect clipping, score
film quality, or prove that suggested corrections actually improved visuals.
Review the private exact-version artifact with your existing player; use the
ledger's returned timecodes and hashes to pin the note. Human decisions must
remain grounded in the actual checked version. No live source, VPS, PS4, account,
media or public posting actions were made by this implementation.
