import datetime as dt
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.dashboard import status


class DashboardTests(unittest.TestCase):
    def test_database_query_is_read_only_and_staleness_is_explicit(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            with sqlite3.connect(p / "assets.sqlite") as c:
                c.execute("CREATE TABLE assets(id TEXT)")
                c.execute("INSERT INTO assets VALUES ('internal-id')")
                c.execute("CREATE TABLE secrets(secret TEXT)")
            (p / "worker-status.json").write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "nodes": [
                            {
                                "worker": "ps4",
                                "online": True,
                                "checked_at": (
                                    dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)
                                ).isoformat(),
                            }
                        ],
                    }
                )
            )
            result = status(p)
            assets = next(x for x in result["modules"] if x["id"] == "assets")
            self.assertEqual(assets["counts"], {"assets": 1})
            self.assertFalse(result["workers"]["nodes"][0]["online"])
            self.assertEqual(result["workers"]["nodes"][0]["state"], "stale")
            self.assertNotIn("internal-id", json.dumps(result))
