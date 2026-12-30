import copy
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path

from porchlight.ops.controller import (
    Controller,
    ControllerError,
    content_sha,
    dispatch_argv,
)


def settings():
    return {
        "blender": "4.0.2",
        "engine": "BLENDER_EEVEE",
        "width": 2,
        "height": 3,
        "resolution_percent": 100,
        "fps": 24,
        "fps_base": 1.0,
        "frame_start": 1,
        "frame_end": 4,
        "frame_step": 1,
        "format": "PNG",
        "color_mode": "RGB",
        "color_depth": "8",
        "view_transform": "AgX",
        "camera": "fixture",
        "cycles_device": None,
        "samples": 16,
    }


def manifest(job="fixture", segments=None):
    return {
        "schema": 1,
        "job_id": job,
        "input_sha256": "a" * 64,
        "settings": settings(),
        "segments": segments
        or [{"worker": "ps4", "start": 1, "end": 2}, {"worker": "vps", "start": 3, "end": 4}],
    }


def caps(worker="ps4", temperature=69, credits=None, ready=True):
    return {
        "blender_versions": ["4.0.2"],
        "engines": ["BLENDER_EEVEE"],
        "ready": ready,
        "requires_temperature": worker == "ps4",
        "temperature_c": temperature,
        "max_start_temperature_c": 71 if worker == "ps4" else None,
        "budget_mode": "credits" if worker == "vps" else "local",
        "credit_remaining": credits,
        "min_credit_headroom": 10 if worker == "vps" else 0,
    }


