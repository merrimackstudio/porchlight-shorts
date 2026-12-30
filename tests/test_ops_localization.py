import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from porchlight.ops.localization import (
    LocalizationError,
    content_key,
    prepare,
    render_srt,
    sample,
    stage,
    timecode,
)


class LocalizationTests(unittest.TestCase):
    def setUp(self):
        self.source, self.translation = sample("original")
        self.source.pop("sample_only")
        self.translation["operator_approved"] = True
        self.translation["approval_ref"] = "test-operator-review"

    def test_timing_and_utf8(self):
        report = prepare(self.source, self.translation)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["state"], "staged_for_human_review")
        actual = [(r["start_ms"], r["end_ms"]) for r in report["cues"]]
        self.assertEqual(actual, [(r["start_ms"], r["end_ms"]) for r in self.source["cues"]])
        srt = render_srt(report).decode("utf-8")
        self.assertIn("00:00:03,800 --> 00:00:07,100", srt)
        self.assertIn("¿Acepta monedas?", srt)
        self.assertIn("mío.", srt)
        self.assertEqual(timecode(3600123), "01:00:00,123")
        self.assertFalse(report["language_quality_verified"])
        self.assertFalse(report["dubbing_generated"])
        self.assertFalse(report["publication_authorized"])

    def test_source_immutable(self):
        before = deepcopy(self.source)
        prepare(self.source, self.translation)
        self.assertEqual(self.source, before)
        self.source["cues"][0]["text"] = "Different words"
        with self.assertRaisesRegex(LocalizationError, "source_content_key"):
            prepare(self.source, self.translation)

    def test_no_missing_duplicate_or_reordered_cues(self):
        for kind in ("missing", "duplicate", "reorder"):
            t = deepcopy(self.translation)
            if kind == "missing":
                t["cues"].pop()
            elif kind == "duplicate":
                t["cues"][1] = t["cues"][0]
            else:
                t["cues"].reverse()
            with self.assertRaises(LocalizationError):
                prepare(self.source, t)

    def test_does_not_change_story_timing(self):
        t = deepcopy(self.translation)
        t["cues"][0]["end_ms"] = 99
        with self.assertRaisesRegex(LocalizationError, "cannot alter"):
            prepare(self.source, t)
        self.source["cues"][1]["start_ms"] = 500
        self.translation["source_content_key"] = content_key(self.source)
        with self.assertRaisesRegex(LocalizationError, "overlapping"):
            prepare(self.source, self.translation)

    def test_speaker_consistency(self):
        for kind in ("missing", "swapped", "samevoice", "wrongcue"):
            t = deepcopy(self.translation)
            if kind == "missing":
                t["speaker_mapping"].pop("B")
            elif kind == "swapped":
                t["speaker_mapping"]["A"]["source_voice"] = "different"
            elif kind == "samevoice":
                t["speaker_mapping"]["B"]["target_voice"] = t["speaker_mapping"]["A"]["target_voice"]
            else:
                t["cues"][0]["speaker"] = "B"
            with self.assertRaises(LocalizationError):
                prepare(self.source, t)

    def test_subtitle_qa_blocks_staging(self):
        self.translation["cues"][0]["text"] = "Una palabra " * 50
        report = prepare(self.source, self.translation)
        self.assertIn("reading_speed_exceeded", report["issues"][0]["issues"])
        self.assertIn("more_than_two_lines", report["issues"][0]["issues"])
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(LocalizationError, "subtitle QA"):
                stage(self.source, self.translation, folder)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_long_word_and_markup(self):
        self.translation["cues"][0]["text"] = "á" * 43
        self.assertIn("line_too_long", prepare(self.source, self.translation)["issues"][0]["issues"])
        self.translation["cues"][0]["text"] = "<i>Texto</i>"
        with self.assertRaisesRegex(LocalizationError, "markup"):
            prepare(self.source, self.translation)

    def test_unapproved_review_only(self):
        self.translation["operator_approved"] = False
        self.translation["approval_ref"] = None
        self.assertEqual(prepare(self.source, self.translation)["state"], "review_required")
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(LocalizationError, "operator approval"):
                stage(self.source, self.translation, folder)
        self.translation["operator_approved"] = True
        with self.assertRaisesRegex(LocalizationError, "approval reference"):
            prepare(self.source, self.translation)

    def test_stage_idempotence_and_conflict(self):
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder) / "original_en.srt"
            original.write_text("English unchanged")
            one = stage(self.source, self.translation, folder)
            two = stage(self.source, self.translation, folder)
            self.assertFalse(one["idempotent"])
            self.assertTrue(two["idempotent"])
            self.assertEqual(one["path"], two["path"])
            self.assertEqual(original.read_text(), "English unchanged")
            manifest = json.loads((Path(one["path"]) / "manifest.json").read_text())
            self.assertFalse(manifest["sample_only"])
            self.assertFalse(manifest["cost_incurred"])
            self.assertEqual(manifest["state"], "staged_for_human_review")
            self.translation["version"] = "new-version"
            revised = prepare(self.source, self.translation)
            self.assertEqual(revised["localization_key"], manifest["localization_key"])
            self.assertNotEqual(
                revised["localization_version_key"], manifest["localization_version_key"]
            )
            with self.assertRaisesRegex(LocalizationError, "existing localization bundle differs"):
                stage(self.source, self.translation, folder)

    def test_version_different_text_new_asset(self):
        first = prepare(self.source, self.translation)
        self.translation["cues"][1]["text"] = "¿Recibe monedas?"
        self.translation["version"] = "demo-v2"
        second = prepare(self.source, self.translation)
        self.assertNotEqual(first["localization_key"], second["localization_key"])

    def test_sample_only_cannot_stage(self):
        s, t = sample("synthetic")
        t.update(operator_approved=True, approval_ref="fixture")
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(LocalizationError, "demonstration"):
                stage(s, t, folder)

    def test_cli_sample_and_review(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            cmd = [sys.executable, "-B", "-m", "porchlight.ops.localization"]
            for kind in ("original", "synthetic"):
                run = subprocess.run(
                    cmd + ["sample", kind, "--output", str(folder)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                result = json.loads(run.stdout)
                m = json.loads((Path(result["path"]) / "manifest.json").read_text())
                self.assertTrue(m["sample_only"])
                self.assertFalse(m["operator_approved"])
                self.assertEqual(m["issues"], [])
            sf = folder / "source.json"
            tf = folder / "translation.json"
            sf.write_text(json.dumps(self.source))
            tf.write_text(json.dumps(self.translation))
            result = subprocess.run(
                cmd + ["source-key", str(sf)], capture_output=True, text=True, check=True
            )
            self.assertEqual(
                json.loads(result.stdout)["source_content_key"], self.translation["source_content_key"]
            )
            result = subprocess.run(
                cmd + ["stage", str(sf), str(tf), "--output", str(folder)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(result.stdout)["state"], "staged_for_human_review")


if __name__ == "__main__":
    unittest.main()
