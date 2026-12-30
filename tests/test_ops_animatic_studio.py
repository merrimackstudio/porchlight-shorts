"""Real local still/playblast storyboard proofs using synthetic generated footage."""

import copy
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageStat

from porchlight.editorial_interop import shot_plan
from porchlight.ops import animatic_studio as a


class AnimaticTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.red = self.root / "red.png"
        self.blue = self.root / "blue.png"
        self.pose = self.root / "pose.png"
        Image.new("RGB", (180, 320), (240, 0, 0)).save(self.red)
        Image.new("RGB", (180, 320), (0, 0, 240)).save(self.blue)
        Image.new("RGB", (180, 320), (100, 100, 100)).save(self.pose)

        def ref(path, kind="still", **kw):
            return dict(
                kind=kind,
                path=path.name,
                sha256=a.file_sha(path),
                approval_ref="synthetic-fixture",
                **kw,
            )

        self.script = {
            "schema": 1,
            "project_id": "sample",
            "fps": 24,
            "width": 180,
            "height": 320,
            "declared_total_frames": 16,
            "beats": [
                {
                    "beat_id": "b1",
                    "summary": "Original setup",
                    "duration_frames": 10,
                    "shots": [
                        {
                            "shot_id": "a",
                            "duration_frames": 6,
                            "intent": "Wide setup",
                            "pose_refs": [
                                {
                                    "path": self.pose.name,
                                    "sha256": a.file_sha(self.pose),
                                    "approval_ref": "synthetic-fixture",
                                    "label": "rough board pose",
                                }
                            ],
                            "media": ref(self.red),
                        },
                        {
                            "shot_id": "b",
                            "duration_frames": 4,
                            "intent": "Reaction",
                            "pose_refs": [],
                            "media": ref(self.blue),
                        },
                    ],
                },
                {
                    "beat_id": "b2",
                    "summary": "Original reversal",
                    "duration_frames": 6,
                    "shots": [
                        {
                            "shot_id": "c",
                            "duration_frames": 6,
                            "intent": "Motion playblast",
                            "pose_refs": [],
                            "media": None,
                        }
                    ],
                },
            ],
        }
        self.ref = ref

    def tearDown(self):
        self.tmp.cleanup()

    def create_clip(self, fps=24):
        p = self.root / "playblast.mp4"
        # Distinct colored frames permit a real cut-order and source-trim check.
        frames = self.root / "sourceframes"
        frames.mkdir()
        for i, color in enumerate(
            (
                (255, 255, 0),
                (255, 0, 255),
                (0, 255, 0),
                (0, 255, 0),
                (0, 255, 0),
                (0, 255, 0),
                (0, 255, 0),
                (0, 255, 0),
                (0, 255, 255),
            )
        ):
            Image.new("RGB", (180, 320), color).save(frames / f"f_{i:03}.png")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-framerate",
                str(fps),
                "-start_number",
                "0",
                "-i",
                str(frames / "f_%03d.png"),
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-pix_fmt",
                "yuv420p",
                "-video_track_timescale",
                "24000",
                str(p),
            ],
            check=True,
        )
        self.script["beats"][1]["shots"][0]["media"] = self.ref(
            p, kind="playblast", source_start_frame=2
        )
        return p

    def test_exact_beat_ranges_and_editorial_interop(self):
        cut = a.make_cut(self.script)
        self.assertEqual(cut["frames"], 16)
        self.assertEqual(
            [(c["start_frame"], c["end_frame"]) for c in cut["clips"]], [(0, 6), (6, 10), (10, 16)]
        )
        fps, total, shots = shot_plan(cut["shot_plan"])
        self.assertEqual((fps, total, len(shots)), (24, 16, 3))
        self.assertEqual(cut["beat_ranges"]["b1"], [{"start_frame": 0, "end_frame": 10}])
        self.assertEqual(a.validate_cut(cut), cut)

    def test_reorder_exact_permutation_version_and_discontinuous_beat(self):
        cut = a.make_cut(self.script)
        child = a.reorder_cut(
            cut, ["a", "c", "b"], parent_sha=a.manifest_sha(cut), edit_note="Original recut"
        )
        self.assertEqual(child["version"], 2)
        self.assertEqual(child["parent_manifest_sha256"], a.manifest_sha(cut))
        self.assertEqual(child["frames"], 16)
        self.assertEqual(child["script_sha256"], cut["script_sha256"])
        self.assertEqual(
            [(c["shot_id"], c["start_frame"], c["end_frame"]) for c in child["clips"]],
            [("a", 0, 6), ("c", 6, 12), ("b", 12, 16)],
        )
        self.assertEqual(
            child["beat_ranges"]["b1"],
            [{"start_frame": 0, "end_frame": 6}, {"start_frame": 12, "end_frame": 16}],
        )
        self.assertEqual(cut["cut_order"], ["a", "b", "c"])
        for bad in (["a", "a", "b"], ["a", "b"], ["a", "b", "d"]):
            with self.assertRaises(a.AnimaticError):
                a.reorder_cut(cut, bad, parent_sha=a.manifest_sha(cut), edit_note="bad")
        with self.assertRaises(a.AnimaticError):
            a.reorder_cut(cut, ["a", "b", "c"], parent_sha="0" * 64, edit_note="bad")

    def test_reject_timing_mutations(self):
        bad = copy.deepcopy(self.script)
        bad["beats"][0]["shots"][0]["duration_frames"] = 7
        with self.assertRaises(a.AnimaticError):
            a.make_cut(bad)
        cut = a.make_cut(self.script)
        cut["clips"][0]["end_frame"] = 7
        with self.assertRaises(a.AnimaticError):
            a.validate_cut(cut)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_actual_render_exact_trim_and_reordered_cut(self):
        self.create_clip()
        base = a.make_cut(self.script)
        parent = a.manifest_sha(base)
        child = a.reorder_cut(base, ["c", "a", "b"], parent_sha=parent, edit_note="Reordered")
        report = a.render(child, self.root, self.root / "review")
        self.assertEqual(report["decode"]["frames"], 16)
        self.assertEqual(report["decode"]["fps"], 24)
        self.assertEqual(report["audio"], "silent_private_review")
        self.assertFalse(report["publish_attempted"])
        self.assertEqual(report["verified_media"][0]["source_start_frame"], 2)
        self.assertEqual(report["verified_media"][0]["source_end_frame"], 8)
        self.assertEqual(report["verified_media"][1]["intentional_held_frames"], 6)
        self.assertEqual(len(report["verified_media"][1]["verified_pose_refs"]), 1)
        movie = self.root / "review" / report["filename"]
        # Inspect actual decoded frame colors at shot boundaries and in held stills.
        for frame, channel in [(0, 1), (5, 1), (6, 0), (11, 0), (12, 2), (15, 2)]:
            raw = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(movie),
                    "-vf",
                    f"select=eq(n\\,{frame})",
                    "-frames:v",
                    "1",
                    "-fps_mode",
                    "passthrough",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-threads",
                    "1",
                    "-",
                ]
            )
            avg = ImageStat.Stat(Image.frombytes("RGB", (180, 320), raw)).mean
            self.assertGreater(avg[channel], 170)
            self.assertLess(max(c for i, c in enumerate(avg) if i != channel), 40)
        with self.assertRaises(a.AnimaticError):
            a.render(child, self.root, self.root / "review")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_wrong_fps_and_missing_board_are_refused(self):
        cut = a.make_cut(self.script)
        with self.assertRaises(a.AnimaticError):
            a.render(cut, self.root, self.root / "missing")
        self.assertFalse((self.root / "missing").exists())
        self.create_clip(fps=30)
        with self.assertRaises(a.AnimaticError):
            a.render(a.make_cut(self.script), self.root, self.root / "fps")
        self.assertFalse((self.root / "fps").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_source_hash_pose_hash_and_trim(self):
        self.create_clip()
        cut = a.make_cut(self.script)
        self.pose.write_bytes(b"changed")
        with self.assertRaises(a.AnimaticError):
            a.render(cut, self.root, self.root / "bad")
        Image.new("RGB", (180, 320), (100, 100, 100)).save(self.pose)
        self.script["beats"][1]["shots"][0]["media"]["source_start_frame"] = 4
        with self.assertRaises(a.AnimaticError):
            a.render(a.make_cut(self.script), self.root, self.root / "trim")

    def test_paths_refuse_traversal_and_symlink(self):
        self.script["beats"][0]["shots"][0]["media"]["path"] = "../outside.png"
        with self.assertRaises(a.AnimaticError):
            a.make_cut(self.script)
        link = self.root / "link.png"
        link.symlink_to(self.red)
        with self.assertRaises(a.AnimaticError):
            a.local_path(self.root, link.name)

    def test_cli_plan_and_reorder(self):
        src = self.root / "script.json"
        src.write_text(json.dumps(self.script))
        cut = self.root / "cut.json"
        self.assertEqual(a.cli(["plan", "--script", str(src), "--output", str(cut)]), 0)
        data = json.loads(cut.read_text())
        order = self.root / "order.json"
        order.write_text(json.dumps(["b", "c", "a"]))
        result = self.root / "child.json"
        self.assertEqual(
            a.cli(
                [
                    "reorder",
                    "--cut",
                    str(cut),
                    "--parent-sha256",
                    a.manifest_sha(data),
                    "--ordering",
                    str(order),
                    "--edit-note",
                    "test",
                    "--output",
                    str(result),
                ]
            ),
            0,
        )
        self.assertEqual(json.loads(result.read_text())["version"], 2)

    @unittest.skipUnless(
        importlib.util.find_spec("opentimelineio") is not None, "Optional native OTIO not installed"
    )
    def test_real_native_otio_exact_interchange(self):
        self.create_clip()
        cut = a.make_cut(self.script)
        report = a.render(cut, self.root, self.root / "otio", otio_requested=True)
        self.assertEqual(report["otio"]["status"], "native_otio_roundtrip_verified")
        self.assertTrue((self.root / "otio/animatic.otio").is_file())


if __name__ == "__main__":
    unittest.main()
