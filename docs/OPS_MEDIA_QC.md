# PlotRoar local media quality control

This additive module analyzes a specific **rendered master** with FFmpeg and ffprobe on the local worker. It never generates narration/music, accesses a network, changes an existing render, uploads, schedules, or publishes. It produces a machine-readable report for the existing review/release pipeline rather than replacing existing rig, geometry or human inspection workflows.

## Quick start

From the repository root, using Python 3.10+ and locally installed `ffmpeg`/`ffprobe`:

```bash
python -m porchlight.ops.media_qc rendered-part1.mp4 \
  --expected-duration 60 --expected-frames 1440 \
  --captions part1.ass --require-captions \
  --collision-report evidence/collision.json --require-collision-report \
  --output qc-report.json
```

Default target size is 1080×1920 with square pixels and no rotation metadata. Use `--size 1920 1080` for a landscape master, or `--any-size` for a diagnostic preview. Omit `--expected-frames` and/or `--expected-duration` only when no independent render contract exists; actual values will still be calculated. The output is JSON both on stdout and, if requested, at `--output`. Escape codes, console logs and video bytes are not mixed into stdout. The process exits `1` when any check is `FAIL`; by default warnings produce `0`, or set `--fail-on-warn` to treat any warning as a blocking exit. `release_authorized` is **always false** regardless of the checks, and the result must not be interpreted as authorization for public release.

The Python API is `assess(video, captions=None, collision_report=None, reference=None, config=Config(...))`. All supplied required files fail closed if missing, empty, malformed or mismatched. Missing optional captions/collision reports deliberately produce explicit WARN; require them with the switches above. Audio is required unless `--allow-no-audio` is intentional (absence remains a WARN). Multiple audio/video tracks fail to avoid analyzing the wrong stream. Configuration supports custom thresholds; defaults are below.

## Signals and their meaning

| Check | Default logic |
| --- | --- |
| Frame count / duration | Count actual decoded presentation frames. Derive exact rational video interval from integer best-effort frame timestamps and the last frame duration, with a labeled container end-timestamp fallback. Missing/invalid/non-increasing timestamps or missing terminal duration fail rather than estimating via nominal fps. Mismatch against expected frame count fails exactly; expected duration tolerance 0.10s. |
| Frame size | 1080×1920, square pixels (unknown SAR may be accepted), no nonzero rotation. Not a test of composition or player-overlay readability. |
| Full decode | FFmpeg maps video and all audio to a null sink with error escalation. Decoding errors fail; a failing probe stops downstream signal analysis with explicit failed checks. |
| Black frames | ≥0.30 s near-black interval, with 98% of pixels below relative luma threshold 0.10: FAIL. Intentional fades should be reviewed and threshold changes documented. |
| Frozen frames | FFmpeg near-static detection (`-60dB`, ≥0.80 s); WARN for detected intervals, FAIL at ≥2.00 s. Purposeful holds can trigger this. FFmpeg reports signal intervals, not judgments of pose/animation quality. |
| Audio levels | FFmpeg sample peak and RMS from `astats`: WARN peak ≥-0.1 dBFS or RMS below -35 dBFS; FAIL total silence, absent measurements, or repeated full-scale sample peaks. This is **clipping risk**, not definitive waveform-clipping, true-peak, or LUFS loudness certification. |
| Audio silence | `silencedetect` at -48 dBFS for ≥0.8 s; WARN for silent regions; FAIL total silence or silence ≥4 s. Intentional dramatic pauses may be valid and need a reviewer. |
| Opening audio | Required audio must contain at least three consecutive 10ms RMS windows above -42 dBFS. The first qualifying window must end within the first 100ms of the actual video presentation timeline; check whether it ends within the first decoded video frame. No sustained signal or late onset fails; a valid exact-master editorial exception warns, never authorizes release. |
| Dead air | Longest quiet interval across the first 10s and full master, and unapproved intervals ≥0.8s, measured from the same sustained-audio windows (WARN). Does not replace the original silence check. |
| Audio extent | Audio decoded sample count / sample rate, compared to video's exact start/end timeline; >0.25 s initial offset or end difference fails. Missing measurements warn. This does not test lip-sync or spoken-word synchronization. |
| Caption timing | SRT/ASS cue structure, valid nonempty timing ranges, chronological ordering, bounds within master duration + tolerance, overlap warnings. Not a speech alignment or accessibility transcription test. |
| Caption safe zone | External ASS `PlayResX/Y` and explicit static `\pos(x,y)` anchor tested against conservative normalized box (x 0.08–0.82, y 0.10–0.78). A measured out-of-zone anchor fails. Missing ASS coordinates, motion/transform/clip/origin overrides, or SRT rendering coordinates WARN. A PASS means all supplied static anchors are in bounds, **not** that full glyphs are visible. Preview actual burned-in text with TikTok/Shorts overlays before publication. |
| Collision provenance | Require declared frame coverage and zero unexpected crossings in an existing producer audit, plus exact master SHA-256 and hash verification of locally referenced source/audit files. FAIL mismatches/missing evidence or nonzero crossings. Does not independently solve or detect visual collisions, pose or occlusions. |
| Reference VMAF | Optional; only requested with `--reference`. If local FFmpeg has no `libvmaf`, it emits WARN without a score. Otherwise it verifies equal size, frame count, exact duration and normalized PTS sequence, then compares the aligned reference; score <85 WARN. Not an aesthetic or geometry metric. |

