import copy
import hashlib
import json
import os
import pwd
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from porchlight.ops.controller import Controller, ControllerError, content_sha
from porchlight.ops.dispatcher import (
    Dispatcher,
    Transport,
    config_load,
    credit_value,
    receipt_entries,
    ssh_argv,
)


def manifest(job="fixture", worker="ps4"):
    return {
        "schema": 1,
        "job_id": job,
        "input_sha256": "a" * 64 if worker == "ps4" else "b" * 64,
        "settings": {
            "blender": "4.0.2",
            "engine": "BLENDER_EEVEE",
            "width": 2,
            "height": 3,
            "resolution_percent": 100,
            "fps": 24,
            "fps_base": 1.0,
            "frame_start": 1,
            "frame_end": 2,
            "frame_step": 1,
            "format": "PNG",
            "color_mode": "RGB",
            "color_depth": "8",
            "view_transform": "AgX",
            "camera": "fixture",
            "cycles_device": None,
            "samples": 16,
        },
        "segments": [{"worker": worker, "start": 1, "end": 2}],
    }


def png(seed=0):
    def chunk(k, p):
        return struct.pack(">I", len(p)) + k + p + struct.pack(">I", zlib.crc32(k + p) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0)
    raw = b"".join(b"\0" + bytes([seed] * 6) for _ in range(3))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def write(path, obj):
    path.write_text(json.dumps(obj))
    os.chmod(path, 0o600)


class FakeProc:
    def __init__(self):
        self.pid = 12345
        self.returncode = None

    def poll(self):
        return self.returncode


