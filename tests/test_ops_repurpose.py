import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.repurpose import render, sha256, validate_plan


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class RepurposeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.src = self.root / "source.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=24",
                "-t",
                "6",
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                str(self.src),
            ],
            check=True,
        )
        self.plan = {
            "schema": 1,
            "rights": "original",
            "source_sha256": sha256(self.src),
            "clips": [
                {
                    "id": "one",
                    "kind": "teaser",
                    "start_s": 0.5,
                    "end_s": 5.5,
                    "title": "Original teaser",
                    "editorial_reason": "Self-contained visual event",
                }
            ],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_render_actual_media(self):
        result = render(self.plan, self.src, self.root / "clips")["outputs"][0]
        self.assertEqual((result["probe"]["width"], result["probe"]["height"]), (1080, 1920))
        self.assertAlmostEqual(result["probe"]["duration"], 5, delta=0.12)
        self.assertFalse(result["publishing_authorized"])
        self.assertTrue((self.root / "clips" / result["cover"]).exists())
        with self.assertRaisesRegex(ValueError, "exists"):
            render(self.plan, self.src, self.root / "clips")

    def test_reject_unverified_media(self):
        self.plan["rights"] = "unknown"
        with self.assertRaisesRegex(ValueError, "rights"):
            validate_plan(self.plan, self.src)

    def test_reject_bad_crop(self):
        c = self.plan["clips"][0]
        c.update(framing="crop", crop=[0, 0, 180, 320], caption_safe=True)
        with self.assertRaisesRegex(ValueError, "outside"):
            validate_plan(self.plan, self.src)

    def test_reject_duplicate_range(self):
        self.plan["clips"].append(dict(self.plan["clips"][0], id="two"))
        with self.assertRaisesRegex(ValueError, "duplicate clip range"):
            validate_plan(self.plan, self.src)

    def test_reject_wrong_digest(self):
        self.plan["source_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA"):
            validate_plan(self.plan, self.src)
