import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from porchlight.art import engine, prop_catalog
from porchlight.art import plotroar_props as props


class OriginalPropTests(unittest.TestCase):
    def test_manifest_and_context(self):
        self.assertEqual(len(props.A), 34)
        self.assertEqual(len(props.SETS), 4)
        for asset in props.A.values():
            self.assertGreaterEqual(len(asset.parts), 3)
            self.assertEqual(len({p.name for p in asset.parts}), len(asset.parts))
            self.assertTrue(asset.anchors)
        self.assertIn("self-checkout", [x["id"] for x in prop_catalog.search("checkout")])
        self.assertIn("baby-shower", [x["id"] for x in prop_catalog.search("baby", "set")])

    def test_all_parts_bounds_lod_and_normals(self):
        for name in props.A:
            high = list(props.parts(name))
            low = list(props.parts(name, lod="low"))
            self.assertLessEqual(len(low), len(high))
            for p, m, c in high:
                self.assertTrue(np.isfinite(m).all())
                tri = prop_catalog.raw_geometry(p, "high")
                self.assertEqual(len(tri) % 3, 0)
                self.assertTrue(np.isfinite(tri).all())
                np.testing.assert_allclose(np.linalg.norm(tri[:, 3:], axis=1), 1, atol=1e-5)
            lo, hi = prop_catalog.bounds(high, "high")
            self.assertTrue((hi > lo).all())

    def test_joint_contact_and_recolor(self):
        for name, a in props.A.items():
            for group, joint in a.joints.items():
                np.testing.assert_allclose(props.joint_matrix(joint, 0), np.eye(4))
                moved = props.group_point(name, group, (0.1, 0.2, 0.3), 0.4)
                self.assertTrue(np.isfinite(moved).all())
                self.assertFalse(np.allclose(props.joint_matrix(joint, 0.4), np.eye(4)))
            for variant in a.variants:
                self.assertTrue(any(c != p.color for p, m, c in props.parts(name, variant=variant)))
        pose = engine.tr(2, 3, 4, ry=0.4)
        self.assertTrue(
            np.allclose(
                props.anchors("phone", pose)["grip"],
                (pose @ np.array([*props.A["phone"].anchors["grip"], 1]))[:3],
            )
        )
        with self.assertRaises(ValueError):
            list(props.parts("front-door", {"door": float("nan")}))
        with self.assertRaises(ValueError):
            list(props.parts("front-door", {"unknown": 1}))
        with self.assertRaises(ValueError):
            props.emit(engine.Stage(), "phone", np.zeros((3, 4)))

    def test_stage_assembly_and_portable_glb(self):
        for name in props.A:
            s = engine.Stage()
            props.emit(s, name)
            self.assertTrue(s.objects or s.meshes)
        for name in props.SETS:
            s = engine.Stage()
            props.emit_set(s, name)
            self.assertGreater(len(s.objects), 20)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "cart.glb"
            stats = prop_catalog.export_glb("grocery-cart", f)
            raw = f.read_bytes()
            self.assertEqual(struct.unpack_from("<4sII", raw), (b"glTF", 2, len(raw)))
            length, chunk = struct.unpack_from("<I4s", raw, 12)
            self.assertEqual(chunk, b"JSON")
            info = json.loads(raw[20 : 20 + length])
            self.assertEqual(info["nodes"][0]["extras"]["axis"], "Y-up")
            self.assertIn("left_grip", info["nodes"][0]["extras"]["anchors"])
            self.assertEqual(len(info["nodes"]), stats["parts"] + 1)
            self.assertGreater(stats["triangles"], 0)

    def test_engine_render(self):
        s = engine.Stage()
        props.emit(s, "self-checkout")
        s.cam((2.3, 2.5, 4), (0, 1, 0), 35)
        g = engine.Renderer(96, 170, "sunny")
        try:
            image = g.render(s)
            self.assertEqual(image.size, (96, 170))
            self.assertGreater(float(np.asarray(image).std()), 10)
        finally:
            g.close()
