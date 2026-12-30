import copy
import hashlib
import http.client
import json
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from porchlight.ops import control, shot_review
from porchlight.ops.cockpit import create_server, validate_config
from porchlight.ops.controller import Controller

ACTOR = "owner@example.invalid"
OTHER = "operator@example.invalid"
ORIGIN = "https://fixture.tailnet.ts.net:4430"
HOST = "fixture.tailnet.ts.net:4430"


def req(rev, action, payload):
    return {"request_id": str(uuid.uuid4()), "revision": rev, "action": action, "payload": payload}


class ShotReviewWebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cdb = self.root / "control.db"
        control.init(self.cdb)
        self.ctr = self.root / "controller.db"
        Controller.init(self.ctr)
        self.db = self.root / "review.db"
        shot_review.init(self.db)
        self.artifacts = self.root / "private-artifacts"
        self.artifacts.mkdir(mode=0o700)
        self.local("episode_create", {"episode_id": "episode", "title": "Fixture episode", "fps": 24})
        self.local(
            "sequence_create",
            {"sequence_id": "sequence", "episode_id": "episode", "first": 1, "last": 1440},
        )
        self.local(
            "shot_create", {"shot_id": "shot", "sequence_id": "sequence", "first": 25, "last": 48}
        )
        self.sha = self.file("secret-review-file.mp4", b"fixture artifact")
        self.local(
            "version_create",
            {
                "version_id": "shot-script-v1",
                "shot_id": "shot",
                "stage": "script",
                "number": 1,
                "source_sha256": "a" * 64,
                "artifact_sha256": self.sha,
                "artifact_ref": "secret-review-file.mp4",
                "dependencies": [],
                "assets": [],
                "supersedes": None,
                "reason": None,
            },
        )
        self.base = {"version_id": "shot-script-v1", "artifact_sha256": self.sha}
        self.cfg = {
            "schema": 1,
            "enabled": True,
            "verified_serve_identity": True,
            "origin": ORIGIN,
            "operators": [ACTOR, OTHER],
            "control_db": str(self.cdb),
            "dashboard_state": str(self.root),
            "controller_db": str(self.ctr),
            "dispatcher_gate_status": str(self.root / "gate.json"),
            "shot_review": {
                "enabled": True,
                "database": str(self.db),
                "artifact_root": str(self.artifacts),
                "owners": [ACTOR],
            },
        }
        self.start(self.cfg)

    def file(self, name, data):
        p = self.artifacts / name
        p.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def revision(self):
        return shot_review.status(self.db)["revision"]

    def local(self, a, p):
        return shot_review.apply(self.db, "local-fixture", req(self.revision(), a, p), self.artifacts)

    def start(self, cfg):
        self.server = create_server(cfg, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def tearDown(self):
        self.stop()
        self.tmp.cleanup()

    def call(
        self,
        path="/api/shot-review",
        method="GET",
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
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        body = r.read()
        out = (r.status, dict(r.getheaders()), body)
        c.close()
        return out

    def token(self, actor=ACTOR, path="/api/shot-review"):
        return json.loads(self.call(path=path, actor=actor)[2])["csrf"]

    def post(self, r, token=None, **kwargs):
        return self.call(
            method="POST", origin=kwargs.pop("origin", ORIGIN), token=token, data=r, **kwargs
        )

    def test_default_disabled_and_base_control_preserved(self):
        self.stop()
        c = copy.deepcopy(self.cfg)
        del c["shot_review"]
        self.start(c)
        self.assertEqual(self.call()[0], 404)
        self.assertEqual(self.call(path="/shot-review")[0], 404)
        self.assertEqual(self.call(path="/api/control")[0], 200)
        self.assertNotIn(b"Open private shot review", self.call(path="/")[2])
        self.assertEqual(
            self.post(req(self.revision(), "submit", self.base), self.token(path="/api/control"))[0],
            404,
        )

    def test_owner_subset_auth_and_no_artifact_paths(self):
        self.assertEqual(self.call(actor=None)[0], 403)
        self.assertEqual(self.call(actor="tag:worker")[0], 403)
        self.assertEqual(self.call(actor=OTHER)[0], 403)
        self.assertEqual(self.call(path="/shot-review", actor=OTHER)[0], 403)
        self.assertEqual(self.call(path="/api/control", actor=OTHER)[0], 200)
        self.assertNotIn(b"Open private shot review", self.call(path="/", actor=OTHER)[2])
        self.assertIn(b"Open private shot review", self.call(path="/")[2])
        body = json.loads(self.call()[2])
        self.assertTrue(body["review"]["artifact_root_ready"])
        self.assertEqual(body["review"]["versions"][0]["artifact_sha256"], self.sha)
        self.assertNotIn("secret-review-file", json.dumps(body))
        self.assertNotIn(str(self.artifacts), json.dumps(body))
        self.assertEqual(self.call(path="/private-artifacts/secret-review-file.mp4")[0], 404)

    def test_origin_csrf_host_and_alternative_write_blocked(self):
        token = self.token()
        r = req(self.revision(), "submit", self.base)
        for kwargs in (
            {"token": None},
            {"token": "invalid"},
            {"token": token, "origin": "https://evil.invalid"},
            {"token": token, "host": "localhost"},
            {"token": token, "actor": OTHER},
            {"token": token, "extra": {"Sec-Fetch-Site": "cross-site"}},
        ):
            self.assertEqual(self.post(r, **kwargs)[0], 403)
        self.assertEqual(self.call(method="OPTIONS")[0], 405)
        self.assertEqual(self.call(method="PUT", origin=ORIGIN, token=token, data=r)[0], 405)
        self.assertEqual(self.post(b"x" * 8193, token)[0], 400)
        self.assertEqual(self.post(b'{"request_id":"x","request_id":"y"}', token)[0], 400)
        self.assertEqual(self.post(r, token, extra={"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.revision(), 4)

    def test_actual_frame_annotation_and_version_bound_correction(self):
        token = self.token()
        r = req(self.revision(), "submit", self.base)
        code, headers, body = self.post(r, token)
        self.assertEqual(code, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(json.loads(body)["state"], "in_review")
        self.assertTrue(json.loads(self.post(r, token)[2])["idempotent_replay"])
        self.assertEqual(self.post(req(4, "approve", self.base), token)[0], 409)
        bad = req(
            self.revision(),
            "annotate",
            self.base | {"frame": 24, "severity": "major", "note": "outside shot"},
        )
        self.assertEqual(self.post(bad, token)[0], 400)
        a = req(
            self.revision(),
            "annotate",
            self.base | {"frame": 26, "severity": "blocker", "note": "Correct exact frame"},
        )
        result = self.post(a, token)
        self.assertEqual(result[0], 200)
        aid = json.loads(result[2])["annotation_id"]
        review = json.loads(self.call()[2])["review"]
        self.assertEqual(review["annotations"][0]["episode_timecode"], "00:00:01:01")
        self.assertEqual(review["annotations"][0]["shot_relative_frame"], 2)
        self.assertEqual(self.post(req(self.revision(), "approve", self.base), token)[0], 400)
        c = req(
            self.revision(),
            "request_correction",
            self.base | {"frame": 26, "note": "Correct framing", "annotation_ids": [aid]},
        )
        self.assertEqual(json.loads(self.post(c, token)[2])["state"], "changes_requested")
        self.assertEqual(control.view(self.cdb)["revision"], 0)

    def test_approval_reopen_and_downstream_stale(self):
        token = self.token()
        self.assertEqual(self.post(req(self.revision(), "submit", self.base), token)[0], 200)
        self.assertEqual(self.post(req(self.revision(), "approve", self.base), token)[0], 200)
        h = self.file("board.dat", b"board")
        self.local(
            "version_create",
            {
                "version_id": "shot-storyboard-v1",
                "shot_id": "shot",
                "stage": "storyboard",
                "number": 1,
                "source_sha256": "a" * 64,
                "artifact_sha256": h,
                "artifact_ref": "board.dat",
                "dependencies": ["shot-script-v1"],
                "assets": [],
                "supersedes": None,
                "reason": None,
            },
        )
        b = {"version_id": "shot-storyboard-v1", "artifact_sha256": h}
        self.local("submit", b)
        self.local("approve", b)
        self.assertEqual(
            self.post(req(self.revision(), "reopen", self.base | {"reason": "Script changes"}), token)[
                0
            ],
            200,
        )
        rows = json.loads(self.call()[2])["review"]["versions"]
        self.assertEqual(
            next(x for x in rows if x["id"] == b["version_id"])["effective_state"], "stale_dependency"
        )

    def test_path_injection_no_create_or_file_serving(self):
        token = self.token()
        rev = self.revision()
        self.assertEqual(
            self.post(req(rev, "submit", self.base | {"artifact_ref": "/etc/passwd"}), token)[0], 400
        )
        self.assertEqual(
            self.post(req(rev, "version_create", {"artifact_ref": "/etc/passwd"}), token)[0], 400
        )
        self.assertEqual(self.post(req(rev, "publish", {}), token)[0], 400)
        self.assertEqual(
            self.post(req(rev, "submit", self.base | {"artifact_sha256": "b" * 64}), token)[0], 400
        )
        self.assertEqual(self.revision(), rev)

    def test_unavailable_permissions_fail_closed_without_breaking_base(self):
        token = self.token()
        rev = self.revision()
        self.artifacts.chmod(0o755)
        self.assertFalse(json.loads(self.call()[2])["review"]["artifact_root_ready"])
        self.assertEqual(self.post(req(rev, "submit", self.base), token)[0], 400)
        self.artifacts.chmod(0o700)
        self.db.chmod(0o644)
        self.assertEqual(self.call()[0], 503)
        self.assertEqual(self.call(path="/api/control")[0], 200)
        self.db.chmod(0o600)
        (self.artifacts / "secret-review-file.mp4").write_bytes(b"tampered")
        self.assertEqual(self.post(req(rev, "submit", self.base), token)[0], 400)
        self.assertEqual(self.revision(), rev)

    def test_private_config_validation_and_nonce_html(self):
        for key, value in [
            ("owners", []),
            ("owners", ["unlisted@example.invalid"]),
            ("database", "../db"),
            ("artifact_root", "/private/../etc"),
        ]:
            c = copy.deepcopy(self.cfg)
            c["shot_review"][key] = value
            with self.assertRaises(ValueError):
                validate_config(c)
        code, h, body = self.call(path="/shot-review")
        self.assertEqual(code, 200)
        self.assertIn("script-src 'nonce-", h["Content-Security-Policy"])
        self.assertNotIn(b"{NONCE}", body)
        self.assertIn(b"max-width:600px", body)
        self.assertIn(b"Approve exact version", body)
