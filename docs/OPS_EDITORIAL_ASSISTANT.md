# Private Editorial Assistant

An optional, independently authored local feature for Porchlight. It extends the
existing [Repurposing](OPS_REPURPOSE.md), [Caption Studio](OPS_CAPTION_STUDIO.md)
and [Shot Review](OPS_SHOT_REVIEW.md). It is not connected to a third-party
editor or model. No production render, worker configuration, upload, account,
authorization or active review ledger changes automatically. Nothing is
published, purchased or fetched. Use original or user-provided authorized
local footage and aligned original speech.

## 1. Automated editorial clip suggestions and reframing

The input is a zero-based, half-open frame plan (frame 0 = 00:00:00:00) that
covers the complete local 24fps master, plus the exact existing caption
alignment JSON (seconds). Example for a five-second synthetic source:

```json
{
  "schema": 1,
  "rights": "original",
  "source_sha256": "<the real SHA256 of your local master>",
  "alignment_sha256": "<the real SHA256 of the aligned original words>",
  "speech_approval_ref": "original-voice-fixture",
  "min_frames": 72,
  "target_frames": 120,
  "max_frames": 120,
  "shots": [
    {"id": "hook", "start_frame": 0, "end_frame": 48, "role": "hook",
     "coverage_verified": true, "focus_boxes": [[100, 60, 40, 80]]},
    {"id": "answer", "start_frame": 48, "end_frame": 120, "role": "payoff",
     "coverage_verified": true, "focus_boxes": [[240, 60, 40, 80]]}
  ]
}
```

The operator or native shot tool supplies actual source-pixel bounding
rectangles `[x,y,width,height]` for all subjects, active props, relevant
titles/captions and important context across the **entire** shot. They are
not guessed from character names. Mark coverage false if the evidence is
unknown. Roles are hook, setup, action, reveal, payoff, hold.

```sh
python -m porchlight.ops.editorial_assistant plan \
  private/master.mp4 private/editorial.json private/words.json
```

The tool verifies source and alignment hashes, actual decoded zero-based 24fps
frame timestamps, frame coverage, square pixels, audio stream start/duration,
and ordered word timing. Mutated files are rejected. Video geometry must be
normalized beforehand (no rotation metadata). Source with audio requires a
nonempty original alignment; the tool cannot infer whether silence or
non-verbal audio contains dialogue. A truly silent source may use an empty
alignment array.

The planner ranks up to five diverse, chronologically contiguous,
operator-labeled hook/action/reveal-to-reveal/payoff clips within the requested
frame budget, preferring complete narrative arcs. No candidate starts or
ends inside an aligned word or contiguous same-speaker/beat phrase. Longer inter-word pauses are explicit
pacing-review prompts; the software does not automatically delete dramatic
silences, speed speech up, fabricate a hook, rearrange a story or guarantee
retention. No candidate is a valid result if no arc fits.

For each shot it finds the largest even pixel-aligned 9:16 crop containing
the union of protected objects and a small clearance margin. It selects the
crop center automatically but keeps it stable within each shot to avoid
camera jitter. If boxes disagree, are too widely spread, or lack complete-shot
coverage, it preserves the full image with letterboxing. This is evidence-based
reframing, **not** a face/subject tracker or claim of automatic optical detection.
A native character forecast can supply bounds; actual output still requires
visual review. A valid mathematical crop cannot prove that unseen objects
or platform overlays remain safe.

Choose the exact proposed clip ID, then render a private portrait review:

```sh
python -m porchlight.ops.editorial_assistant render \
  private/master.mp4 private/editorial.json private/words.json \
  --clip-id clip-0-120 --out private/cut-review --width 720 --height 1280
```

This snapshots and rehashes the local original, uses bounded single-thread
FFmpeg render work, and re-encodes cropped/fit shots at exact 24fps. The
original audio interval stays contiguous (48kHz/AAC, no time stretch or
new audio). It verifies output dimensions, frame count, decoded timestamps,
audio stream alignment, duration and full decode; both source and result
hashes are recorded in `receipt.json` with actual chosen shot rectangles.
`clip.mp4` is compressed review media, not a lossless archive; no current
native source or publishing state is overwritten.

