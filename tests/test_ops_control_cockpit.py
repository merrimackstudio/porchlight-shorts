import copy
import http.client
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from porchlight.ops import control
from porchlight.ops.cockpit import CSRF, create_server, validate_config
from porchlight.ops.controller import Controller
from porchlight.ops.dispatcher import Dispatcher, config_load
from tests import test_ops_dispatcher as fixtures

ACTOR = "operator@example.invalid"
OTHER = "other@example.invalid"
ORIGIN = "https://fixture.tailnet.ts.net:4430"
HOST = "fixture.tailnet.ts.net:4430"


def req(revision, action, payload=None, ident=None):
    return {
        "request_id": ident or str(uuid.uuid4()),
        "revision": revision,
        "action": action,
        "payload": payload or {},
    }


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "control.db"
        control.init(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fail_closed_initial_and_idempotent_revision(self):
        self.assertTrue(control.view(self.path)["paused"])
        r = req(0, "worker", {"worker": "ps4", "enabled": True})
        first = control.apply(self.path, ACTOR, r)
        self.assertEqual(first["revision"], 1)
        self.assertTrue(control.apply(self.path, ACTOR, r)["idempotent_replay"])
        self.assertEqual(len(control.view(self.path)["audit"]), 1)
        with self.assertRaises(control.Conflict):
            control.apply(self.path, ACTOR, req(0, "pause"))
        with self.assertRaises(control.Conflict):
            control.apply(self.path, OTHER, r)
        bad = copy.deepcopy(r)
        bad["action"] = "resume"
        bad["payload"] = {}
        with self.assertRaises(control.Conflict):
            control.apply(self.path, ACTOR, bad)
        self.assertTrue(control.view(self.path)["paused"])

    def test_plans_never_execute_and_audit_append_only(self):
        r = control.apply(self.path, ACTOR, req(0, "media_review", {"media_sha256": "a" * 64}))
        self.assertEqual(r["state"], "operator_review_required_not_executed")
        self.assertTrue(control.view(self.path)["paused"])
        self.assertEqual(len(control.view(self.path)["plans"]), 1)
        c = sqlite3.connect(self.path)
        with self.assertRaises(sqlite3.Error):
            c.execute("DELETE FROM audit")
        with self.assertRaises(sqlite3.Error):
            c.execute("UPDATE plans SET kind='bad'")
        c.close()

    def test_two_writers_one_revision(self):
        results = []
        barrier = threading.Barrier(2)

        def f(a):
            barrier.wait()
            try:
                results.append(control.apply(self.path, ACTOR, req(0, a))["state"])
            except control.Conflict:
                results.append("conflict")

        threads = [threading.Thread(target=f, args=(a,)) for a in ("pause", "resume")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["conflict", "control_saved_new_claims_only"])
        self.assertEqual(len(control.view(self.path)["audit"]), 1)

    def test_pause_commit_serialized_against_short_claim_gate(self):
        control.apply(self.path, ACTOR, req(0, "worker", {"worker": "ps4", "enabled": True}))
        control.apply(self.path, ACTOR, req(1, "resume"))
        started = threading.Event()
        done = threading.Event()

        def pause():
            started.set()
            control.apply(self.path, ACTOR, req(2, "pause"))
            done.set()

        with control.claim_gate(self.path, "ps4") as (allowed, rev):
            self.assertTrue(allowed)
            self.assertEqual(rev, 2)
            t = threading.Thread(target=pause)
            t.start()
            started.wait(2)
            self.assertFalse(done.wait(0.08))
        t.join(5)
        self.assertTrue(done.is_set())
        with control.claim_gate(self.path, "ps4") as (allowed, rev):
            self.assertFalse(allowed)
            self.assertEqual(rev, 3)

    def test_invalid_actions_no_revision_mutation(self):
        for a, p in [
            ("shell", {"command": "id"}),
            ("worker", {"worker": "cloud", "enabled": True}),
            ("media_review", {"media_sha256": "bad"}),
            (
                "publishing_plan",
                {"media_sha256": "a" * 64, "platform": "tiktok", "planned_at": "2027-01-01T12:00:00"},
            ),
        ]:
            with self.assertRaises(ValueError):
                control.apply(self.path, ACTOR, req(0, a, p))
        self.assertEqual(control.view(self.path)["revision"], 0)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.control = self.root / "control.db"
        control.init(self.control)
        self.db = self.root / "controller.db"
        Controller.init(self.db)
        with Controller(self.db) as c:
            c.offer(fixtures.manifest())
        self.cfg = {
            "schema": 1,
            "enabled": True,
            "verified_serve_identity": True,
            "origin": ORIGIN,
            "operators": [ACTOR, OTHER],
            "control_db": str(self.control),
            "dashboard_state": str(self.root),
            "controller_db": str(self.db),
            "dispatcher_gate_status": str(self.root / "gate.json"),
        }
        self.server = create_server(self.cfg, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def call(
        self,
        method="GET",
        path="/api/control",
        actor=ACTOR,
        host=HOST,
        origin=None,
        token=None,
        data=None,
        extra=None,
    ):
        headers = {"Host": host}
        if actor is not None:
            headers["Tailscale-User-Login"] = actor
        if origin is not None:
            headers["Origin"] = origin
        if token is not None:
            headers["X-PlotRoar-CSRF"] = token
        if data is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(data).encode() if not isinstance(data, bytes) else data
        if extra:
            headers.update(extra)
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        raw = r.read()
        result = (r.status, dict(r.getheaders()), raw)
        c.close()
        return result

    def token(self):
        return json.loads(self.call()[2])["csrf"]

    def post(self, r, **kwargs):
        return self.call("POST", origin=kwargs.pop("origin", ORIGIN), data=r, **kwargs)

    def test_missing_tagged_foreign_host_and_origin_denied(self):
        for kwargs in (
            {"actor": None},
            {"actor": "tag:worker"},
            {"actor": "unknown@example.invalid"},
            {"host": "localhost"},
            {"origin": "https://evil.invalid"},
        ):
            self.assertEqual(self.call(**kwargs)[0], 403)
        token = self.token()
        self.assertEqual(
            self.post(req(0, "resume"), token=token, origin="https://evil.invalid")[0], 403
        )
        self.assertEqual(self.post(req(0, "resume"), token=token, actor=OTHER)[0], 403)
        self.assertEqual(
            self.post(req(0, "resume"), token=token, extra={"Sec-Fetch-Site": "cross-site"})[0], 403
        )
        self.assertEqual(control.view(self.control)["revision"], 0)

    def test_csrf_origin_json_post_and_no_cors(self):
        token = self.token()
        r = req(0, "resume")
        self.assertEqual(self.post(r)[0], 403)
        self.assertEqual(self.post(r, token="invalid")[0], 403)
        self.assertEqual(self.call("POST", token=token, data=r)[0], 403)
        self.assertEqual(self.call("OPTIONS")[0], 405)
        code, h, body = self.post(r, token=token)
        self.assertEqual(code, 200)
        self.assertNotIn("Access-Control-Allow-Origin", h)
        self.assertEqual(json.loads(body)["revision"], 1)
        self.assertEqual(self.post(r, token=token)[0], 200)
        self.assertEqual(self.post(req(0, "pause"), token=token)[0], 409)
        self.assertEqual(
            self.post(req(1, "pause"), token=token, extra={"Content-Type": "text/plain"})[0], 400
        )
        self.assertEqual(self.post(b"x" * 8193, token=token)[0], 400)
        self.assertEqual(self.post(b'{"request_id":"x","request_id":"y"}', token=token)[0], 400)

    def test_duplicate_identity_header_deny(self):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        c.putrequest("GET", "/api/control", skip_host=True)
        c.putheader("Host", HOST)
        c.putheader("Tailscale-User-Login", ACTOR)
        c.putheader("Tailscale-User-Login", OTHER)
        c.endheaders()
        r = c.getresponse()
        self.assertEqual(r.status, 403)
        r.read()
        c.close()

    def test_nonce_html_and_typed_plan_known_source(self):
        code, h, b = self.call(path="/")
        self.assertEqual(code, 200)
        self.assertIn("script-src 'nonce-", h["Content-Security-Policy"])
        self.assertNotIn(b"{NONCE}", b)
        token = self.token()
        a = req(0, "qa_review", {"job_id": "fixture", "source_sha256": "b" * 64})
        self.assertEqual(self.post(a, token=token)[0], 400)
        a = req(0, "qa_review", {"job_id": "fixture", "source_sha256": "a" * 64})
        self.assertEqual(self.post(a, token=token)[0], 200)
        self.assertEqual(
            control.view(self.control)["plans"][0]["state"], "operator_review_required_not_executed"
        )
        self.assertEqual(
            self.post(
                req(1, "priority_plan", {"job_id": "unknown", "priority": "urgent"}), token=token
            )[0],
            400,
        )

    def test_dispatcher_gate_status_binding_and_live_process(self):
        marker = {
            "schema": 1,
            "state": "enforced",
            "observed_at": time.time(),
            "revision": 0,
            "paused": True,
            "workers": {"ps4": False, "vps": False},
            "process": control.process_identity(os.getpid()),
            "state_binding": control.state_binding(self.control),
        }
        p = Path(self.cfg["dispatcher_gate_status"])
        p.write_text(json.dumps(marker))
        p.chmod(0o600)
        g = json.loads(self.call()[2])["actual"]["dispatcher_gate"]
        self.assertEqual(g["state"], "enforced")
        self.assertNotIn("process", g)
        marker["state_binding"] = "bad"
        p.write_text(json.dumps(marker))
        self.assertEqual(json.loads(self.call()[2])["actual"]["dispatcher_gate"]["state"], "unverified")

    def test_calendar_preserved_and_private_fields_excluded(self):
        (self.root / "schedule-preview.json").write_text(
            json.dumps(
                {
                    "entries": [
                        {
                            "time": "2027-01-01T12:00:00-05:00",
                            "title": "Fixture story",
                            "platform": "youtube",
                            "status": "scheduled",
                            "private_url": "do-not-send",
                            "account_id": "secret",
                        }
                    ]
                }
            )
        )
        calendar = json.loads(self.call()[2])["actual"]["schedule"]
        self.assertEqual(
            calendar["entries"],
            [
                {
                    "time": "2027-01-01T12:00:00-05:00",
                    "title": "Fixture story",
                    "platform": "youtube",
                    "status": "scheduled",
                }
            ],
        )

    def test_config_fail_closed_and_expired_token(self):
        for key, value in [
            ("enabled", False),
            ("verified_serve_identity", False),
            ("operators", []),
            ("origin", "http://fixture.tailnet.ts.net"),
        ]:
            c = copy.deepcopy(self.cfg)
            c[key] = value
            with self.assertRaises(ValueError):
                validate_config(c)
        now = [1000]
        csrf = CSRF(clock=lambda: now[0])
        token = csrf.issue(ACTOR, ORIGIN)
        self.assertTrue(csrf.verify(token, ACTOR, ORIGIN))
        now[0] += 901
        self.assertFalse(csrf.verify(token, ACTOR, ORIGIN))


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.DispatcherTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.db = self.f.root / "control.db"
        control.init(self.db)
        self.d = Dispatcher(
            config_load(self.f.config),
            enable=True,
            transport=self.f.tr,
            clock=self.f.clock,
            control_state=self.db,
        )

    def command(self, action, payload=None):
        rev = control.view(self.db)["revision"]
        return control.apply(self.db, ACTOR, req(rev, action, payload))

    def test_pause_and_worker_hold_no_new_claims_active_heartbeats_continue(self):
        self.d.tick()
        self.assertFalse(self.f.tr.launches)
        self.command("worker", {"worker": "vps", "enabled": True})
        self.command("resume")
        self.d.tick()
        self.assertEqual([w for w, _ in self.f.tr.launches], ["vps"])
        vps = self.f.tr.proc["vps"]
        self.command("pause")
        self.command("worker", {"worker": "ps4", "enabled": True})
        self.f.now[0] += 5
        r = self.d.tick()
        self.assertTrue(r["control_gate"]["paused"])
        self.assertIn(vps, self.d.children.values())
        self.assertEqual(len(self.f.tr.launches), 1)
        self.assertEqual(self.f.state("vps"), "running")
        with Controller(self.f.db, read_only=True, clock=self.f.clock) as c:
            self.assertEqual(
                next(a["expires_at"] for a in c.status()["allocations"] if a["worker"] == "vps"),
                self.f.now[0] + 180,
            )
        self.command("resume")
        self.f.tr.busy.add("ps4")
        self.d.tick()
        self.assertEqual(len(self.f.tr.launches), 1)
        self.f.tr.busy.clear()
        self.d.tick()
        self.assertEqual(len(self.f.tr.launches), 2)
        self.d.tick()
        self.assertEqual(len(self.f.tr.launches), 2)
        self.assertIn(vps, self.d.children.values())

    def test_missing_db_holds_claims_and_default_is_unchanged(self):
        self.db.unlink()
        r = self.d.tick()
        self.assertEqual(r["control_gate"]["state"], "held_invalid")
        self.assertFalse(self.f.tr.launches)
        d = Dispatcher(config_load(self.f.config), enable=True, transport=self.f.tr, clock=self.f.clock)
        d.tick()
        self.assertEqual(len(self.f.tr.launches), 2)

    def test_root_dispatcher_fixed_nonroot_owner_and_marker(self):
        uid = os.getuid()
        gid = os.getgid()
        if uid == 0:
            self.skipTest("requires nonroot fixture filesystem owner")
        self.command("worker", {"worker": "ps4", "enabled": True})
        self.command("resume")
        with (
            patch("porchlight.ops.dispatcher.os.geteuid", return_value=0),
            patch(
                "porchlight.ops.dispatcher.pwd.getpwnam",
                return_value=SimpleNamespace(pw_uid=uid, pw_gid=gid),
            ),
        ):
            d = Dispatcher(
                config_load(self.f.config),
                enable=True,
                transport=self.f.tr,
                clock=self.f.clock,
                control_state=self.db,
            )
            self.assertEqual(d.control_owner, (uid, gid))
            self.assertTrue(control.read_state(self.db, uid)["workers"]["ps4"])
            with self.assertRaises(ValueError):
                control.read_state(self.db, uid + 1)
            with self.assertRaises(ValueError):
                control.connect(self.db, False, uid)
            r = d.tick()
            self.assertEqual(r["control_gate"]["state"], "enforced")
        marker = self.db.parent / "control-gate-status.json"
        self.assertEqual(marker.stat().st_uid, uid)
        self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            json.loads(marker.read_text())["state_binding"], control.state_binding(self.db)
        )
        self.assertEqual(len(self.f.tr.launches), 1)
        with self.assertRaises(ValueError):
            control.read_state(self.db, uid + 1)

    def test_unknown_root_operator_holds_without_launch(self):
        with (
            patch("porchlight.ops.dispatcher.os.geteuid", return_value=0),
            patch("porchlight.ops.dispatcher.pwd.getpwnam", side_effect=KeyError("unknown")),
        ):
            d = Dispatcher(
                config_load(self.f.config),
                enable=True,
                transport=self.f.tr,
                clock=self.f.clock,
                control_state=self.db,
            )
            self.assertIsNone(d.control_owner)
            self.assertEqual(d.tick()["control_gate"]["state"], "held_status_unavailable")
            self.assertFalse(self.f.tr.launches)
