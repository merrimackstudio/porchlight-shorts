import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from porchlight.ops import shot_review as sr
from tests import test_ops_controller as fixtures


def request(rev, action, payload):
    return {"request_id": str(uuid.uuid4()), "revision": rev, "action": action, "payload": payload}


class ShotReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "ledger.db"
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir()
        sr.init(self.db)
        self.act("episode_create", {"episode_id": "ep", "title": "Fixture", "fps": 24})
        self.act(
            "sequence_create", {"sequence_id": "seq", "episode_id": "ep", "first": 1, "last": 1440}
        )
        self.act("shot_create", {"shot_id": "s1", "sequence_id": "seq", "first": 1, "last": 2})

    def tearDown(self):
        self.tmp.cleanup()

    def state(self):
        return sr.status(self.db)

    def act(self, a, p):
        return sr.apply(
            self.db, "operator-fixture", request(self.state()["revision"], a, p), self.artifacts
        )

    def file(self, name, data):
        p = self.artifacts / name
        p.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def make(self, stage, number=1, deps=None, assets=None, supersedes=None, reason=None, shot="s1"):
        ident = f"{shot}-{stage}-v{number}"
        h = self.file(ident + ".dat", ident.encode())
        p = {
            "version_id": ident,
            "shot_id": shot,
            "stage": stage,
            "number": number,
            "source_sha256": "a" * 64,
            "artifact_sha256": h,
            "artifact_ref": ident + ".dat",
            "dependencies": deps or [],
            "assets": assets or [],
            "supersedes": supersedes,
            "reason": reason,
        }
        self.act("version_create", p)
        return {"version_id": ident, "artifact_sha256": h}

    def approve(self, p):
        self.act("submit", p)
        self.act("approve", p)

    def effective(self, p):
        return next(
            v["effective_state"] for v in self.state()["versions"] if v["id"] == p["version_id"]
        )

    def test_full_seven_stage_workflow(self):
        prev = None
        for stage in sr.STAGES:
            p = self.make(stage, deps=[prev["version_id"]] if prev else [])
            self.approve(p)
            prev = p
        self.assertEqual(self.state()["shot_progress"][0]["approved_stages"], 7)
        self.assertFalse(self.state()["publication_authorized"])

    def test_overlap_and_out_of_range(self):
        for action, p in [
            (
                "sequence_create",
                {"sequence_id": "dup", "episode_id": "ep", "first": 1440, "last": 1500},
            ),
            ("shot_create", {"shot_id": "bad", "sequence_id": "seq", "first": 2, "last": 4}),
            ("shot_create", {"shot_id": "bad", "sequence_id": "seq", "first": 1441, "last": 1442}),
        ]:
            with self.assertRaises(ValueError):
                self.act(action, p)
        self.assertEqual(len(self.state()["shots"]), 1)

    def test_immediate_previous_stage_required(self):
        with self.assertRaises(ValueError):
            self.make("animation")
        p = self.make("script")
        self.act("submit", p)
        with self.assertRaises(ValueError):
            self.make("storyboard", deps=[p["version_id"]])

    def test_exact_frame_annotations_block_and_target_correction(self):
        p = self.make("script")
        self.act("submit", p)
        with self.assertRaises(ValueError):
            self.act("annotate", p | {"frame": 3, "severity": "major", "note": "outside shot"})
        with self.assertRaises(ValueError):
            self.act(
                "annotate",
                p | {"artifact_sha256": "b" * 64, "frame": 2, "severity": "minor", "note": "wrong cut"},
            )
        a = self.act("annotate", p | {"frame": 2, "severity": "blocker", "note": "Wrong framing"})
        ann = self.state()["annotations"][0]
        self.assertEqual(ann["episode_timecode"], "00:00:00:01")
        self.assertEqual(ann["shot_relative_frame"], 2)
        with self.assertRaises(ValueError):
            self.act("approve", p)
        self.act(
            "request_correction",
            p | {"frame": 2, "note": "Fix exact frame", "annotation_ids": [a["annotation_id"]]},
        )
        self.assertEqual(self.effective(p), "changes_requested")
        new = self.make("script", 2, supersedes=p["version_id"], reason="Corrected framing")
        self.approve(new)
        self.assertEqual(self.effective(p), "superseded")
        self.assertEqual(self.effective(new), "approved")
        self.assertEqual(len(self.state()["annotations"]), 1)

    def test_reopen_invalidates_downstream_and_supersession_exact(self):
        a = self.make("script")
        self.approve(a)
        b = self.make("storyboard", deps=[a["version_id"]])
        self.approve(b)
        self.act("reopen", a | {"reason": "Script correction"})
        self.assertEqual(self.effective(b), "stale_dependency")
        with self.assertRaises(ValueError):
            self.make("script", 2, supersedes="wrong", reason="changed")
        a2 = self.make("script", 2, supersedes=a["version_id"], reason="changed")
        self.approve(a2)
        self.assertEqual(self.effective(b), "stale_dependency")
        b2 = self.make(
            "storyboard", 2, deps=[a2["version_id"]], supersedes=b["version_id"], reason="updated board"
        )
        self.approve(b2)
        self.assertEqual(self.effective(b2), "approved")

    def test_asset_versions_pinned_and_hash_revalidation(self):
        h = self.file("asset.glb", b"original asset")
        self.act(
            "asset_register",
            {
                "asset_id": "chair",
                "version": 1,
                "kind": "prop",
                "sha256": h,
                "artifact_ref": "asset.glb",
            },
        )
        a = self.make("script", assets=[{"asset_id": "chair", "version": 1, "sha256": h}])
        self.act("submit", a)
        h2 = self.file("asset2.glb", b"updated asset")
        self.act(
            "asset_register",
            {
                "asset_id": "chair",
                "version": 2,
                "kind": "prop",
                "sha256": h2,
                "artifact_ref": "asset2.glb",
            },
        )
        self.assertEqual(self.effective(a), "in_review")
        (self.artifacts / "asset.glb").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.act("approve", a)
        (self.artifacts / "asset.glb").write_bytes(b"original asset")
        self.act("approve", a)
        self.assertEqual(self.effective(a), "approved")

    def test_tampered_artifact_blocks_review_and_annotation(self):
        a = self.make("script")
        self.act("submit", a)
        (self.artifacts / (a["version_id"] + ".dat")).write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.act("annotate", a | {"frame": 1, "severity": "note", "note": "not exact bytes"})
        with self.assertRaises(ValueError):
            self.act("approve", a)

    def test_manifest_exact_source_fps_coverage(self):
        prev = None
        for stage in ("script", "storyboard", "layout"):
            p = self.make(stage, deps=[prev["version_id"]] if prev else [])
            self.approve(p)
            prev = p
        a = self.make("animation", deps=[prev["version_id"]])
        m = fixtures.manifest("fixture", [{"worker": "ps4", "start": 1, "end": 2}])
        m["settings"]["fps"] = 30
        h = self.file("native.json", json.dumps(m).encode())
        with self.assertRaises(ValueError):
            self.act("manifest_link", a | {"manifest_ref": "native.json", "manifest_raw_sha256": h})
        m["settings"]["fps"] = 24
        m["segments"][0]["end"] = 1
        h = self.file("native.json", json.dumps(m).encode())
        with self.assertRaises(ValueError):
            self.act("manifest_link", a | {"manifest_ref": "native.json", "manifest_raw_sha256": h})
        m["segments"][0]["end"] = 2
        h = self.file("native.json", json.dumps(m).encode())
        self.act("manifest_link", a | {"manifest_ref": "native.json", "manifest_raw_sha256": h})
        self.act("submit", a)
        (self.artifacts / "native.json").write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.act("approve", a)

    def test_cross_shot_dependencies_and_wrong_annotation_reference(self):
        self.act("shot_create", {"shot_id": "s2", "sequence_id": "seq", "first": 3, "last": 4})
        a = self.make("script")
        self.approve(a)
        b = self.make("script", shot="s2", deps=[a["version_id"]])
        self.act("submit", b)
        ann = self.act("annotate", b | {"frame": 3, "severity": "minor", "note": "s2 annotation"})
        with self.assertRaises(ValueError):
            self.act(
                "request_correction",
                a | {"frame": 1, "note": "wrong annotation", "annotation_ids": [ann["annotation_id"]]},
            )
        self.act("reopen", a | {"reason": "needs fix"})
        self.assertEqual(self.effective(b), "stale_dependency")

    def test_idempotency_stale_revision_concurrency_and_audit(self):
        rev = self.state()["revision"]
        r = request(rev, "shot_create", {"shot_id": "s2", "sequence_id": "seq", "first": 3, "last": 4})
        result = sr.apply(self.db, "operator-fixture", r, self.artifacts)
        self.assertTrue(sr.apply(self.db, "operator-fixture", r, self.artifacts)["idempotent_replay"])
        with self.assertRaises(sr.Conflict):
            sr.apply(self.db, "other", r, self.artifacts)
        with self.assertRaises(sr.Conflict):
            sr.apply(
                self.db,
                "operator-fixture",
                request(
                    rev, "shot_create", {"shot_id": "s3", "sequence_id": "seq", "first": 5, "last": 6}
                ),
                self.artifacts,
            )
        rev = result["revision"]
        barrier = threading.Barrier(2)
        out = []

        def run(i):
            barrier.wait()
            try:
                sr.apply(
                    self.db,
                    "operator-fixture",
                    request(
                        rev,
                        "shot_create",
                        {
                            "shot_id": "s" + str(i),
                            "sequence_id": "seq",
                            "first": i * 2,
                            "last": i * 2 + 1,
                        },
                    ),
                    self.artifacts,
                )
                out.append("ok")
            except sr.Conflict:
                out.append("conflict")

        ts = [threading.Thread(target=run, args=(i,)) for i in (3, 4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(sorted(out), ["conflict", "ok"])
        c = sqlite3.connect(self.db)
        with self.assertRaises(sqlite3.Error):
            c.execute("DELETE FROM audit")
        c.close()

    def test_symlink_and_path_traversal_rejected(self):
        h = self.file("real", b"fixture")
        (self.artifacts / "link").symlink_to(self.artifacts / "real")
        for p in ("../real", "/tmp/real", "."):
            with self.assertRaises(ValueError):
                sr.verify_file(self.artifacts, p, h)
        with self.assertRaises(OSError):
            sr.verify_file(self.artifacts, "link", h)

    def test_cli_dry_run_actual_validation_and_commit(self):
        before = self.db.read_bytes()
        r = request(
            self.state()["revision"],
            "shot_create",
            {"shot_id": "s2", "sequence_id": "seq", "first": 3, "last": 4},
        )
        f = self.root / "request.json"
        f.write_text(json.dumps(r))
        cmd = [
            sys.executable,
            "-m",
            "porchlight.ops.shot_review",
            "--db",
            str(self.db),
            "apply",
            "--actor",
            "operator-fixture",
            "--request",
            str(f),
            "--artifact-root",
            str(self.artifacts),
        ]
        out = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(json.loads(out.stdout)["dry_run"])
        self.assertEqual(before, self.db.read_bytes())
        out = subprocess.run(cmd + ["--commit"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(len(self.state()["shots"]), 2)

    def test_verify_current_artifact_readonly_and_immutable_links(self):
        h = self.file("asset", b"asset")
        self.act(
            "asset_register",
            {"asset_id": "fixture", "version": 1, "kind": "prop", "sha256": h, "artifact_ref": "asset"},
        )
        a = self.make("script", assets=[{"asset_id": "fixture", "version": 1, "sha256": h}])
        self.approve(a)
        before = self.db.read_bytes()
        result = sr.verify_version(self.db, a["version_id"], self.artifacts)
        self.assertEqual(result["effective_state"], "approved")
        self.assertGreater(result["verified_bytes"], 0)
        self.assertEqual(before, self.db.read_bytes())
        c = sqlite3.connect(self.db)
        with self.assertRaises(sqlite3.Error):
            c.execute("UPDATE assets SET sha256='bad'")
        with self.assertRaises(sqlite3.Error):
            c.execute("DELETE FROM version_assets")
        c.close()
        (self.artifacts / "asset").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            sr.verify_version(self.db, a["version_id"], self.artifacts)
