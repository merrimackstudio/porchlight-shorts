# Private local archive and integrity guard

This optional module is **local-only**, review-first and offline. No storage
bucket, AWS transfer, paid tools, external media fetch, publication, active worker
changes, or deletion of existing data are implemented. The archive uses SHA256
content-addressed objects and an immutable, content-hashed snapshot manifest.
The system copies only explicitly listed authorized files, never recursively
sweeps a workspace. Existing objects are independently checked before reuse.

## Usage

Use a private, operator-owned parent directory, not a public repository or cloud
sync folder. Example commands (private paths are illustrative):

```sh
python -m porchlight.ops.archive_integrity --archive /private/archive init
# After local authorization; creates a new directory, refuses existing:
python -m porchlight.ops.archive_integrity --archive /private/archive init --apply
python -m porchlight.ops.archive_integrity --archive /private/archive snapshot \
    --source /private/source --spec /private/spec.json
# Explicit authorized local write only:
python -m porchlight.ops.archive_integrity --archive /private/archive snapshot \
    --source /private/source --spec /private/spec.json --apply
python -m porchlight.ops.archive_integrity --archive /private/archive restore \
    --snapshot <snapshot-sha256> --destination /private/restore-new
# Explicit authorized local restore to NEW non-existing destination only:
python -m porchlight.ops.archive_integrity --archive /private/archive restore \
    --snapshot <snapshot-sha256> --destination /private/restore-new --apply
python -m porchlight.ops.archive_integrity --archive /private/archive audit \
    --asset-db /private/assets.db --controller-db /private/controller.db \
    --publishing-db /private/publishing.db
python -m porchlight.ops.archive_integrity --archive /private/archive retention \
    --keep-latest 3 --days 30
```

All operations except explicit `--apply` return plans or read-only reports. Set
`--max-bytes` (default 20 GiB, upper bound 1 TiB) and `--reserve-bytes` (default
1 GiB) **before** the subcommand. Disk limits govern planned/actual bytes and
free-space reserve is rechecked before each write. Filesystem metadata overhead
can still vary; allow extra headroom. Archive and source must not contain one
another. Init/restore require a private owner-only destination parent, existing
archive directories must be owner-only. Restore uses Linux atomic no-replace
rename, fails closed where unsupported, and verifies every file against exact
size/hash. It never overwrites a destination, modifies existing media, or
removes a committed snapshot/object. Failed attempts remove only their own
new staging files; orphan objects can remain, by design.

`spec.json` exact schema:

```json
{
  "schema": 1,
  "source_id": "original-story-a",
  "version": "v1",
  "entries": [
    {"path": "source/master.blend", "kind": "blend", "source_identity": "story-a"},
    {"path": "renders/final.mp4", "kind": "media", "source_identity": "story-a"},
    {"path": "renders/manifest.json", "kind": "manifest", "source_identity": "job-a"},
    {"path": "renders/001.pgm", "kind": "frame_sample", "source_identity": "story-a"}
  ]
}
```

Allowed kinds: blend, frame, media, asset, manifest, receipt, audio, subtitle,
frame_sample, document. Identity labels are stable identifiers, not proof of
rights. Do not include secrets, keys, environment files, private accounts,
credential config, unrelated personal files or externally fetched music. Only
archive authorized local sources. For active SQLite files use an independently
coherent read-only backup exported by the owning application, not a raw live
DB file with unsettled WAL. Do not archive a live mutable render folder as a
completed snapshot. Freeze/copy stable verified artifacts then archive them.

Snapshots hold relative filenames, content SHA, exact size, kind and identity.
Source/version labels are immutable; rerunning an exact version is idempotent,
changed contents require a new label. Archive object paths and manifest paths
are restricted, reads descend using no-symlink directory descriptors, nonregular
files and path traversal are rejected. JSON duplicate keys are rejected. This
is file integrity, not cryptographic authentication: archive owner/host must be
trusted and private; a malicious owner who rewrites content and all hashes is
outside this threat model. Local same-disk copies are not disaster recovery.

## Provenance and duplicate review

`audit` revalidates actual archive object bytes. Exact duplicate output/media
hashes across distinct source identities are review flags, not proof of theft.
Ordinary copies of the same story or frame in successive snapshots are expected
and content-deduplicated. Asset catalog matches are hash/size identity evidence,
not licensing determination. Controller frame matches require the original
validated receipt digest and actual local PNG artifact revalidation. Matching
controller publication reservations/confirmations or publishing-store receipts/
drafts produce duplicate holds. No duplicate upload is performed or authorized.
Missing or stale external receipts mean unknown status; reconcile with the actual
publishing controller/provider before upload, and keep using existing publisher
idempotency and creator approval gates.

Optional near-duplicate evidence is a local, operator-prepared **P5 binary 9×8
8-bit grayscale PGM** frame sample (no comments). The module recomputes a 64-bit
horizontal difference hash, and reports cross-identity pairs within Hamming
distance 6, after SHA256 validation of each archived sample. Supply consistent
frames from authorized local media with source identity and sampling method
tracked in the archived manifest/receipt; the tool does not fetch or decode
external videos. Flat backgrounds, overlays, different crops, and similar
compositions can cause false positives or negatives. No plagiarism, copyright,
novelty, virality, or originality determination is made. Manual review required.

Retention is advisory only: preserve at least the latest N per source plus all
within the retention window, and flag older snapshots for operator review. No
prune/delete command exists. Shared content must never be removed simply because
one old manifest is flagged. No data transfer to S3; separate approved backup
transport, cost and retention decisions are required for off-device recovery.
