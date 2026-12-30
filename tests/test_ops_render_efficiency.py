import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.controller import Controller, content_sha
from porchlight.ops.render_efficiency import _fit, plan
from tests.test_ops_controller import caps, manifest, receipt


class EfficiencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "db"
        Controller.init(self.db)
        self.c = Controller(self.db, clock=lambda: 1000.0)
        self.c.register("ps4", caps())
        self.c.register("vps", caps("vps", credits=200))
        self.target = manifest(
            "target", [{"worker": "ps4", "start": 5, "end": 6}, {"worker": "vps", "start": 7, "end": 8}]
        )
        self.target["settings"]["frame_end"] = 8
        self.timings = []
        self.resources = {
            "workers": {
                "ps4": {
                    "verified": True,
                    "observed_at": 1000,
                    "free_bytes": 1000000,
                    "disk_reserve_bytes": 100,
                },
                "vps": {
                    "verified": True,
                    "observed_at": 1000,
                    "free_bytes": 1000000,
                    "disk_reserve_bytes": 100,
                    "estimated_cpu_credits": 10,
                    "credit_unit": "cpu_credits",
                    "billing_policy": "verified_standard_no_surplus",
                },
            }
        }

    def tearDown(self):
        self.c.close()
        self.temp.cleanup()

    def add(self, job, worker, first, last, elapsed):
        m = manifest(job, [{"worker": worker, "start": first, "end": last}])
        m["settings"]["frame_end"] = 8
        self.c.offer(m)
        claim = self.c.claim(worker)
        path = self.root / job
        r = receipt(claim, path)
        self.c.complete(claim["token"], r, path)
        self.timings.append(
            {
                "verified": True,
                "source": "native_wall_clock",
                "elapsed_seconds": elapsed,
                "receipt_sha256": content_sha(r),
                "worker": worker,
                "frame_start": first,
                "frame_end": last,
            }
        )
        return r, path

    def run_plan(self):
        return plan(self.db, self.target, self.timings, self.resources, now=1000)

    def test_model_no_data(self):
        self.assertIsNone(_fit([])["seconds_per_frame"])

    def test_model_startup(self):
        r = _fit([(1, 7), (3, 11), (5, 15)])
        self.assertEqual(r["confidence"], "moderate")
        self.assertEqual(r["startup_seconds"], 5)
        self.assertEqual(r["seconds_per_frame"], 2)

    def test_single_sample_no_startup_claim(self):
        self.assertIsNone(_fit([(2, 10)])["startup_seconds"])

    def test_verified_receipt_required_and_allocations_nonoverlap(self):
        self.add("a", "ps4", 1, 2, 10)
        self.add("b", "vps", 3, 4, 20)
        p = self.run_plan()
        self.assertEqual(p["revalidated_receipts"], 2)
        self.assertEqual(p["models"]["ps4"]["seconds_per_frame"], 5)
        self.assertEqual(p["cache_candidates"], [])
        self.assertEqual(p["existing_ledger_ranges_held"], [[1, 4]])
        assigned = [n for a in p["allocations"] for n in range(a["first"], a["last"] + 1)]
        self.assertEqual(sorted(assigned), [5, 6, 7, 8])
        self.assertFalse(p["authorization"])

    def test_tampered_artifact_rejected(self):
        r, path = self.add("a", "ps4", 1, 2, 10)
        (path / "frame_0001.png").write_bytes(b"bad")
        p = self.run_plan()
        self.assertEqual(p["revalidated_receipts"], 0)
        self.assertEqual(len(p["rejected_receipts"]), 1)

    def test_exact_settings_and_timing_identity(self):
        self.add("a", "ps4", 1, 2, 10)
        self.timings[0]["frame_end"] = 3
        p = self.run_plan()
        self.assertEqual(len(p["unmatched_timing_samples"]), 1)
        self.assertEqual(p["models"]["ps4"]["confidence"], "unknown")
        self.target["settings"]["samples"] = 64
        self.assertEqual(self.run_plan()["revalidated_receipts"], 0)

    def test_cache_requires_provenance(self):
        r, _ = self.add("a", "ps4", 1, 2, 10)
        self.resources["cache_provenance"] = {
            "verified": True,
            "input_sha256": self.target["input_sha256"],
            "settings_sha256": content_sha(self.target["settings"]),
            "dependencies": "all_packed_or_content_addressed",
            "environment": "identical_verified",
        }
        p = self.run_plan()
        self.assertEqual([x["frame"] for x in p["cache_candidates"]], [1, 2])
        self.assertEqual(p["cache_candidates"][0]["sha256"], r["outputs"][0]["sha256"])

    def test_credit_units_and_thermal_independent(self):
        self.add("a", "ps4", 1, 2, 10)
        self.add("b", "vps", 3, 4, 20)
        self.c.register("ps4", caps(temperature=72))
        self.resources["workers"]["vps"]["credit_unit"] = "usd"
        p = self.run_plan()
        self.assertEqual(p["allocations"], [])
        self.assertTrue(any("thermal guard" in x["reasons"] for x in p["blocked_workers"]))
        self.assertTrue(
            any("CPU credit reserve unknown/insufficient" in x["reasons"] for x in p["blocked_workers"])
        )

    def test_existing_target_and_active_worker_not_reallocated(self):
        self.add("a", "ps4", 1, 2, 10)
        self.c.offer(self.target)
        p = self.run_plan()
        self.assertEqual(p["allocations"], [])

    def test_stale_disk(self):
        self.add("a", "ps4", 1, 2, 10)
        self.resources["workers"]["ps4"]["observed_at"] = 0
        self.assertEqual(self.run_plan()["allocations"], [])

    def test_cli_readonly(self):
        self.add("a", "ps4", 1, 2, 10)
        for name, data in [
            ("manifest", self.target),
            ("timings", self.timings),
            ("resources", self.resources),
        ]:
            (self.root / name).write_text(json.dumps(data))
        before = self.db.read_bytes()
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "porchlight.ops.render_efficiency",
                "--db",
                str(self.db),
                "--manifest",
                str(self.root / "manifest"),
                "--timings",
                str(self.root / "timings"),
                "--resources",
                str(self.root / "resources"),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["advisory_only"])
        self.assertEqual(before, self.db.read_bytes())
