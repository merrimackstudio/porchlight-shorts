import copy
import importlib.machinery
import importlib.util
import io
import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from porchlight.ops import control, dell, render_status
from porchlight.ops.controller import Controller, ControllerError, content_sha, dispatch_argv
from porchlight.ops.dispatcher import Dispatcher, Transport, receipt_entries, ssh_argv, validate_config
from tests import test_ops_dispatcher as fixtures

ROOT = Path(__file__).resolve().parents[1]


TEMPLATE = ROOT / "docs/dell-worker.example.json"


def configure_fixture():
    """Fill the committed placeholder template with synthetic test values."""
    cfg = json.loads(TEMPLATE.read_text())
    worker = cfg["workers"]["dell"]
    prefix = "/private/fixture-dell-worker"
    worker["prefix"] = prefix
    worker["host"] = "fixture-dell"
    worker["engines"] = ["BLENDER_EEVEE"]
    worker["runtime"] = {
        "blender": prefix + "/runtime/blender",
        "python_deps": prefix + "/deps",
        "source": prefix + "/source",
        "jobs_root": prefix + "/jobs",
    }
    cfg["dell_ssh"].update(host="fixture-dell.fixture-tailnet.ts.net", user="fixture-user")
    cfg["dell_ssh"]["identity_file"] = "/private/ssh/dell-test-key"
    cfg["dell_ssh"]["known_hosts_file"] = "/private/ssh/dell-known-hosts"
    return cfg