class FakeTransport:
    def __init__(self, manifests, clock, native_roots):
        self.manifests = manifests
        self.clock = clock
        self.native_roots = native_roots
        self.launches = []
        self.probes = []
        self.proc = {}
        self.busy = set()
        self.bad_stage = False
        self.bad_dry = False
        self.receipts = {}
        self.copy_corrupt = False
        self.copy_calls = 0

    def probe(self, w):
        self.probes.append(w)
        return {
            "host": "plotroar-ps4" if w == "ps4" else "vps-fixture",
            "observed_at": self.clock(),
            "engines_active": ["blender"] if w in self.busy else [],
            "temperature_c": 68,
            "blender_present": True,
            "ffmpeg_present": True,
            "ffprobe_present": True,
        }

    def verify_stage(self, w, stage, prefix):
        m = self.manifests[w]
        return {
            "manifest_sha256": content_sha(m),
            "input_sha256": "0" * 64 if self.bad_stage else m["input_sha256"],
        }

    def dry_run(self, w, argv):
        m = self.manifests[w]
        return {
            "state": "dry-run passed",
            "manifest_sha256": "0" * 64 if self.bad_dry else content_sha(m),
            "settings": m["settings"],
            "worker": w,
            "frame_range": [1, 2],
            "destination": f"{self.native_roots[w]}/{m['job_id']}/frames-0001-0002",
        }

    def launch(self, w, argv, log):
        self.launches.append((w, argv))
        p = FakeProc()
        self.proc[w] = p
        return p

    def execution_id(self, w, proc):
        return "fixture-exec:" + w

    def receipt(self, w, native_folder):
        if w not in self.receipts:
            raise OSError("no actual terminal receipt")
        return copy.deepcopy(self.receipts[w])

    def complete_fixture(self, w, failed=False):
        m = self.manifests[w]
        r = {
            "schema": 1,
            "job_id": m["job_id"],
            "worker": w,
            "manifest_sha256": content_sha(m),
            "input_sha256": m["input_sha256"],
            "settings": m["settings"],
            "frame_start": 1,
            "frame_end": 2,
            "host": "plotroar-ps4" if w == "ps4" else "vps-fixture",
        }
        if failed:
            r.update(state="failed", error="synthetic verified failure")
        else:
            r.update(
                state="validated",
                frames_present=2,
                outputs=[
                    {
                        "frame": i,
                        "name": f"frame_{i:04d}.png",
                        "bytes": len(png(i)),
                        "sha256": hashlib.sha256(png(i)).hexdigest(),
                    }
                    for i in (1, 2)
                ],
                ffprobe={"codec_name": "png", "width": 2, "height": 3, "nb_read_frames": "2"},
            )
        self.receipts[w] = r
        self.proc[w].returncode = 1 if failed else 0

    def copy_frames(self, w, native_folder, entries, dest, cap):
        self.copy_calls += 1
        dest.mkdir(mode=0o700)
        for e in entries:
            i = int(e["name"][6:10])
            (dest / e["name"]).write_bytes(png(9 if self.copy_corrupt else i))


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "controller.sqlite3"
        Controller.init(self.db)
        self.now = [1000.0]
        self.clock = lambda: self.now[0]
        self.m = {"ps4": manifest(), "vps": manifest("fixture_vps", "vps")}
        self.native = {w: str(self.root / w / "jobs") for w in self.m}
        self.cfg = {
            "schema": 1,
            "enabled": True,
            "database": str(self.db),
            "state_dir": str(self.root / "state"),
            "artifact_dir": str(self.root / "artifacts"),
            "ps4_ssh": {
                "host": "127.0.0.1",
                "port": 2222,
                "user": "worker-user",
                "identity_file": "/private/ssh/test-key",
                "known_hosts_file": "/private/ssh/test-hosts",
            },
            "status_snapshot": str(self.root / "snapshot.json"),
            "credit_sample": str(self.root / "credit.json"),
            "workers": {
                w: {
                    "prefix": str(self.root / w),
                    "host": "plotroar-ps4" if w == "ps4" else "vps-fixture",
                    "blender_versions": ["4.0.2"],
                    "engines": ["BLENDER_EEVEE"],
                    "min_credit_headroom": 200 if w == "vps" else 0,
                }
                for w in self.m
            },
            "jobs": {
                mm["job_id"]: {
                    w: {
                        "manifest": str(self.root / w / "manifest.json"),
                        "blend": str(self.root / w / "master.blend"),
                        "root": self.native[w],
                    }
                }
                for w, mm in self.m.items()
            },
            "max_transfer_bytes": 1024 * 1024,
            "min_disk_free_bytes": 0,
            "snapshot_max_age": 60,
            "credit_max_age": 300,
            "interval_seconds": 5,
            "lease_ttl": 180,
            "max_runtime_seconds": 3600,
        }
        self.cfg["workers"]["vps"]["run_as"] = "render-test"
        self.config = self.root / "config.json"
        write(self.config, self.cfg)
        self.snapshot()
        self.credit()
        with Controller(self.db, clock=self.clock) as c:
            for m in self.m.values():
                c.offer(m, required_credit=30)
        self.tr = FakeTransport(self.m, self.clock, self.native)

    def tearDown(self):
        self.tmp.cleanup()

    def snapshot(self, active=None, temperature=69):
        active = active or {}
        write(
            Path(self.cfg["status_snapshot"]),
            {
                "schema": 1,
                "checked_at": self.clock(),
                "nodes": [
                    {
                        "worker": w,
                        "online": True,
                        "checked_at": self.clock(),
                        "active_chunks": active.get(w, []),
                        "temperature": [{"c": temperature}],
                    }
                    for w in self.m
                ],
            },
        )

    def credit(self, remaining=2304, guard=True):
        c = {
            "schema": 1,
            "source": "aws_cloudwatch_cpu_credit_balance",
            "verified": True,
            "observed_at": self.clock(),
            "unit": "cpu_credits",
            "credit_remaining": remaining,
        }
        if guard:
            c["billing_guard"] = {
                "policy": "standard_no_surplus",
                "verified": True,
                "observed_at": self.clock(),
                "source": "aws_ec2_credit_specification",
                "cpu_credit_mode": "standard",
            }
        write(Path(self.cfg["credit_sample"]), c)

    def state(self, w):
        with Controller(self.db, clock=self.clock, read_only=True) as c:
            return next(a["state"] for a in c.status()["allocations"] if a["worker"] == w)

    def dispatcher(self, enable=True):
        return Dispatcher(config_load(self.config), enable=enable, transport=self.tr, clock=self.clock)

    def test_observe_never_mutates_or_probes(self):
        d = self.dispatcher(enable=False)
        r = d.tick()
        self.assertEqual(r["mode"], "observe")
        self.assertFalse(Path(self.cfg["state_dir"]).exists())
        self.assertFalse(self.tr.probes or self.tr.launches)
        self.assertEqual(self.state("ps4"), "queued")

    def test_billing_and_cpu_credit_distinct(self):
        self.assertEqual(credit_value(self.cfg, self.clock())[0], 2304)
        self.credit(guard=False)
        self.assertIsNone(credit_value(self.cfg, self.clock())[0])
        self.credit(remaining=210)
        d = self.dispatcher()
        d.tick()
        self.assertEqual(self.state("vps"), "queued")  # 200 reserve + 30 estimate
        self.assertEqual(self.state("ps4"), "running")

    def test_snapshot_stale_prevents_all_claims(self):
        self.now[0] += 61
        self.dispatcher().tick()
        self.assertFalse(self.tr.launches)
        self.assertEqual(self.state("ps4"), "queued")

    def test_active_native_or_live_engine_prevents_claim(self):
        self.snapshot(active={"ps4": [{"state": "rendering"}]})
        self.tr.busy.add("vps")
        self.dispatcher().tick()
        self.assertFalse(self.tr.launches)

    def test_launch_and_complete_both_verified(self):
        d = self.dispatcher()
        with d.lock():
            d.tick()
            self.assertEqual({w for w, _ in self.tr.launches}, {"ps4", "vps"})
            self.assertEqual(self.state("ps4"), "running")
            self.tr.complete_fixture("ps4")
            self.tr.complete_fixture("vps")
            d.tick()
        self.assertEqual(self.state("ps4"), "validated")
        self.assertEqual(self.state("vps"), "validated")
        self.assertEqual(self.tr.copy_calls, 2)
        self.assertEqual(len(self.tr.launches), 2)

    def test_stage_hash_mismatch_never_launches(self):
        self.tr.bad_stage = True
        self.dispatcher().tick()
        self.assertFalse(self.tr.launches)
        self.assertEqual(self.state("ps4"), "not_started")

    def test_dry_run_mismatch_never_launches(self):
        self.tr.bad_dry = True
        self.dispatcher().tick()
        self.assertFalse(self.tr.launches)
        self.assertEqual(self.state("ps4"), "not_started")

    def test_missing_terminal_receipt_uncertain_no_duplicate(self):
        d = self.dispatcher()
        d.tick()
        self.tr.proc["ps4"].returncode = 255
        d.tick()
        d.tick()
        self.assertEqual(self.state("ps4"), "uncertain")
        self.assertEqual(sum(w == "ps4" for w, _ in self.tr.launches), 1)

    def test_restart_accepts_terminal_receipt_only(self):
        d = self.dispatcher()
        d.tick()
        self.tr.complete_fixture("ps4")
        restarted = self.dispatcher()
        restarted.tick()
        self.assertEqual(self.state("ps4"), "validated")
        self.assertEqual(self.state("vps"), "uncertain")
        self.assertEqual(len(self.tr.launches), 2)

    def test_failed_receipt_requires_matching_identity(self):
        d = self.dispatcher()
        d.tick()
        self.tr.complete_fixture("ps4", failed=True)
        self.tr.complete_fixture("vps", failed=True)
        self.tr.receipts["vps"]["input_sha256"] = "0" * 64
        d.tick()
        self.assertEqual(self.state("ps4"), "failed")
        self.assertEqual(self.state("vps"), "uncertain")

    def test_corrupt_transferred_frame_never_complete(self):
        d = self.dispatcher()
        d.tick()
        self.tr.complete_fixture("ps4")
        self.tr.copy_corrupt = True
        d.tick()
        self.assertEqual(self.state("ps4"), "uncertain")

    def test_bounded_receipt_rejects_duplicate_names(self):
        d = self.dispatcher()
        d.tick()
        self.tr.complete_fixture("ps4")
        r = self.tr.receipts["ps4"]
        record = d.records()[0][1]
        if record["claim"]["worker"] != "ps4":
            record = d.records()[1][1]
        with self.assertRaises(ControllerError):
            receipt_entries(record["claim"], r, 32)
        bad = copy.deepcopy(r)
        bad["outputs"][1] = bad["outputs"][0]
        with self.assertRaises(ControllerError):
            receipt_entries(record["claim"], bad, 100000)

    def test_real_local_stage_subprocess_and_copy(self):
        # Local fixture runs under current non-root test identity.
        if os.geteuid() == 0:
            self.skipTest("real local fixture must not execute native worker as root")
        cfg = copy.deepcopy(self.cfg)
        cfg["workers"]["vps"]["run_as"] = pwd.getpwuid(os.geteuid()).pw_name
        trans = Transport(cfg)
        w = self.root / "vps"
        w.mkdir()
        blend = w / "master.blend"
        blend.write_bytes(b"synthetic")
        m = manifest("local", "vps")
        m["input_sha256"] = hashlib.sha256(b"synthetic").hexdigest()
        mp = w / "manifest.json"
        write(mp, m)
        stage = {"manifest": str(mp), "blend": str(blend), "root": str(w / "jobs")}
        self.assertEqual(
            trans.verify_stage("vps", stage, str(w)),
            {"manifest_sha256": content_sha(m), "input_sha256": m["input_sha256"]},
        )
        f = w / "frame_0001.png"
        f.write_bytes(png(1))
        dest = w / "copy"
        trans.copy_frames("vps", str(w), [{"name": f.name, "bytes": f.stat().st_size}], dest, 1024)
        self.assertEqual((dest / f.name).read_bytes(), f.read_bytes())
        ssh = trans.argv("ps4", ["/usr/bin/python3", "-c", "print('test')", "/path/a;echo x"])
        self.assertEqual(ssh[:-1], ssh_argv(cfg["ps4_ssh"]))
        self.assertIn("'/path/a;echo x'", ssh[-1])

    def test_root_dispatch_uses_nonroot_runuser_and_strict_loopback(self):
        transport = Transport(self.cfg)
        with patch("porchlight.ops.dispatcher.os.geteuid", return_value=0):
            self.assertEqual(
                transport.argv("vps", ["/usr/local/bin/plotroar-render-worker"]),
                [
                    "/usr/sbin/runuser",
                    "-u",
                    "render-test",
                    "--",
                    "/usr/local/bin/plotroar-render-worker",
                ],
            )
        bad = copy.deepcopy(self.cfg["ps4_ssh"])
        bad["host"] = "1.2.3.4"
        with self.assertRaises(ControllerError):
            ssh_argv(bad)

    def test_cli_observe_and_config_privacy(self):
        p = subprocess.run(
            [sys.executable, "-B", "-m", "porchlight.ops.dispatcher", "--config", str(self.config)],
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(p.stdout)["mode"], "observe")
        os.chmod(self.config, 0o644)
        with self.assertRaises(ControllerError):
            config_load(self.config)


if __name__ == "__main__":
    unittest.main()
