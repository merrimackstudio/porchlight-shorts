import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.publishing_ops import (
    PublishingError,
    PublishingStore,
    caption_next,
    media_sha256,
    slots,
    stamp,
)

N = "2026-12-29T00:00:00Z"
DAY = "2026-12-30"
A = "test-channel"
GATES = dict(
    creator_approved=True,
    rights_confirmed=True,
    ai_label_required=False,
    ai_label_approved=True,
    made_for_kids=False,
    audience_approved=True,
)


def rec(i, when="2026-12-30T09:00:00-05:00", **extra):
    row = dict(
        platform="youtube",
        account_id=A,
        receipt_id=i,
        title="Example " + i,
        status="scheduled",
        source="studio",
        scheduled_at=when,
    )
    row.update(extra)
    return row


class PublishingTests(unittest.TestCase):
    def setUp(self):
        self.db = PublishingStore(":memory:")

    def tearDown(self):
        self.db.close()

    def snapshot(self, rows=(), **kwargs):
        return self.db.import_receipts(
            "youtube",
            A,
            rows,
            observed_at=kwargs.pop("observed_at", N),
            complete=kwargs.pop("complete", True),
            **kwargs,
        )

    def asset(self, h="a", **kwargs):
        return self.db.upsert_asset(h * 64, kwargs.pop("title", "Story " + h), **(GATES | kwargs))

    def reserve(self, h="a", when="2026-12-30T09:00:00-05:00", platform="youtube", account=A):
        return self.db.reserve(platform, account, h * 64, when, now=N)

    def test_dst_slots(self):
        actual = [stamp(x) for x in slots("2027-03-13", 3, now=N)]
        self.assertEqual(actual[0], "2027-03-13T14:00:00+00:00")
        self.assertEqual(actual[3], "2027-03-14T13:00:00+00:00")
        self.assertEqual(actual[5], "2027-03-14T22:00:00+00:00")
        self.assertEqual(stamp(slots("2027-11-07", 1, now=N)[0]), "2027-11-07T14:00:00+00:00")
        self.assertEqual(len(actual), 9)
        self.assertIn("6:00 PM ET", caption_next(actual[5]))

    def test_no_complete_snapshot(self):
        self.asset()
        self.snapshot(complete=False)
        with self.assertRaisesRegex(PublishingError, "complete authoritative"):
            self.reserve()

    def test_unknown_status(self):
        self.asset()
        self.snapshot([rec("vid", status="unknown")])
        with self.assertRaisesRegex(PublishingError, "unknown_status"):
            self.reserve()

    def test_approval_unknown_and_false(self):
        self.snapshot()
        for field in ("rights_confirmed", "creator_approved", "ai_label_approved", "audience_approved"):
            self.asset(**{field: False})
            with self.assertRaisesRegex(PublishingError, "missing approvals"):
                self.reserve()
        self.asset(ai_label_required=None)
        with self.assertRaisesRegex(PublishingError, "ai_disclosure"):
            self.reserve()
        self.asset(made_for_kids=None)
        with self.assertRaisesRegex(PublishingError, "coppa"):
            self.reserve()

    def test_exact_hash_and_idempotence(self):
        self.snapshot()
        self.asset()
        one = self.reserve()
        two = self.reserve()
        self.assertEqual(one, two)
        with self.assertRaisesRegex(PublishingError, "another slot"):
            self.reserve(when="2026-12-30T13:00:00-05:00")
        self.asset(creator_approved=None)
        self.assertEqual(self.db.drafts("youtube", A)[0]["state"], "blocked")
        self.assertIn("creator_approved", self.db.drafts("youtube", A)[0]["approval_issues"])
        with self.assertRaisesRegex(PublishingError, "creator_approved"):
            self.reserve()

    def test_same_hash_can_be_scheduled_on_other_platform(self):
        self.snapshot()
        self.asset()
        self.reserve()
        self.db.import_receipts("tiktok", "test-tiktok", [], observed_at=N, complete=True)
        self.reserve(platform="tiktok", account="test-tiktok")

    def test_hard_cutoff_and_naive(self):
        self.snapshot()
        self.asset()
        for value in ["2026-12-30T18:01:00-05:00", "2026-12-30T22:00:00-05:00", "2026-12-30T09:00:00"]:
            with self.assertRaises(PublishingError):
                self.reserve(when=value)

    def test_receipt_id_dedup(self):
        row = rec("vid")
        self.assertEqual(self.snapshot([row])["added"], 1)
        self.assertEqual(self.snapshot([row])["added"], 0)
        with self.assertRaisesRegex(PublishingError, "duplicate receipt_id"):
            self.snapshot([row, row])
        self.assertEqual(len(self.db.receipts("youtube", A)), 1)

    def test_tiktok_native_id_not_fabricated(self):
        r = rec(
            "publication-id",
            platform="tiktok",
            account_id="tik",
            source="vidiq",
            post_id="connector-post",
            platform_post_id=None,
        )
        self.db.import_receipts("tiktok", "tik", [r], observed_at=N, complete=True)
        got = self.db.receipts("tiktok", "tik")[0]
        self.assertIsNone(got["platform_post_id"])
        self.assertEqual(got["receipt_id"], "publication-id")
        self.assertEqual(got["post_id"], "connector-post")

    def test_native_duplicate_drift_and_unbound(self):
        r1 = rec(
            "publication-one",
            platform="tiktok",
            account_id="tik",
            source="vidiq",
            platform_post_id="native",
        )
        r2 = rec(
            "publication-two",
            platform="tiktok",
            account_id="tik",
            source="vidiq",
            platform_post_id="native",
            scheduled_at="2026-12-30T13:00:00-05:00",
        )
        result = self.db.import_receipts("tiktok", "tik", [r1, r2], observed_at=N, complete=True)
        self.assertIn("duplicate_native_id", [x["code"] for x in result["drift"]])
        self.snapshot([rec("vid")])
        self.asset(title="Example vid")
        with self.assertRaisesRegex(PublishingError, "unbound existing title"):
            self.reserve(when="2026-12-30T13:00:00-05:00")

    def test_16_per_platform_and_exact_slots(self):
        times = slots(DAY, 6, now=N)[:16]
        rows = [rec(str(i), stamp(dt)) for i, dt in enumerate(times)]
        self.snapshot(rows)
        self.snapshot(rows)
        self.assertEqual(len(self.db.receipts("youtube", A)), 16)
        tikrows = [r | {"platform": "tiktok", "account_id": "tik", "source": "vidiq"} for r in rows]
        self.db.import_receipts("tiktok", "tik", tikrows, observed_at=N, complete=True)
        self.db.import_receipts("tiktok", "tik", tikrows, observed_at=N, complete=True)
        self.assertEqual(len(self.db.receipts("tiktok", "tik")), 16)
        self.assertEqual(len(self.db.recommend("tiktok", "tik", start=DAY, days=6, now=N)), 2)
        free = self.db.recommend("youtube", A, start=DAY, days=6, now=N)
        self.assertEqual(len(free), 2)
        self.assertEqual(free[0], stamp(slots("2027-01-04", 1, now=N)[1]))

    def test_part_order_and_caption(self):
        self.snapshot()
        self.asset("a", story_id="s", part=1)
        self.asset("b", story_id="s", part=2)
        with self.assertRaisesRegex(PublishingError, "Part 1"):
            self.reserve("b")
        self.reserve("a")
        self.reserve("b", "2026-12-30T13:00:00-05:00")
        with self.assertRaisesRegex(PublishingError, "bound verified"):
            self.db.part1_caption("youtube", A, "s")
        self.snapshot(
            [
                rec("p1", story_id="s", part=1, media_sha256="a" * 64),
                rec("p2", "2026-12-30T13:00:00-05:00", story_id="s", part=2, media_sha256="b" * 64),
            ]
        )
        self.assertEqual(self.db.drafts("youtube", A), [])
        self.assertIn("1:00 PM ET", self.db.part1_caption("youtube", A, "s"))
        with self.assertRaisesRegex(PublishingError, "authoritative account receipt"):
            self.reserve("a", "2026-12-30T18:00:00-05:00")

    def test_missing_reconciliation_and_conflicting_hash(self):
        r = rec("vid", media_sha256="a" * 64)
        self.snapshot([r])
        self.snapshot([])
        self.assertIn("missing_receipt", [x["code"] for x in self.db.drift("youtube", A)])
        self.assertEqual(len(self.db.receipts("youtube", A)), 1)
        self.snapshot([r])
        self.assertEqual(self.db.drift("youtube", A), [])
        with self.assertRaisesRegex(PublishingError, "conflicting identity"):
            self.snapshot([r | {"media_sha256": "b" * 64}])

    def test_clis_and_file_hash(self):
        with tempfile.TemporaryDirectory() as path:
            p = Path(path)
            file = p / "receipt.json"
            file.write_text(json.dumps([rec("vid")]))
            db = p / "db.sqlite"
            cmd = [sys.executable, "-B", "-m", "porchlight.ops.publishing_ops", "--db", str(db)]
            result = subprocess.run(
                cmd + ["import", "youtube", A, str(file), "--observed-at", N, "--complete"],
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(json.loads(result.stdout)["added"], 1)
            result = subprocess.run(
                cmd + ["status", "youtube", A], text=True, capture_output=True, check=True
            )
            self.assertEqual(json.loads(result.stdout)["receipts"][0]["receipt_id"], "vid")
            file.write_bytes(b"abc")
            self.assertEqual(
                media_sha256(file), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
            )


if __name__ == "__main__":
    unittest.main()
