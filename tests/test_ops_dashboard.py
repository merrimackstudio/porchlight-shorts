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

    def test_growth_module_cards_are_explicit_and_do_not_claim_data(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            result = status(p)
            rows = {row["id"]: row for row in result["modules"]}
            for key in (
                "story_intelligence",
                "animation_director",
                "audience_intelligence",
                "thumbnail_lab",
                "localization",
                "recovery_finance",
            ):
                self.assertEqual(rows[key]["state"], "available")
                self.assertIsNone(rows[key]["evidence"])

    def test_filmmaking_tools_have_explicit_cards(self):
        with tempfile.TemporaryDirectory() as d:
            rows = {r["id"]: r for r in status(Path(d))["modules"]}
            for key in (
                "motion_rig_lab",
                "scene_layout_lab",
                "dialogue_mix_lab",
                "render_efficiency",
                "film_assembly",
            ):
                self.assertEqual(rows[key]["state"], "available")
                self.assertIsNone(rows[key]["evidence"])

    def test_advanced_pipeline_cards_are_evidence_neutral(self):
        with tempfile.TemporaryDirectory() as d:
            rows = {r["id"]: r for r in status(Path(d))["modules"]}
            for key in (
                "lip_sync_lab",
                "caption_studio",
                "cinematography_lab",
                "effects_lab",
                "archive_integrity",
            ):
                self.assertEqual(rows[key]["state"], "available")
                self.assertIsNone(rows[key]["evidence"])

    def test_studio_tools_cards_never_fabricate_operational_state(self):
        with tempfile.TemporaryDirectory() as d:
            rows = {r["id"]: r for r in status(Path(d))["modules"]}
            for key in (
                "animatic_studio",
                "performance_library",
                "shot_review",
                "lighting_compositing",
                "environment_factory",
                "simulation_cache",
            ):
                self.assertEqual(rows[key]["state"], "available")
                self.assertIsNone(rows[key]["evidence"])
                self.assertNotIn("counts", rows[key])
