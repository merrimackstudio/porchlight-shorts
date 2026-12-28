"""Mock network after validating real local media fixtures."""

import subprocess
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests
from pydantic import ValidationError

from porchlight.models import dump, read
from porchlight.releases import Approval, Release, inspect_master, release_master


def reply(code=200, body=None, **headers):
    r = Mock(status_code=code, headers=headers)
    r.json.return_value = body or {}
    return r


class ExternalRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = TemporaryDirectory()
        cls.media = Path(cls.scratch.name) / "native.mp4"
        # Real 1080x1920 H.264 / AAC fixture, no third-party content.
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=1080x1920:r=12",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=48000:cl=mono",
                "-t",
                "4.5",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(cls.media),
            ],
            check=True,
        )
        cls.master = inspect_master(cls.media)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ledger = Path(temp.name) / "release-ledger"
        self.r = Release(
            version=1,
            platform="youtube",
            account="owner",
            title="Fixture",
            description="Original test",
            visibility="private",
            publish_at=None,
            made_for_kids=False,
            synthetic=True,
            master=self.master,
        )
        self.a = Approval(
            manifest_sha256=self.r.ticket,
            exact_cut_reviewed=True,
            audio_visual_rights_confirmed=True,
            account_history_checked=True,
            confirmed=True,
        )
        self.client = Mock()
        self.client.get.return_value = reply(
            body={
                "items": [
                    {"id": "owner", "snippet": {"title": "Channel"}},
                ]
            }
        )
        self.client.post.return_value = reply(Location="https://www.googleapis.com/upload/fixture")
        self.client.put.return_value = reply(201, {"id": "abcdefghij0"})

    def send(self, **kwargs):
        return release_master(
            self.r, self.media, self.ledger, approval=self.a, client=self.client, **kwargs
        )

    def test_dry_run_no_network_or_ledger(self):
        self.assertFalse(self.send()["upload"])
        self.assertFalse(self.ledger.exists())
        self.assertFalse(self.client.mock_calls)

    def test_live_needs_approval_exact(self):
        with self.assertRaisesRegex(ValueError, "Exact owner approval"):
            release_master(self.r, self.media, self.ledger, live=True, client=self.client)
        changed = self.r.model_copy(update={"title": "Changed"})
        with self.assertRaisesRegex(ValueError, "Exact owner approval"):
            release_master(
                changed, self.media, self.ledger, live=True, approval=self.a, client=self.client
            )
        self.assertFalse(self.client.mock_calls)

    def test_strict_attestation_flags(self):
        with self.assertRaises(ValidationError):
            Approval(**(self.a.model_dump() | {"confirmed": False}))
        with self.assertRaises(ValidationError):
            Approval(**(self.a.model_dump() | {"confirmed": 1}))

    def test_reject_stale_master(self):
        bad = self.master.model_copy(update={"sha256": "a" * 64})
        changed = self.r.model_copy(update={"master": bad})
        with self.assertRaisesRegex(ValueError, "Master or technical"):
            release_master(changed, self.media, self.ledger, client=self.client)
        self.assertFalse(self.client.mock_calls)

    def test_wrong_identity(self):
        self.client.get.return_value = reply(
            body={
                "items": [
                    {"id": "someone-else", "snippet": {"title": "Different"}},
                ]
            }
        )
        with self.assertRaisesRegex(ValueError, "Wrong authorized"):
            self.send(live=True)
        self.client.post.assert_not_called()

    def test_idempotent_upload_and_metadata_change_rejected(self):
        done = self.send(live=True)
        self.assertEqual(done["video"], "abcdefghij0")
        self.assertEqual(self.send(live=True)["status"], "already-uploaded")
        self.client.post.assert_called_once()
        changed = self.r.model_copy(update={"title": "Changed"})
        with self.assertRaisesRegex(ValueError, "already has a release"):
            release_master(
                changed,
                self.media,
                self.ledger,
                live=True,
                approval=self.a.model_copy(update={"manifest_sha256": changed.ticket}),
                client=self.client,
            )
        self.assertFalse(list(self.ledger.glob("tmp*")))

    def test_uncertain_init_stops_second_upload(self):
        self.client.post.side_effect = requests.Timeout()
        with self.assertRaises(requests.Timeout):
            self.send(live=True)
        with self.assertRaisesRegex(ValueError, "Uncertain previous initialization"):
            self.send(live=True)
        self.client.post.assert_called_once()

    def test_transfer_resume_reuses_session(self):
        self.ledger.mkdir(mode=0o700)
        transfer = self.ledger / (self.r.dedup + ".transfer.json")
        dump(
            self.ledger / (self.r.dedup + ".json"), {"ticket": self.r.ticket, "status": "initializing"}
        )
        dump(
            transfer,
            {
                "ticket": self.r.ticket,
                "url": "https://www.googleapis.com/upload/fixture",
                "created": datetime.now(UTC).timestamp(),
            },
        )
        self.assertEqual(self.send(live=True)["video"], "abcdefghij0")
        self.client.post.assert_not_called()
        self.assertNotIn("url", read(transfer))

    def test_tiktok_no_unapproved_adapter(self):
        self.r = self.r.model_copy(update={"platform": "tiktok"})
        self.a = self.a.model_copy(update={"manifest_sha256": self.r.ticket})
        self.assertEqual(self.send()["adapter"], "manual-handoff")
        with self.assertRaisesRegex(ValueError, "approved Content Posting"):
            self.send(live=True)
        self.assertFalse(self.client.mock_calls)

    def test_schedule_and_disclosures(self):
        future = datetime.now(UTC) + timedelta(days=1)
        self.r = self.r.model_copy(update={"visibility": "scheduled", "publish_at": future})
        status = self.send()["requested"]["status"]
        self.assertEqual(status["privacyStatus"], "private")
        self.assertTrue(status["containsSyntheticMedia"])
        self.assertFalse(status["selfDeclaredMadeForKids"])
        self.assertTrue(status["publishAt"].endswith("Z"))

    @patch("porchlight.releases.inspect_master")
    def test_snapshot_changed_blocks_before_transfer(self, inspect):
        inspect.side_effect = [self.master, self.master.model_copy(update={"sha256": "f" * 64})]
        with self.assertRaisesRegex(ValueError, "Master or technical"):
            self.send(live=True)
        self.client.post.assert_not_called()
