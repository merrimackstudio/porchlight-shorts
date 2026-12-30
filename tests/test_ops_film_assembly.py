"""Real synthetic local PNG and FFmpeg assembly; no production assets or audio."""

import copy
import hashlib
import json
import shutil
import struct
import tempfile
import unittest
import wave
import zlib
from pathlib import Path

from porchlight.ops import film_assembly as fa
from porchlight.ops.controller import content_sha, file_sha


def png(path, rgb, width=16, height=16):
    def chunk(name, payload):
        return (
            struct.pack(">I", len(payload))
            + name
            + payload
            + struct.pack(">I", zlib.crc32(name + payload) & 0xFFFFFFFF)
        )

    data = b"\x89PNG\r\n\x1a\n"
    data += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress((b"\0" + bytes(rgb) * width) * height))
    data += chunk(b"IEND", b"")
    path.write_bytes(data)


class TestAssembly(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "source.blend"
        self.source.write_bytes(b"synthetic source bytes, never executed")
        sha = file_sha(self.source)
        self.settings = dict(
            blender="4.0.2",
            engine="CYCLES",
            width=16,
            height=16,
            resolution_percent=100,
            fps=24,
            fps_base=1.0,
            frame_start=1,
            frame_end=4,
            frame_step=1,
            format="PNG",
            color_mode="RGB",
            color_depth="8",
            view_transform="Standard",
            camera="Camera",
            cycles_device="CPU",
            samples=1,
        )
        self.manifest = {
            "schema": 1,
            "job_id": "synthetic-job",
            "input_sha256": sha,
            "settings": self.settings,
            "segments": [
                {"worker": "vps", "start": 1, "end": 2},
                {"worker": "cloud", "start": 3, "end": 4},
            ],
        }
        self.write("manifest.json", self.manifest)
        self.plan = dict(
            schema=1,
            timeline_id="synthetic-review",
            fps=24,
            width=16,
            height=16,
            frame_count=4,
            segments=[],
        )
        colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
        for i, (start, end) in enumerate(((1, 2), (3, 4))):
            folder = self.root / f"segment{i}"
            folder.mkdir()
            outputs = []
            for n in range(start, end + 1):
                file = folder / f"frame_{n:04d}.png"
                png(file, colors[n - 1])
                outputs.append(
                    {
                        "frame": n,
                        "name": file.name,
                        "bytes": file.stat().st_size,
                        "sha256": file_sha(file),
                    }
                )
            receipt = dict(
                schema=1,
                job_id=self.manifest["job_id"],
                manifest_sha256=content_sha(self.manifest),
                input_sha256=sha,
                settings=self.settings,
                frame_start=start,
                frame_end=end,
                frames_present=2,
                outputs=list(reversed(outputs)),
            )
            if i == 0:
                receipt.update(
                    state="validated",
                    host="example-native-host",
                    worker="vps",
                    ffprobe={"codec_name": "png", "width": 16, "height": 16, "nb_read_frames": "2"},
                )
                kind = "native_worker_receipt"
            else:
                receipt.update(state="operator_reconciled", operator_evidence="reviewed-local-example")
                kind = "operator_reconciled_segment"
            receiptname = f"receipt{i}.json"
            self.write(receiptname, receipt)
            self.plan["segments"].append(
                dict(
                    provenance=kind,
                    manifest="manifest.json",
                    manifest_sha256=content_sha(self.manifest),
                    source="source.blend",
                    source_sha256=sha,
                    receipt=receiptname,
                    receipt_sha256=content_sha(receipt),
                    artifact_dir=folder.name,
                    frame_start=start,
                    frame_end=end,
                    global_start=start,
                    global_end=end,
                )
            )

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, obj):
        (self.root / name).write_text(json.dumps(obj))

    def produce_audio(self, count):
        path = self.root / "original.wav"
        with wave.open(str(path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(48000)
            # Synthetic quiet silence, no music.
            audio.writeframes(b"\0\0" * count)
        self.plan["audio"] = dict(
            path=path.name,
            bytes=path.stat().st_size,
            sha256=file_sha(path),
            kind="approved_original_mix",
            approval_ref="synthetic-fixture-approval",
        )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_real_assembly_exact_pixels_and_timeline(self):
        result = fa.assemble(self.plan, self.root, self.root / "result")
        self.assertEqual(result["frame_count"], 4)
        self.assertEqual(result["master"]["decoded_frames"], 4)
        self.assertEqual(result["preview"]["decoded_frames"], 4)
        self.assertTrue(result["master"]["pixel_exact"])
        self.assertFalse(result["preview"]["pixel_exact"])
        self.assertEqual(result["master"]["audio_streams"], 0)
        self.assertEqual(result["segments"][0]["provenance"]["kind"], "native_worker_receipt")
        self.assertEqual(result["segments"][1]["provenance"]["kind"], "operator_reconciled_segment")
        self.assertNotIn("declared_worker", result["segments"][1]["provenance"])
        expected = [
            hashlib.sha256(bytes(c) * 16 * 16).hexdigest()
            for c in [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
        ]
        self.assertEqual(result["decoded_rgb_sha256"], expected)
        self.assertTrue((self.root / "result" / "assembly-receipt.json").exists())
        self.assertFalse(result["publication_attempted"])
        with self.assertRaises(fa.AssemblyError):
            fa.assemble(self.plan, self.root, self.root / "result")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_exact_approved_audio(self):
        self.produce_audio(8000)
        with self.assertRaises(fa.AssemblyError):
            fa.assemble(self.plan, self.root, self.root / "no-approval")
        self.assertFalse((self.root / "no-approval").exists())
        result = fa.assemble(self.plan, self.root, self.root / "with-audio", allow_approved_audio=True)
        self.assertEqual(result["master"]["audio_streams"], 1)
        self.assertEqual(result["preview"]["audio_streams"], 1)
        self.assertEqual(result["audio"]["sample_frames"], 8000)

    def test_audio_length_mismatch(self):
        self.produce_audio(7999)
        with self.assertRaises(fa.AssemblyError):
            fa.assemble(self.plan, self.root, self.root / "bad-audio", allow_approved_audio=True)
        self.assertFalse((self.root / "bad-audio").exists())

    def test_gap_overlap_and_duplicate_source(self):
        for start in (2, 4):
            plan = copy.deepcopy(self.plan)
            plan["segments"][1]["global_start"] = start
            with self.assertRaises(fa.AssemblyError):
                fa.verify_plan(plan)
        plan = copy.deepcopy(self.plan)
        plan["segments"][1]["frame_start"] = 2
        plan["segments"][1]["frame_end"] = 3
        with self.assertRaises(fa.AssemblyError):
            fa.verify_plan(plan)

    def test_corrupt_frame_crc_even_if_manifested_hash_updated(self):
        path = self.root / "segment0/frame_0001.png"
        data = bytearray(path.read_bytes())
        data[-1] ^= 1
        path.write_bytes(data)
        receipt = json.loads((self.root / "receipt0.json").read_text())
        rec = next(x for x in receipt["outputs"] if x["frame"] == 1)
        rec["sha256"] = file_sha(path)
        self.write("receipt0.json", receipt)
        self.plan["segments"][0]["receipt_sha256"] = content_sha(receipt)
        with self.assertRaises(ValueError):
            fa.assemble(self.plan, self.root, self.root / "wrong")
        self.assertFalse((self.root / "wrong").exists())

    def test_hash_and_source_mutation(self):
        self.source.write_bytes(b"changed")
        with self.assertRaises(fa.AssemblyError):
            fa.assemble(self.plan, self.root, self.root / "wrong")
        self.assertFalse((self.root / "wrong").exists())

    def test_native_identity_and_operator_claims(self):
        receipt = json.loads((self.root / "receipt1.json").read_text())
        receipt["worker"] = "cloud"
        self.write("receipt1.json", receipt)
        self.plan["segments"][1]["receipt_sha256"] = content_sha(receipt)
        with self.assertRaises(fa.AssemblyError):
            fa.assemble(self.plan, self.root, self.root / "wrong")

    def test_path_traversal_and_symlink_refused(self):
        self.plan["segments"][0]["source"] = "../source.blend"
        with self.assertRaises(fa.AssemblyError):
            fa.assemble(self.plan, self.root, self.root / "wrong")
        symlink = self.root / "link.blend"
        symlink.symlink_to(self.source)
        self.plan["segments"][0]["source"] = "link.blend"
        with self.assertRaises(fa.AssemblyError):
            fa.assemble(self.plan, self.root, self.root / "wrong")

    def test_cli_uses_actual_plan(self):
        self.write("assembly.json", self.plan)
        result = fa.cli(
            [
                "--plan",
                str(self.root / "assembly.json"),
                "--input-root",
                str(self.root),
                "--output-dir",
                str(self.root / "cli"),
            ]
        )
        self.assertEqual(result, 0)
        self.assertTrue((self.root / "cli/master.mkv").exists())


if __name__ == "__main__":
    unittest.main()