def load_native():
    loader = importlib.machinery.SourceFileLoader(
        "dell_test_native_worker", str(ROOT / "ops/worker/plotroar-render-worker")
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


native = load_native()


class ThreeWorkerTransport(fixtures.FakeTransport):
    def __init__(self, m, clock, roots):
        super().__init__({w: m for w in roots}, clock, roots)
        self.dell_probe = {}

    def probe(self, w):
        p = super().probe(w)
        if w == "dell":
            p.update(
                host=configure_fixture()["workers"]["dell"]["host"],
                temperature_c=50,
                free_bytes=20 * dell.GIB,
                on_ac=True,
            )
            p.update(self.dell_probe)
        return p

    def dry_run(self, w, argv):
        d = super().dry_run(w, argv)
        seg = next(s for s in self.manifests[w]["segments"] if s["worker"] == w)
        d["frame_range"] = [seg["start"], seg["end"]]
        d["destination"] = (
            f"{self.native_roots[w]}/{self.manifests[w]['job_id']}/"
            f"frames-{seg['start']:04d}-{seg['end']:04d}"
        )
        return d


class DellDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.DispatcherTests("test_observe_never_mutates_or_probes")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        os.chmod(self.f.root, 0o700)
        self.cfg = copy.deepcopy(self.f.cfg)
        self.db = self.f.root / "three.sqlite3"
        Controller.init(self.db)
        self.cfg["database"] = str(self.db)
        self.dell_config = configure_fixture()
        self.cfg["workers"].update(copy.deepcopy(self.dell_config["workers"]))
        self.cfg["dell_ssh"] = copy.deepcopy(self.dell_config["dell_ssh"])
        self.dell_prefix = self.cfg["workers"]["dell"]["prefix"]
        self.dell_host = self.cfg["workers"]["dell"]["host"]
        self.roots = {
            "vps": self.f.native["vps"],
            "ps4": self.f.native["ps4"],
            "dell": self.cfg["workers"]["dell"]["runtime"]["jobs_root"],
        }
        self.m = fixtures.manifest("three")
        self.m["input_sha256"] = "c" * 64
        self.m["settings"]["blender"] = "4.3.2"
        self.m["settings"]["frame_end"] = 360
        self.m["segments"] = dell.split_chunks(1, 360)
        self.cfg["jobs"] = {
            "three": {
                w: {
                    "manifest": self.cfg["workers"][w]["prefix"] + "/manifest.json",
                    "blend": self.cfg["workers"][w]["prefix"] + "/master.blend",
                    "root": self.roots[w],
                }
                for w in self.roots
            }
        }
        for w in ("vps", "ps4"):
            self.cfg["workers"][w]["blender_versions"] = ["4.3.2"]
        with Controller(self.db, clock=self.f.clock) as c:
            c.offer(self.m)
        self.tr = ThreeWorkerTransport(self.m, self.f.clock, self.roots)
        self.gate = self.f.root / "control.sqlite3"
        control.init(self.gate)
        self.change("resume", {})
        self.change("worker", {"worker": "vps", "enabled": True})
        self.change("worker", {"worker": "ps4", "enabled": True})
        self.snapshot()

    def change(self, action, payload):
        state = control.read_state(self.gate)
        return control.apply(
            self.gate,
            "owner@example.com",
            {
                "request_id": str(uuid.uuid4()),
                "revision": state["revision"],
                "action": action,
                "payload": payload,
            },
        )

    def snapshot(self, **changes):
        self.dell_node = {
            "worker": "dell",
            "online": True,
            "checked_at": self.f.clock(),
            "active_chunks": [],
            "temperature": [{"name": "coretemp", "c": 50}],
            "disk": {"free": 20 * dell.GIB},
            "on_ac": True,
        }
        self.dell_node.update(changes)
        nodes = [
            {
                "worker": w,
                "online": True,
                "checked_at": self.f.clock(),
                "active_chunks": [],
                "temperature": [{"c": 50}],
            }
            for w in ("vps", "ps4")
        ]
        fixtures.write(
            Path(self.cfg["status_snapshot"]),
            {"schema": 1, "checked_at": self.f.clock(), "nodes": [*nodes, self.dell_node]},
        )

    def dispatcher(self, gated=True):
        return Dispatcher(
            validate_config(self.cfg),
            enable=True,
            transport=self.tr,
            clock=self.f.clock,
            control_state=self.gate if gated else None,
        )

    def enable_dell(self, enabled=True):
        self.change("worker", {"worker": "dell", "enabled": enabled})

    def test_three_workers_claim_disjoint_chunks_once(self):
        self.enable_dell()
        d = self.dispatcher()
        with d.lock():
            observed = d.tick()
            d.tick()
        ranges = {}
        for w, argv in self.tr.launches:
            self.assertNotIn(w, ranges)
            ranges[w] = (int(argv[argv.index("--first") + 1]), int(argv[argv.index("--last") + 1]))
        self.assertEqual(ranges, {"vps": (1, 120), "ps4": (121, 240), "dell": (241, 360)})
        covered = [n for a, b in ranges.values() for n in range(a, b + 1)]
        self.assertEqual(sorted(covered), list(range(1, 361)))
        with Controller(self.db, clock=self.f.clock, read_only=True) as c:
            row = c.conn.execute("SELECT capabilities FROM workers WHERE name='dell'").fetchone()
            caps = json.loads(row["capabilities"])
        self.assertTrue(caps["requires_temperature"])
        self.assertEqual(caps["budget_mode"], "local")
        dell_argv = next(argv for w, argv in self.tr.launches if w == "dell")
        self.assertEqual(dell_argv[-2:], ["--thermal-limit", "70"])
        self.assertIn("dell", {w["worker"] for w in observed["workers"]})

    def test_dell_requires_explicit_operator_enable(self):
        self.assertNotIn("dell", control.read_state(self.gate)["workers"])
        with control.claim_gate(self.gate, "dell") as (allowed, _):
            self.assertFalse(allowed)
        self.dispatcher().tick()
        self.assertNotIn("dell", [w for w, _ in self.tr.launches])
        self.dispatcher(gated=False).tick()
        self.assertNotIn("dell", [w for w, _ in self.tr.launches])
        self.enable_dell()
        with control.claim_gate(self.gate, "dell") as (allowed, _):
            self.assertTrue(allowed)
        state = control.read_state(self.gate)["workers"]
        self.assertEqual(state, {"ps4": True, "vps": True, "dell": True})
        self.enable_dell(False)
        self.dispatcher().tick()
        self.assertNotIn("dell", [w for w, _ in self.tr.launches])
        self.enable_dell()
        self.dispatcher().tick()
        self.assertIn("dell", [w for w, _ in self.tr.launches])

    def test_existing_two_worker_config_remains_valid(self):
        self.assertIs(validate_config(self.f.cfg), self.f.cfg)
        self.assertEqual(set(self.f.cfg["workers"]), {"ps4", "vps"})

    def test_unsafe_snapshot_and_live_probes_block_only_dell(self):
        bad = [
            ({"temperature": []}, "dell_temperature_unknown"),
            ({"temperature": [{"c": float("nan")}]}, "dell_temperature_unknown"),
            ({"temperature": [{"c": None}]}, "dell_temperature_unknown"),
            ({"temperature": [{"c": 64.01}]}, "dell_thermal_gate"),
            ({"temperature": [{"c": 74}]}, "dell_thermal_gate"),
            ({"disk": {"free": dell.GUARDS["min_free_bytes"] - 1}}, "dell_disk_unknown_or_below_floor"),
            ({"disk": None}, "dell_disk_unknown_or_below_floor"),
            ({"on_ac": False}, "dell_ac_power_required"),
            ({"on_ac": None}, "dell_ac_power_required"),
        ]
        from porchlight.ops.dispatcher import readiness

        probe = self.tr.probe("dell")
        self.snapshot(temperature=[{"c": 64}], disk={"free": dell.GUARDS["min_free_bytes"]})
        self.assertTrue(readiness(self.cfg, "dell", {"dell": self.dell_node}, None, probe)[0])
        self.snapshot()
        for change, reason in bad:
            with self.subTest(change=change):
                node = dict(self.dell_node, **change)
                good, actual, _ = readiness(self.cfg, "dell", {"dell": node}, None)
                self.assertFalse(good)
                self.assertEqual(actual, reason)
        for change in (
            {"temperature_c": None},
            {"temperature_c": 68},
            {"free_bytes": 1},
            {"on_ac": False},
            {"host": self.f.cfg["workers"]["ps4"]["host"]},
            {"engines_active": ["blender"]},
        ):
            with self.subTest(probe=change):
                self.assertFalse(
                    readiness(self.cfg, "dell", {"dell": self.dell_node}, None, dict(probe, **change))[
                        0
                    ]
                )
        self.enable_dell()
        self.tr.dell_probe = {"on_ac": False}
        self.dispatcher().tick()
        self.assertEqual({w for w, _ in self.tr.launches}, {"ps4", "vps"})

    def test_final_preflight_blocks_dell_if_conditions_change(self):
        self.enable_dell()
        original = self.tr.probe
        calls = []

        def probe(w):
            p = original(w)
            if w == "dell":
                calls.append(w)
                if len(calls) > 1:
                    p["temperature_c"] = 69
            return p

        self.tr.probe = probe
        self.dispatcher().tick()
        self.assertNotIn("dell", [w for w, _ in self.tr.launches])
        with Controller(self.db, read_only=True) as c:
            states = {a["worker"]: a["state"] for a in c.status()["allocations"]}
        self.assertEqual(states["dell"], "not_started")

    def test_fixed_strict_ssh_and_no_shared_identity(self):
        args = Transport(validate_config(self.cfg)).argv(
            "dell", ["/usr/bin/python3", "-c", "print('x')"]
        )
        self.assertEqual(args[-2], self.cfg["dell_ssh"]["user"] + "@" + self.cfg["dell_ssh"]["host"])
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("UserKnownHostsFile=/private/ssh/dell-known-hosts", args)
        self.assertIn("/dev/null", args)
        self.assertEqual(shlex.split(args[-1]), ["/usr/bin/python3", "-c", "print('x')"])
        self.assertEqual(ssh_argv(self.cfg["ps4_ssh"])[-1], "worker-user@127.0.0.1")
        for key, value in (
            ("host", "example.invalid"),
            ("host", "-oProxyCommand=invalid"),
            ("host", "<dell-ssh-target>"),
            ("host", "127.0.0.1"),
            ("user", "root"),
            ("port", 0),
            ("identity_file", self.cfg["ps4_ssh"]["identity_file"]),
        ):
            with self.subTest(key=key, value=value):
                cfg = copy.deepcopy(self.cfg)
                cfg["dell_ssh"][key] = value
                with self.assertRaises(ControllerError):
                    validate_config(cfg)
        for field, value in (
            ("prefix", "/"),
            ("prefix", "/private/another-fixture-worker"),
            ("prefix", "<dell-paths>"),
            ("host", self.f.cfg["workers"]["ps4"]["host"]),
            ("blender_versions", ["4.0.2"]),
        ):
            cfg = copy.deepcopy(self.cfg)
            cfg["workers"]["dell"][field] = value
            with self.assertRaises(ControllerError):
                validate_config(cfg)
        cfg = copy.deepcopy(self.cfg)
        del cfg["dell_ssh"]
        with self.assertRaises(ControllerError):
            validate_config(cfg)

    def test_template_and_runtime_configuration(self):
        template = json.loads(TEMPLATE.read_text())
        text = TEMPLATE.read_text()
        for placeholder in ("<dell-ssh-target>", "<dell-paths>", "<dell-known-hosts-file>"):
            self.assertIn(placeholder, text)
        cfg = copy.deepcopy(self.cfg)
        cfg["workers"]["dell"] = template["workers"]["dell"]
        cfg["dell_ssh"] = template["dell_ssh"]
        with self.assertRaises(ControllerError):
            validate_config(cfg)

        worker = self.cfg["workers"]["dell"]
        claim = {
            "job_id": "three",
            "worker": "dell",
            "manifest_sha256": content_sha(self.m),
            "manifest": self.m,
            "first": 241,
            "last": 360,
            "claimed": True,
            "token": "a" * 32,
        }
        argv = dispatch_argv(
            claim,
            self.dell_prefix + "/manifest.json",
            self.dell_prefix + "/master.blend",
            self.roots["dell"],
        )
        transport = Transport(validate_config(self.cfg))
        for command in (argv, [*argv, "--dry-run"]):
            remote = shlex.split(transport.argv("dell", command)[-1])
            runtime = json.loads(remote[remote.index("--dell-runtime") + 1])
            self.assertEqual(
                runtime,
                {
                    "prefix": worker["prefix"],
                    "host": worker["host"],
                    "blender": worker["runtime"]["blender"],
                    "python_deps": worker["runtime"]["python_deps"],
                },
            )
        probe = dell.probe_source(worker)
        self.assertIn(repr(worker["prefix"]), probe)
        self.assertIn(repr(worker["runtime"]["blender"]), probe)

        for key in sorted(dell.RUNTIME_KEYS):
            cfg = copy.deepcopy(self.cfg)
            cfg["workers"]["dell"]["runtime"][key] = "/private/outside-fixture"
            with self.assertRaises(ControllerError):
                validate_config(cfg)
        cfg = copy.deepcopy(self.cfg)
        del cfg["workers"]["dell"]["runtime"]
        with self.assertRaises(ControllerError):
            validate_config(cfg)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            runtime = {
                "prefix": tmp,
                "host": self.dell_host,
                "blender": str(base / "blender"),
                "python_deps": str(base / "deps"),
            }
            with patch.object(native.socket, "gethostname", return_value=self.dell_host):
                self.assertEqual(native.load_dell_runtime(json.dumps(runtime)), runtime)
                guard = native.DellGuard([base], python_deps=runtime["python_deps"])
                self.assertEqual(guard.environment()["PYTHONPATH"], runtime["python_deps"])
                with self.assertRaisesRegex(ValueError, "runtime configuration required"):
                    native.load_dell_runtime(None)
                with self.assertRaisesRegex(ValueError, "outside worker directory"):
                    native.load_dell_runtime(
                        json.dumps(dict(runtime, blender="/private/outside-fixture"))
                    )
            with patch.object(native.socket, "gethostname", return_value="another-fixture"):
                with self.assertRaisesRegex(ValueError, "hostname mismatch"):
                    native.load_dell_runtime(json.dumps(runtime))

    def test_dell_receipt_and_transfer_use_remote_transport(self):
        transport = Transport(self.cfg)
        with patch("porchlight.ops.dispatcher.subprocess.run") as run:
            run.return_value = SimpleNamespace(stdout=b'{"state":"rendering"}')
            self.assertEqual(
                transport.receipt("dell", self.dell_prefix + "/jobs/a/frames-0001-0001"),
                {"state": "rendering"},
            )
            self.assertEqual(
                run.call_args.args[0][-2],
                self.cfg["dell_ssh"]["user"] + "@" + self.cfg["dell_ssh"]["host"],
            )
        claim = {
            "job_id": "three",
            "worker": "dell",
            "manifest_sha256": content_sha(self.m),
            "manifest": self.m,
            "first": 241,
            "last": 360,
            "claimed": True,
            "token": "a" * 32,
        }
        receipt = {
            "schema": 1,
            "job_id": "three",
            "worker": "dell",
            "manifest_sha256": content_sha(self.m),
            "input_sha256": self.m["input_sha256"],
            "settings": self.m["settings"],
            "frame_start": 241,
            "frame_end": 360,
            "host": "vps-fixture",
            "state": "failed",
            "error": "fixture",
        }
        with self.assertRaisesRegex(ControllerError, "host mismatch"):
            receipt_entries(claim, receipt, 1000, dell_host=self.dell_host)
        receipt["host"] = self.dell_host
        self.assertIsNone(receipt_entries(claim, receipt, 1000, dell_host=self.dell_host))
        self.assertIn("dell", dispatch_argv(claim, "/a/m.json", "/a/b.blend", "/a/jobs"))

    def test_split_chunks_and_overlap_rejection(self):
        segments = dell.split_chunks(1, 740)
        self.assertEqual([s["worker"] for s in segments], ["vps", "ps4", "dell"] * 2 + ["vps"])
        self.assertEqual(segments[-1]["end"], 740)
        self.assertTrue(all(1 <= s["end"] - s["start"] + 1 <= 120 for s in segments))
        m = copy.deepcopy(self.m)
        m["job_id"] = "overlap"
        m["segments"] = [{"worker": "dell", "start": 120, "end": 121}]
        with Controller(self.db, clock=self.f.clock) as c:
            with self.assertRaisesRegex(ControllerError, "overlapping"):
                c.offer(m)
        m["settings"]["frame_end"] = 360
        m["segments"] = [
            {"worker": "ps4", "start": 1, "end": 120},
            {"worker": "dell", "start": 120, "end": 240},
        ]
        with Controller(self.db, clock=self.f.clock) as c:
            with self.assertRaisesRegex(ControllerError, "overlapping"):
                c.offer(m)

    def test_controller_rejects_relaxed_dell_capabilities(self):
        caps = self.dispatcher().capability("dell", 50, None, True)
        with Controller(self.db, clock=self.f.clock) as c:
            c.register("dell", caps)
            for change in (
                {"requires_temperature": False},
                {"max_start_temperature_c": 71},
                {"budget_mode": "credits"},
            ):
                with self.assertRaises(ControllerError):
                    c.register("dell", dict(caps, **change))
            c.register("dell", dict(caps, temperature_c=65))
            self.assertFalse(c.claim("dell")["claimed"])

    def test_collector_includes_dell_and_marks_it_unreachable(self):
        fixture_root = self.f.root / "status"
        fixture_root.mkdir()
        out = self.f.root / "collected.json"

        def run(args, **kwargs):
            if args == ["dell-command"]:
                raise subprocess.CalledProcessError(1, args)
            return SimpleNamespace(stdout=json.dumps({"worker": "ps4", "online": True}))

        with patch.object(render_status, "snapshot", return_value={"worker": "vps"}):
            with patch.object(render_status.subprocess, "run", side_effect=run):
                data = render_status.collect(fixture_root, out, ["ps4-command"], ["dell-command"])
        self.assertEqual([n["worker"] for n in data["nodes"]], ["vps", "ps4", "dell"])
        self.assertFalse(data["nodes"][-1]["online"])
        with patch.object(render_status, "snapshot", return_value={"worker": "vps"}):
            with patch.object(
                render_status.subprocess,
                "run",
                return_value=SimpleNamespace(stdout=json.dumps(self.dell_node)),
            ):
                data = render_status.collect(fixture_root, out, dell_args=["dell-command"])
        self.assertEqual(data["nodes"][-1], self.dell_node)
        compile(dell.probe_source(self.cfg["workers"]["dell"]), "dell-probe", "exec")


class DellNativeGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.hw = self.root / "sys/class/hwmon/hwmon7"
        self.hw.mkdir(parents=True)
        (self.hw / "name").write_text("coretemp")
        (self.hw / "temp1_input").write_text("50000")
        (self.hw / "temp2_input").write_text("51000")
        ac = self.root / "sys/class/power_supply/AC"
        ac.mkdir(parents=True)
        (ac / "online").write_text("1")
        self.free = 20 * dell.GIB

        original_path = Path

        def mapped(value="."):
            text = str(value)
            if text.startswith("/sys/"):
                return original_path(str(self.root) + text)
            return original_path(value)

        for p in (
            patch.object(native, "Path", side_effect=mapped),
            patch.object(
                native.shutil, "disk_usage", side_effect=lambda _: SimpleNamespace(free=self.free)
            ),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.guard = native.DellGuard([self.root], python_deps=str(self.root / "deps"))

    def temp(self, c):
        (self.hw / "temp1_input").write_text(str(int(c * 1000)))

    def test_guard_profile_is_conservative_and_matches_dispatcher(self):
        g = dell.GUARDS
        self.assertEqual(dict(g), native.DELL_GUARDS)
        self.assertEqual(g["sensor"], "coretemp")
        self.assertLess(g["resume_c"], g["throttle_c"])
        self.assertLess(g["throttle_c"], g["pause_c"])
        self.assertLess(g["pause_c"], 70)
        self.assertLess(g["pause_c"], g["hard_limit_c"])
        self.assertLessEqual(g["hard_limit_c"], 70)
        self.assertGreaterEqual(g["min_free_bytes"], 10.5 * dell.GIB)
        self.assertTrue(g["require_ac"])
        self.assertEqual((g["max_cores"], g["throttled_cores"]), (2, 1))
        self.assertLessEqual(g["sample_seconds"], 0.25)
        self.assertGreater(g["frame_cooldown_seconds"], 0)

    def test_temperature_start_throttle_and_hard_limit(self):
        self.temp(64)
        self.assertEqual(self.guard.start(), 64)
        self.temp(64.5)
        with self.assertRaisesRegex(ValueError, "too warm"):
            self.guard.start()
        self.temp(65)
        self.guard()
        self.assertEqual(self.guard.threads(), 1)
        self.assertEqual(len(self.guard.allowed_cpus()), 1)
        self.temp(50)
        self.guard()
        self.assertEqual(self.guard.threads(), 1)  # remains throttled for this chunk
        self.temp(69.75)
        self.assertEqual(self.guard(), 69.75)
        self.temp(70)
        with self.assertRaisesRegex(ValueError, "hard limit"):
            self.guard()
        self.assertEqual(native.DellGuard([self.root], hard_limit=80).hard_limit, 70)

    def test_missing_sensor_battery_and_low_disk_fail_closed(self):
        ac = self.root / "sys/class/power_supply/AC/online"
        ac.write_text("0")
        with self.assertRaisesRegex(ValueError, "AC power"):
            self.guard()
        ac.unlink()
        with self.assertRaisesRegex(ValueError, "AC power"):
            self.guard()
        ac.write_text("1")
        self.free = dell.GUARDS["min_free_bytes"] - 1
        with self.assertRaisesRegex(ValueError, "disk"):
            self.guard()
        self.free += 1
        self.guard()
        (self.hw / "temp2_input").write_text("invalid")
        with self.assertRaisesRegex(RuntimeError, "unreadable"):
            self.guard()
        (self.hw / "temp1_input").unlink()
        (self.hw / "temp2_input").unlink()
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.guard()

    def test_frame_cooldown_pauses_until_cool(self):
        self.temp(68)
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            if seconds == dell.GUARDS["sample_seconds"]:
                self.temp(66 if len(sleeps) == 2 else 64)

        with patch.object(native.time, "sleep", side_effect=sleep):
            self.guard.between_frames()
        self.assertEqual(sleeps[0], 0.5)
        self.assertEqual(self.guard.pauses, 1)
        self.assertEqual(self.guard.last_temp, 64)

    def test_running_process_pauses_resumes_and_aborts(self):
        events = []

        class Proc:
            pid = 424242
            returncode = None

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                steps.append(1)
                if len(steps) == 1:
                    self.outer.temp(68)
                elif len(steps) == 2:
                    self.outer.temp(66)
                elif len(steps) == 3:
                    self.outer.temp(64)
                else:
                    self.outer.temp(70)
                raise subprocess.TimeoutExpired("fixture", timeout)

        steps = []
        proc = Proc()
        proc.outer = self
        with (
            patch.object(native.subprocess, "Popen", return_value=proc) as popen,
            patch.object(self.guard, "restrict"),
            patch.object(native.os, "killpg", side_effect=lambda pid, sig: events.append((pid, sig))),
            patch.object(native, "stop_dell_child") as stop,
        ):
            with self.assertRaisesRegex(ValueError, "hard limit"):
                native.run_dell(["fixture"], io.BytesIO(), self.guard)
        self.assertEqual(events, [(proc.pid, signal.SIGSTOP), (proc.pid, signal.SIGCONT)])
        stop.assert_called_once_with(proc)
        self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_native_worker_renders_dell_frames_with_portable_blender(self):
        base = self.root / "worker"
        base.mkdir()
        blender = base / "blender"
        blender.write_text("fixture")
        blender.chmod(0o700)
        blend = base / "master.blend"
        blend.write_bytes(b"fixture blend")
        m = fixtures.manifest("native", "dell")
        import hashlib

        m["input_sha256"] = hashlib.sha256(blend.read_bytes()).hexdigest()
        m["settings"]["blender"] = "4.3.2"
        manifest = base / "manifest.json"
        manifest.write_text(json.dumps(m))
        root = base / "jobs"
        argv = [
            "worker",
            "--manifest",
            str(manifest),
            "--blend",
            str(blend),
            "--worker",
            "dell",
            "--first",
            "1",
            "--last",
            "2",
            "--root",
            str(root),
            "--thermal-limit",
            "70",
        ]
        fixture = configure_fixture()["workers"]["dell"]
        configured = dict(
            prefix=str(base),
            host=fixture["host"],
            blender=str(blender),
            python_deps=str(base / "deps"),
        )
        argv += ["--dell-runtime", json.dumps(configured)]
        commands = []

        def run(cmd, log, guard=None, status_cb=None):
            commands.append(cmd)
            frame = int(cmd[cmd.index("-f") + 1])
            output = root / "native/frames-0001-0002" / f"frame_{frame:04d}.png"
            output.write_bytes(fixtures.png(frame))
            self.temp(66)

        with (
            patch.object(native.socket, "gethostname", return_value=configured["host"]),
            patch.object(native, "active_engines", return_value=[]),
            patch.object(native, "dell_scene_settings", return_value=m["settings"]),
            patch.object(native, "run_checked", side_effect=run),
            patch.object(native, "verify_images", return_value=({}, [])),
            patch.object(native.time, "sleep") as sleep,
            patch.object(sys, "argv", argv),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertEqual(native.main(), 0)
        self.assertEqual(len(commands), 2)
        self.assertEqual(commands[0][0], str(blender))
        self.assertEqual(commands[0][commands[0].index("-t") + 1], "2")
        self.assertEqual(commands[1][commands[1].index("-t") + 1], "1")
        self.assertEqual([c[-1] for c in commands], ["1", "2"])
        self.assertEqual(
            [c.args[0] for c in sleep.call_args_list].count(0.5),
            2,
        )
        status = json.loads((root / "native/frames-0001-0002/status.json").read_text())
        self.assertEqual(status["state"], "validated")
        self.assertEqual(status["host"], configured["host"])
        self.assertTrue((base / ".plotroar-dell-render.lock").exists())
