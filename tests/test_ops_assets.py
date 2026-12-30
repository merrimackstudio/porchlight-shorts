import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.assets import Catalog


class AssetCatalogTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "private-files"
        self.root.mkdir()
        self.db = self.base / "private-db.sqlite"
        self.cat = Catalog(self.db, self.root)
        self.addCleanup(self.cat.close)

    def file(self, filename, data=b"test modeled geometry"):
        path = self.root / filename
        path.write_bytes(data)
        return path

    def register(self, filename, asset_id="banana-v2", **kwargs):
        defaults = dict(
            name="Curved Banana",
            kind="prop",
            version="2",
            labels=["food", "Jamaican market"],
            contacts=["right_hand_grip"],
            scale_m=[0.25, 0.05, 0.05],
            rig_compatibility=["R15"],
            source="PlotRoar original",
            license="Studio-owned",
            rights="approved",
            status="active",
        )
        defaults.update(kwargs)
        return self.cat.register(filename, asset_id=asset_id, **defaults)

    def test_registered_content_hash_and_idempotency(self):
        self.file("secret-filename.glb")
        row = self.register("secret-filename.glb")
        self.assertEqual(row["sha256"], hashlib.sha256(b"test modeled geometry").hexdigest())
        self.assertEqual(row["scale_m"], [0.25, 0.05, 0.05])
        self.assertEqual(self.register("secret-filename.glb"), row)
        self.assertNotIn("secret-filename", json.dumps(row))
        self.assertNotIn(str(self.root), self.db.read_bytes().decode("utf-8", "ignore"))

    def test_duplicate_hash_detected(self):
        self.file("first.glb")
        self.file("copy.glb")
        self.register("first.glb")
        with self.assertRaisesRegex(ValueError, "duplicate content"):
            self.register("copy.glb", asset_id="copy")
        self.assertEqual(len(self.cat.search()), 1)

    def test_same_logical_variant_version_cannot_overwrite(self):
        self.file("first.glb")
        self.file("second.glb", b"new geometry")
        self.register("first.glb")
        with self.assertRaisesRegex(ValueError, "new version"):
            self.register("second.glb", asset_id="banana-new")
        updated = self.register("second.glb", asset_id="banana-v3", version="3")
        self.assertEqual(updated["version"], "3")

    def test_ranked_search_and_filters(self):
        self.file("banana.glb")
        self.file("actor.glb", b"character")
        self.register("banana.glb")
        self.register(
            "actor.glb",
            asset_id="actor",
            kind="character",
            name="Shopkeeper",
            labels=["banana", "food"],
            contacts=["right_hand_grip"],
            rig_compatibility=["R15"],
            rights="unknown",
        )
        self.assertEqual([i["asset_id"] for i in self.cat.search("banana")], ["banana-v2", "actor"])
        self.assertEqual(
            [
                i["asset_id"]
                for i in self.cat.search(
                    "right hand grip", kind="prop", labels=["FOOD"], rig="r15", approved_only=True
                )
            ],
            ["banana-v2"],
        )
        self.assertEqual(self.cat.search("banana unrelated"), [])
        self.assertEqual(len(self.cat.search("banana", approved_only=True)), 1)

    def test_unknown_rights_are_fail_closed_and_reviewable(self):
        self.file("rig.glb", b"rig")
        self.register(
            "rig.glb",
            asset_id="rig",
            kind="rig",
            rights="unknown",
            source="unknown",
            license="unknown",
            status="review",
        )
        with self.assertRaisesRegex(ValueError, "not active"):
            self.cat.manifest("scene-1", ["rig"])
        with self.assertRaisesRegex(ValueError, "known source"):
            self.cat.review(
                "rig", source="unknown", license="original", rights="approved", status="active"
            )
        report = self.cat.audit()
        self.assertFalse(report["ready"])
        self.assertEqual(
            {i["issue"] for i in report["issues"]},
            {"rights_unknown", "provenance_unknown", "status_review"},
        )
        self.cat.review(
            "rig", source="Studio original", license="Studio-owned", rights="approved", status="active"
        )
        self.assertTrue(self.cat.audit()["ready"])
        self.assertEqual(self.cat.manifest("scene-1", ["rig"])["assets"][0]["asset_id"], "rig")

    def test_audit_rejects_tampering_and_missing_assets(self):
        path = self.file("banana.glb")
        self.register(path)
        path.write_bytes(b"modified")
        self.assertEqual(self.cat.audit()["issues"][0]["issue"], "content_changed")
        with self.assertRaisesRegex(ValueError, "content_changed"):
            self.cat.manifest("scene-1", ["banana-v2"])
        path.unlink()
        self.assertEqual(self.cat.audit()["issues"][0]["issue"], "missing_file")

    def test_invalid_hash_flagged(self):
        self.file("banana.glb")
        self.register("banana.glb")
        with self.cat.conn:
            self.cat.conn.execute("UPDATE assets SET sha256=''")
        self.assertEqual(self.cat.audit()["issues"][0]["issue"], "missing_or_invalid_hash")

    def test_private_root_and_source_constraints(self):
        outside = self.base / "external.glb"
        outside.write_bytes(b"outside")
        with self.assertRaisesRegex(ValueError, "inside"):
            self.register(outside)
        alias = self.root / "alias.glb"
        alias.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "inside"):
            self.register(alias)
        self.file("asset.glb")
        for source in [
            "/home/user/secret",
            "https://username:password@example.org",
            "https://example.org/resource?token=abc",
        ]:
            with self.assertRaises(ValueError):
                self.register("asset.glb", source=source)
        with self.assertRaisesRegex(ValueError, "positive finite"):
            self.register("asset.glb", scale_m=[0.2, float("nan"), 0.2])

    def test_manifest_pins_revision_and_excludes_paths(self):
        self.file("hidden.glb")
        self.register("hidden.glb")
        self.file("character.blend", b"original character")
        self.register("character.blend", asset_id="hero", name="Hero", kind="character")
        manifest = self.cat.manifest("kitchen-scene", ["hero", "banana-v2"])
        self.assertEqual([i["asset_id"] for i in manifest["assets"]], ["hero", "banana-v2"])
        self.assertEqual(manifest["assets"][1]["version"], "2")
        body = json.dumps(manifest)
        for private in [str(self.root), "hidden.glb", "character.blend", "private_relpath"]:
            self.assertNotIn(private, body)
        with self.assertRaisesRegex(ValueError, "unique"):
            self.cat.manifest("scene", ["hero", "hero"])

    def test_cli_roundtrip(self):
        self.file("test.glb")
        base = [
            sys.executable,
            "-m",
            "porchlight.ops.assets",
            "--db",
            str(self.db),
            "--root",
            str(self.root),
        ]
        proc = subprocess.run(
            base
            + [
                "register",
                "test.glb",
                "--asset-id",
                "fixture",
                "--name",
                "Test Prop",
                "--kind",
                "prop",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["rights"], "unknown")
        proc = subprocess.run(base + ["audit"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stdout)["assets_checked"], 1)


if __name__ == "__main__":
    unittest.main()
