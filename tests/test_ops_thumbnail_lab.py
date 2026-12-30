import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.thumbnail_lab import PROFILES, generate, make_variant

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None


@unittest.skipUnless(Image is not None, "Pillow required")
class ThumbnailTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.frame = Image.new("RGB", (640, 360), (20, 25, 30))
        d = ImageDraw.Draw(self.frame)
        d.rectangle((160, 40, 480, 320), fill=(220, 116, 30))

    def test_profiles_and_crop_metrics(self):
        for profile, (dims, _) in PROFILES.items():
            for style in ("clean", "ember", "framed"):
                out, metrics, quality, warnings = make_variant(
                    self.frame, profile, style, "ONLY FIVE BUCKS", (0.4, 0.2, 0.6, 0.8)
                )
                self.assertEqual(out.size, dims)
                self.assertTrue(metrics["scene_luma_10_90_spread"] > 0.05)
                self.assertIn("contrast", quality)
                if style == "framed":
                    self.assertAlmostEqual(metrics["source_pixels_retained_fraction"], 1)
                elif profile != "youtube-long":
                    self.assertLess(metrics["source_pixels_retained_fraction"], 0.5)
                if style != "clean":
                    self.assertEqual(metrics["text_in_safe_zone_fraction"], 1)
                    self.assertGreater(metrics["text_contrast_ratio"], 4.5)
                else:
                    self.assertIsNone(metrics["text_contrast_ratio"])

    def test_multiline_exact_hierarchy_and_subject_clearance(self):
        portrait = Image.new("RGB", (540, 960), (30, 40, 50))
        text = "HE SOLD BREAKUP TICKETS"
        for style in ("ember", "framed"):
            _, metrics, quality, warnings = make_variant(
                portrait, "youtube-shorts", style, text, (0.08, 0.10, 0.78, 0.47)
            )
            lines = metrics["text_rendered_lines"]
            self.assertIn(len(lines), (2, 3))
            self.assertEqual(" ".join(lines), text)
            self.assertGreater(metrics["text_rendered_height_fraction_of_width"], 0.075)
            self.assertEqual(metrics["text_in_safe_zone_fraction"], 1.0)
            self.assertEqual(metrics["subject_overlap_by_text_fraction"], 0.0)
            self.assertGreater(metrics["text_contrast_ratio"], 4.5)

    def test_oversized_word_is_omitted_with_explicit_warning(self):
        _, metrics, quality, warnings = make_variant(self.frame, "youtube-shorts", "ember", "W" * 50)
        self.assertIsNone(metrics["text_rendered_lines"])
        self.assertIsNone(quality["legibility"])
        self.assertTrue(any("omitted" in warning for warning in warnings))

    def test_unknown_subject_explicit(self):
        _, metrics, quality, warnings = make_variant(self.frame, "youtube-shorts", "clean")
        self.assertIsNone(metrics["subject_in_safe_zone_fraction"])
        self.assertIsNone(quality["safe_subject"])
        self.assertTrue(any("unmeasured" in w for w in warnings))

    def test_invalid_bbox_and_unapproved_rights(self):
        with self.assertRaisesRegex(ValueError, "subject box"):
            make_variant(self.frame, "tiktok", "clean", subject_box=(-1, 0, 1, 1))
        with self.assertRaisesRegex(ValueError, "rights confirmation"):
            generate("missing.mp4", self.root / "out", "tiktok", [0])
        with self.assertRaisesRegex(ValueError, "text must be approved"):
            generate(
                "missing.mp4",
                self.root / "out",
                "tiktok",
                [0],
                rights_confirmed=True,
                text="FIVE BUCKS",
            )
        self.assertFalse((self.root / "out").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_actual_ffmpeg_cli_roundtrip(self):
        # Synthetic fixture generated in private temp storage; no third-party media.
        source = self.root / "fixture.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=10:duration=2",
                "-c:v",
                "mpeg4",
                "-y",
                str(source),
            ],
            check=True,
        )
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        out = self.root / "out"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "porchlight.ops.thumbnail_lab",
                "--source",
                str(source),
                "--output",
                str(out),
                "--profile",
                "youtube-shorts",
                "--approved-timecode",
                "0.5",
                "--rights-confirmed",
                "--cover-text",
                "SYNTHETIC TEST",
                "--text-confirmed",
                "--subject-box",
                ".42",
                ".2",
                ".57",
                ".8",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["source_sha256"], digest)
        self.assertEqual(report["status"], "private_review_only")
        self.assertEqual(len(report["candidates"]), 3)
        self.assertNotIn(str(source), result.stdout)
        self.assertIn("no predicted CTR", report["score_note"])
        for c in report["candidates"]:
            f = out / c["file"]
            self.assertEqual(c["sha256"], hashlib.sha256(f.read_bytes()).hexdigest())
            with Image.open(f) as im:
                self.assertEqual(im.size, (1080, 1920))
        self.assertEqual(json.loads((out / "report.json").read_text()), report)
        with self.assertRaisesRegex(ValueError, "before video duration"):
            generate(source, self.root / "invalid", "tiktok", [2], rights_confirmed=True)
        with self.assertRaises(FileExistsError):
            generate(source, out, "tiktok", [0], rights_confirmed=True)


if __name__ == "__main__":
    unittest.main()