def png(seed=0):
    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0)
    raw = b"".join(b"\0" + bytes([seed] * 6) for _ in range(3))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def receipt(c, artifact):
    artifact.mkdir()
    m = c["manifest"]
    outputs = []
    for n in range(c["first"], c["last"] + 1):
        f = artifact / f"frame_{n:04d}.png"
        data = png(n)
        f.write_bytes(data)
        outputs.append(
            {"frame": n, "name": f.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        )
    return {
        "schema": 1,
        "job_id": c["job_id"],
        "worker": c["worker"],
        "host": "plotroar-ps4" if c["worker"] == "ps4" else "vps-test",
        "manifest_sha256": content_sha(m),
        "input_sha256": m["input_sha256"],
        "settings": m["settings"],
        "frame_start": c["first"],
        "frame_end": c["last"],
        "state": "validated",
        "frames_present": len(outputs),
        "outputs": outputs,
        "ffprobe": {"codec_name": "png", "width": 2, "height": 3, "nb_read_frames": str(len(outputs))},
    }


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "control.db"
        Controller.init(self.db)
        self.clock = [1000.0]
        self.c = Controller(self.db, clock=lambda: self.clock[0])

    def tearDown(self):
        self.c.close()
        self.tmp.cleanup()

    def offer(self, m=None):
        return self.c.offer(m or manifest(), required_credit=4)

    def claim(self, w="ps4"):
        self.c.register(w, caps(w, credits=20 if w == "vps" else None))
        return self.c.claim(w)

    def test_init_refuses_unrelated_database(self):
        p = self.root / "unrelated.db"
        p.touch()
        with self.assertRaises(ControllerError):
            Controller.init(p)

    def test_offer_idempotent_and_manifest_immutable(self):
        a = self.offer()
        self.assertFalse(a["already_offered"])
        self.assertTrue(self.offer()["already_offered"])
        bad = manifest()
        bad["input_sha256"] = "b" * 64
        with self.assertRaises(ControllerError):
            self.offer(bad)
        overlap = manifest(
            "overlap",
            [{"worker": "ps4", "start": 1, "end": 3}, {"worker": "vps", "start": 3, "end": 4}],
        )
        with self.assertRaises(ControllerError):
            self.offer(overlap)
        copied = manifest("same-source-new-id")
        with self.assertRaises(ControllerError):
            self.offer(copied)

    def test_credit_thermal_stale_and_capability_gate(self):
        self.offer()
        self.c.register("ps4", caps(temperature=None))
        self.assertEqual(self.c.claim("ps4")["reason"], "thermal_headroom_unknown_or_insufficient")
        self.c.register("ps4", caps(temperature=71))
        self.assertFalse(self.c.claim("ps4")["claimed"])
        self.c.register("vps", caps("vps", credits=13))
        self.assertEqual(self.c.claim("vps")["reason"], "credit_headroom_unknown_or_insufficient")
        self.c.register("vps", caps("vps", credits=35))
        self.clock[0] += 61
        self.assertEqual(self.c.claim("vps")["reason"], "stale_telemetry")
        c = caps("vps", credits=35)
        c["blender_versions"] = ["4.1.0"]
        self.c.register("vps", c)
        self.assertEqual(self.c.claim("vps")["reason"], "renderer_unsupported")
        self.c.register("vps", caps("vps", credits=35))
        self.assertTrue(self.c.claim("vps")["claimed"])

    def test_concurrent_claim_one_worker_and_distinct_workers(self):
        self.offer()
        self.c.register("ps4", caps())
        self.c.register("vps", caps("vps", credits=20))
        b = threading.Barrier(3)
        results = []
        errors = []

        def run(w):
            try:
                with Controller(self.db, clock=lambda: self.clock[0]) as c:
                    b.wait()
                    results.append(c.claim(w))
            except BaseException as e:
                errors.append(e)

        ts = [threading.Thread(target=run, args=(w,)) for w in ("ps4", "ps4", "vps")]
        for t in ts:
            t.start()
        for t in ts:
            t.join(10)
        self.assertFalse(errors)
        self.assertEqual(sum(r["claimed"] for r in results), 2)
        self.assertEqual(len({r["allocation"] for r in results if r["claimed"]}), 2)

    def test_stale_lease_never_auto_reissues(self):
        self.offer()
        a = self.claim()
        self.clock[0] += 121
        self.assertEqual(self.c.status()["allocations"][0]["effective_state"], "uncertain")
        self.c.register("ps4", caps())
        self.assertEqual(self.c.claim("ps4")["reason"], "worker_uncertain")
        with self.assertRaises(ControllerError):
            self.c.retry(a["allocation"], "not proof")
        self.c.reconcile(a["token"], "not_started", "SSM confirms never submitted")
        self.c.retry(a["allocation"], "confirmed no remote process or output")
        n = self.c.claim("ps4")
        self.assertEqual(n["attempt"], 2)
        self.assertNotEqual(n["token"], a["token"])

    def test_started_and_external_execution_history(self):
        self.offer()
        a = self.claim()
        self.c.heartbeat(a["token"], started=True, external_execution_id="ssm-1")
        with self.assertRaises(ControllerError):
            self.c.heartbeat(a["token"], external_execution_id="ssm-2")
        with self.assertRaises(ControllerError):
            self.c.reconcile(a["token"], "not_started", "untrue")
        self.c.reconcile(a["token"], "failed", "verified nonzero exit on ssm-1")
        self.c.retry(a["allocation"], "new isolated output root")
        n = self.c.claim("ps4")
        with self.assertRaises(ControllerError):
            self.c.heartbeat(n["token"], external_execution_id="ssm-1")
        self.c.heartbeat(n["token"], external_execution_id="ssm-2")
        self.assertEqual(len(self.c.list()["executions"]), 2)

    def test_validated_completion_and_duplicate_protection(self):
        self.offer()
        a = self.claim()
        self.c.heartbeat(a["token"], external_execution_id="cmd-ps4")
        art = self.root / "output"
        r = receipt(a, art)
        got = self.c.complete(a["token"], r, art)
        self.assertEqual(got["state"], "validated")
        self.assertTrue(self.c.complete(a["token"], r, art)["already_complete"])
        with self.assertRaises(ControllerError):
            self.c.retry(a["allocation"], "cannot retry validated")

    def test_wrong_receipt_and_corrupt_artifact_fail_closed(self):
        self.offer()
        a = self.claim()
        art = self.root / "out"
        r = receipt(a, art)
        bad = copy.deepcopy(r)
        bad["manifest_sha256"] = "b" * 64
        with self.assertRaises(ControllerError):
            self.c.complete(a["token"], bad, art)
        bad = copy.deepcopy(r)
        bad["outputs"][1]["frame"] = 1
        with self.assertRaises(ControllerError):
            self.c.complete(a["token"], bad, art)
        f = art / "frame_0001.png"
        raw = f.read_bytes()
        f.write_bytes(raw[:-1] + b"\0")
        bad = copy.deepcopy(r)
        bad["outputs"][0]["sha256"] = hashlib.sha256(f.read_bytes()).hexdigest()
        with self.assertRaises(ControllerError):
            self.c.complete(a["token"], bad, art)
        self.assertEqual(self.c.list()["allocations"][0]["state"], "leased")

    def test_expired_completion_requires_reconcile(self):
        self.offer()
        a = self.claim()
        art = self.root / "out"
        r = receipt(a, art)
        self.clock[0] += 121
        with self.assertRaises(ControllerError):
            self.c.complete(a["token"], r, art)
        self.assertEqual(
            self.c.reconcile(a["token"], "validated", "verified remote exit/receipt", r, art)["state"],
            "validated",
        )

    def test_adopt_verified_historical_no_fake_claim(self):
        m = manifest()
        self.offer(m)
        a = {"job_id": m["job_id"], "worker": "ps4", "first": 1, "last": 2, "manifest": m}
        art = self.root / "out"
        r = receipt(a, art)
        self.c.adopt_completed(
            m["job_id"], "ps4", 1, 2, r, art, "old-ssm", "verified SSM + transferred frames"
        )
        row = self.c.list()["allocations"][0]
        self.assertEqual(
            (row["state"], row["attempt"], row["external_execution_id"]), ("validated", 0, "old-ssm")
        )
        self.assertEqual(self.c.list()["executions"][0]["attempt"], 0)
        self.assertEqual(self.claim()["reason"], "no_queued_allocation")

    def test_publish_gate_and_idempotency(self):
        self.offer()
        with self.assertRaises(ControllerError):
            self.c.reserve_publish("fixture", "youtube", "c" * 64, "approval")
        for w in ("ps4", "vps"):
            a = self.claim(w)
            art = self.root / w
            r = receipt(a, art)
            self.c.complete(a["token"], r, art)
        self.c.reserve_publish("fixture", "youtube", "c" * 64, "approval-1")
        with self.assertRaises(ControllerError):
            self.c.reserve_publish("fixture", "youtube", "c" * 64, "approval-1")
        i = self.c.reserve_publish("fixture", "tiktok", "c" * 64, "approval-2")
        self.c.confirm_publish(i["token"], "post123", "https://www.tiktok.com/@test/video/post123")
        self.assertEqual(self.c.status()["publications"][1]["state"], "confirmed")

    def test_partial_manifest_blocks_publish(self):
        self.offer(manifest("partial", [{"worker": "ps4", "start": 1, "end": 2}]))
        a = self.claim()
        art = self.root / "out"
        r = receipt(a, art)
        self.c.complete(a["token"], r, art)
        with self.assertRaises(ControllerError):
            self.c.reserve_publish("partial", "youtube", "c" * 64, "approval")

    def test_dispatch_argv_strict_paths_and_manifest(self):
        self.offer()
        a = self.claim()
        argv = dispatch_argv(
            a,
            "/home/plotroar/private/manifest.json",
            "/home/plotroar/private/master.blend",
            "/home/plotroar/private/jobs",
        )
        self.assertEqual(argv[0], "/usr/local/bin/plotroar-render-worker")
        self.assertEqual(argv[-2:], ["--thermal-limit", "78"])
        with self.assertRaises(ControllerError):
            dispatch_argv(a, "/tmp/../fixture.json", "/tmp/master.blend", "/tmp/jobs")
        wrong = dict(a, first=2)
        with self.assertRaises(ControllerError):
            dispatch_argv(wrong, "/tmp/m.json", "/tmp/master.blend", "/tmp/jobs")

    def test_cli_and_readonly_status(self):
        db = self.root / "cli.db"

        def cli(*args):
            p = subprocess.run(
                [sys.executable, "-B", "-m", "porchlight.ops.controller", "--db", str(db), *args],
                text=True,
                capture_output=True,
                check=True,
            )
            return json.loads(p.stdout)

        self.assertTrue(cli("init")["created"])
        m = self.root / "manifest.json"
        m.write_text(json.dumps(manifest()))
        c = self.root / "caps.json"
        c.write_text(json.dumps(caps()))
        cli("offer", "--manifest", str(m))
        cli("register", "--worker", "ps4", "--capabilities", str(c))
        a = cli("claim", "--worker", "ps4")
        self.assertTrue(a["claimed"])
        self.assertEqual(cli("status")["allocations"][0]["state"], "leased")
        with Controller(db, read_only=True) as ctl:
            with self.assertRaises(ControllerError):
                ctl.offer(manifest("new"))


if __name__ == "__main__":
    unittest.main()
