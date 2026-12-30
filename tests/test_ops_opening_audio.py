import shutil
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from porchlight.ops.media_qc import Config, assess, sha256
from porchlight.ops.opening_audio import QuietOverride, evaluate, measure


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
class OpeningAudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def fixture(self, name, expression, *, offset=None):
        path = self.root / f"{name}.mkv"
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x90:r=24",
        ]
        if offset is not None:
            cmd.extend(["-itsoffset", str(offset)])
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc={expression}:s=16000",
                "-t",
                "3",
                "-c:a",
                "pcm_f32le",
                "-c:v",
                "mpeg4",
                "-threads",
                "1",
                "-pix_fmt",
                "yuv420p",
                str(path),
            ]
        )
        subprocess.run(cmd, check=True, capture_output=True, timeout=30)
        return path

    def result(self, path, override=None):
        return assess(
            path,
            config=Config(expected_size=(160, 90), opening_quiet_override=override),
        )

    def test_first_video_frame(self):
        path = self.fixture("first", "0.2*sin(2*PI*440*t)")
        qc = self.result(path)
        opening = qc["checks"]["audio_opening"]
        self.assertEqual(opening["status"], "PASS")
        self.assertEqual(opening["onset_seconds"], 0)
        self.assertTrue(opening["onset_within_first_frame"])
        self.assertFalse(qc["release_authorized"])

    def test_encoded_hiss_and_transient_not_opening(self):
        path = self.fixture(
            "hiss",
            "if(lt(t\\,0.01)\\,0.3*sin(2*PI*440*t)\\,if(lt(t\\,0.5)\\,0.0001*sin(2*PI*133*t)\\,0.2*sin(2*PI*440*t)))",
        )
        opening = self.result(path)["checks"]["audio_opening"]
        self.assertEqual(opening["status"], "FAIL")
        self.assertAlmostEqual(opening["onset_seconds"], 0.5, delta=0.02)

    def test_late_stream_pts(self):
        path = self.fixture("offset", "0.2*sin(2*PI*440*t)", offset=0.3)
        opening = self.result(path)["checks"]["audio_opening"]
        self.assertEqual(opening["status"], "FAIL")
        self.assertAlmostEqual(opening["onset_seconds"], 0.3, delta=0.02)

    def test_threshold_and_first_frame(self):
        early = self.fixture("early", "if(lt(t\\,0.06)\\,0\\,0.2*sin(2*PI*440*t))")
        late = self.fixture("late", "if(lt(t\\,0.115)\\,0\\,0.2*sin(2*PI*440*t))")
        a = self.result(early)["checks"]["audio_opening"]
        b = self.result(late)["checks"]["audio_opening"]
        self.assertEqual(a["status"], "PASS")
        self.assertFalse(a["onset_within_first_frame"])
        self.assertEqual(b["status"], "FAIL")

    def test_deliberate_quiet_exact_sha(self):
        path = self.fixture("quiet", "if(lt(t\\,0.5)\\,0\\,0.2*sin(2*PI*440*t))")
        good = QuietOverride(sha256(path), "Intentional suspense hold", 0.6)
        wrong = QuietOverride("0" * 64, "Other master", 0.6)
        self.assertEqual(self.result(path, good)["checks"]["audio_opening"]["status"], "WARN")
        self.assertEqual(self.result(path, wrong)["checks"]["audio_opening"]["status"], "FAIL")

    def test_dead_air_and_clipping(self):
        path = self.fixture("pause", "if(between(t\\,0.5\\,1.6)\\,0\\,0.2*sin(2*PI*440*t))")
        dead = self.result(path)["checks"]["audio_dead_air"]
        self.assertEqual(dead["status"], "WARN")
        self.assertAlmostEqual(dead["first_10s_longest_dead_air_seconds"], 1.1, delta=0.02)
        clipped = self.fixture("clip", "1")
        qc = self.result(clipped)
        self.assertEqual(qc["checks"]["audio_levels"]["status"], "FAIL")
        self.assertGreater(qc["checks"]["audio_opening"]["resampled_full_scale_sample_count"], 0)

    def test_all_silence_cannot_be_excepted(self):
        path = self.fixture("silent", "0")
        override = QuietOverride(sha256(path), "Attempted exception", 3)
        self.assertEqual(self.result(path, override)["checks"]["audio_opening"]["status"], "FAIL")

    def test_stereo_antiphase_not_cancelled(self):
        path = self.fixture("stereo", "0.2*sin(2*PI*440*t)|-0.2*sin(2*PI*440*t)")
        metrics = measure(path, Fraction(0), Fraction(3), 2, 20)
        opening, _ = evaluate(metrics, 1 / 24, sha256(path))
        self.assertEqual(opening["status"], "PASS")
        self.assertEqual(metrics["channels"], 2)

    def test_first_ten_vs_full(self):
        p = self.root / "12s.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "aevalsrc=if(between(t\\,10.1\\,11.8)\\,0\\,0.2*sin(2*PI*440*t)):s=16000",
                "-t",
                "12",
                "-c:a",
                "pcm_f32le",
                str(p),
            ],
            check=True,
            capture_output=True,
        )
        m = measure(p, Fraction(0), Fraction(12), 1, 20)
        self.assertEqual(m["first_10s_longest_dead_air_seconds"], 0)
        self.assertAlmostEqual(m["full_longest_dead_air_seconds"], 1.7, delta=0.02)
