# Dialogue and Foley Mix Lab

The laboratory is a local FFmpeg-based production aid for reviewing exact, approved original dialogue and separately rights-confirmed **non-musical** Foley. It cannot generate voices, translate, purchase credits, use a third-party API, retrieve music, publish, or replace a finished video. It makes a new review-only PCM24 WAV and objective JSON report, preserving source files. Natural speech delivery, translation accuracy, word intelligibility, story impact, realism and the final picture/sound sync require human audiovisual review; none is certified by the reported numbers.

## Prerequisites and input

Install local FFmpeg/ffprobe with `loudnorm`, `ebur128` and `astats`, plus Python 3.10+. The tests exercised the installed actual FFmpeg 7.1.6 binary. No network or paid services are used. Feed exact PCM16 WAV stems, not MP3 or video container files. If an authorized original recording needs conversion, prepare it separately at the intended sample rate and channel count, review its entire decoded audio, and hash the final exact WAV. The lab intentionally refuses implicit format conversion/resampling, clipping repair, trimming, extending, stretching, pitch shifting, tempo changes, or word deletion.

Keep the manifest and each stem inside a private staging directory. Do not commit real dialogue, private source paths or approval references. The exact SHA-256 is mandatory for every clip. `approved: true` must reflect actual operator approval of the exact source bytes; `rights_ref` and `approval_ref` identify corresponding real records. A supplied string is an operator assertion, not automated license verification. No music, including protected music or a clip mislabeled as an effect, belongs in this lab.

```json
{
  "version": "scene-v1",
  "sample_rate": 48000,
  "channels": 1,
  "duration_samples": 192000,
  "target_lufs": -16,
  "true_peak_ceiling_dbtp": -1,
  "speech_target_rms_dbfs": -20,
  "foley_gain_db": -10,
  "duck_db": -12,
  "duck_fade_ms": 50,
  "allow_dialogue_overlap": false,
  "dialogue": [
    {
      "cue_id": "line-a", "speaker_id": "Maya", "voice_id": "voice-maya",
      "kind": "original_speech", "path": "maya.wav",
      "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "start_sample": 0, "end_sample": 48000, "approved": true,
      "approval_ref": "ACTUAL_OPERATOR_REVIEW", "rights_ref": "ACTUAL_SOURCE_RIGHTS"
    },
    {
      "cue_id": "line-b", "speaker_id": "Leo", "voice_id": "voice-leo",
      "kind": "original_speech", "path": "leo.wav",
      "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "start_sample": 96000, "end_sample": 144000, "approved": true,
      "approval_ref": "ACTUAL_OPERATOR_REVIEW", "rights_ref": "ACTUAL_SOURCE_RIGHTS"
    }
  ],
  "foley": [
    {
      "cue_id": "door-latch", "kind": "licensed_foley", "path": "door.wav",
      "sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
      "start_sample": 24000, "end_sample": 48000, "approved": true,
      "approval_ref": "ACTUAL_EFFECT_REVIEW", "rights_ref": "ACTUAL_EFFECT_LICENSE"
    }
  ],
  "intentional_gaps": [
    {"start_sample": 48000, "end_sample": 96000, "reason": "reaction hold"},
    {"start_sample": 144000, "end_sample": 192000, "reason": "comedic pause"}
  ]
}
```

All digest and review strings above are examples, not permissions. Sample intervals are **inclusive start, exclusive end**, in units of frames at the stated sample rate, not milliseconds. Every source WAV must have exactly `end_sample - start_sample` sample frames. Channels are 1 or 2; all cues must match. Cue IDs are unique across roles. Voices remain consistent per character and distinct between characters; dialogues overlapping in time need explicit approval through `allow_dialogue_overlap`. Gaps cover silence *between cues*, not inferred missing words within a stem; reasons are required and must fit entirely within actual uncovered timeline ranges. Sources must be inside the manifest folder, no remote URL. Ten-minute and memory limits bound local processing.

## Mixing and measurement

1. Validate exact source bytes and approval/rights metadata. Decode only the validated PCM data. Reject mismatched timing, format, hashes, speaker assignment or unapproved effects. Record full-scale input samples as possible source clipping; normalization cannot repair damaged speech.
2. Apply one bounded (+/-12 dB) static gain per speaker based on speech-bus RMS, preserving that character's intra-cue amplitude dynamics. Place the full original samples on the precise sample timeline without changing duration or pitch. Set Foley level and duck it during actual speech intervals with smooth linear attacks/releases around the dialogue; the original effect remains full duration.
3. Sum dialogue and Foley in a floating-point bus so pre-normalization overlap does not clip. Measure integrated loudness, true peak and loudness range using **FFmpeg loudnorm (analysis only)**. Compute a single fixed gain limited by the true-peak ceiling with margin, never dynamic normalization or a speed change. Export PCM24 WAV at the exact original sample rate, channel count and timeline length.
4. Measure the final WAV using `loudnorm`, `ebur128=peak=true` and float-domain `astats`. Cross-check integrated loudness (default -16 LUFS, +/-1 tolerance), true peak (default -1 dBTP ceiling), sample peak, loudness range, finite samples and exact decoded sample count (ffprobe). High dynamic range, full-scale source, unexplained gaps over one second, silent/quiet dialogue, and speech-to-Foley ratio below 12 dB are explicit review blockers. The lab cannot force a loudness target when true-peak headroom is insufficient; it lowers gain and blocks review rather than distorting speech.
5. Report aggregate character-level RMS and per-cue estimated RMS and speech-to-Foley ratios as **masking proxies only**. These do not measure word recognition, frequency masking, pronunciation, perceived naturalness, microphone quality or human emotion. Deliberate overlaps are noted but dialogue-versus-dialogue intelligibility is not automatically established. Inspect the complete decoded recording and picture in the actual player before sign-off. Listen for robotic/distorted syllables, clipped consonants, unnatural pauses and sound effects that compete with voices. Verify cue alignment with actual character movement and mouth shapes.

```bash
python -B -m porchlight.ops.dialogue_mix_lab /private/mix/manifest.json --output /private/mix/reviews
```

The deterministic manifest-keyed `dialogue-<SHA256>` folder contains `review_mix.wav` and `report.json`. Existing bundle paths are refused rather than overwritten. `ready_for_human_review` is only a technical QA state; `blocked_review` preserves the mix for diagnostics and lists issues. Both have `publication_authorized: false`, `naturalness_verified: false`, and `word_intelligibility_verified: false`. A real mix should receive human review, audio/visual rights clearance and exact-version media release approval before using the separately authorized publishing workflow. Do not use a dialogue WAV hash as the video SHA.

## Test locally

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_ops_dialogue_mix_lab.py' -v
```

Tests create short synthetic PCM measurement tones and deterministic noise (no music or real dialogue). They exercise real FFmpeg measurements, exact sample count/rate, normalized clean fixture, effect ducking, valid/invalid gap markings, original preservation, source clipping, exact hashes/rights, mismatched lengths, voice IDs, music rejection, overlap blocking, deterministic bundle refusal and CLI output. If FFmpeg is absent, these integration tests are skipped rather than pretending to measure audio. No actual production speech was supplied to these tests, so no claim about actual episode voice quality is made.
