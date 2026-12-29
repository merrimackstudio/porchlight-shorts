"""Synthetic-only tests for editorial import and interoperability."""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from porchlight.editorial_interop import (
    compare,
    detected_csv,
    export_otio,
    lip_manifest,
    matches,
    rhubarb,
    shot_plan,
)


def cues():
    return {
        "metadata": {"duration": 1.0, "soundFile": "generic.wav"},
        "mouthCues": [
            {"start": 0.0, "end": 0.2, "value": "X"},
            {"start": 0.2, "end": 0.5, "value": "A"},
            {"start": 0.5, "end": 0.55, "value": "B"},
            {"start": 0.7, "end": 1.0, "value": "G"},
        ],
    }


def manifest():
    return {
        "fps": 20,
        "frames": 60,
        "roles": ["cashier", "visitor"],
        "tracks": [
            {
                "role": "cashier",
                "file": "cue.json",
                "offset_seconds": 1.0,
                "speaking_windows": [[1.25, 1.8]],
            }
        ],
    }


def plan():
    return {
        "fps": 24,
        "frames": 120,
        "shots": [
            {"id": "first", "start_frame": 0, "end_frame": 36},
            {"id": "second", "start_frame": 36, "end_frame": 72},
            {"id": "last", "start_frame": 72, "end_frame": 120},
        ],
    }


def write_detect(path, starts=(1, 38, 73, 100), ends=(37, 72, 99, 120)):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Timecode List:", "00:00:01.542"])
        writer.writerow(["Scene Number", "Start Frame", "End Frame"])
        for i, (a, b) in enumerate(zip(starts, ends, strict=True), 1):
            writer.writerow([i, a, b])


class EditorialInteropTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)
        (self.dir / "cue.json").write_text(json.dumps(cues()))
        self.csv = self.dir / "cuts.csv"
        write_detect(self.csv)

    def test_rhubarb_validation(self):
        duration, data = rhubarb(cues())
        self.assertEqual(duration, 1)
        self.assertEqual(data[-1].value, "G")
        for field, value in [("start", 0.1), ("end", 1.1), ("value", "Z"), ("start", True)]:
            bad = cues()
            bad["mouthCues"][1][field] = value
            with self.assertRaises(ValueError):
                rhubarb(bad)
        bad = cues()
        bad["metadata"]["duration"] = float("nan")
        with self.assertRaises(ValueError):
            rhubarb(bad)

    def test_role_mask_offset_and_silence(self):
        result = lip_manifest(manifest(), self.dir)
        self.assertEqual(result["visemes"], list("ABCDEFGHX"))
        active = result["role_weights"]["cashier"]
        other = result["role_weights"]["visitor"]
        self.assertEqual(len(active), 60)
        self.assertEqual(active[24][-1], 1.0)  # Before mask.
        self.assertEqual(active[25][0], 1.0)
        self.assertEqual(active[30][1], 1.0)
        self.assertEqual(active[32][-1], 1.0)  # Uncovered gap.
        self.assertEqual(active[35][6], 1.0)
        self.assertEqual(active[36][-1], 1.0)  # After mask.
        self.assertTrue(all(frame[-1] == 1 for frame in other))
        for frame in active:
            self.assertAlmostEqual(sum(frame), 1.0)
            self.assertTrue(all(0 <= x <= 1 for x in frame))

    def test_partial_frame_preserves_rest(self):
        m = manifest()
        m["tracks"][0]["speaking_windows"] = [[1.275, 1.8]]
        result = lip_manifest(m, self.dir)
        first = result["role_weights"]["cashier"][25]
        self.assertAlmostEqual(first[0], 0.5)
        self.assertAlmostEqual(first[-1], 0.5)

    def test_no_narrator_or_overlapping_role(self):
        m = manifest()
        m["roles"].append("narrator")
        with self.assertRaises(ValueError):
            lip_manifest(m, self.dir)
        m = manifest()
        m["tracks"] *= 2
        with self.assertRaises(ValueError):
            lip_manifest(m, self.dir)
        m = manifest()
        m["tracks"][0]["role"] = "narrator"
        with self.assertRaises(ValueError):
            lip_manifest(m, self.dir)

    def test_invalid_windows(self):
        for bad in [[[0.9, 1.4]], [[1.2, 2.1]], [[1.4, 1.3]], [[1.2, 1.6], [1.5, 1.7]]]:
            m = manifest()
            m["tracks"][0]["speaking_windows"] = bad
            with self.assertRaises(ValueError):
                lip_manifest(m, self.dir)

    def test_cut_frames_and_tolerance(self):
        fps, total, planned = shot_plan(plan())
        observed = detected_csv(self.csv, total)
        self.assertEqual((observed[1].start, observed[-1].end), (37, 120))
        strict = compare(fps, total, planned, observed)
        self.assertEqual(strict["missing_planned"], [36])
        self.assertEqual(strict["additional_detected"], [37, 99])
        tolerant = compare(fps, total, planned, observed, 1)
        self.assertEqual(tolerant["missing_planned"], [])
        self.assertEqual(tolerant["additional_detected"], [99])
        self.assertEqual(tolerant["matched"][0]["offset_frames"], 1)

    def test_boundary_alignment_avoids_greedy_failure(self):
        self.assertEqual(matches([10, 12], [8, 10], 2), [(10, 8), (12, 10)])
        self.assertEqual(matches([10], [9, 10], 2), [(10, 10)])
        self.assertEqual(matches([10], [], 2), [])

    def test_invalid_shot_and_csv_coverage(self):
        p = plan()
        p["shots"][1]["start_frame"] = 37
        with self.assertRaises(ValueError):
            shot_plan(p)
        write_detect(self.csv, starts=(1, 38), ends=(36, 120))
        with self.assertRaises(ValueError):
            detected_csv(self.csv, 120)
        write_detect(self.csv, starts=(1, 38), ends=(37, 119))
        with self.assertRaises(ValueError):
            detected_csv(self.csv, 120)

    def test_otio_dependency_and_local_name(self):
        fps, total, planned = shot_plan(plan())
        observed = detected_csv(self.csv, total)
        with self.assertRaises(ValueError):
            export_otio(
                fps, total, planned, observed, self.dir / "cut.otio", "https://example.org/v.mp4"
            )
        with patch.dict(sys.modules, {"opentimelineio": None}):
            with self.assertRaisesRegex(RuntimeError, "Install optional"):
                export_otio(fps, total, planned, observed, self.dir / "cut.otio", "test.mp4")

    def test_otio_optional_roundtrip(self):
        try:
            import opentimelineio as otio
        except ImportError:
            self.skipTest("Optional OTIO package not installed")
        fps, total, planned = shot_plan(plan())
        observed = detected_csv(self.csv, total)
        output = self.dir / "cut.otio"
        export_otio(fps, total, planned, observed, output, "test.mp4")
        read = otio.adapters.read_from_file(str(output))
        self.assertEqual(read.duration().value, total)
        self.assertEqual(read.tracks[0][1].source_range.start_time.value, 37)

    def test_command_entry_points(self):
        path = self.dir / "plan.json"
        path.write_text(json.dumps(plan()))
        r = subprocess.run(
            [sys.executable, "-m", "porchlight.editorial_interop", "cuts", str(path), str(self.csv)],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(r.stdout)["detected_shots"], 4)
        path.write_text(json.dumps(manifest()))
        r = subprocess.run(
            [sys.executable, "-m", "porchlight.editorial_interop", "lip", str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(r.stdout)["frames"], 60)
        path.write_text("{}")
        r = subprocess.run(
            [sys.executable, "-m", "porchlight.editorial_interop", "lip", str(path)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 2)
