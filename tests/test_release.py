from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import requests
from fastapi.testclient import TestClient
from pydantic import ValidationError

from porchlight.analytics import watch
from porchlight.models import dump, read, sha
from porchlight.quality import digest
from porchlight.queue import STEPS, Queue
from porchlight.web import app
from porchlight.youtube import Decision, clean, metadata, publish, safe_location, transmit

from .test_queue import Scratch


def choice(**kw):
    fields = dict(
        title="Parcel",
        description="Review me",
        visibility="private",
        made_for_kids=False,
        synthetic=True,
        confirm=True,
        channel="owner",
        digest="a" * 64,
    )
    return Decision(**(fields | kw))


def reply(code=200, body=None, **headers):
    r = Mock(status_code=code, headers=headers)
    r.json.return_value = body or {}
    return r


def owner(client):
    client.get.return_value = reply(body={"items": [{"id": "owner", "snippet": {"title": "Channel"}}]})
    return client


class Release(Scratch):
    def setUp(self):
        super().setUp()
        self.q = Queue(self.cfg, STEPS[:3])
        self.j = self.q.enqueue()
        self.q.run(self.j)
        self.p = self.q.path(self.j)
        for name in ("short.mp4", "board.json", "words.srt", "layout.json", "timing.json"):
            (self.p / name).write_text("fixture")
        self.d = choice(digest=digest(self.p))
        dump(
            self.p / "quality.json",
            {"passed": True, "checks": {"example": True}, "digest": self.d.digest},
        )
        dump(self.p / "check.done", {"quality.json": sha(self.p / "quality.json")})

    def test_no_implicit_consent(self):
        for change in (
            {"made_for_kids": None},
            {"synthetic": None},
            {"confirm": False},
            {"description": "😀" * 1251},
            {"title": "<xml>"},
            {"made_for_kids": "false"},
        ):
            with self.assertRaises(ValidationError):
                choice(**change)

    def test_schedule(self):
        future = datetime.now(UTC) + timedelta(days=2)
        body = metadata(choice(visibility="scheduled", publish_at=future))
        self.assertEqual(body["status"]["privacyStatus"], "private")
        self.assertTrue(body["status"]["publishAt"].endswith("Z"))
        with self.assertRaises(ValueError):
            metadata(choice(visibility="scheduled", publish_at=future - timedelta(days=4)))
        with self.assertRaises(ValueError):
            choice(visibility="scheduled", publish_at="2027-01-05T10:00")
        with self.assertRaises(ValueError):
            choice(visibility="unlisted", publish_at=future)

    def test_simulate_and_stale(self):
        client = Mock()
        self.assertEqual(
            publish(self.q, self.j, self.d, client=client)["status"]["privacyStatus"], "private"
        )
        self.assertFalse(client.mock_calls)
        (self.p / "words.srt").write_text("changed")
        with self.assertRaises(ValueError):
            publish(self.q, self.j, self.d, live=True, client=client)
        self.assertFalse(client.mock_calls)

    def test_wrong_channel(self):
        client = owner(Mock())
        with self.assertRaises(ValueError):
            publish(
                self.q,
                self.j,
                self.d.model_copy(update={"channel": "different"}),
                live=True,
                client=client,
            )
        client.post.assert_not_called()

    @patch("porchlight.youtube.time.sleep")
    def test_upload_recovery_and_replay(self, sleep):
        client = owner(Mock())
        client.post.return_value = reply(Location="https://www.googleapis.com/upload/simulated")
        client.put.side_effect = [
            requests.Timeout(),
            reply(308, Range="bytes=0-2"),
            reply(201, {"id": "abcdefghij0"}),
        ]
        done = publish(self.q, self.j, self.d, live=True, client=client)
        self.assertEqual(done["video"], "abcdefghij0")
        self.assertEqual(client.put.call_args_list[-1].kwargs["data"], b"ture")
        self.assertEqual(client.put.call_args_list[1].kwargs["headers"]["Content-Range"], "bytes */7")
        with self.assertRaises(ValueError):
            publish(self.q, self.j, self.d, live=True, client=client)
        client.post.assert_called_once()
        self.assertEqual(read(self.p / "transfer.json")["video"], done["video"])
        self.assertNotIn("url", read(self.p / "transfer.json"))

    def test_session_pinned(self):
        for x in (
            "http://www.googleapis.com",
            "https://www.googleapis.com.example.com",
            "https://user@www.googleapis.com/",
        ):
            with self.assertRaises(ValueError):
                safe_location(x)
        record = self.p / "transfer.json"
        dump(record, {"ticket": "old"})
        with self.assertRaises(ValueError):
            transmit(Mock(), self.p / "short.mp4", {}, record, "new")

    def test_analytics(self):
        dump(self.p / "approval.json", {"channel": "owner"})
        dump(self.p / "transfer.json", {"video": "test"})
        self.q.change(self.j, "review", "uploaded")
        c = Mock()
        c.get.side_effect = [
            reply(body={"items": [{"id": "owner", "snippet": {"title": "test"}}]}),
            reply(body={"columnHeaders": [{"name": "engagedViews"}], "rows": [[12]]}),
            reply(),
        ]
        self.assertEqual(watch(self.q, self.j, c)["summary"]["rows"], [[12]])
        self.assertEqual(c.get.call_args.kwargs["params"]["dimensions"], "elapsedVideoTimeRatio")
        with patch("porchlight.youtube.ROOT", self.p / "test-only"):
            clean(self.q, True)
        self.assertFalse((self.p / "approval.json").exists())
        self.assertTrue((self.p / "short.mp4").exists())

    def test_web_gates_and_range(self):
        c = TestClient(app(self.cfg), base_url="http://localhost")
        state = c.get("/api").json()
        headers = {"Origin": "http://localhost", "X-Review": state["csrf"]}
        url = "/api/jobs/" + self.j + "/upload"
        self.assertEqual(c.post(url, json={}).status_code, 403)
        self.assertEqual(c.post(url, headers=headers, json=self.d.model_dump()).status_code, 403)
        self.assertEqual(c.get("/media/" + self.j + "/transfer.json").status_code, 404)
        self.assertEqual(
            c.get("/media/" + self.j + "/short.mp4", headers={"Range": "bytes=0-2"}).status_code, 206
        )
        self.assertEqual(
            c.post(
                url.replace("upload", "simulate"), headers=headers, json=self.d.model_dump()
            ).status_code,
            200,
        )
        self.assertEqual(c.get("/", headers={"Host": "untrusted.test"}).status_code, 400)
