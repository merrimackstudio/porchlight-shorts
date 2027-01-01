import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from porchlight.ops import editorial_assistant as ed
from porchlight.ops import repurpose, shot_review
from porchlight.ops.controller import canonical
from tests import test_ops_controller as fixtures
from tests import test_ops_shot_review as review_fixtures


def run(*args):
    return subprocess.run(args, check=True, capture_output=True)


class EditorialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "source.mp4"
        self.alignment = self.root / "words.json"
        self.words = [
            {"beat": 1, "speaker": "A", "start": 0.1, "end": 0.35, "text": "Come"},
            {"beat": 1, "speaker": "A", "start": 0.4, "end": 0.7, "text": "hear."},
            {"beat": 2, "speaker": "B", "start": 1.7, "end": 1.9, "text": "Whoa!"},
            {"beat": 3, "speaker": "A", "start": 2.1, "end": 2.8, "text": "Exactly."},
        ]
        self.alignment.write_bytes(canonical(self.words))
        run(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:size=320x180:rate=24:duration=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=330:sample_rate=48000:duration=3",
            "-vf",
            "drawbox=x=12:y=50:w=40:h=80:color=red:t=fill:enable='lt(t,1)',"
            "drawbox=x=12:y=50:w=40:h=80:color=green:t=fill:enable='between(t,1,1.999)',"
            "drawbox=x=265:y=50:w=40:h=80:color=green:t=fill:enable='between(t,1,1.999)',"
            "drawbox=x=265:y=50:w=40:h=80:color=blue:t=fill:enable='gte(t,2)'",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(self.source),
        )
        self.editorial = {
            "schema": 1,
            "rights": "original",
            "source_sha256": repurpose.sha256(self.source),
            "alignment_sha256": repurpose.sha256(self.alignment),
            "speech_approval_ref": "fixture",
            "min_frames": 72,
            "max_frames": 72,
            "target_frames": 72,
            "shots": [
                {
                    "id": "one",
                    "start_frame": 0,
                    "end_frame": 24,
                    "role": "hook",
                    "coverage_verified": True,
                    "focus_boxes": [[12, 50, 40, 80]],
                },
                {
                    "id": "two",
                    "start_frame": 24,
                    "end_frame": 48,
                    "role": "action",
                    "coverage_verified": True,
                    "focus_boxes": [[12, 50, 40, 80], [265, 50, 40, 80]],
                },
                {
                    "id": "three",
                    "start_frame": 48,
                    "end_frame": 72,
                    "role": "payoff",
                    "coverage_verified": True,
                    "focus_boxes": [[265, 50, 40, 80]],
                },
            ],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_real_source_and_crop_containment(self):
        p = ed.plan(self.source, self.editorial, self.alignment)
        c = p["candidates"][0]
        self.assertEqual(c["frames"], 72)
        self.assertEqual([s["framing"]["mode"] for s in c["shots"]], ["crop", "fit", "crop"])
        self.assertEqual(c["shots"][0]["framing"]["box"][0], 0)
        self.assertGreater(c["shots"][2]["framing"]["box"][0], 200)
        self.assertEqual(p["pacing_review"][0]["start_ms"], 700)
        self.assertFalse(p["publication_authorized"])
        self.assertEqual(repurpose.sha256(self.source), self.editorial["source_sha256"])

    def test_unknown_coverage_preserves_full_frame(self):
        value = copy.deepcopy(self.editorial)
        value["shots"][0]["coverage_verified"] = False
        p = ed.plan(self.source, value, self.alignment)
        self.assertEqual(p["candidates"][0]["shots"][0]["framing"]["mode"], "fit")

    def test_stale_hash_and_bad_shot_fail(self):
        value = copy.deepcopy(self.editorial)
        value["source_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            ed.plan(self.source, value, self.alignment)
        value = copy.deepcopy(self.editorial)
        value["shots"][1]["start_frame"] = 25
        with self.assertRaises(ValueError):
            ed.plan(self.source, value, self.alignment)

    def test_no_clip_cut_inside_word(self):
        value = copy.deepcopy(self.editorial)
        value["min_frames"] = 24
        value["target_frames"] = 48
        value["shots"][1]["role"] = "reveal"
        value["shots"][1]["end_frame"] = 45  # 1.875s crosses 'Whoa!'
        value["shots"][2]["start_frame"] = 45
        p = ed.plan(self.source, value, self.alignment)
        self.assertFalse(any(c["end_frame"] == 45 or c["start_frame"] == 45 for c in p["candidates"]))

    def test_real_cli_render_pixels_audio_and_no_overwrite(self):
        job = self.root / "editorial.json"
        job.write_bytes(canonical(self.editorial))
        out = self.root / "preview"
        receipt = json.loads(
            run(
                sys.executable,
                "-m",
                "porchlight.ops.editorial_assistant",
                "render",
                str(self.source),
                str(job),
                str(self.alignment),
                "--clip-id",
                "clip-0-72",
                "--out",
                str(out),
                "--width",
                "180",
                "--height",
                "320",
            ).stdout
        )
        self.assertEqual(receipt["rendered"]["frames"], 72)
        self.assertTrue(receipt["rendered"]["audio"])
        self.assertEqual(receipt["media_sha256"], repurpose.sha256(out / "clip.mp4"))
        for timestamp, channel, expected in (("0.5", 0, True), ("1.5", 1, True), ("2.5", 2, True)):
            frame = self.root / f"frame-{timestamp}.png"
            run(
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                timestamp,
                "-i",
                str(out / "clip.mp4"),
                "-frames:v",
                "1",
                "-threads",
                "1",
                str(frame),
            )
            with Image.open(frame) as im:
                self.assertEqual(im.size, (180, 320))
                colored = sum(
                    px[channel] > 60 and px[channel] > max(px[i] for i in range(3) if i != channel) + 25
                    for px in im.convert("RGB").getdata()
                )
                self.assertEqual(colored > 150, expected)
        with self.assertRaises(ValueError):
            ed.render(
                self.source, self.editorial, self.alignment, "clip-0-72", out, width=180, height=320
            )
        self.assertEqual(repurpose.sha256(self.source), self.editorial["source_sha256"])

    def patch(self):
        return {
            "schema": 1,
            "alignment_sha256": repurpose.sha256(self.alignment),
            "speech_approval_ref": "fixture",
            "corrections": [
                {
                    "index": 1,
                    "old_text": "hear.",
                    "new_text": "here.",
                    "reason": "Original reviewed speech",
                    "reviewed_original_audio": True,
                }
            ],
        }

    def test_caption_correction_cli_preserves_timing_and_source(self):
        patch = self.root / "patch.json"
        patch.write_bytes(canonical(self.patch()))
        font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
        if not font.exists():
            self.skipTest("Local DejaVu font missing")
        out = self.root / "caption"
        result = json.loads(
            run(
                sys.executable,
                "-m",
                "porchlight.ops.editorial_assistant",
                "captions",
                str(self.alignment),
                str(patch),
                str(out),
                str(font),
                "--duration-ms",
                "3000",
                "--width",
                "360",
                "--height",
                "640",
            ).stdout
        )
        corrected = json.loads((out / "corrected-alignment.json").read_bytes())
        self.assertEqual(corrected[1], self.words[1] | {"text": "here."})
        self.assertEqual(
            [c for i, c in enumerate(corrected) if i != 1],
            [w for i, w in enumerate(self.words) if i != 1],
        )
        self.assertIn("here.", (out / "captions.srt").read_text())
        self.assertFalse(result["publication_authorized"])
        self.assertEqual(json.loads(self.alignment.read_bytes()), self.words)
        self.assertEqual(
            repurpose.sha256(out / "corrected-alignment.json"), result["corrected_alignment_sha256"]
        )

    def test_reject_stale_or_unreviewed_caption_changes(self):
        patch = self.patch()
        patch["corrections"][0]["old_text"] = "Not source"
        with self.assertRaises(ValueError):
            ed.correct_captions(self.alignment, patch, duration_ms=3000)
        patch = self.patch()
        patch["corrections"][0]["reviewed_original_audio"] = False
        with self.assertRaises(ValueError):
            ed.correct_captions(self.alignment, patch, duration_ms=3000)


class ScopedNoteTests(unittest.TestCase):
    def test_real_ledger_range_and_bound_asset(self):
        f = review_fixtures.ShotReviewTests()
        f.setUp()
        try:
            h = f.file("chair.glb", b"original synthetic chair")
            f.act(
                "asset_register",
                {
                    "asset_id": "chair",
                    "version": 1,
                    "kind": "prop",
                    "sha256": h,
                    "artifact_ref": "chair.glb",
                },
            )
            prev = None
            for stage in ("script", "storyboard", "layout"):
                prev = f.make(stage, deps=[prev["version_id"]] if prev else [])
                f.approve(prev)
            a = f.make(
                "animation",
                deps=[prev["version_id"]],
                assets=[{"asset_id": "chair", "version": 1, "sha256": h}],
            )
            m = fixtures.manifest("fixture", [{"worker": "ps4", "start": 1, "end": 2}])
            manifest_hash = f.file("native.json", json.dumps(m).encode())
            f.act(
                "manifest_link",
                a | {"manifest_ref": "native.json", "manifest_raw_sha256": manifest_hash},
            )
            revision = f.state()["revision"]
            payload = {
                "schema": 1,
                **a,
                "manifest_raw_sha256": manifest_hash,
                "first_frame": 1,
                "last_frame": 2,
                "asset": {"id": "chair", "version": 1, "sha256": h},
                "severity": "major",
                "note": "Check contact across these frames",
            }
            result = ed.scoped_note(f.db, f.artifacts, payload)
            self.assertEqual(result["shot_relative_range"], [1, 2])
            self.assertEqual(result["end_seconds"], 2 / 24)
            self.assertFalse(result["ledger_mutated"])
            self.assertEqual(shot_review.status(f.db)["revision"], revision)
            wrong = payload | {"asset": {"id": "chair", "version": 2, "sha256": h}}
            with self.assertRaises(ValueError):
                ed.scoped_note(f.db, f.artifacts, wrong)
            (f.artifacts / "chair.glb").write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                ed.scoped_note(f.db, f.artifacts, payload)
        finally:
            f.tearDown()


if __name__ == "__main__":
    unittest.main()
