import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from porchlight.ops import simulation_cache as sim

NATIVE = Path(__file__).resolve().parents[1] / "tools" / "blender_simulation_cache.py"


@unittest.skipUnless(shutil.which("blender"), "Blender required for native solver fixture")
class NativeSimulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.source = cls.root / "source.json"
        cls.cache = cls.root / "cache.json"
        cls.source.write_text(json.dumps(sim.fixture_spec(), sort_keys=True))
        cls.report = sim.bake(cls.source, cls.cache, NATIVE)
        cls.samples = json.loads(cls.cache.read_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def mutated(self, transform):
        data = copy.deepcopy(self.samples)
        transform(data)
        path = self.root / "mutant.json"
        path.write_text(json.dumps(data))
        return path

    def test_native_proof(self):
        report = self.report
        self.assertEqual(report["frames"], 48)
        self.assertEqual(report["cloth_vertices"], 81)
        self.assertLessEqual(report["max_pin_drift"], 0.025)
        self.assertLessEqual(report["cloth_min_z"], 0.05)
        self.assertGreaterEqual(report["cloth_min_z"], -0.015)
        self.assertGreater(report["max_rigid_motion"], 0.1)
        self.assertGreaterEqual(report["rigid_min_pair_clearance"], -0.025)
        self.assertAlmostEqual(report["rigid_min_floor_clearance"], 0, delta=0.025)

    def test_repeat_and_reverse_replay(self):
        second = self.root / "repeat.json"
        sim.bake(self.source, second, NATIVE)
        self.assertEqual(sim.digest(self.cache), sim.digest(second))
        self.assertEqual(
            sim.replay(self.source, self.cache, NATIVE)["replay"],
            "exact_native_reverse_order_without_simulation",
        )

    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            sim.bake(self.source, self.cache, NATIVE)

    def test_unordered_frame(self):
        bad = self.mutated(lambda d: d["samples"].reverse())
        with self.assertRaisesRegex(ValueError, "unordered"):
            sim.verify(self.source, bad)

    def test_pinned_vertex(self):
        bad = self.mutated(lambda d: d["samples"][5]["cloth"][0].__setitem__(0, 0))
        with self.assertRaisesRegex(ValueError, "pin/ground"):
            sim.verify(self.source, bad)

    def test_ground_penetration(self):
        bad = self.mutated(lambda d: d["samples"][10]["cloth"][-1].__setitem__(2, -0.5))
        with self.assertRaisesRegex(ValueError, "pin/ground"):
            sim.verify(self.source, bad)

    def test_rigid_overlap(self):
        def change(d):
            r = d["samples"][5]["rigid"]
            r[1]["position"] = r[0]["position"]

        bad = self.mutated(change)
        with self.assertRaisesRegex(ValueError, "floor/overlap"):
            sim.verify(self.source, bad)

    def test_source_and_producer_identity(self):
        bad = self.mutated(lambda d: d.__setitem__("source_sha256", "0" * 64))
        with self.assertRaisesRegex(ValueError, "source identity"):
            sim.verify(self.source, bad)
        with self.assertRaisesRegex(ValueError, "producer identity"):
            sim.verify(self.source, self.cache, "0" * 64)

    def test_native_bake_flag(self):
        bad = self.mutated(lambda d: d["native_bakes"].__setitem__("cloth", False))
        with self.assertRaisesRegex(ValueError, "bake not confirmed"):
            sim.verify(self.source, bad)


class BoundedSpecTests(unittest.TestCase):
    def test_bad_bounds(self):
        for frames, seed in [(121, 1), (1, 1), (True, 1), (48, -1), (48, 99999)]:
            with self.subTest(frames=frames, seed=seed), self.assertRaises(ValueError):
                sim.fixture_spec(frames, seed)