The interval thresholds are intentionally conservative and configurable through `Config`. Detection quality depends on the available FFmpeg build. An apparently good clip still requires a human viewing the full render, especially character contacts, prop interpenetration, speaker identity and timing, fully animated interactions, set realism, camera framing, caption glyph readability, story continuity and brand fit. A reference metric never substitutes for these.

## Opening-audio gate and quiet exceptions

A master intended for short-form viewing should start with audible dialogue,
sound or authorized sound design ideally on frame one. This additive check
decodes the actual single audio track as 16kHz float PCM on the exact first
decoded video PTS, with timestamp gaps/tail padded to the video window. It
retains separate channels and measures their maximum RMS to avoid anti-phase
downmix cancellation. A -42 dBFS RMS window must be followed by two consecutive
qualifying 10ms windows; isolated pops and low-level codec noise do not count.
The first qualifying window's end, not a rounded or guessed speech timestamp,
must be ≤100ms. It reports both start and end; timing resolution is 10ms.
The `onset_within_first_frame` indicator uses the actual first video-frame
presentation interval. The detector verifies audible energy, not intelligibility,
artistic relevance, transient quality, speech versus music or sound licensing.
Existing sample clipping, silence and A/V extent checks remain active and
independent. Resampled full-scale count is a secondary diagnostic, not
true-peak certification. Resource limit: 600 seconds, 8 channels, temporary
PCM at 16kHz; longer/higher-channel masters fail closed rather than skip.

Only an expressly intended quiet opening can receive a bounded exception:
supply exact master SHA-256, a specific editorial rationale and the latest
acceptable onset (greater than 0.1s, maximum 4s). Example:

```sh
python -m porchlight.ops.media_qc rendered-part1.mp4 \
  --opening-quiet-sha256 <exact-local-master-sha256> \
  --opening-quiet-reason "Approved quiet suspense opening" \
  --opening-quiet-until 0.6
```

The exception changes only an otherwise-late sustained opening to WARN when
the actual measured onset fits the limit. It cannot pass an entirely silent
master, other exact-master digests, independent clipping/silence failures, or
release authorization. Other quiet intervals still warn. The ordinary
`--fail-on-warn` policy can block even an intentional quiet exposure. Synthetic
PCM/FFmpeg tests exercise first-frame signal, late timestamps, low-level hiss
and short clicks, late windows, stereo phase cancellation, silence, clipping,
first-ten-second vs full dead air, and exact-hash exceptions. No copyrighted
audio is sourced or included.

## Collision evidence wrapper

Existing scene-level BVH/audit JSON remains unchanged. A producer that has actually run collision checks should create a separate manifest after rendering and record hashes of the exact source and audit artifacts. Illustrative structure (values are placeholders, not actual audit evidence):

```json
{
  "schema": "plotroar-collision-evidence-v1",
  "video_sha256": "<64 lowercase hexadecimal characters of final master>",
  "source_sha256": "<hash of exact animation source named in evidence>",
  "checker": "rig-bvh-audit/actual-version",
  "scope": "Actual tested meshes, contacts, frame range and exclusions; state what is not covered",
  "frames_checked": 1440,
  "unexpected_crossings": 0,
  "evidence": [
    {"path": "raw-collision-report.json", "sha256": "<actual SHA-256>"},
    {"path": "animation-source.blend", "sha256": "<actual SHA-256>"}
  ]
}
```

Evidence paths must be relative and remain under the report directory (symlink escapes and absolute paths are rejected). Source hash must match one verified evidence-file hash. Frame count must match the decoded master, not a short preview. Do not simply combine legacy scene counts or overwrite old evidence to make a PASS; re-audit or create traceable coverage for the full assembled master. Checksums establish correspondence and file integrity only: they cannot establish whether the producer's collision statements are truthful or sufficient. The QC implementation deliberately does not infer a result from a title such as `QA-PASS` or count numbers in an old log.

## Local regression tests

```bash
python -m unittest discover -s tests -p test_ops_media_qc.py -v
```

Tests generate tiny local synthesized videos with FFmpeg (moving color pattern with sine audio, black and static cases, silent and full-scale audio, shortened and absent audio) and temporary synthetic SRT/ASS/audit evidence files. The CLI JSON and exit codes are tested through the actual entry point. No copyrighted material, external provider, credits, network, PS4 or VPS resources are needed. The fixture audits are explicitly test-only and not production evidence.
