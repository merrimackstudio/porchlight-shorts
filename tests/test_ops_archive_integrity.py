import copy
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.archive_integrity import (
    audit,
    init_archive,
    restore,
    retention,
    snapshot,
)
from porchlight.ops.controller import Controller
from tests import test_ops_controller as fixture


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.src = self.root / "source"
        self.src.mkdir()
        self.archive = self.root / "archive"
        init_archive(self.archive)
        self.limit = 1024 * 1024
        (self.src / "a.mp4").write_bytes(b"original media fixture")
        (self.src / "b.mp4").write_bytes(b"original media fixture")
        self.spec = {
            "schema": 1,
            "source_id": "film",
            "version": "v1",
            "entries": [
                {"path": "a.mp4", "kind": "media", "source_identity": "story-a"},
                {"path": "b.mp4", "kind": "media", "source_identity": "story-b"},
            ],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def save(self):
        return snapshot(self.archive, self.src, self.spec, self.limit, 0, True)

    def test_dry_run_no_writes_dedup_and_verified_restore(self):
        p = snapshot(self.archive, self.src, self.spec, self.limit, 0)
        self.assertTrue(p["dry_run"])
        self.assertEqual(p["new_object_bytes"], len(b"original media fixture"))
        self.assertFalse(list((self.archive / "objects").iterdir()))
        r = self.save()
        self.assertEqual(len(list((self.archive / "objects").iterdir())), 1)
        self.assertEqual(self.save()["snapshot_sha256"], r["snapshot_sha256"])
        out = self.root / "restored"
        restore(self.archive, r["snapshot_sha256"], out, self.limit, 0)
        self.assertFalse(out.exists())
        result = restore(self.archive, r["snapshot_sha256"], out, self.limit, 0, True)
        self.assertEqual(result["state"], "verified_restored_new_destination")
        self.assertEqual((out / "a.mp4").read_bytes(), (self.src / "a.mp4").read_bytes())
        self.assertEqual((out / "b.mp4").read_bytes(), (out / "a.mp4").read_bytes())
        self.assertEqual((out / "a.mp4").stat().st_mode & 0o777, 0o600)

    def test_no_overwrite_restore(self):
        r = self.save()
        out = self.root / "existing"
        out.mkdir()
        (out / "sentinel").write_text("keep")
        with self.assertRaises(ValueError):
            restore(self.archive, r["snapshot_sha256"], out, self.limit, 0, True)
        self.assertEqual((out / "sentinel").read_text(), "keep")

    def test_immutable_version(self):
        self.save()
        (self.src / "a.mp4").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.save()
        self.spec["version"] = "v2"
        self.save()
        self.assertEqual(len(list((self.archive / "manifests").iterdir())), 2)

    def test_corruption_fails_restore_and_audit_flags(self):
        r = self.save()
        obj = next((self.archive / "objects").iterdir())
        obj.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            restore(self.archive, r["snapshot_sha256"], self.root / "out", self.limit, 0, True)
        self.assertFalse((self.root / "out").exists())
        self.assertEqual(audit(self.archive, self.limit)["verified_objects"], 0)

    def test_path_traversal_symlink_fifo(self):
        for p in ("../a.mp4", "/tmp/test", ".", "a//b"):
            s = copy.deepcopy(self.spec)
            s["entries"][0]["path"] = p
            with self.assertRaises(ValueError):
                snapshot(self.archive, self.src, s, self.limit, 0)
        (self.src / "link").symlink_to(self.src / "a.mp4")
        s = copy.deepcopy(self.spec)
        s["entries"][0]["path"] = "link"
        with self.assertRaises(OSError):
            snapshot(self.archive, self.src, s, self.limit, 0)
        (self.src / "nested").symlink_to(self.src, target_is_directory=True)
        s["entries"][0]["path"] = "nested/a.mp4"
        with self.assertRaises(OSError):
            snapshot(self.archive, self.src, s, self.limit, 0)
        os.mkfifo(self.src / "fifo")
        s["entries"][0]["path"] = "fifo"
        with self.assertRaises(ValueError):
            snapshot(self.archive, self.src, s, self.limit, 0)

    def test_size_guard(self):
        with self.assertRaises(ValueError):
            snapshot(self.archive, self.src, self.spec, 1, 0)
        with self.assertRaises(ValueError):
            snapshot(self.archive, self.src, self.spec, self.limit, 2**60)

    def test_exact_and_perceptual_samples(self):
        for i, offset in enumerate((0, 1)):
            p = f"sample{i}.pgm"
            (self.src / p).write_bytes(b"P5\n9 8\n255\n" + bytes([x + offset for x in range(72)]))
            self.spec["entries"].append(
                {"path": p, "kind": "frame_sample", "source_identity": f"story-{i}"}
            )
        self.save()
        r = audit(self.archive, self.limit)
        self.assertEqual(len(r["exact_cross_identity_duplicates"]), 1)
        self.assertEqual(r["near_duplicate_frame_samples"][0]["hamming_distance"], 0)
        self.assertFalse(r["originality_claim"])
        self.assertFalse(r["publication_authorized"])

    def test_publication_holds_and_asset_lookup(self):
        r = self.save()
        sha = r["manifest"]["entries"][0]["sha256"]
        db = self.root / "p.db"
        con = sqlite3.connect(db)
        con.executescript(
            "CREATE TABLE publishing_receipts(platform,account_id,media_sha256,status);CREATE TABLE publishing_drafts(platform,account_id,media_sha256);"
        )
        con.execute(
            "INSERT INTO publishing_receipts VALUES (?,?,?,?)", ("youtube", "fixture", sha, "published")
        )
        con.commit()
        con.close()
        asset = self.root / "a.db"
        con = sqlite3.connect(asset)
        con.execute("CREATE TABLE assets(asset_id,sha256,size_bytes)")
        con.execute(
            "INSERT INTO assets VALUES (?,?,?)",
            ("fixture-asset", sha, r["manifest"]["entries"][0]["bytes"]),
        )
        con.commit()
        con.close()
        before = db.read_bytes()
        a = audit(self.archive, self.limit, asset_db=asset, publishing_db=db)
        self.assertTrue(a["publication_duplicate_holds"][0]["hold_duplicate"])
        self.assertEqual(a["asset_catalog_hash_matches"][0]["asset_id"], "fixture-asset")
        self.assertEqual(db.read_bytes(), before)

    def test_controller_revalidated_frame_receipt(self):
        db = self.root / "ctrl"
        Controller.init(db)
        with Controller(db, clock=lambda: 1000) as c:
            c.register("ps4", fixture.caps())
            c.offer(fixture.manifest("f", [{"worker": "ps4", "start": 1, "end": 2}]))
            claim = c.claim("ps4")
            folder = self.root / "framefiles"
            r = fixture.receipt(claim, folder)
            c.complete(claim["token"], r, folder)
        src = folder
        spec = {
            "schema": 1,
            "source_id": "frames",
            "version": "v1",
            "entries": [
                {"path": x["name"], "kind": "frame", "source_identity": "f"} for x in r["outputs"]
            ],
        }
        snapshot(self.archive, src, spec, self.limit, 0, True)
        a = audit(self.archive, self.limit, controller_db=db)
        self.assertEqual(len(a["revalidated_controller_frame_matches"]), 2)
        (folder / "frame_0001.png").write_bytes(b"bad")
        a = audit(self.archive, self.limit, controller_db=db)
        self.assertFalse(a["revalidated_controller_frame_matches"])
        self.assertTrue(a["problems"])

    def test_retention_no_delete(self):
        r = self.save()
        before = set((self.archive / "manifests").iterdir())
        p = retention(self.archive, self.limit, 1, 1, now=10**10)
        self.assertIn(r["snapshot_sha256"], p["keep"])
        self.assertFalse(p["deletion_authorized"])
        self.assertEqual(before, set((self.archive / "manifests").iterdir()))

    def test_cli_default_dry_run(self):
        s = self.root / "spec.json"
        s.write_text(json.dumps(self.spec))
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "porchlight.ops.archive_integrity",
                "--archive",
                str(self.archive),
                "--reserve-bytes",
                "0",
                "snapshot",
                "--source",
                str(self.src),
                "--spec",
                str(s),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["dry_run"])
        self.assertFalse(list((self.archive / "objects").iterdir()))
