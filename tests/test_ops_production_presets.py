import io
import json
import sqlite3
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from porchlight.ops import assets
from porchlight.ops import production_presets as p


class FixtureCatalog:
    """Local synthetic catalog contract; production uses Catalog.manifest."""

    def __init__(self):
        self.revoked = False
        self.revision = "a" * 64

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def manifest(self, scene, ids):
        if self.revoked or not ids or len(set(ids)) != len(ids):
            raise ValueError("Unavailable or duplicate asset")
        return {
            "schema_version": 1,
            "scene_id": scene,
            "assets": [{"asset_id": i, "sha256": self.revision, "rights": "approved"} for i in ids],
        }


class ProductionPresetTests(unittest.TestCase):
    def setUp(self):
        self.cat = FixtureCatalog()

    def build(self, **kw):
        return p.build_bundle(self.cat, "scene", ["actor"], "town-review", "offer_parcel", **kw)

    def test_preset_and_cli(self):
        self.assertEqual(p.preset("town-master")["episode_frames"], 1440)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(p.main(["list"]), 0)
        self.assertEqual(len(json.loads(out.getvalue())), 2)
        with self.assertRaises(ValueError):
            p.preset("bogus")

    def test_cli_build_and_verify(self):
        args = ["--db", "private-db", "--root", "private-root", "--output", "new-review"]
        out = io.StringIO()
        with patch.object(p, "Catalog", return_value=self.cat), redirect_stdout(out):
            with patch.object(p, "write_bundle") as write:
                self.assertEqual(
                    p.main(
                        [
                            "build",
                            *args,
                            "--scene",
                            "scene",
                            "--asset",
                            "actor",
                            "--preset",
                            "town-review",
                            "--action",
                            "offer_parcel",
                        ]
                    ),
                    0,
                )
            files = write.call_args.args[1]
            self.assertEqual(files, self.build())
            with patch.object(p, "read_bundle", return_value=files):
                self.assertEqual(p.main(["verify", *args]), 0)

    def test_cli_disk_roundtrip_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "private-assets"
            root.mkdir()
            (root / "actor.glb").write_bytes(b"synthetic asset")
            db = base / "catalog.sqlite"
            with assets.Catalog(db, root) as cat:
                cat.register(
                    "actor.glb",
                    asset_id="actor",
                    name="Synthetic actor",
                    kind="character",
                    source="Original test fixture",
                    license="MIT",
                    rights="approved",
                    status="active",
                )
            output = base / "review"
            args = ["--db", str(db), "--root", str(root), "--output", str(output)]
            request = [
                "build",
                *args,
                "--scene",
                "scene",
                "--asset",
                "actor",
                "--preset",
                "town-review",
                "--action",
                "offer_parcel",
            ]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(p.main(request), 0)
                self.assertEqual(p.main(["verify", *args]), 0)
                first = (output / "manifest.json").read_bytes()
                with self.assertRaises(SystemExit) as error:
                    p.main(request)
                self.assertEqual(error.exception.code, 2)
                self.assertEqual((output / "manifest.json").read_bytes(), first)
                (root / "actor.glb").write_bytes(b"changed fixture")
                with self.assertRaises(SystemExit) as error:
                    p.main(["verify", *args])
                self.assertEqual(error.exception.code, 2)

    def test_deterministic_review(self):
        a = self.build()
        self.assertEqual(a, self.build())
        manifest = p.verify_bundle(self.cat, a)
        self.assertFalse(manifest["artistic_approval"])
        self.assertFalse(manifest["release_authorized"])
        self.assertEqual(manifest["performance_status"], "PASS")
        self.assertEqual(manifest["performance_sample_count"], 37)
        self.assertEqual(manifest["evidence_kind"], "authored_pose_plan")
        self.assertEqual(len(manifest["manifest_sha256"]), 64)
        report = json.loads(a["performance.json"])
        tree = ET.fromstring(a["performance-contact-sheet.svg"])
        self.assertIn("not rendered geometry", "".join(tree.itertext()))
        self.assertEqual(len(tree.findall(".//{http://www.w3.org/2000/svg}polyline")), 40)
        self.assertEqual(report["status"], "PASS")

    def test_incompatible_asset_and_changes_rejected(self):
        bundle = self.build()
        self.cat.revision = "b" * 64
        with self.assertRaises(ValueError):
            p.verify_bundle(self.cat, bundle)
        self.cat.revoked = True
        with self.assertRaises(ValueError):
            self.build()

    def test_tampered_bundle_rejected(self):
        a = self.build()
        a["performance-contact-sheet.svg"] += b" "
        with self.assertRaises(ValueError):
            p.verify_bundle(self.cat, a)

    def test_invalid_performance_and_nonfinite_input(self):
        with self.assertRaises(ValueError):
            self.build(duration=float("nan"))
        with self.assertRaises(ValueError):
            self.build(scale=3)
        with self.assertRaises(ValueError):
            p.build_bundle(self.cat, "scene", ["actor"], "town-review", "invalid")

    def test_real_catalog_license_and_provenance(self):
        # Use installed stdlib files as disposable metadata-only fixtures; never copy bytes.
        root = Path(json.__file__).parent
        cat = assets.Catalog.__new__(assets.Catalog)
        cat.root = root
        cat.conn = sqlite3.connect(":memory:")
        cat.conn.row_factory = sqlite3.Row
        cat.conn.executescript(assets.SCHEMA)
        self.addCleanup(cat.close)
        cat.register(
            "__init__.py",
            asset_id="test-a",
            name="Test A",
            kind="prop",
            source="Test original A",
            license="MIT",
            rights="approved",
            status="active",
        )
        cat.register(
            "decoder.py",
            asset_id="test-b",
            name="Test B",
            kind="prop",
            source="Test original B",
            license="CC BY 4.0",
            rights="approved",
            status="active",
        )
        self.assertEqual([x["asset_id"] for x in cat.search("MIT")], ["test-a"])
        self.assertEqual([x["asset_id"] for x in cat.search(license_filter="mit")], ["test-a"])
        self.assertEqual(
            [x["asset_id"] for x in cat.search(source_filter="Test original B")], ["test-b"]
        )
        self.assertEqual(cat.search(source_filter="Test original A", license_filter="CC BY 4.0"), [])
        bundle = p.build_bundle(cat, "scene", ["test-a"], "town-review", "accuse")
        self.assertEqual(p.verify_bundle(cat, bundle)["assets"]["assets"][0]["asset_id"], "test-a")
        cat.review(
            "test-a", source="Test original A", license="MIT", rights="restricted", status="review"
        )
        with self.assertRaises(ValueError):
            p.verify_bundle(cat, bundle)

    def test_distinct_motion_presets_change_bundle(self):
        a = self.build()
        b = self.build(scale=1.2)
        self.assertNotEqual(a, b)
        c = p.build_bundle(self.cat, "scene", ["actor"], "town-master", "double_take")
        self.assertNotEqual(a, c)
        self.assertEqual(p.verify_bundle(self.cat, c)["preset"]["width"], 1080)


if __name__ == "__main__":
    unittest.main()
