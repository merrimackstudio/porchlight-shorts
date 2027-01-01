import base64
import contextlib
import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests
from oauthlib.oauth2 import MismatchingStateError

from porchlight.ops import youtube_offline as yt

CHANNEL = "UC" + "a" * 22
OTHER = "UC" + "b" * 22
ID1 = "v" * 11
ID2 = "w" * 11
PLAYLIST = "UU" + "a" * 22
NOW = 1_700_000_000


class Reply:
    def __init__(self, status, data):
        self.status_code, self.data = status, data

    def json(self):
        return self.data


class Transport:
    def __init__(self, get=(), post=()):
        self.gets, self.posts = list(get), list(post)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        if not self.gets:
            raise AssertionError("Unexpected GET")
        r = self.gets.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        if not self.posts:
            raise AssertionError("Unexpected POST")
        return self.posts.pop(0)


def record(channel=CHANNEL, expires=NOW + 3600):
    return {
        "schema": 1,
        "channel": channel,
        "scope": yt.READ_SCOPE,
        "client_id": "TEST-NOT-A-REAL-CLIENT.apps.googleusercontent.com",
        "client_secret": "fixture-not-live-client-secret",
        "refresh_token": "fixture-not-live-refresh",
        "access_token": "fixture-not-live-access",
        "expires_at": expires,
        "reauthorization_required": False,
    }


def ownership(channel=CHANNEL):
    return Reply(
        200,
        {
            "items": [
                {
                    "id": channel,
                    "snippet": {"title": "Synthetic channel"},
                    "contentDetails": {"relatedPlaylists": {"uploads": PLAYLIST}},
                }
            ]
        },
    )


def refresh(scope=yt.READ_SCOPE, rotated=None):
    value = {
        "access_token": "fixture-rotated-access",
        "expires_in": 3600,
        "scope": scope,
        "token_type": "Bearer",
    }
    if rotated is not None:
        value["refresh_token"] = rotated
    return Reply(200, value)


def owned_video(channel=CHANNEL, vid=ID1):
    return {
        "id": vid,
        "etag": "fixture-etag",
        "snippet": {
            "channelId": channel,
            "title": "Original",
            "description": "No change",
            "tags": ["original"],
            "categoryId": "1",
            "defaultLanguage": "en",
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": "2027-01-05T14:00:00Z",
            "selfDeclaredMadeForKids": False,
            "embeddable": True,
        },
        "contentDetails": {"duration": "PT1M"},
    }


