import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pydantic import ValidationError

from porchlight.analytics import Direction, direct
from porchlight.models import Seed, Settings, read
from porchlight.queue import STEPS, Queue, Step, lock
from porchlight.research import investigate
from porchlight.topics import choose, similar


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Settings(state=Path(tmp.name), retry_limit=0)


class Generation(Scratch):
    def test_config(self):
        self.assertEqual(Settings.load().fps, 30)
        with self.assertRaises(ValidationError):
            Settings(width=1280)
        with self.assertRaises(ValidationError):
            Settings(token="private")

    def test_budget(self):
        q = Queue(self.cfg.model_copy(update={"cpu_hour_usd": 1.0, "budget_usd": 0}))
        with self.assertRaisesRegex(ValueError, "budget"):
            q.enqueue()

    def test_close_ideas(self):
        self.assertTrue(similar("This is my new HOUSE!", "this is my new house."))
        seed = choose(self.cfg, [])
        with self.assertRaises(ValueError):
            choose(self.cfg, [dict(slug="other", idea=seed.idea)])

    def test_editor_queue(self):
        q = Queue(self.cfg, STEPS[:3])
        jid = q.enqueue()
        q.run(jid)
        self.assertEqual(q.job(jid)["status"], "review")
        self.assertEqual(len(read(q.path(jid) / "costs.json")["attempts"]), 3)
        with self.assertRaises(ValueError):
            q.enqueue()
        with self.assertRaises(ValueError):
            q.path("../../test")

    def test_evidence(self):
        q = Queue(self.cfg)
        ctx = q.context(q.enqueue())
        ctx.seed.claims.append("Unsupported factual statement")
        with self.assertRaisesRegex(ValueError, "source"):
            investigate(ctx)

    def test_no_worker_collisions(self):
        q = Queue(self.cfg)
        with lock(q.root / "work.lock"), self.assertRaises(RuntimeError):
            q.tick()

    def test_crash_recovery(self):
        q = Queue(self.cfg, STEPS[:3])
        j = q.enqueue()
        q.tick()
        q.change(j, "queued", "working")
        q.run(j)
        self.assertEqual(q.job(j)["status"], "review")

    def test_resume_rejects_edits(self):
        q = Queue(self.cfg, STEPS[:2])
        j = q.enqueue()
        q.tick()
        (q.path(j) / "topic.json").write_text("{}")
        q.tick()
        self.assertEqual(q.job(j)["status"], "failed")

    def test_retry_checkpoint(self):
        run = Mock(side_effect=[TimeoutError(), None])
        q = Queue(self.cfg.model_copy(update={"retry_limit": 1}), STEPS[:1] + (Step("test", run, ()),))
        j = q.enqueue()
        q.tick()
        q.tick()
        self.assertEqual(q.job(j)["status"], "retry")
        self.assertFalse(q.tick())
        with patch("porchlight.queue.time.time", return_value=time.time() + 5):
            q.tick()
        self.assertEqual(run.call_count, 2)
        self.assertEqual(q.job(j)["status"], "review")

    @patch("porchlight.topics.requests.get")
    def test_trend_source_remains_transient(self, get):
        get.return_value.json.return_value = {
            "items": [{"snippet": {"title": "Blackout in the roleplay map"}}]
        }
        cfg = self.cfg.model_copy(update={"trends": "youtube", "script_engine": "ollama"})
        with patch.dict("os.environ", YOUTUBE_API_KEY="placeholder"):
            q = Queue(cfg)
            s = choose(cfg, [])
            self.assertNotIn("roleplay map", s.model_dump_json())
            self.assertEqual(s.slug, "lights-out")
            choose(cfg, [], dry=True)
            get.assert_called_once()
            self.assertEqual(q.list(), [])

    @patch("porchlight.writing.requests.post")
    def test_notes_inform_local_writer(self, post):
        cfg = self.cfg.model_copy(update={"script_engine": "ollama"})
        direct(cfg, Direction(topic="window", style="neon", hook="Lead with the signal"))
        q = Queue(cfg, STEPS[:3])
        j = q.enqueue()
        self.assertEqual(q.job(j)["slug"], "lights-out")
        story = Seed.model_validate(read(Path("stories/01-tip.json"))).story
        post.return_value.json.return_value = {"response": story.model_dump_json()}
        q.run(j)
        self.assertEqual(q.context(j).cfg.style, "neon")
        self.assertIn("Lead with the signal", post.call_args.kwargs["json"]["prompt"])
