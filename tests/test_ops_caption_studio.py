"""Real local FFmpeg burn-in plus synthetic exact original speech fixtures."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from porchlight.ops import caption_studio as cs

FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
FONT_ALT = Path("/usr/local/share/fonts/DejaVuSans-Bold.ttf")
FONT = FONT if FONT.is_file() else FONT_ALT
WORDS = [
    {"beat": 1, "speaker": "A", "start": 0.20, "end": 0.40, "text": "This"},
    {"beat": 1, "speaker": "A", "start": 0.45, "end": 0.62, "text": "is"},
    {"beat": 1, "speaker": "A", "start": 0.65, "end": 0.85, "text": "original."},
    {"beat": 2, "speaker": "B", "start": 1.20, "end": 1.45, "text": "Absolutely"},
    {"beat": 2, "speaker": "B", "start": 1.50, "end": 1.75, "text": "correct!"},
]


@unittest.skipUnless(FONT.is_file(), "Local DejaVu Sans font required")
class TestCaptionStudio(unittest.TestCase):
    def params(self):
        return dict(
            duration_ms=2000,
            width=360,
            height=640,
            font_path=FONT,
            source_sha256="1" * 64,
            approval_ref="synthetic-original-speech",
        )

    def test_exact_words_speaker_and_order(self):
        report = cs.studio(WORDS, **self.params())
        self.assertEqual(report["word_count"], 5)
        self.assertEqual(report["cue_count"], 2)
        self.assertEqual([c["speaker"] for c in report["cues"]], ["A", "B"])
        self.assertEqual(
            [w["text"] for c in report["cues"] for w in c["words"]], [w["text"] for w in WORDS]
        )
        self.assertNotEqual(
            report["cues"][0]["speaker_highlight"], report["cues"][1]["speaker_highlight"]
        )
        self.assertTrue(all(c["contrast_ratio"] >= 4.5 for c in report["cues"]))
        self.assertTrue(all(c["safe"] and len(c["lines"]) <= 2 for c in report["cues"]))
        self.assertLessEqual(report["cues"][0]["end_ms"], report["cues"][1]["start_ms"])
        srt = cs.srt(report)
        tokens = []
        for block in srt.strip().split("\n\n"):
            tokens.extend(" ".join(block.split("\n")[2:]).split())
        self.assertEqual(tokens, [w["text"] for w in WORDS])
        ass = cs.ass(report)
        events = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
        self.assertEqual(len(events), 5)
        for event, cue in zip(events, [report["cues"][0]] * 3 + [report["cues"][1]] * 2):
            text = re.sub(r"\{[^}]*\}", "", event.split(",", 9)[-1]).replace(r"\N", " ")
            self.assertEqual(text, " ".join(w["text"] for w in cue["words"]))
        self.assertIn("0:00:00.45", events[1])

    def test_actual_measurement_and_two_line_wrap(self):
        rows = [
            {"beat": 1, "speaker": "A", "start": i * 0.5, "end": i * 0.5 + 0.4, "text": word}
            for i, word in enumerate(["Original", "words", "must", "stay", "intact"])
        ]
        opts = self.params()
        opts.update(duration_ms=3000, font_px=35)
        report = cs.studio(rows, **opts)
        self.assertTrue(any(len(c["lines"]) == 2 for c in report["cues"]))
        self.assertTrue(all(c["safe"] for c in report["cues"]))
        for cue in report["cues"]:
            x1, y1, x2, y2 = cue["estimated_box_normalized"]
            self.assertGreaterEqual(x1, cs.SAFE_ZONE[0] - 1e-6)
            self.assertLessEqual(x2, cs.SAFE_ZONE[2] + 1e-6)
            self.assertGreaterEqual(y1, cs.SAFE_ZONE[1] - 1e-6)
            self.assertLessEqual(y2, cs.SAFE_ZONE[3] + 1e-6)

    def test_fast_reading_flag_and_unknown_actual(self):
        rows = [{"beat": 1, "speaker": "A", "start": 0.1, "end": 0.2, "text": "Extraordinary"}]
        opts = self.params()
        opts["max_hold_ms"] = 0
        report = cs.studio(rows, **opts)
        self.assertEqual(report["quality"]["status"], "private_review_required")
        self.assertEqual(report["quality"]["issues"][0]["code"], "fast_reading")
        self.assertIn("unknown", report["quality"]["actual_background_and_occlusion"])

    def test_reject_overlap_injection_and_word_too_wide(self):
        for bad in ["{\\pos(1,1)}", "<script>", "split words", "\\N", "abc\u202edef", "x" * 150]:
            rows = [{"beat": 1, "speaker": "A", "start": 0.1, "end": 1.2, "text": bad}]
            with self.assertRaises(cs.CaptionError):
                cs.studio(rows, **self.params())
        rows = [dict(WORDS[0]), dict(WORDS[1], start=0.3)]
        with self.assertRaises(cs.CaptionError):
            cs.studio(rows, **self.params())

    def test_reject_gapped_short_ass_word(self):
        rows = [
            {"beat": 1, "speaker": "A", "start": 0.100, "end": 0.101, "text": "A"},
            {"beat": 1, "speaker": "A", "start": 0.102, "end": 0.200, "text": "word"},
        ]
        report = cs.studio(rows, **self.params())
        self.assertTrue(
            any(i["code"] == "word_shorter_than_one_24fps_frame" for i in report["quality"]["issues"])
        )
        with self.assertRaises(cs.CaptionError):
            cs.ass(report)  # both starts round to the same centisecond

    def test_file_build_hash_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "words.json"
            source.write_text(json.dumps(WORDS))
            opts = self.params()
            opts["source_sha256"] = cs.file_sha(source)
            report = cs.build(source, root / "result", **opts)
            self.assertEqual(
                report["caption_files"]["ass_sha256"], cs.file_sha(root / "result/captions.ass")
            )
            self.assertTrue((root / "result/captions.srt").exists())
            with self.assertRaises(cs.CaptionError):
                cs.build(source, root / "result", **opts)
            opts["source_sha256"] = "0" * 64
            with self.assertRaises(cs.CaptionError):
                cs.build(source, root / "bad", **opts)
            self.assertFalse((root / "bad").exists())

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and ffprobe required"
    )
    def test_real_9x16_burn_in_actual_pixels_and_exact_48_frames(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "words.json"
            source.write_text(json.dumps(WORDS))
            movie = root / "source.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=360x640:r=24:d=2",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-threads",
                    "1",
                    str(movie),
                ],
                check=True,
            )
            opts = self.params()
            opts["source_sha256"] = cs.file_sha(source)
            report = cs.build(
                source, root / "result", **opts, burn_input=movie, burn_source_sha256=cs.file_sha(movie)
            )
            result = report["burn_preview"]
            self.assertEqual(
                (result["frames"], result["fps"], result["width"], result["height"]), (48, 24, 360, 640)
            )
            self.assertEqual(result["audio"], "silent_review_only")
            # Verify the actual rendered bright glyphs, not just calculated geometry.
            raw = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-ss",
                    "0.6",
                    "-i",
                    str(root / "result/caption-preview.mp4"),
                    "-frames:v",
                    "1",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-threads",
                    "1",
                    "-",
                ]
            )
            img = Image.frombytes("RGB", (360, 640), raw)
            mask = img.convert("L").point(lambda p: 255 if p > 80 else 0)
            bbox = mask.getbbox()
            self.assertIsNotNone(bbox)
            x1, y1, x2, y2 = bbox
            self.assertGreaterEqual(x1, int(360 * cs.SAFE_ZONE[0]))
            self.assertLessEqual(x2, int(360 * cs.SAFE_ZONE[2]))
            self.assertGreaterEqual(y1, int(640 * cs.SAFE_ZONE[1]))
            self.assertLessEqual(y2, int(640 * cs.SAFE_ZONE[3]))
            self.assertEqual(cs.probe(root / "result/caption-preview.mp4")["frames"], 48)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "words.json"
            path.write_text(json.dumps(WORDS))
            code = cs.cli(
                [
                    "--alignment",
                    str(path),
                    "--alignment-sha256",
                    cs.file_sha(path),
                    "--original-speech-approval-ref",
                    "synthetic-original-speech",
                    "--duration-ms",
                    "2000",
                    "--width",
                    "360",
                    "--height",
                    "640",
                    "--font",
                    str(FONT),
                    "--output-dir",
                    str(root / "captions"),
                ]
            )
            self.assertEqual(code, 0)
            self.assertTrue((root / "captions/captions.ass").exists())


if __name__ == "__main__":
    unittest.main()