## 2. Caption correction and review

The existing Caption Studio is still authoritative for layout, ASS word
highlight, SRT and readability. Add an explicit review patch after listening
to the actual authorized original audio:

```json
{
  "schema": 1,
  "alignment_sha256": "<actual original alignment file SHA256>",
  "speech_approval_ref": "original-voice-fixture",
  "corrections": [
    {"index": 1, "old_text": "hear.", "new_text": "here.",
     "reason": "Reviewed original dialogue", "reviewed_original_audio": true}
  ]
}
```

```sh
python -m porchlight.ops.editorial_assistant captions \
  private/words.json private/correction.json private/caption-review \
  /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf \
  --duration-ms 5000 --width 720 --height 1280
```

Each index is a zero-based original timed-word index. Corrections require
matching exact old text, an explicit reason and reviewed-original-audio
acknowledgment. They are validated by the existing original-speech token
rules; markup, multiword replacement, stale hashes and conflicting edits fail.
No insertion, deletion, speaker reassignment or timing change is attempted.
For these, create a newly verified local acoustic alignment rather than
pretending the old timing remains accurate. The operator's approval reference
is a declaration, not independently verified rights or pronunciation.

The fresh directory includes corrected alignment, original-and-corrected
hashes, the explicit change receipt, actual measured font quality flags and
the regenerated ASS and SRT files. Existing Caption Studio can generate a
silent visual burn-in from those exact corrected alignment bytes on request.
An editorial correction does not certify a final mix, alter source audio,
approve artwork, or publish anything.

## 3. Scoped editorial notes

Use the existing private shot-review database and artifact root. Author a
note on a current exact stage version including its manifest and optional
asset ID/version/hash. **This scope uses the ledger's one-based inclusive
frames**, not the clip planner's half-open frame indices.

```json
{
  "schema": 1,
  "version_id": "shot01-animation-v1",
  "artifact_sha256": "<exact current artifact SHA256>",
  "manifest_raw_sha256": "<exact linked manifest SHA256>",
  "first_frame": 25,
  "last_frame": 49,
  "asset": {"id": "chair", "version": 1, "sha256": "<exact pinned chair SHA256>"},
  "severity": "major",
  "note": "Inspect hand contact during the reach"
}
```

Set `asset` to null to scope a note to the shot/range alone. The exact linked
manifest is always required. The command reads a consistent ledger snapshot,
checks the current version and its effective dependencies, exact in-shot
frame range, actual artifact/manifest/asset bytes and known pinned version,
and creates a fresh immutable-by-convention private note receipt. It refuses
superseded/tampered/unlinked evidence rather than silently redirecting a
note to a new version.

```sh
python -m porchlight.ops.editorial_assistant note \
  private/review.sqlite private/artifacts private/annotation.json \
  --out private/note-01.json
```

The note receipt includes episode, shot-relative frames, exact time interval
and verified byte count, with a canonical payload SHA. It is a sidecar
editorial handoff, not a review-ledger mutation. Use the existing authenticated
shot-review panel to record an actual blocking annotation or request a
correction from the exact version; these sidecars alone never set review
approval or block publishing. Do not treat a printed note as an accepted
operator decision.

## Local checks and limitations

```sh
python -m unittest tests.test_ops_editorial_assistant -v
```

Synthetic fixture tests exercise actual FFmpeg color/subject crops and
letterbox fallback, exact decoded 72-frame portrait review with an original
technical test tone, rejection for stale metadata and speech-boundary cuts,
real caption regeneration and unchanged timings, actual shot-review
manifest/asset evidence and tamper rejection. No private media, viewer data,
deployment identifiers, real production notes, or external songs are included.
The existing localhost/CLI entry points are tested; this source-only change
does not deploy a new cockpit screen, add public routes or certify physical
iPhone playback.

