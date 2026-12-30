import copy
import json
import os
import unittest

from porchlight.ops.controller import Controller
from porchlight.ops.dispatcher import Dispatcher, config_load, write_atomic
from tests import test_ops_dispatcher as fixtures


class ReloadTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.DispatcherTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.d = Dispatcher(
            config_load(self.f.config),
            enable=True,
            transport=self.f.tr,
            clock=self.f.clock,
            queue_reload_path=self.f.config,
        )

    def add_job(self, job="new_ps4", source="c" * 64):
        m = fixtures.manifest(job, "ps4")
        m["input_sha256"] = source
        with Controller(self.f.db, clock=self.f.clock) as c:
            c.offer(m)
        cfg = copy.deepcopy(self.d.cfg)
        path = self.f.root / "ps4"
        cfg["jobs"][job] = {
            "ps4": {
                "manifest": str(path / (job + ".json")),
                "blend": str(path / (job + ".blend")),
                "root": self.f.native["ps4"],
            }
        }
        return m, cfg

    def status(self):
        with Controller(self.f.db, clock=self.f.clock, read_only=True) as c:
            return c.status()

    def test_active_vps_keeps_handle_and_new_ps4_launches_once(self):
        self.d.tick()
        self.assertEqual(len(self.f.tr.launches), 2)
        vps_handle = self.f.tr.proc["vps"]
        self.f.tr.complete_fixture("ps4")
        self.d.tick()
        self.assertIn(vps_handle, self.d.children.values())
        m, cfg = self.add_job()
        self.f.m["ps4"] = m
        # Fake transport normally reuses execution ID; give new attempt a distinct native identity.
        self.f.tr.execution_id = lambda worker, proc: "fixture-exec:new:" + worker
        write_atomic(self.f.config, cfg)
        result = self.d.tick()
        self.assertEqual(result["queue_reload"]["state"], "accepted")
        self.assertEqual(result["queue_reload"]["added"], ["new_ps4"])
        self.assertIn(vps_handle, self.d.children.values())
        self.assertEqual(len(self.f.tr.launches), 3)
        self.d.tick()
        self.assertEqual(len(self.f.tr.launches), 3)

    def test_invalid_core_change_keeps_heartbeat_and_prohibits_new_claim(self):
        self.d.tick()
        vps_handle = self.f.tr.proc["vps"]
        before = self.status()["allocations"][1]["expires_at"]
        self.f.now[0] += 5
        cfg = copy.deepcopy(self.d.cfg)
        cfg["ps4_ssh"]["identity_file"] = "/changed/key"
        write_atomic(self.f.config, cfg)
        r = self.d.tick()
        self.assertEqual(r["queue_reload"]["state"], "held")
        self.assertIn(vps_handle, self.d.children.values())
        self.assertEqual(len(self.f.tr.launches), 2)
        self.assertGreater(self.status()["allocations"][1]["expires_at"], before)
        self.assertNotEqual(self.d.cfg["ps4_ssh"]["identity_file"], "/changed/key")

    def test_removal_replace_and_unknown_job_hold(self):
        cfg = copy.deepcopy(self.d.cfg)
        del cfg["jobs"]["fixture"]
        write_atomic(self.f.config, cfg)
        self.assertEqual(self.d.tick()["queue_reload"]["state"], "held")
        cfg = copy.deepcopy(self.d.cfg)
        cfg["jobs"]["fixture"]["ps4"]["root"] = str(self.f.root / "ps4" / "other")
        write_atomic(self.f.config, cfg)
        self.assertEqual(self.d.tick()["queue_reload"]["state"], "held")
        cfg = copy.deepcopy(self.d.cfg)
        cfg["jobs"]["unknown"] = copy.deepcopy(cfg["jobs"]["fixture"])
        write_atomic(self.f.config, cfg)
        self.assertEqual(self.d.tick()["queue_reload"]["state"], "held")
        self.assertFalse(self.f.tr.launches)

    def test_partial_duplicate_keys_private_mode_and_symlink_hold(self):
        self.f.config.write_text("{")
        self.assertEqual(self.d.tick()["queue_reload"]["state"], "held")
        raw = json.dumps(self.d.cfg)
        self.f.config.write_text(raw[:-1] + ',"jobs":{}}')
        self.assertEqual(self.d.tick()["queue_reload"]["state"], "held")
        write_atomic(self.f.config, self.d.cfg)
        os.chmod(self.f.config, 0o644)
        self.assertEqual(self.d.tick()["queue_reload"]["state"], "held")
        target = self.f.root / "other.json"
        write_atomic(target, self.d.cfg)
        self.f.config.unlink()
        self.f.config.symlink_to(target)
        self.assertEqual(self.d.tick()["queue_reload"]["state"], "held")
        self.assertFalse(self.f.tr.launches)

    def test_wrong_worker_mapping_hold(self):
        m, cfg = self.add_job()
        cfg["jobs"][m["job_id"]] = {"vps": copy.deepcopy(cfg["jobs"]["fixture_vps"]["vps"])}
        write_atomic(self.f.config, cfg)
        self.assertEqual(self.d.tick()["queue_reload"]["state"], "held")

    def test_new_mapping_actual_stage_hash_still_checked_on_claim(self):
        self.d.tick()
        self.f.tr.complete_fixture("ps4")
        self.d.tick()
        m, cfg = self.add_job()
        self.f.m["ps4"] = m
        self.f.tr.bad_stage = True
        write_atomic(self.f.config, cfg)
        r = self.d.tick()
        self.assertEqual(r["queue_reload"]["state"], "accepted")
        self.assertEqual(len(self.f.tr.launches), 2)
        self.assertEqual(
            next(a["state"] for a in self.status()["allocations"] if a["job_id"] == m["job_id"]),
            "not_started",
        )

    def test_disabled_default_ignores_config_changes(self):
        d = Dispatcher(config_load(self.f.config), enable=True, transport=self.f.tr, clock=self.f.clock)
        self.f.config.write_text("{")
        r = d.tick()
        self.assertEqual(r["queue_reload"]["state"], "disabled")
        self.assertEqual(len(self.f.tr.launches), 2)
