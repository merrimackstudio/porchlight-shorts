# Publishing operations: local control center

This module records source-confirmed scheduling receipts and creates local draft reservations. It intentionally cannot call YouTube or TikTok write APIs, upload files, sign in, or publish anything. Direct YouTube Studio scheduling and the authorized TikTok connector remain separate. A draft reservation is not a scheduled post. Platform acknowledgement is required before a recommendation is reported as scheduled.

## Schedule policy

* Each platform/account has three possible slots per Eastern calendar day: **9:00 AM, 1:00 PM, 6:00 PM ET**, including weekends. No new slot after 6 PM. Dates and time offsets are converted using `America/New_York`, not a hard-coded UTC offset; the transition to/from daylight saving time is automatic. Three per day is a maximum, not a forced quota regardless of content quality.
* No reservation for a past slot; neither platform shares the other platform's quota. Existing off-policy schedules are imported intact with an `outside_policy_slot` warning and consume that day's capacity. The ledger never moves a real publication.
* A story's Part 1 must precede Part 2 on each platform. A second version of the same story/part is blocked. A Part 2 caption is either constructed for a verified, exact-media scheduled receipt or withheld; a tentative slot cannot be promised to viewers.
* Reserve only an exact media SHA-256 with explicit creator approval, audio/visual rights confirmation, AI disclosure requirement and decision approval, explicit made-for-kids decision, and audience decision approval. Null is unknown and fails closed. False is valid for the explicit AI-label-required or made-for-kids decisions, but not the approval gates. A real release still requires platform-specific metadata, visibility, disclosure, audience, time, and exact version review before any external write.

## Runtime data and import

Run from the repository root with Python 3.10+; no third-party dependencies. The SQLite database and receipt JSON are **private runtime files**, not source-control artifacts. Store them in an access-controlled data directory. Do not commit real channel IDs, post IDs, credentials, or private hash manifests. The module never needs credentials.

```json
[
  {
    "platform": "youtube",
    "account_id": "EXAMPLE_CHANNEL",
    "receipt_id": "EXAMPLE_VIDEO",
    "platform_post_id": "EXAMPLE_VIDEO",
    "post_id": null,
    "title": "The Example: Part 1",
    "scheduled_at": "2027-01-05T09:00:00-05:00",
    "status": "scheduled",
    "source": "studio",
    "media_sha256": null,
    "story_id": "example-story",
    "part": 1
  }
]
```

`receipt_id` is native YouTube video ID, and for TikTok the authoritative vidIQ publication ID. The optional TikTok `post_id` is a separate connector post ID; `platform_post_id` **must stay null** until the native TikTok ID is observed. The module accepts legacy `video_id` as receipt ID alias only if it agrees with `receipt_id`. Native ID is auto-bound for YouTube from its observed native receipt ID. Do not use titles, generated UUIDs, guessed timestamps or upload attempts as authoritative identity. `media_sha256` stays null where actual source bytes and matching publication receipt are not established. Unbound records still occupy slots and prevent same-title reservations; the ledger cannot establish content identity for a differently titled unbound historical post, so an independent source/hash check remains essential before release.

Required fields per observed row: `platform`, `account_id`, `receipt_id`, `title`, `status`, `source`. A scheduled receipt requires an aware `scheduled_at`. `status` accepts `scheduled`, `published`, `cancelled`, `failed`, or `unknown`. For multipart stories, `story_id` and `part` must occur together. Report unknowns instead of inventing a value.

Import each account separately. Import the **16 verified scheduled YouTube** and **16 verified scheduled TikTok** records as independently sourced input, preserving their exact receipt IDs and observed times. No fabricated fixtures should be used in production. An import counted twice is still one receipt (unique key: platform/account/receipt ID). Do not pass `--complete` unless the authoritative account scope is actually complete at the observation time. A partial import stores evidence but gates recommendations. Before importing a later complete snapshot include all relevant prior ledger receipts (including subsequently published or cancelled posts), not merely the next screen of pending posts. Otherwise missing rows are flagged and continue to block action. A fresh matching reconciliation clears previously resolved drift; unknown states and collisions remain blocking.

```bash
python -B -m porchlight.ops.publishing_ops --db /private/publishing.sqlite import \
  youtube EXAMPLE_CHANNEL /private/youtube_receipts.json \
  --observed-at 2027-01-04T15:00:00Z --complete
python -B -m porchlight.ops.publishing_ops --db /private/publishing.sqlite status youtube EXAMPLE_CHANNEL
python -B -m porchlight.ops.publishing_ops --db /private/publishing.sqlite recommend \
  youtube EXAMPLE_CHANNEL --start 2027-01-05 --days 90
```

`reconcile` accepts the same arguments as `import`. It reports missing IDs, schedule/status changes, duplicate media/native/connector IDs, timeslot and day-limit conflicts, part-order conflicts, and local-draft receipt mismatches. A receipt with unknown status, missing expected record or unresolved mismatch blocks recommendations instead of freeing a slot. Stale timestamp imports and conflicting media identity for the same receipt ID are rejected atomically. A valid receipt that matches an exact-hash draft at the same time retires only that local draft.

## Exact-media approvals and local drafts

```json
{
  "media_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "title": "Example episode",
  "story_id": "example-new-story",
  "part": 1,
  "creator_approved": true,
  "rights_confirmed": true,
  "ai_label_required": false,
  "ai_label_approved": true,
  "made_for_kids": false,
  "audience_approved": true
}
```

The sample digest is illustrative only. Compute a real SHA from the final approved master with the `media_sha256(path)` helper; never invent a digest. Re-upserting the asset replaces approval decisions; omitted decisions are unknown. The same digest cannot be reused for a different story/part. A revoked approval changes the associated draft state to `blocked` and retains the occupied slot until reviewed. Render revisions must receive a new digest and fresh approval. Reserve with:

```bash
python -B -m porchlight.ops.publishing_ops --db /private/publishing.sqlite asset /private/approved_asset.json
python -B -m porchlight.ops.publishing_ops --db /private/publishing.sqlite reserve youtube EXAMPLE_CHANNEL \
  REAL_SHA256 2027-01-05T09:00:00-05:00
python -B -m porchlight.ops.publishing_ops --db /private/publishing.sqlite caption youtube EXAMPLE_CHANNEL example-new-story
```

The reserve operation is idempotent for the same account/hash/slot, but refuses a second slot or existing authoritative receipt. The caption command requires a verified, hash-bound scheduled Part 2, not a recommendation. Exact approved copy and metadata, human review, publishing and receipt verification take place using the separate platform workflow. No actual platform action is taken by this module.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_ops_publishing.py' -v
```

Uses placeholders for all public source tests. Covers spring/fall DST, hard cutoff, no-snapshot and unknown-status gating, explicit approval checks, receipt ID dedup, TikTok nullable native ID, duplicate native ID drift, unbound title collision, 16-account snapshot occupation, exact media idempotence and cross-platform scheduling, part sequencing, caption proof, missing and conflicting receipts, and CLI/file hashes.