class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = yt.Store(self.root / "vault", CHANNEL, create=True)
        self.path = self.root / "vault" / "token.json"

    def tearDown(self):
        self.tmp.cleanup()

    def save(self, r=None):
        with self.store.locked() as fd:
            self.store.save(fd, r or record())

    def load(self):
        with self.store.locked() as fd:
            return self.store.load(fd)

    def inspector(self, transport):
        return yt.Inspector(self.store, transport, now=lambda: NOW)

    def cli(self, command, transport):
        out = io.StringIO()
        original_umask = os.umask(0o077)
        try:
            with contextlib.redirect_stdout(out):
                value = yt.cli(
                    ["--store", str(self.store.root), "--expected-channel", CHANNEL, *command],
                    http=transport,
                    now=lambda: NOW,
                )
        finally:
            os.umask(original_umask)
        response = json.loads(out.getvalue())
        self.assertEqual(response, value)
        self.assertNotIn("fixture-not-live-refresh", out.getvalue())
        self.assertNotIn("fixture-not-live-access", out.getvalue())
        self.assertNotIn("fixture-not-live-client-secret", out.getvalue())
        return response

    def test_real_local_cli_status_no_network(self):
        self.save()
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "porchlight.ops.youtube_offline",
                "--store",
                str(self.store.root),
                "--expected-channel",
                CHANNEL,
                "status",
            ],
            capture_output=True,
            check=True,
            text=True,
        )
        data = json.loads(r.stdout)
        self.assertEqual(data["status"], "configured_not_verified")
        self.assertFalse(data["network_used"])
        self.assertNotIn("fixture-not-live-refresh", r.stdout + r.stderr)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.store.root.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.store.root / "token.lock").stat().st_mode), 0o600)

    def test_expiring_token_refresh_persists_rotation_and_reuses(self):
        self.save(record(expires=NOW + 1))
        t = Transport(get=[ownership(), ownership()], post=[refresh(rotated="fixture-new-refresh")])
        self.assertEqual(self.cli(["verify"], t)["channel"]["id"], CHANNEL)
        self.assertEqual(self.load()["refresh_token"], "fixture-new-refresh")
        self.assertEqual(self.load()["expires_at"], NOW + 3600)
        self.assertEqual(self.cli(["verify"], t)["channel"]["id"], CHANNEL)
        self.assertEqual([c[0] for c in t.calls], ["POST", "GET", "GET"])
        self.assertEqual(t.calls[0][1], yt.TOKEN_URL)
        self.assertEqual(t.calls[0][2]["data"]["refresh_token"], record()["refresh_token"])
        self.assertTrue(all(c[2]["allow_redirects"] is False for c in t.calls))
        self.assertEqual(t.calls[-1][2]["headers"]["Authorization"], "Bearer fixture-rotated-access")
        self.assertFalse(list(self.store.root.glob(".token-*.tmp")))

    def test_one_refresh_after_401_and_preserve_unrotated_token(self):
        self.save()
        t = Transport(get=[Reply(401, {}), ownership()], post=[refresh()])
        self.assertEqual(self.cli(["verify"], t)["channel"]["id"], CHANNEL)
        self.assertEqual([c[0] for c in t.calls], ["GET", "POST", "GET"])
        self.assertEqual(self.load()["refresh_token"], record()["refresh_token"])

    def test_invalid_grant_persists_stop_marker_no_repeated_request(self):
        self.save(record(expires=NOW - 1))
        t = Transport(
            post=[Reply(400, {"error": "invalid_grant", "error_description": "fixture-private"})]
        )
        with self.assertRaisesRegex(yt.OfflineError, "consent must be renewed") as exc:
            self.cli(["verify"], t)
        self.assertNotIn("fixture-private", str(exc.exception))
        self.assertTrue(self.load()["reauthorization_required"])
        self.assertEqual(self.cli(["status"], t)["status"], "renew_consent")
        with self.assertRaises(yt.OfflineError):
            self.cli(["verify"], t)
        self.assertEqual(len(t.calls), 1)

    def test_repeated_401_stops_after_single_refresh(self):
        self.save()
        t = Transport(get=[Reply(401, {}), Reply(401, {})], post=[refresh()])
        with self.assertRaises(yt.OfflineError):
            self.cli(["verify"], t)
        self.assertTrue(self.load()["reauthorization_required"])
        self.assertEqual([c[0] for c in t.calls], ["GET", "POST", "GET"])

    def test_quota_network_redirect_and_broadened_scope_fail_closed(self):
        self.save()
        initial = self.path.read_bytes()
        for response in [Reply(403, {"private": "do not leak"}), Reply(302, {})]:
            t = Transport(get=[response])
            with self.assertRaises(yt.OfflineError):
                self.cli(["verify"], t)
            self.assertEqual(len(t.calls), 1)
            self.assertEqual(self.path.read_bytes(), initial)
        t = Transport(get=[requests.ConnectionError("fixture secret request details")])
        with self.assertRaises(yt.OfflineError) as exc:
            self.cli(["verify"], t)
        self.assertNotIn("fixture secret", str(exc.exception))
        self.save(record(expires=NOW - 1))
        old = self.path.read_bytes()
        t = Transport(post=[refresh(yt.READ_SCOPE + " https://www.googleapis.com/auth/youtube")])
        with self.assertRaises(yt.OfflineError):
            self.cli(["verify"], t)
        self.assertEqual(self.path.read_bytes(), old)

    def test_unsafe_permission_symlink_hardlink_and_wrong_channel(self):
        self.save()
        self.path.chmod(0o644)
        with self.assertRaises(yt.OfflineError):
            self.inspector(Transport()).readiness()
        self.path.chmod(0o600)
        hard = self.root / "copy"
        os.link(self.path, hard)
        with self.assertRaises(yt.OfflineError):
            self.inspector(Transport()).readiness()
        hard.unlink()
        self.path.rename(self.root / "real")
        self.path.symlink_to(self.root / "real")
        with self.assertRaises(OSError):
            self.inspector(Transport()).readiness()
        self.path.unlink()
        (self.root / "real").rename(self.path)
        with self.assertRaises(yt.OfflineError):
            yt.Inspector(yt.Store(self.store.root, OTHER), Transport()).readiness()

    def test_channel_mismatch_no_playlist_or_video_reads(self):
        self.save()
        t = Transport(get=[ownership(OTHER)])
        with self.assertRaisesRegex(yt.OfflineError, "channel does not match"):
            self.cli(["list", "--limit", "2"], t)
        self.assertEqual(len(t.calls), 1)

    def test_list_pagination_and_video_channel_guard(self):
        self.save()
        t = Transport(
            get=[
                ownership(),
                Reply(
                    200,
                    {"items": [{"contentDetails": {"videoId": ID1}}], "nextPageToken": "fixture-next"},
                ),
                Reply(200, {"items": [{"contentDetails": {"videoId": ID2}}]}),
                Reply(200, {"items": [owned_video(vid=ID2), owned_video()]}),
            ]
        )
        result = self.cli(["list", "--limit", "2"], t)
        self.assertEqual([v["id"] for v in result["videos"]], [ID1, ID2])
        self.assertTrue(result["complete"])
        self.assertEqual(t.calls[2][2]["params"]["pageToken"], "fixture-next")
        self.assertEqual([c[0] for c in t.calls], ["GET"] * 4)
        t = Transport(get=[ownership(), Reply(200, {"items": [owned_video(OTHER)]})])
        with self.assertRaises(yt.OfflineError):
            self.cli(["video", ID1], t)

    def test_missing_video_not_invented(self):
        self.save()
        t = Transport(
            get=[
                ownership(),
                Reply(200, {"items": [{"contentDetails": {"videoId": ID1}}]}),
                Reply(200, {"items": []}),
            ]
        )
        result = self.cli(["list"], t)
        self.assertEqual(result["unavailable_video_ids"], [ID1])
        self.assertFalse(result["complete"])

    def test_metadata_plan_is_readonly_diff_and_preserves_unknowns(self):
        self.save()
        plan = {
            "schema": 1,
            "channel": CHANNEL,
            "video_id": ID1,
            "expected_etag": "fixture-etag",
            "changes": {"title": "New", "tags": ["example"]},
        }
        p = self.root / "plan.json"
        p.write_bytes(yt.canonical(plan))
        t = Transport(get=[ownership(), Reply(200, {"items": [owned_video()]})])
        r = self.cli(["plan", str(p)], t)
        self.assertEqual(r["before"], {"title": "Original", "tags": ["original"]})
        self.assertEqual(r["observed_publish_at"], "2027-01-05T14:00:00Z")
        self.assertIsNone(r["observed_synthetic_media"])
        self.assertFalse(r["synthetic_media_readback_authoritative"])
        self.assertFalse(r["live_write_enabled"])
        self.assertEqual([c[0] for c in t.calls], ["GET", "GET"])
        plan["expected_etag"] = "stale"
        p.write_bytes(yt.canonical(plan))
        t = Transport(get=[ownership(), Reply(200, {"items": [owned_video()]})])
        with self.assertRaisesRegex(yt.OfflineError, "Metadata changed"):
            self.cli(["plan", str(p)], t)
        plan["changes"] = {"privacyStatus": "public"}
        p.write_bytes(yt.canonical(plan))
        t = Transport()
        with self.assertRaisesRegex(yt.OfflineError, "no status or schedule edits"):
            self.cli(["plan", str(p)], t)
        self.assertFalse(t.calls)

    def test_real_oauth_library_pkce_and_state_without_network(self):
        config = {
            "installed": {
                "client_id": record()["client_id"],
                "client_secret": record()["client_secret"],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": yt.TOKEN_URL,
            }
        }
        states = set()
        for _ in range(2):
            flow = yt.InstalledAppFlow.from_client_config(
                config, scopes=[yt.READ_SCOPE], autogenerate_code_verifier=True
            )
            flow.redirect_uri = "http://127.0.0.1:11223/"
            url, state = flow.authorization_url(access_type="offline", prompt="consent")
            q = parse_qs(urlsplit(url).query)
            self.assertEqual(q["scope"], [yt.READ_SCOPE])
            self.assertEqual(q["state"], [state])
            self.assertEqual(q["code_challenge_method"], ["S256"])
            expected = (
                base64.urlsafe_b64encode(hashlib.sha256(flow.code_verifier.encode()).digest())
                .decode()
                .rstrip("=")
            )
            self.assertEqual(q["code_challenge"], [expected])
            self.assertNotIn(flow.code_verifier, url)
            self.assertNotIn(state, states)
            states.add(state)
            with patch("requests.Session.request", side_effect=AssertionError("Unexpected HTTP")):
                with self.assertRaises(MismatchingStateError):
                    flow.fetch_token(
                        authorization_response="https://127.0.0.1:11223/?code=fixture&state=wrong"
                    )

    def test_refresh_lock_serializes_parallel_reads(self):
        self.save(record(expires=NOW - 1))
        transport = Transport(get=[ownership(), ownership()], post=[refresh()])
        inspector = self.inspector(transport)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: inspector.identity(), range(2)))
        self.assertEqual([r["id"] for r in results], [CHANNEL, CHANNEL])
        self.assertEqual([c[0] for c in transport.calls], ["POST", "GET", "GET"])

    def test_failed_atomic_replace_preserves_old_record(self):
        self.save()
        previous = self.path.read_bytes()
        with self.store.locked() as fd:
            with patch("os.replace", side_effect=OSError("fixture disk fault")):
                with self.assertRaises(OSError):
                    self.store.save(fd, record(expires=NOW + 99))
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertFalse(list(self.store.root.glob(".token-*.tmp")))

    def test_mock_desktop_consent_pins_scope_pkce_loopback_and_identity(self):
        client = self.root / "client.json"
        config = {
            "installed": {
                "client_id": record()["client_id"],
                "client_secret": record()["client_secret"],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": yt.TOKEN_URL,
            }
        }
        client.write_bytes(yt.canonical(config))
        client.chmod(0o600)
        calls = []
        credentials = SimpleNamespace(
            scopes=[yt.READ_SCOPE],
            granted_scopes=[yt.READ_SCOPE],
            refresh_token=record()["refresh_token"],
            token=record()["access_token"],
            expiry=datetime.fromtimestamp(NOW + 3600, UTC),
        )

        def factory(c, **kwargs):
            calls.append(("factory", c, kwargs))

            def local(**kwargs):
                calls.append(("server", kwargs))
                return credentials

            return SimpleNamespace(run_local_server=local)

        initial = Transport(get=[ownership(OTHER)])
        with self.assertRaisesRegex(yt.OfflineError, "channel does not match"):
            yt.authorize(self.store, client, initial, flow_factory=factory, now=lambda: NOW)
        self.assertFalse(self.path.exists())
        result = yt.authorize(
            self.store, client, Transport(get=[ownership()]), flow_factory=factory, now=lambda: NOW
        )
        self.assertEqual(result["channel"]["id"], CHANNEL)
        self.assertEqual(calls[0][2], {"scopes": [yt.READ_SCOPE], "autogenerate_code_verifier": True})
        self.assertEqual(calls[1][1]["host"], "127.0.0.1")
        self.assertEqual(calls[1][1]["port"], 0)
        self.assertEqual(calls[1][1]["access_type"], "offline")
        self.assertEqual(calls[1][1]["authorization_prompt_message"], "")
        self.assertEqual(self.load()["scope"], yt.READ_SCOPE)
        credentials.granted_scopes.append("https://www.googleapis.com/auth/youtube")
        old = self.path.read_bytes()
        with self.assertRaises(yt.OfflineError):
            yt.authorize(self.store, client, Transport(), flow_factory=factory, now=lambda: NOW)
        self.assertEqual(old, self.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
