"""Media QC regression tests using real, tiny local synthetic media."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.media_qc import Config, assess, sha256


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg fixture tools unavailable"
)
class TestMediaQC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="plotroar-qc-")
        cls.root = Path(cls.tmp.name)
        cls.valid = cls.make_video(
            "valid", "testsrc2=s=160x90:r=10", "sine=frequency=440:sample_rate=16000", 3
        )
        cls.black = cls.make_video(
            "black", "color=black:s=160x90:r=10", "sine=frequency=440:sample_rate=16000", 3
        )
        cls.freeze = cls.make_video(
            "freeze", "color=red:s=160x90:r=10", "sine=frequency=440:sample_rate=16000", 3
        )
        cls.silent = cls.make_video("silent", "testsrc2=s=160x90:r=10", "anullsrc=r=16000:cl=mono", 5)
        cls.clipped = cls.make_video("clipped", "testsrc2=s=160x90:r=10", "aevalsrc=1:s=16000", 3)
        cls.noaudio = cls.make_video("noaudio", "testsrc2=s=160x90:r=10", None, 3)
        cls.short_audio = cls.make_video(
            "short-audio",
            "testsrc2=s=160x90:r=10",
            "sine=frequency=440:sample_rate=16000:duration=1",
            3,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def make_video(cls, name, video, audio, duration):
        path = cls.root / f"{name}.mkv"
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-f",
            "lavfi",
            "-i",
            video,
        ]
        if audio is not None:
            cmd += ["-f", "lavfi", "-i", audio, "-c:a", "pcm_f32le"]
        cmd += ["-t", str(duration), "-c:v", "mpeg4", "-threads", "1", "-pix_fmt", "yuv420p", str(path)]
        subprocess.run(cmd, check=True, capture_output=True, timeout=30)
        return path

    def config(self, **kwargs):
        return Config(expected_size=(160, 90), **kwargs)

    def write_ass(self, name, body):
        path = self.root / (name + ".ass")
        path.write_text(
            "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            + body,
            encoding="utf-8",
        )
        return path

    def make_collision_report(self, path=None, **modifications):
        audit = self.root / "raw-evidence.json"
        audit.write_text('{"test_fixture":true,"crossings":0}', encoding="utf-8")
        source = self.root / "source-fixture.txt"
        source.write_text("synthetic fixture source", encoding="utf-8")
        data = {
            "schema": "plotroar-collision-evidence-v1",
            "video_sha256": sha256(self.valid),
            "source_sha256": sha256(source),
            "checker": "fixture/1",
            "scope": "Test fixture declaration; no geometry claimed",
            "frames_checked": 30,
            "unexpected_crossings": 0,
            "evidence": [
                {"path": audit.name, "sha256": sha256(audit)},
                {"path": source.name, "sha256": sha256(source)},
            ],
        }
        data.update(modifications)
        path = path or self.root / "collision.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def check(self, result, name, state):
        self.assertEqual(result["checks"][name]["status"], state, result["checks"][name])

    def test_good_media_decode_duration_frames(self):
        result = assess(self.valid, config=self.config(expected_frames=30, expected_duration=3.0))
        for name in (
            "media_asset",
            "full_decode",
            "frame_count",
            "duration",
            "frame_size",
            "black_frames",
            "frozen_frames",
            "audio_stream",
            "audio_levels",
            "audio_silence",
            "audio_video_alignment",
        ):
            self.check(result, name, "PASS")
        self.assertEqual(result["metadata"]["decoded_frame_count"], 30)
        self.assertEqual(result["metadata"]["exact_duration"], "3")
        self.assertFalse(result["release_authorized"])
        # No optional evidence is silently passed.
        self.check(result, "caption_timing", "WARN")
        self.check(result, "collision_provenance", "WARN")
        self.assertEqual(result["status"], "WARN")

    def test_pass_with_static_anchors_and_fixture_provenance(self):
        ass = self.write_ass(
            "valid", r"Dialogue: 0,0:00:00.10,0:00:01.10,Default,,0,0,0,,{\pos(450,1050)}Caption"
        )
        report = self.make_collision_report()
        result = assess(
            self.valid,
            captions=ass,
            collision_report=report,
            config=self.config(
                expected_duration=3.0,
                expected_frames=30,
                require_captions=True,
                require_collision_report=True,
            ),
        )
        self.check(result, "caption_timing", "PASS")
        self.check(result, "caption_safe_zone", "PASS")
        self.check(result, "collision_provenance", "PASS")
        self.assertEqual(result["status"], "PASS")

    def test_negative_black_and_freeze(self):
        result = assess(self.black, config=self.config())
        self.check(result, "black_frames", "FAIL")
        self.check(result, "frozen_frames", "FAIL")
        result = assess(self.freeze, config=self.config())
        self.check(result, "black_frames", "PASS")
        self.check(result, "frozen_frames", "FAIL")

    def test_negative_silence_and_clipping(self):
        result = assess(self.silent, config=self.config())
        self.check(result, "audio_levels", "FAIL")
        self.check(result, "audio_silence", "FAIL")
        result = assess(self.clipped, config=self.config())
        self.check(result, "audio_levels", "FAIL")

    def test_short_audio_extent(self):
        result = assess(self.short_audio, config=self.config())
        self.check(result, "audio_video_alignment", "FAIL")
        self.check(result, "full_decode", "PASS")

    def test_no_audio_and_invalid_media(self):
        result = assess(self.noaudio, config=self.config())
        self.check(result, "audio_stream", "FAIL")
        self.check(result, "audio_silence", "FAIL")
        missing = assess(self.root / "missing.mp4", config=self.config())
        self.check(missing, "media_asset", "FAIL")
        self.check(missing, "full_decode", "FAIL")
        broken = self.root / "broken.mp4"
        broken.write_bytes(b"not a valid container")
        result = assess(broken, config=self.config())
        self.check(result, "full_decode", "FAIL")

    def test_wrong_frame_count_duration_size(self):
        result = assess(
            self.valid,
            config=Config(expected_frames=31, expected_duration=4, expected_size=(1080, 1920)),
        )
        for name in ("frame_count", "duration", "frame_size"):
            self.check(result, name, "FAIL")

    def test_srt_timing_valid_invalid_and_unmeasurable_safe_zone(self):
        srt = self.root / "captions.srt"
        srt.write_text(
            "1\n00:00:00,100 --> 00:00:01,500\nWelcome\n\n2\n00:00:01,500 --> 00:00:02,900\nHome\n",
            encoding="utf-8",
        )
        result = assess(self.valid, captions=srt, config=self.config())
        self.check(result, "caption_timing", "PASS")
        self.check(result, "caption_safe_zone", "WARN")
        srt.write_text("1\n00:00:02,100 --> 00:00:05,500\nOut of bounds\n", encoding="utf-8")
        result = assess(self.valid, captions=srt, config=self.config())
        self.check(result, "caption_timing", "FAIL")
        srt.write_text("this is malformed", encoding="utf-8")
        result = assess(self.valid, captions=srt, config=self.config())
        self.check(result, "caption_timing", "FAIL")

    def test_ass_anchor_outside_and_dynamic(self):
        bad = self.write_ass(
            "bad", r"Dialogue: 0,0:00:00.10,0:00:01.10,Default,,0,0,0,,{\pos(1040,1800)}Obscured"
        )
        result = assess(self.valid, captions=bad, config=self.config())
        self.check(result, "caption_safe_zone", "FAIL")
        self.assertEqual(result["checks"]["caption_safe_zone"]["out_of_zone_cue_indices"], [1])
        dynamic = self.write_ass(
            "dynamic",
            r"Dialogue: 0,0:00:00.10,0:00:01.10,Default,,0,0,0,,{\move(450,1000,500,1100)}Dynamic",
        )
        result = assess(self.valid, captions=dynamic, config=self.config())
        self.check(result, "caption_safe_zone", "WARN")

    def test_missing_and_bad_collision_evidence(self):
        result = assess(
            self.valid, config=self.config(require_captions=True, require_collision_report=True)
        )
        self.check(result, "caption_timing", "FAIL")
        self.check(result, "collision_provenance", "FAIL")
        result = assess(
            self.valid,
            captions=self.root / "missing.srt",
            collision_report=self.root / "missing.json",
            config=self.config(),
        )
        self.check(result, "caption_timing", "FAIL")
        self.check(result, "collision_provenance", "FAIL")
        result = assess(
            self.valid,
            collision_report=self.make_collision_report(video_sha256="0" * 64),
            config=self.config(),
        )
        self.check(result, "collision_provenance", "FAIL")
        result = assess(
            self.valid,
            collision_report=self.make_collision_report(unexpected_crossings=2),
            config=self.config(),
        )
        self.check(result, "collision_provenance", "FAIL")
        result = assess(
            self.valid,
            collision_report=self.make_collision_report(frames_checked=29),
            config=self.config(),
        )
        self.check(result, "collision_provenance", "FAIL")
        report = self.make_collision_report()
        (self.root / "raw-evidence.json").write_text("tampered", encoding="utf-8")
        result = assess(self.valid, collision_report=report, config=self.config())
        self.check(result, "collision_provenance", "FAIL")

    def test_optional_reference_missing_fails_and_capability_is_truthful(self):
        result = assess(self.valid, reference=self.root / "missing-reference.mp4", config=self.config())
        self.check(result, "reference_vmaf", "FAIL")
        result = assess(self.valid, reference=self.valid, config=self.config())
        ff = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=True
        )
        if "libvmaf" not in ff.stdout:
            self.check(result, "reference_vmaf", "WARN")
            self.assertNotIn("score", result["checks"]["reference_vmaf"])
        else:
            self.check(result, "reference_vmaf", "PASS")

    def test_module_cli_exit_and_report(self):
        out = self.root / "cli.json"
        cmd = [
            sys.executable,
            "-m",
            "porchlight.ops.media_qc",
            str(self.valid),
            "--size",
            "160",
            "90",
            "--expected-frames",
            "30",
            "--expected-duration",
            "3",
            "--output",
            str(out),
        ]
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), json.loads(out.read_text()))
        proc = subprocess.run(
            cmd + ["--fail-on-warn"], check=False, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(proc.returncode, 1)
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "porchlight.ops.media_qc",
                str(self.valid),
                "--expected-frames",
                "31",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
