"""Source-only editorial gate tests, with wholly fictional generic examples."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from porchlight.story_lab import Plan, audit, signature


def fixture():
    return {
        "slug": "misplaced-ticket",
        "title": "The misplaced ticket",
        "format": "comedy",
        "premise": "A cashier finds a queue ticket which belongs to the wrong counter.",
        "stakes": "Returning the ticket may cost her a turn.",
        "outcome": "The ticket turns out to be a claim slip and reunites a lost object.",
        "locations": ["counter"],
        "props": ["ticket"],
        "characters": [
            {
                "id": "cashier",
                "objective": "Find the ticket owner.",
                "voice_key": "voice-a",
                "speech_style": "Short direct questions.",
            },
            {
                "id": "visitor",
                "objective": "Recover a missing parcel.",
                "voice_key": "voice-b",
                "speech_style": "Carefully explains details.",
            },
        ],
        "target_seconds": 15,
        "beats": [
            {
                "id": "start",
                "kind": "hook",
                "duration_seconds": 2,
                "location": "counter",
                "visible": ["cashier"],
                "speaker": "cashier",
                "line": "Wrong ticket!",
                "visual": "Cashier turns the paper ticket toward camera.",
                "changes": "A mixup appears.",
                "stakes_level": 1,
                "opens": ["owner"],
                "introduces": ["ticket-found"],
                "actions": [
                    {
                        "actor": "cashier",
                        "verb": "turn",
                        "prop": "ticket",
                        "minimum_seconds": 0.8,
                        "capability": "ready",
                        "contact": True,
                    }
                ],
            },
            {
                "id": "search",
                "kind": "escalation",
                "duration_seconds": 4,
                "location": "counter",
                "visible": ["cashier", "visitor"],
                "speaker": "cashier",
                "line": "I have to find the owner.",
                "visual": "Cashier checks the ticket against a counter label.",
                "cause": ["start"],
                "requires": ["ticket-found"],
                "changes": "Her queue closes early.",
                "stakes_level": 3,
            },
            {
                "id": "clue",
                "kind": "reveal",
                "duration_seconds": 4,
                "location": "counter",
                "visible": ["visitor"],
                "speaker": "visitor",
                "line": "That number matches my claim slip.",
                "visual": "Visitor points to the number on the paper.",
                "cause": ["search"],
                "changes": "The ticket has a second purpose.",
                "stakes_level": 4,
            },
            {
                "id": "finish",
                "kind": "payoff",
                "duration_seconds": 5,
                "location": "counter",
                "visible": ["cashier", "visitor"],
                "speaker": "visitor",
                "line": "Now I can collect my parcel.",
                "visual": "Cashier returns the slip to the visitor.",
                "cause": ["clue"],
                "changes": "The lost owner is identified.",
                "stakes_level": 0,
                "closes": ["owner"],
            },
        ],
    }


def codes(r):
    return {issue["code"] for issue in r["issues"]}


class StoryLabTest(unittest.TestCase):
    def test_valid(self):
        r = audit(Plan.model_validate(fixture()))
        self.assertEqual(r["status"], "editor_review")
        self.assertEqual(r["runtime_seconds"], 15)
        self.assertEqual(r["open_questions"], [])
        self.assertGreater(len(r["human_review"]), 3)
        self.assertEqual(r["beat_timing"][1]["start"], 2)

    def test_late_and_overloaded_hook(self):
        data = fixture()
        data["beats"][0]["line"] = (
            "A very long dramatic monologue that nobody could finish in two seconds."
        )
        r = audit(Plan.model_validate(data))
        self.assertEqual(r["status"], "blocked")
        self.assertTrue({"hook_late", "timing_overflow"} <= codes(r))

    def test_future_cause_and_continuity(self):
        data = fixture()
        data["beats"][1]["cause"] = ["finish"]
        data["beats"][1]["requires"] = ["unestablished"]
        self.assertTrue({"bad_cause", "continuity"} <= codes(audit(Plan.model_validate(data))))

    def test_missing_payoff(self):
        data = fixture()
        data["beats"][-1]["closes"] = []
        self.assertIn("unresolved_questions", codes(audit(Plan.model_validate(data))))

    def test_invisible_character(self):
        data = fixture()
        data["beats"][0]["speaker"] = "visitor"
        self.assertIn("invisible_speaker", codes(audit(Plan.model_validate(data))))

    def test_physical_action_gate(self):
        data = fixture()
        action = data["beats"][0]["actions"][0]
        action["capability"] = "needs_asset"
        action["prop"] = "missing"
        r = audit(Plan.model_validate(data))
        self.assertTrue({"action_not_ready", "action_asset"} <= codes(r))

    def test_sequential_budget(self):
        data = fixture()
        first = data["beats"][0]
        first["actions"] *= 3
        first["action_timing"] = "sequential"
        self.assertIn("timing_overflow", codes(audit(Plan.model_validate(data))))

    def test_voice_collision(self):
        data = fixture()
        data["characters"][1]["voice_key"] = "voice-a"
        result = audit(Plan.model_validate(data))
        self.assertIn("voice_collision", codes(result))
        self.assertEqual(result["status"], "editor_review")

    def test_duplicate_and_punctuation(self):
        first = Plan.model_validate(fixture())
        data = fixture()
        data["slug"] = "moved-ticket"
        data["title"] = "Different title"
        data["beats"][0]["line"] = "WRONG TICKET."
        second = Plan.model_validate(data)
        self.assertEqual(signature(first), signature(second))
        self.assertIn("exact_duplicate", codes(audit(second, [first])))

    def test_runtime(self):
        data = fixture()
        data["target_seconds"] = 20
        self.assertIn("runtime_mismatch", codes(audit(Plan.model_validate(data))))

    def test_unknown_fields(self):
        data = fixture()
        data["virality_score"] = 100
        with self.assertRaises(ValidationError):
            Plan.model_validate(data)

    def test_pair(self):
        one = fixture()
        one.update(series="ticket-series", final_part=False)
        one["beats"][-1].update(kind="cliffhanger", closes=[])
        previous = Plan.model_validate(one)
        self.assertEqual(audit(previous)["status"], "editor_review")
        two = fixture()
        two.update(
            slug="ticket-conclusion",
            series="ticket-series",
            part=2,
            incoming_questions=["owner"],
            initial_facts=["ticket-found"],
        )
        two["beats"][0]["opens"] = []
        current = Plan.model_validate(two)
        self.assertIn("previous_required", codes(audit(current)))
        self.assertEqual(audit(current, previous=previous)["status"], "editor_review")
        two["initial_facts"] = []
        self.assertIn("series_continuity", codes(audit(Plan.model_validate(two), previous=previous)))

    def test_cli_animatic(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            path.write_text(json.dumps(fixture()), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "porchlight.story_lab", "animatic", str(path)],
                check=True,
                capture_output=True,
                text=True,
            )
            report = json.loads(result.stdout)
            self.assertEqual(len(report["animatic"]), 4)
            self.assertTrue(report["animatic"][0]["actions"][0]["contact"])
            data = fixture()
            data["beats"][-1]["closes"] = []
            path.write_text(json.dumps(data), encoding="utf-8")
            failed = subprocess.run(
                [sys.executable, "-m", "porchlight.story_lab", "check", str(path)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(failed.returncode, 2)
