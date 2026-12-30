# Lip-sync and facial performance lab

A local, review-only bridge from exact, approved original character speech and externally supplied timing evidence to native 24fps mouth-shape curves and independent authored facial acting. It uses neither generated speech nor cloud transcription. It never adjusts audio length, retrieves music, guesses phoneme timing, changes production rigs/workers, or publishes anything. It is compatible with the `porchlight.editorial_interop` A–H/X occupancy format (`porchlight-viseme-weights/1`), but adds exact stem identity, provider word activity, and independent facial tracks.

## What the timing evidence means

* **Rhubarb mouth cues:** import an actual, separately generated and checked Rhubarb JSON file with `metadata.duration` and `mouthCues` (`start`, `end`, `value`). It uses labels A–H and X; X is the rest shape. The official documentation and examples are at [Rhubarb](https://github.com/DanielSWolf/rhubarb-lip-sync). Its [official releases](https://github.com/DanielSWolf/rhubarb-lip-sync/releases) show v1.14.0 and [license](https://github.com/DanielSWolf/rhubarb-lip-sync/blob/master/LICENSE.md) is MIT for project code with third-party notices. The official Linux release was retrieved for a temporary local x86-64 validation (not installed on any live worker). The downloaded archive matched the official listed byte length of 87,225,003; the binary reported v1.14.0. Local archive SHA-256: `a9a9074862cff47b2d59b8bf399a678a3b0b74f9452ad6ad94cb292913dd8667`; local binary SHA-256: `d9aefa0627f843cd306333cc761368c4750ceddfa43236f0e607fa074249390c`. Upstream release metadata did not publish a cryptographic digest, so these are local provenance values rather than independent publisher-checksum verification. The importer does not assert recognizer accuracy. Use only the official release/license, record exact version and local file hash, check the source audio, and review recognizer output. No unverified add-ons or live-worker installation.
* **Provider word timings:** import an actual supplied provider alignment with `words`, each carrying `text`, `start`, `end` and optional `type` (`word`, `spacing`, `audio_event`). Only word rows count as speech-time occupancy. Word-only evidence is not sufficient to infer P/B/M closure, vowels, syllables, phonemes or tongue shapes. The module keeps the mouth on X for these unobserved shapes and separately exposes `word_activity` between 0 and 1. An animator may choose a distinct coarse activity control for preview, but it is not precise lip sync. Obtain actual acoustic mouth/phoneme cues or do deliberate human-authored lip sync before final production.
* **Real voice assets:** the operator must connect the alignment file to the exact approved stem hash. If timing was obtained from a different original recording or derivative, verify the audio lineage and absence of any retiming, delay, or duration change before asserting that the alignment matches the stem. Never derive phonemes by dividing a word duration. The code validates recorded identity and timing, not actual spoken words or translation accuracy. X includes genuine rest **and unknown mouth shape intervals**; the `word_only_tracks` list distinguishes unresolved timing evidence.

## Exact input contract

Keep manifest, local PCM16 WAV files, and alignment JSON files in an access-controlled runtime directory, not source control. WAV must have the declared sample rate and mono/stereo samples, matching the original cue's exact sample count. For this 24fps implementation the sample rate must divide evenly by 24 (48 kHz recommended). Full episode frames are an integer count, zero-based in the input. The adapter maps output row index 0 to Blender frame 1.

```json
{
  "fps": 24,
  "frames": 48,
  "sample_rate": 48000,
  "roles": ["Maya", "Leo"],
  "tracks": [
    {
      "role": "Maya", "cue_id": "line-maya", "voice_id": "voice-maya",
      "kind": "original_speech", "approved": true,
      "approval_ref": "ACTUAL_APPROVED_STEM_RECORD", "rights_ref": "ACTUAL_RIGHTS_RECORD",
      "stem_file": "maya.wav", "stem_sha256": "ACTUAL_SHA256",
      "offset_samples": 0,
      "alignment_kind": "rhubarb", "alignment_file": "maya-mouths.json",
      "alignment_sha256": "ACTUAL_ALIGNMENT_SHA256", "alignment_stem_sha256": "ACTUAL_SHA256",
      "alignment_ref": "ACTUAL_LOCAL_RECOGNIZER_VERSION_OR_PROVIDER_ALIGNMENT_RECORD"
    },
    {
      "role": "Leo", "cue_id": "line-leo", "voice_id": "voice-leo",
      "kind": "original_speech", "approved": true,
      "approval_ref": "ACTUAL_APPROVED_STEM_RECORD", "rights_ref": "ACTUAL_RIGHTS_RECORD",
      "stem_file": "leo.wav", "stem_sha256": "ACTUAL_SHA256",
      "offset_samples": 48000,
      "alignment_kind": "provider_words", "alignment_file": "leo-words.json",
      "alignment_sha256": "ACTUAL_ALIGNMENT_SHA256", "alignment_stem_sha256": "ACTUAL_SHA256",
      "alignment_ref": "ACTUAL_PROVIDER_WORD_ALIGNMENT_RECORD"
    }
  ],
  "face_events": [
    {"role": "Maya", "channel": "blink_left", "start_frame": 4,
     "peak_frame": 5, "end_frame": 7, "peak_weight": 1.0,
     "direction_ref": "authored reaction beat"}
  ]
}
```

All approval and digest strings above are placeholders, never actual permission or valid digests. Obtain SHA-256 of the exact authorized local bytes. Each cue's offset in sample frames is exact; its `offset_samples + actual_samples` must fit the full video. Local timing seconds are parsed as exact decimal fractions, not rounded to integer frames before occupancy. Rhubarb's documented hundredth-of-second duration truncation is tolerated only up to 10 ms and any trailing unlabeled region remains X. Same-role clips and local events cannot overlap, cue IDs are unique, roles are distinct and one voice identity per character is enforced. Cross-character conversation overlap is permitted because separate rigs can talk concurrently; human review determines if it sounds understandable. Off-camera narrator is excluded from animated cast. Do not attach narration to a listening character merely to fill a frame.

`face_events` are authored directional controls independent of the mouth: `blink_left`, `blink_right`, `brow_raise`, `brow_frown`, `smile`, `squint`. Frame ranges are start-inclusive/end-exclusive. `peak_frame` gives the authored apex, and the linear envelope goes toward 0 at `end_frame`. Overlapping same-channel events combine by maximum, not sum. The shape key mapping must be independent; don't map a blink to a mouth key. These are not automatically generated emotion judgments or blinking at imaginary speech times. If a character needs eyes to track another actor or props, author that separately with native rig controls.

## Compile and bake

```bash
python -B -m porchlight.ops.lip_sync_lab /private/dialogue/lip_manifest.json --output /private/dialogue/review_curves.json
```

The command returns a review-only report, no video, and refuses overwriting an existing output. `role_weights` follows `porchlight-viseme-weights/1`: one list per role, exactly `frames` rows of nine floats with ordered labels A,B,C,D,E,F,G,H,X, values between 0 and 1 and total 1 per frame. Each value is the fractional occupation of that shape in the half-open frame interval; actual overlapping fractions blend only when supplied cues cross a frame boundary. No artificial phoneme/timing generation. It also returns the actual word events, separately timed `word_activity`, independent `face_channels`, stem/alignment hash evidence and review indicators. Even valid Rhubarb shape evidence is flagged for human viseme review (`phoneme_timing_verified=false`, `naturalness_verified=false`, `publication_authorized=false`).

The optional native Blender function operates on an isolated project copy with pre-existing character mesh shape keys; it does not build actual face geometry for you. Require exact 24fps (`fps_base=1`), frame start 1 and frame end equal to report frames. In a Blender Python script:

```python
import json
from porchlight.ops.lip_sync_lab import bake_blender

report = json.load(open('/private/dialogue/review_curves.json'))
bindings = {
    'Maya': {
        'object': 'Maya_Face',
        'visemes': {s: 'Viseme_' + s for s in 'ABCDEFGHX'},
        'face': {'blink_left': 'Blink_L'},
    },
    'Leo': {
        'object': 'Leo_Face',
        'visemes': {s: 'Viseme_' + s for s in 'ABCDEFGHX'},
        'face': {},
        # Optional separate coarse activity shape: not a phoneme curve.
        'word_activity': 'SpeechActivity',
    },
}
print(bake_blender(report, bindings))
```

The native bake prevalidates all roles and independent shape keys including X. It refuses shared mesh-key data, Basis, unsupported slider range, missing keys, or **any existing animation/driver data** on those shape-key datablocks, avoiding destructive replacement. Use a copy and save under a new filename; the function itself does not save or publish. Dense per-frame Blender value keyframes with linear interpolation preserve the exact frame samples. Native shape proportions, tongue/lip contact, eyelid deformation, jaw geometry, skeletal pose and expression quality still need artistic review. At every edit watch the actual rendered result and listen to the exact stem, check closed lips at appropriate observed cue shapes, no talking from silent listeners, no jaw clipping, accurate eye focus and continuously moving natural reactions. Avoid adding a coarse activity key and X on a real face unless its geometry is designed to combine them safely. The optional coarse channel is not suitable as a final lip-sync substitute.

## Verification and limitations

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_ops_lip_sync_lab.py' -v
```

The actual local native Blender 4.3.2 test created two synthetic triangle meshes with independent mouth, face and optional activity shape keys, baked 528 keys per character (1056 total), evaluated both characters' timed values at exact scene frames, saved a temporary `.blend`, reopened it and verified evaluated values again. This is an actual native bake/persistence test, not a photorealistic render or verification of real character geometry. Other tests check fractional frame occupancy/rest, word-only no invented phonemes, independent face acting, timing limits, exact approved source/alignment hashes, voice consistency, invalid overlap/shape/duration, and CLI refusal to overwrite. Synthetic fixture WAVs are silence; timing records are intentionally authored test data, not claimed real recognition. No real character video, paid voice, external service or worker was modified.
