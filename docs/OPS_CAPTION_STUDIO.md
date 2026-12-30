# Caption Studio: exact speech-to-screen captions

An additive private caption compositor and readability review layer for
PlotRoar. It takes an already aligned, user-authorized, original speech
word list and a local font. No transcription request, lyrics lookup,
song reconstruction, translation, generated voice, external audio,
asset retrieval, upload or schedule occurs. It supplements media QC
and editorial/localization tools rather than replacing them.

## Prepare exact inputs

The local alignment JSON is an array of original timed tokens, compatible
with the existing speaker/beat alignment output:

```json
[
  {"beat": 1, "speaker": "Narrator", "start": 0.20, "end": 0.40, "text": "This"},
  {"beat": 1, "speaker": "Narrator", "start": 0.45, "end": 0.85, "text": "works."}
]
```

This is a synthetic example, not production dialogue. Every record has
exactly the five keys above and the true original word. Times are seconds,
finite, nonnegative, chronological and non-overlapping. Words are
individual plain-text tokens; unsafe markup, control/bidi characters,
line break injection or joined strings are refused rather than rewritten.
No words are added, corrected, removed or invented. The input raw file
SHA256 and actual original-speech approval reference are mandatory.
The reference records a declared real approval; the tool cannot acquire
or independently verify rights. Use only supplied/authorized material.

Use a local licensed TrueType or OpenType font and its real file.
Pillow measures actual selected font glyph bounds and line lengths,
and the report identifies its name, style, size and exact file SHA256.
No font is fetched or embedded in public source. For reproducible ASS,
keep the exact licensed font available to the final local renderer.
The default 9:16 canvas is 1080×1920; use the actual source dimensions
and its exact duration rounded to milliseconds.

```sh
python -m porchlight.ops.caption_studio \
  --alignment private/aligned-original-words.json \
  --alignment-sha256 EXACT_FILE_SHA256 \
  --original-speech-approval-ref VERIFIED_APPROVAL_REFERENCE \
  --duration-ms 60000 --width 1080 --height 1920 \
  --font /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf \
  --output-dir private/caption-review
```

The output directory must be new, and the tool does not overwrite it.
Only fixed local commands are used. The input audio itself is not
read, changed or reconstructed; alignment provenance is supplied.

## Layout and timing

- Speaker-aware, high-contrast highlight colors; no caption crosses a
  speaker change or editorial beat. More than six speakers reusing a
  color is explicitly flagged.
- Phrase chunking uses observed gaps, apparent punctuation, bounded
  maximum words, duration, and measured actual rendered-font line width.
  The default maximum is 7 words/3.2 seconds with a 550ms gap bound.
  A complete token that cannot fit safe width is refused rather than
  cropped, shrunk invisibly, hyphenated or truncated.
- Choose a balanced line break when two lines are needed; font size
  defaults to 4.1% of canvas height, configurable via --font-px.
  No phrase exceeds two lines. The bottom-center anchor and estimated
  glyph/opaque box are evaluated against a conservative normalized
  `[0.08, 0.10, 0.82, 0.78]` safe zone. Actual platform overlays vary;
  this is not a guarantee of every device's player safety.
- Opaque dark box and measured color luminance contrast (at least 4.5:1);
  separately verify minimum sample glyph height. The actual background,
  moving subject occlusion, fallback glyphs and subjective readability
  remain unknown until visual/device review.
- Exact word starts/ends are retained as millisecond observations. The ASS
  event boundaries are rounded consistently to centiseconds; overlapping
  source times or indistinguishable rounded starts fail. Highlight changes
  at each aligned word's start, holding until the next word starts or
  the phrase ends (including brief silence). SRT is static phrase-level;
  it retains every word exactly once and merely wraps whitespace.
- Phrases can hold briefly after speech, up to 350ms available silence
  without overlapping the next word/phrase or clip boundary. They do not
  slow audio or change source time.
- Reading speed is measured in characters per displayed second
  (default 20 chars/s), and words shorter than one 24fps frame are flagged.
  Insufficient available reading time is reported, never hidden by
  deleting text or inventing an extended scene.
- Word-highlight ASS repeats the complete phrase as separate non-overlapping
  timed events, with exactly one active word in the speaker's highlight
  color. Repetition across events is a display behavior, not added speech.
  Output JSON records the exact unique sequence, cue timing, measured
  boxes, glyph dimensions, contrast and every review flag.

The three private outputs are `captions.srt`, `captions.ass` and
`caption-report.json`. The report includes original aligned text, so
never commit it or the rendered captions into a public repository.

## Actual FFmpeg burn-in

Optionally use the known, authorized local 9:16 video master and its
exact raw file SHA256. The command above additionally takes:

```sh
--burn-input private/known-master.mp4 \
--burn-source-sha256 EXACT_MASTER_SHA256
```

The compositor stages the exact verified source and font, uses actual
FFmpeg/libass and generates `caption-preview.mp4` (silent private
review, H.264 CRF14, yuv420p, faststart) without altering original
media. It verifies source and output exact dimensions, 24fps,
monotonically ordered decoded frame timestamps and identical frame
counts; the complete output must decode without error. The video output
is a compressed visual review, not a lossless archive master. No
audio is included; combine captions with approved audio separately
through verified film assembly/editorial tools. This never signifies
release approval or publication readiness.

The real synthetic test renders a black 360×640 48-frame source and
extracts decoded pixels at an actual highlighted word interval. It
asserts that real bright glyphs are inside the normalized safe area.
This verifies the local test case, not every scene/font or mobile player.
For production, visually review and measure actual rendered glyphs,
background occlusion and caption alignment throughout the exported
sequence using the creator's device. Do not bypass explicit review
flags just because decode tests pass.

## Tests

```sh
python -m unittest discover -s tests -p test_ops_caption_studio.py -v
```

Requires Pillow, a local DejaVu Sans Bold font for fixture tests, and
FFmpeg/ffprobe with libass and libx264 for burn-in. Tests are locally
generated synthetic dialogue and frames, exact token preservation,
speaker colors, two-line font bounds, contrast, read-rate flags,
overlap/markup/hash rejection, no overwrite, real FFmpeg frame timing
and actual bright pixel position. Test fixture speech/audio is never
obtained from an external work.
