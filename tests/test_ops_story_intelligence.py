"""Synthetic fixtures only; no real creator content, accounts or production readiness claims."""

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.story_intelligence import (
    audit_with_story_lab,
    compare_history,
    evaluate,
    measure_spoken_ms,
    plot_fingerprint,
    release_caption,
    story_lab_plans,
    validate_insights,
    words,
)


def fixture():
    plot = {
        "setting": "neighborhood hardware shop",
        "conflict": "wrong receipt prevents a customer recovering a keepsake",
        "mechanism": "manual receipt ledger with swapped drawer labels",
        "twist": "the clerk hid the correct ledger behind a broken shelf",
        "payoff": "customer receives keepsake after manager verifies duplicate receipt",
    }
    hook = {
        "silent_visual": True,
        "start_ms": 0,
        "end_ms": 2000,
        "visible_object": "broken receipt drawer",
        "observable_action": "customer lifts drawer",
        "visible_consequence": "receipt slips fall out",
        "visual_question": "which receipt is correct?",
    }
    roles = {
        "hero": {
            "voice_profile": "direct, warm, low register",
            "motivation": "recover keepsake",
            "wpm": 165,
        },
        "clerk": {
            "voice_profile": "nervous, clipped sentences",
            "motivation": "conceal mistake",
            "wpm": 150,
        },
    }

    def episode(part):
        starts = [0, 2000, 14000, 26000, 40000, 50000]
        ends = starts[1:] + [60000]
        result = []
        for index, (start, end) in enumerate(zip(starts, ends)):
            ident = f"p{part}-b{index}"
            kind = "hook" if index == 0 else "beat"
            if part == 1:
                if index == 1:
                    kind = "setup"
                if index == 2:
                    kind = "escalation"
                if index == 3:
                    kind = "twist"
                if index == 5:
                    kind = "cliffhanger"
            elif index == 2:
                kind = "escalation"
            elif index == 5:
                kind = "resolution"
            speaker = "hero" if index % 2 else "clerk"
            b = {
                "id": ident,
                "kind": kind,
                "start_ms": start,
                "end_ms": end,
                "caused_by": [f"p{part}-b{index - 1}"] if index else ["p1-b5"] if part == 2 else [],
                "consequence": f"New story state {part}-{index}",
                "visual": "Customer moves receipt towards counter",
                "prop": "test receipt",
                "prop_or_location": "test receipt",
                "location": "test shop",
                "actor": speaker,
                "visible_roles": ["hero", "clerk"],
                "action": "lift receipt",
                "action_ms": 1000,
                "contact": True,
                "action_readiness": "ready",
                "readiness_evidence": "synthetic test fixture only",
                "stakes": min(5, index + 1) if part == 1 else [3, 4, 5, 5, 4, 1][index],
                "dialogue": []
                if index == 0
                else [
                    {
                        "speaker": speaker,
                        "text": f"Receipt number {index} is hidden behind that old drawer. Check the date.",
                        "pause_ms": 100,
                    }
                ],
            }
            if part == 1 and index == 3:
                b["pays_off"] = ["p1-b1"]
            if part == 1 and index == 5:
                b.update(question_id="what-receipt", question="Who changed the ledger?")
            if part == 2 and index == 5:
                b["resolves_questions"] = ["what-receipt"]
            result.append(b)
        return {
            "part": part,
            "hook": hook,
            "beats": result,
            "cta": {
                "type": "return_for_part2",
                "text": "Find the truth in Part 2.",
                "next_slot_caption": None,
            }
            if part == 1
            else {"type": "share", "text": "Send this to a friend."},
        }

    return {
        "id": "hardware-receipt-fixture",
        "title": "The Hidden Receipt",
        "format": "drama",
        "original_fiction": True,
        "rights_confirmed": True,
        "plot": plot,
        "hook": hook,
        "roles": roles,
        "episodes": [episode(1), episode(2)],
        "insight_ids": [],
    }


def different_history():
    return [
        {
            "id": "other",
            "title": "The Shop Window",
            "plot": {
                "setting": "city aquarium on rainy afternoon",
                "conflict": "friends lose a borrowed costume",
                "mechanism": "costume swapped at crowded photo booth",
                "twist": "tour guide uses costume as missing mascot",
                "payoff": "friends return mascot costume and get apology",
            },
        }
    ]


def codes(result):
    return {x["code"] for x in result["errors"]}


