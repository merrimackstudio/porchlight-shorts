# Storyboard & animatic studio: edit before expensive renders

This additive local tool builds an exact 24fps rough cut from original script
beats, selected storyboard stills, rough pose references and local playblasts.
It complements existing animation/layout tools and `editorial_interop` rather
than acting as a scene renderer, camera generator or final video assembler.
No production worker is contacted; no network media, music, paid service,
Blender Studio subscription, upload or schedule occurs.

The approach is inspired by Blender Studio's documented workflow: rough
storyboards establish visual direction, the early edit is an animatic, the
editorial sequence defines shot timing, and later shot versions are integrated
into the edit. It is a lightweight offline alternative, **not** a claim of
using proprietary studio assets or having installed their entire pipeline.

Official references:
- [Blender Studio Storyboard](https://studio.blender.org/tools/pipeline-overview/pre-production/storyboard)
- [Blender Studio Editorial](https://studio.blender.org/tools/pipeline-overview/pre-production/editorial)
- [Blender Studio edit-centric workflow](https://studio.blender.org/tools/pipeline/workflow)
- [OpenTimelineIO timeline ranges](https://opentimelineio.readthedocs.io/en/v0.18.1/tutorials/time-ranges.html)
- [OpenTimelineIO timeline structure](https://opentimelineio.readthedocs.io/en/latest/tutorials/otio-timeline-structure.html)

## 1. Story beats and source boards

Create an original script draft with explicit beat durations in integer
24fps frames, shot IDs, dramatic intent and selected media. Input times are
exact editorial decisions, not invented timing estimated from speech.
The script order establishes original chronology; each fully covering
shot/beat frame count is checked. The reference sample below is fictional
and uses a placeholder for the actual raw asset SHA256.

```json
{
  "schema": 1,
  "project_id": "original-episode",
  "fps": 24,
  "width": 540,
  "height": 960,
  "declared_total_frames": 120,
  "editor_note": "Private rough draft",
  "beats": [
    {
      "beat_id": "setup",
      "summary": "The original story introduces the problem",
      "duration_frames": 120,
      "shots": [
        {
          "shot_id": "setup-wide",
          "duration_frames": 48,
          "intent": "Wide shot shows geography and motivation",
          "pose_refs": [],
          "media": {
            "kind": "still",
            "path": "boards/approved-wide.png",
            "sha256": "<exact raw bytes SHA256>",
            "approval_ref": "actual-authorized-reference"
          }
        },
        {
          "shot_id": "setup-reaction",
          "duration_frames": 72,
          "intent": "Reaction provides a new visual clue",
          "pose_refs": [],
          "media": {
            "kind": "playblast",
            "path": "playblasts/approved-reaction.mp4",
            "sha256": "<exact raw bytes SHA256>",
            "approval_ref": "actual-authorized-reference",
            "source_start_frame": 0
          }
        }
      ]
    }
  ]
}
```

Each shot can additionally include up to 24 pose references using
`{"path":"...", "sha256":"...", "approval_ref":"...", "label":"..."}`.
Those single PNG/JPEG/WebP boards are decoded and hash-verified but not
automatically inserted into the edit: select a media board explicitly
or create another distinct shot to show multiple timed pose panels.
A `media:null` placeholder is permitted for planning, but a complete
animatic render refuses any unselected shot. It never substitutes a
made-up placeholder clip.

Media must be authorized original local material. Asset approvals are
operator-declared references to actual user permission, not automatically
satisfied by inventing a token. Every source is opened from the selected
local input root, staged, raw-byte SHA256 checked, then decoded; no remote
URL, external source path or symlink. Stills must be single PNG/JPEG/WebP.
Playblasts must be local MP4/MOV/MKV, true 24fps with contiguous decoded
timestamps beginning at zero, and the chosen source-frame trim must fit
the measured count. Other framerates or missing data are refused, not
silently sped up, converted or duplicated.

## 2. Plan and version the edit

```sh
python -m porchlight.ops.animatic_studio plan \
  --script private/storyboard.json --output private/cut-v001.json
```

The plan emits an immutable-by-verification JSON containing the normalized
script and canonical SHA, named shots, each zero-based half-open global
interval `[start_frame,end_frame)`, beat intervals, cut order and version.
It uses the existing `editorial_interop.shot_plan` to enforce exact
coverage and duration, then emits a matching plan for later scene-cut QA.
Initial version 1 has no parent. The canonical manifest hash is compact
JSON with sorted keys, UTF-8 and no nonfinite values, not a hash of
indented-file bytes.

To make a non-destructive edit, write an exact permutation of the existing
shot IDs in a local JSON array and produce a new version:

```sh
python -m porchlight.ops.animatic_studio reorder \
  --cut private/cut-v001.json --parent-sha256 EXACT_CANONICAL_PARENT_SHA \
  --ordering private/new-order.json --edit-note "Move reaction earlier" \
  --output private/cut-v002.json
```

Each new cut must reference the exact parent hash, increments its version,
and preserves the identical original script, every source and trim,
every shot ID and total frame count. Duplicate, missing, unknown or changed
IDs are rejected; source content mutation is not a mere reorder. If a
beat becomes discontinuous after reordering, its ranges are reported as
multiple exact intervals, not one misleading span. Output paths must
be new. Timing changes, shot replacement or editorial content revisions
require a new explicitly version-controlled storyboard project/plan,
not silent overwriting of an old immutable cut.

## 3. Render a temporally complete private animatic

```sh
python -m porchlight.ops.animatic_studio render \
  --cut private/cut-v002.json --input-root private/authorized-sources \
  --output-dir private/new-animatic
```

The default reviewer-friendly 540×960 (or chosen even 9:16 dimensions)
output preserves each source's aspect ratio with black letterbox/pillarbox
where needed. A still is intentionally held for its planned interval;
that explicit hold is not mistaken for an accidental dropped frame.
A playblast is cut by actual frame index and decoded without frame-rate
conversion. All staged frames have unique global names and must cover the
cut exactly, including shot boundaries. FFmpeg encodes H.264 CRF18 in
a faststart MP4 for a low-complexity visual review. The output is **silent**;
audio may only be assembled separately from verified authorized sources
using film assembly. No unapproved audio or external music is retained.

The reviewer directory contains:
- `PROJECT-animatic-vNNN.mp4`, source-order verified rough cut,
  not the final video master.
- `cut.json` exact immutable editable order, timing and lineage.
- `shot-plan.json` compatible with existing scene-cut analysis.
- `animatic-receipt.json`: raw output SHA256, actual decoded frame
  count and timestamp cadence, per-shot verified source hashes/pose board
  references, still-hold and playblast-trim evidence, private review status.

For editable native OTIO, add `--otio`. This requires the previously
documented optional free package `OpenTimelineIO==0.18.1`. The module
uses the existing `editorial_interop.export_otio` adapter, then annotates
the timeline as **planned verified animatic**, not detected scenes.
The resulting native `animatic.otio` references the local MP4 basename
and each exact trimmed range in the assembled story reel. Editors can
reorder those clips, but the canonical source plan remains the versioned
cut JSON. The exporter verifies a real library parse/write/read roundtrip
for total duration, clip count, shot identifiers, media reference and exact
source ranges. Without the optional library, explicit --otio fails; no
homemade JSON or fake OTIO is presented as native interchange. The default
render remains available without it.

FFprobe and full FFmpeg decode verify dimensions, strict timestamp order,
24fps cadence, exact frame count and no audio stream. A real synthetic
test also inspects decoded pixels at each revised shot boundary to confirm
source order and indexed trims. These checks do not establish subjective
animation quality, performance, story quality, production asset rights,
device playback, or actual Blender VSE import. Review the rough cut
visually and approve artistic intent before allocating final renders.

## Tests

```sh
python -m unittest discover -s tests -p test_ops_animatic_studio.py -v
```

Tests use locally generated colored boards and distinct synthetic playblast
frames; no production art is included. They verify actual 16-frame 24fps
9:16 output, exact source trim and reordered boundary pixels, version
lineage and split beat intervals, native OTIO optional roundtrip, malformed
inputs, missing media, mismatched SHA and no-overwrite behavior.
The actual local test run included native OpenTimelineIO 0.18.1 installed
into a temporary test directory, not a paid dependency or system runtime.
