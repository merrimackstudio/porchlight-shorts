# Exact local film assembly and provenance

`porchlight.ops.film_assembly` assembles verified local PNG segment artifacts
from the existing render controller into a contiguous global 24fps timeline.
It **does not render, dispatch, launch Blender, alter source files, fetch
media, request credits, or upload/schedule anything**. It does not prove that
a native worker actually executed a receipt; it independently verifies bytes
and fields against the supplied expected digests. It does not certify creative
quality, lip-sync, music ownership, subjective distortion or geometrical
collision absence. Continue to use editorial and media QC for those checks.

## Input plan schema 1

Create a local JSON plan containing:
- `schema: 1`, `timeline_id`, integer `fps: 24`, even integer
  `width`, `height`, `frame_count`.
- An ordered list of `segments`, whose global inclusive ranges tile exactly
  1 through frame_count. Local inclusive ranges must have the corresponding
  count. Every segment specifies its exact existing controller manifest,
  original source file, and receipt. No gaps, repeats or overlap across a
  manifest and source frame are accepted.
- Optional `audio`: exact local PCM WAV; no audio is attached by default.

The following is a schema illustration only. Replace angle-bracket fields
with verified genuine locally observed SHA256 values and relative paths.

```json
{
  "schema": 1,
  "timeline_id": "Episode-1-private",
  "fps": 24,
  "width": 1080,
  "height": 1920,
  "frame_count": 1440,
  "segments": [
    {
      "provenance": "native_worker_receipt",
      "manifest": "job/manifest.json",
      "manifest_sha256": "<canonical controller manifest SHA256>",
      "source": "job/original.blend",
      "source_sha256": "<actual original bytes SHA256>",
      "receipt": "job/worker-receipt.json",
      "receipt_sha256": "<canonical controller receipt SHA256>",
      "artifact_dir": "job/segment",
      "frame_start": 1,
      "frame_end": 1440,
      "global_start": 1,
      "global_end": 1440
    }
  ]
}
```

The manifest must be the existing native controller schema 1 with original
source SHA, immutable settings, and allocated segments. JSON hashes use
`controller.content_sha()`: sorted keys, compact separators, UTF-8
serialization and no nonfinite values (rather than raw JSON file byte hash).
Original source files and each PNG use raw file SHA256.
This assembly supports contiguous noninterlaced 8-bit RGB PNG at actual
manifest dimensions and exactly 24 fps (`fps_base: 1`,
`frame_step: 1`). Any resolution, fps, frame count, hash, or PNG color
mismatch fails. Alpha/16-bit/gray input is unsupported, not converted
silently. Manifest shot-specific scene/camera settings may differ between
segments and are preserved in the output receipt. Source file bytes
are hashed **only**; no blend, script, shell text or source code is executed.

Native validated receipts must match `controller` worker/host/manifest/source/
settings and exact offered segment, state `validated`, per-frame SHA256,
byte counts, names and ffprobe PNG dimensions/count. The PS4 host restriction
is maintained. A supplied native receipt is not cryptographic host proof.
Use the expected trusted local receipt SHA obtained from the controller.

For an interrupted or imported partial render where a real native receipt
is unavailable, use a **separate** operator reconciliation record. No
fabricated worker/host, validation or lease status is allowed. Set segment
provenance to `operator_reconciled_segment`. The exact reconciliation
receipt fields (no extra keys):
- schema: 1, job_id, manifest_sha256, input_sha256, settings
- frame_start/end, frames_present
- state: "operator_reconciled"
- operator_evidence: opaque local evidence reference from actual independent
  inspection of the source/frames and history (not an invented execution ID)
- outputs: each local frame's frame, name (e.g. frame_0001.png), bytes, sha256

Reconciled ranges must lie inside an offered manifest allocation; they may
be a subset, but cannot borrow identity from a nonexistent native receipt.
Use separate directories containing exactly the expected frame image names.
Native and reconciled identities are distinctly emitted in assembly receipt.

## Audio gate

Silent private review is the default. To attach audio, add an `audio`
object containing relative `path`, raw bytes `sha256`, `bytes` size,
`kind` one of user_supplied_audio, approved_original_narration,
approved_original_mix, and exact `approval_ref` (opaque user approval
evidence for this exact asset, not a self-approval). Also supply explicit
`--allow-approved-audio`. 48 kHz uncompressed integer PCM WAV, mono/stereo,
16/24/32-bit, and exact sample-frame count 2000 × timeline frame count are
required; no automatic trimming, padding, looping, music fetching,
alignment guesses, synthesis or retiming. A reference is an operator
attestation, not automatic legal rights certification. Existing rights
and source verification requirements remain.

## Outputs and verification

```sh
python -m porchlight.ops.film_assembly \
  --plan private/assembly.json \
  --input-root private/imported-assets \
  --output-dir private/new-verified-review

# Same invocation with the additional --allow-approved-audio only when
# the exact asset and evidence were explicitly approved.
```

The input root is local and referenced paths stay beneath it. Absolute
segment paths, traversal and symlinks are rejected. Inputs are copied into
a private temporary staging directory via hash-checked byte streams.
Each PNG receives controller CRC, dimensions, color and decompressed
scanline validation, then FFmpeg actual full decoding. Explicit global
frame filenames enforce planned order rather than filename sorting or
framerate conversion. Output directory must not exist; all expensive
validation and encoding happen before the new output reservation.

The new private output contains:
- `master.mkv`: archive-quality lossless FFV1 level 3 with slice CRC.
  Every decoded RGB24 frame SHA256 equals its ordered original decoded
  PNG counterpart. Approved audio, when included, is copied losslessly
  and its decoded PCM SHA256 is compared to the input.
- `preview.mp4`: standard H.264 high-quality CRF14, yuv420p and faststart,
  AAC if approved audio present. This is **not pixel-lossless**;
  its per-frame count, strict ordered PTS, decoded stream integrity and
  dimensions/cadence are verified. No trimming or playback speed change.
- `assembly-receipt.json`: exact plan hash; native/reconciled provenance,
  manifest and source digests, per-frame ordered PNG and decoded RGB digests,
  FPS, frame count, exact rational duration, source settings, both file hashes,
  and audio reference if supplied.

MKV's millisecond timestamps quantize 24fps presentation by less than one
time-base tick. Verification checks each timestamp against its rational
24fps target with at most one tick tolerance; MP4 uses a 24,000Hz video
track clock. Both outputs must fully decode without error, have exactly
the planned frame count and one video stream; optional audio adds exactly
one verified stream. Any fault refuses the entire output. Files are moved
to a fresh output directory after verification; this is not a concurrent
distributed publication transaction. Neither output reserves publication.

Verification is narrowly scoped to local media bytes, not proof of real
worker execution, user device playback, perceptual quality or creative
approval. Only the original licensed/user-authorized audio in hand can
be included. No media, private filenames/digests or generated review files
should be committed to the public repository.

## Tests

```sh
python -m unittest discover -s tests -p test_ops_film_assembly.py -v
```

Fixtures generate four genuine 16x16 PNGs of different solid colors and
two segments (native-shaped test receipt and explicit reconciliation),
then run actual local FFmpeg+ffprobe for silent and synthetic-silence audio
masters/previews. Tests independently assert original RGB pixel digests,
provenance, no-overwrite refusal, corrupted CRC with updated SHA refusal,
source mutation, gap/overlap/repeated source frames, symlink/traversal,
audio authorization and duration mismatch. These are synthetic fixture
receipts, not real VPS/PS4/cloud-worker verification.