class StoryIntelligenceTests(unittest.TestCase):
    def test_ready_structure_and_no_side_effects(self):
        r = evaluate(fixture(), history=different_history())
        self.assertEqual(r["verdict"], "ready_for_human_review")
        self.assertEqual(r["editorial_score"], 100)
        self.assertEqual(r["side_effects"], {"network_calls": 0, "paid_calls": 0, "publication": False})
        self.assertTrue(all((x["planned_duration_ms"] == 60000 for x in r["episodes"])))

    def test_near_duplicate_structured_plot_and_case(self):
        c = fixture()
        old = copy.deepcopy(c)
        old["id"] = "previous"
        old["title"] = "different title"
        old["plot"]["setting"] = "Different hardware shop neighborhood"
        old["plot"]["conflict"] = "Changed conflict phrase"
        self.assertIn("duplicate_plot", codes(evaluate(c, history=[old])))
        self.assertEqual(
            plot_fingerprint(c["plot"]), plot_fingerprint({k: v.upper() for k, v in c["plot"].items()})
        )

    def test_same_title_rejected(self):
        c = fixture()
        old = different_history()[0]
        old["title"] = c["title"].upper()
        self.assertTrue(compare_history(c, [old])["duplicates"])

    def test_history_missing_not_claimed_complete(self):
        r = evaluate(fixture())
        self.assertFalse(r["history"]["history_complete"])
        self.assertIn("history_missing", {x["code"] for x in r["warnings"]})
        self.assertLess(r["editorial_score"], 100)

    def test_hook_is_silent_and_within_two_seconds(self):
        c = fixture()
        c["hook"]["silent_visual"] = False
        c["episodes"][0]["beats"][0]["end_ms"] = 3000
        r = evaluate(c)
        self.assertIn("silent_hook", codes(r))
        self.assertIn("episode_hook", codes(r))

    def test_second_hook_required(self):
        c = fixture()
        c["episodes"][1]["hook"] = {}
        self.assertIn("second_silent_hook", codes(evaluate(c)))

    def test_causality_rejects_forward_and_self_links(self):
        c = fixture()
        c["episodes"][0]["beats"][1]["caused_by"] = ["p1-b4", "p1-b1"]
        self.assertIn("causal_link", codes(evaluate(c)))

    def test_twist_needs_seed_and_cliffhanger_resolution(self):
        c = fixture()
        c["episodes"][0]["beats"][3]["pays_off"] = []
        c["episodes"][1]["beats"][-1]["resolves_questions"] = []
        r = evaluate(c)
        self.assertIn("unseeded_twist", codes(r))
        self.assertIn("unresolved_cliffhanger", codes(r))

    def test_no_false_part_three(self):
        c = fixture()
        c["episodes"][1]["cta"]["text"] = "Follow for Part 3!"
        self.assertIn("false_next_part", codes(evaluate(c)))

    def test_duration_and_spoken_budget(self):
        c = fixture()
        c["episodes"][1]["beats"][-1]["end_ms"] = 59000
        c["episodes"][0]["beats"][1]["dialogue"][0]["text"] = "word " * 100
        r = evaluate(c)
        self.assertIn("duration", codes(r))
        self.assertIn("speech_overrun", codes(r))
        self.assertEqual(len(words("Don't make a two-part story")), 5)
        self.assertEqual(
            measure_spoken_ms(
                [{"speaker": "clerk", "text": "one two three", "pause_ms": 200}],
                {"clerk": {"wpm": 150}},
            ),
            1400,
        )

    def test_action_budget(self):
        c = fixture()
        c["episodes"][0]["beats"][1]["action_ms"] = 50000
        self.assertIn("speech_overrun", codes(evaluate(c)))

    def test_distinct_natural_voice_roles(self):
        c = fixture()
        c["roles"]["hero"]["voice_profile"] = c["roles"]["clerk"]["voice_profile"]
        self.assertIn("distinct_roles", codes(evaluate(c)))

    def test_confirmed_slot_dst_and_exact_caption(self):
        slot = {
            "confirmed": True,
            "at": "2027-07-01T22:00:00Z",
            "tz": "America/New_York",
            "platform": "YouTube",
        }
        self.assertIn("6:00 PM EDT", release_caption(slot))
        c = fixture()
        self.assertIn("next_slot_mismatch", codes(evaluate(c, release_slot=slot)))
        c["episodes"][0]["cta"]["next_slot_caption"] = release_caption(slot)
        self.assertNotIn("next_slot_mismatch", codes(evaluate(c, release_slot=slot)))
        self.assertIn("5:00 PM EST", release_caption({**slot, "at": "2027-01-01T22:00:00Z"}))

    def test_unconfirmed_and_naive_schedule_rejected(self):
        c = fixture()
        c["episodes"][0]["cta"]["text"] = "Come back tomorrow at 6 PM."
        self.assertIn("unconfirmed_release_time", codes(evaluate(c)))
        c["episodes"][0]["cta"]["next_slot_caption"] = "6 PM tomorrow"
        self.assertIn("unconfirmed_release_slot", codes(evaluate(c)))
        self.assertIn(
            "invalid_release_slot",
            codes(
                evaluate(
                    fixture(),
                    release_slot={
                        "confirmed": True,
                        "at": "2027-01-01T22:00:00",
                        "tz": "America/New_York",
                        "platform": "YouTube",
                    },
                )
            ),
        )

    def test_evidence_rights_and_metrics_not_invented(self):
        e = {
            "id": "allowed",
            "approved": True,
            "rights": "owned",
            "abstract_only": True,
            "lesson": "Make consequences visible",
            "source_ref": "owned test fixture",
            "observed_at": "2026-12-29T21:00:00Z",
            "metrics": [
                {
                    "name": "views",
                    "unit": "count",
                    "value": 123,
                    "verified": True,
                    "source_ref": "owned record",
                    "observed_at": "2026-12-29T21:00:00Z",
                }
            ],
        }
        r = validate_insights([e], ["allowed"])
        self.assertEqual(r["selected"][0]["metrics"][0]["value"], 123)
        bad = {**e, "id": "unapproved", "transcript": "raw protected material", "approved": False}
        c = fixture()
        c["insight_ids"] = ["unapproved"]
        self.assertIn("unapproved_insight", codes(evaluate(c, insights=[bad])))
        c = fixture()
        c["trend_claims"] = ["guaranteed virality"]
        self.assertIn("trend_claims", codes(evaluate(c)))

    def test_title_only_history_still_blocks_exact_title(self):
        c = fixture()
        r = evaluate(c, history=[{"id": "old", "title": c["title"]}])
        self.assertIn("duplicate_plot", codes(r))
        self.assertEqual(r["history"]["malformed_indexes"], [0])

    def test_hard_150_word_ceiling_independent_of_wpm(self):
        c = fixture()
        for b in c["episodes"][0]["beats"][1:]:
            b["dialogue"][0]["text"] = "word " * 31
        self.assertIn("word_ceiling", codes(evaluate(c)))

    def test_selected_insight_requires_original_application(self):
        c = fixture()
        c["insight_ids"] = ["lesson"]
        evidence = {
            "id": "lesson",
            "approved": True,
            "rights": "owned",
            "abstract_only": True,
            "lesson": "Make consequences visible",
            "source_ref": "synthetic fixture",
            "observed_at": "2026-12-29T21:00:00Z",
        }
        self.assertIn("insight_application", codes(evaluate(c, insights=[evidence])))
        c["insight_applications"] = {
            "lesson": "Show two paper receipts falling from the drawer while the customer reacts."
        }
        result = evaluate(c, insights=[evidence])
        self.assertNotIn("insight_application", codes(result))
        self.assertEqual(len(result["evidence"]["comparison"]), 1)
        self.assertIn("unapproved_insight", codes(evaluate(c, insights=[evidence, evidence])))

    def test_repeated_cta_warning(self):
        c = fixture()
        r = evaluate(c, previous_ctas=[c["episodes"][0]["cta"]["text"]])
        self.assertIn("repeated_cta", {x["code"] for x in r["warnings"]})

    def test_malformed_fields_are_not_passed(self):
        c = fixture()
        c["roles"]["hero"]["wpm"] = float("nan")
        c["episodes"][0]["beats"][1]["dialogue"][0]["speaker"] = []
        self.assertIn("role", codes(evaluate(c)))
        self.assertIn("dialogue", codes(evaluate(c)))

    def test_story_lab_adapter_preserves_questions_and_does_not_assume_asset_ready(self):
        c = fixture()
        del c["episodes"][0]["beats"][1]["action_readiness"]
        p = story_lab_plans(c)
        self.assertEqual(p[0]["beats"][1]["actions"][0]["capability"], "needs_asset")
        self.assertEqual(p[1]["incoming_questions"], ["what-receipt"])
        self.assertIn("beat-p1-b5", p[1]["initial_facts"])
        self.assertEqual(sum((x["duration_seconds"] for x in p[0]["beats"])), 60)
        self.assertEqual(sum((x["duration_seconds"] for x in p[1]["beats"])), 60)

    def test_story_lab_integrated_audit(self):
        if importlib.util.find_spec("porchlight.story_lab") is None:
            self.skipTest("existing Story Lab not present in standalone module workspace")
        r = audit_with_story_lab(fixture())
        self.assertEqual(r["status"], "editor_review", r)
        c = fixture()
        del c["episodes"][0]["beats"][1]["action_readiness"]
        self.assertEqual(audit_with_story_lab(c)["status"], "blocked")

    def test_entry_point_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "candidate.json"
            p.write_text(json.dumps(fixture()))
            run = subprocess.run(
                [sys.executable, "-m", "porchlight.ops.story_intelligence", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout)["verdict"], "ready_for_human_review")
            c = fixture()
            c["rights_confirmed"] = False
            p.write_text(json.dumps(c))
            run = subprocess.run(
                [sys.executable, "-m", "porchlight.ops.story_intelligence", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run.returncode, 1, run.stderr)
            p.write_text("not JSON")
            run = subprocess.run(
                [sys.executable, "-m", "porchlight.ops.story_intelligence", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run.returncode, 2)


if __name__ == "__main__":
    unittest.main()
