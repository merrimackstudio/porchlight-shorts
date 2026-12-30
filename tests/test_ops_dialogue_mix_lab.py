import hashlib
import json
import math
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from porchlight.ops.dialogue_mix_lab import MixError, validate_and_mix

FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")
SR = 48000


def fixture(path, n, amp=0.2, kind="test-tone", ch=1):
    # Synthetic measurement fixture only, not music or a real speech naturalness test.
    rnd = random.Random(22)
    with wave.open(str(path), "wb") as f:
        f.setparams((ch, 2, SR, n, "NONE", "not compressed"))
        if kind == "noise":
            seq = (int(rnd.uniform(-amp, amp) * 32767) for i in range(n))
        elif kind == "clipped":
            seq = (32767 if i % 2 else -32768 for i in range(n))
        else:
            seq = (
                int(
                    amp
                    * 32767
                    * math.sin(2 * math.pi * 440 * i / SR)
                    * (0.8 + 0.2 * math.sin(2 * math.pi * 4 * i / SR))
                )
                for i in range(n)
            )
        data = bytearray()
        for value in seq:
            data.extend(struct.pack("<" + "h" * ch, *([value] * ch)))
        f.writeframes(data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def entry(
    base,
    filename,
    cue,
    start,
    end,
    kind="original_speech",
    amp=0.2,
    voice="voice-a",
    speaker="a",
    fixture_kind="test-tone",
):
    sha = fixture(base / filename, end - start, amp, fixture_kind)
    row = dict(
        cue_id=cue,
        path=filename,
        sha256=sha,
        start_sample=start,
        end_sample=end,
        kind=kind,
        approved=True,
        approval_ref="synthetic-test-only",
        rights_ref="generated-local-test-fixture",
    )
    if kind == "original_speech":
        row.update(speaker_id=speaker, voice_id=voice)
    return row


@unittest.skipUnless(FFMPEG, "local FFmpeg/ffprobe required")
class DialogueMixTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.m = dict(
            version="test-v1",
            sample_rate=SR,
            channels=1,
            duration_samples=SR * 4,
            dialogue=[
                entry(self.base, "a.wav", "a", 0, SR),
                entry(self.base, "b.wav", "b", SR * 2, SR * 3, amp=0.1, voice="voice-b", speaker="b"),
            ],
            foley=[
                entry(
                    self.base,
                    "fx.wav",
                    "fx",
                    0,
                    SR * 4,
                    kind="original_foley",
                    amp=0.2,
                    fixture_kind="noise",
                )
            ],
            intentional_gaps=[
                dict(start_sample=SR, end_sample=2 * SR, reason="comedic pause"),
                dict(start_sample=SR * 3, end_sample=SR * 4, reason="reaction hold"),
            ],
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_mix_sample_rate_loudness_peak_duck_and_gaps(self):
        expected = (self.base / "a.wav").read_bytes()
        result = validate_and_mix(self.m, self.base, self.base / "out")
        r = result["report"]
        self.assertEqual(r["state"], "ready_for_human_review", r["issues"])
        self.assertEqual(r["probe"], {"sample_rate": SR, "channels": 1, "duration_samples": SR * 4})
        self.assertGreater(r["dialogue_to_foley_db"], 12)
        self.assertTrue(all(x["intentional"] for x in r["gaps"]))
        self.assertLessEqual(r["measured_after"]["loudnorm"]["input_tp"], -0.95)
        self.assertLessEqual(abs(r["measured_after"]["loudnorm"]["input_i"] + 16), 1)
        self.assertIsNotNone(r["measured_after"]["ebur128"]["integrated_lufs"])
        self.assertIsNotNone(r["measured_after"]["astats"]["rms_dbfs"])
        self.assertFalse(r["publication_authorized"])
        self.assertFalse(r["naturalness_verified"])
        self.assertEqual(expected, (self.base / "a.wav").read_bytes())
        self.assertEqual(
            r["review_mix_sha256"],
            hashlib.sha256((Path(result["path"]) / "review_mix.wav").read_bytes()).hexdigest(),
        )
        with self.assertRaisesRegex(MixError, "already exists"):
            validate_and_mix(self.m, self.base, self.base / "out")

    def test_hash_and_missing_rights(self):
        self.m["dialogue"][0]["sha256"] = "b" * 64
        with self.assertRaisesRegex(MixError, "SHA-256"):
            validate_and_mix(self.m, self.base, self.base / "out")
        self.m["dialogue"][0]["sha256"] = hashlib.sha256((self.base / "a.wav").read_bytes()).hexdigest()
        self.m["foley"][0]["rights_ref"] = None
        with self.assertRaisesRegex(MixError, "rights_ref"):
            validate_and_mix(self.m, self.base, self.base / "out")

    def test_wrong_timing_and_music_rejected(self):
        self.m["dialogue"][0]["end_sample"] -= 1
        with self.assertRaisesRegex(MixError, "sample count"):
            validate_and_mix(self.m, self.base, self.base / "out")
        self.m["dialogue"][0]["end_sample"] += 1
        self.m["foley"][0]["kind"] = "music"
        with self.assertRaisesRegex(MixError, "non-musical"):
            validate_and_mix(self.m, self.base, self.base / "out")

    def test_voice_consistency(self):
        self.m["dialogue"][1]["speaker_id"] = "a"
        with self.assertRaisesRegex(MixError, "inconsistent"):
            validate_and_mix(self.m, self.base, self.base / "out")

    def test_overlap_fails_closed(self):
        self.m["dialogue"][1]["start_sample"] = SR // 2
        self.m["dialogue"][1]["end_sample"] = SR + SR // 2
        with self.assertRaisesRegex(MixError, "allow_dialogue_overlap"):
            validate_and_mix(self.m, self.base, self.base / "out")

    def test_clipped_source_cannot_pass(self):
        self.m["dialogue"][0]["sha256"] = fixture(self.base / "a.wav", SR, kind="clipped")
        r = validate_and_mix(self.m, self.base, self.base / "out")["report"]
        self.assertEqual(r["state"], "blocked_review")
        self.assertIn("source_full_scale_samples", [i["issue"] for i in r["issues"]])

    def test_intentional_gap_cannot_overlap(self):
        self.m["intentional_gaps"][0]["start_sample"] = SR - 1
        with self.assertRaisesRegex(MixError, "overlaps"):
            validate_and_mix(self.m, self.base, self.base / "out")

    def test_cli(self):
        target = self.base / "manifest.json"
        target.write_text(json.dumps(self.m))
        r = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "porchlight.ops.dialogue_mix_lab",
                str(target),
                "--output",
                str(self.base / "out"),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("report", json.loads(r.stdout))


if __name__ == "__main__":
    unittest.main()
