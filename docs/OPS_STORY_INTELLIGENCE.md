# Story Intelligence — offline two-part editorial gate

Story Intelligence complements `porchlight.story_lab`, introducing a concept-level rubric before narration, asset construction, and rendering. It is **not** an audience model, trend forecast, automated script generator, proof of originality/rights, or release authorization. No network access, scraping, paid calls, or publisher interactions occur.

## Workflow

1. Prepare a private original two-part story plan. Define the unique mechanism, conflict, stakes, and concrete outcome first. A high score does not excuse a weak punchline or implausible decision.
2. Add **only** caller-authorized, abstract observational lessons: what an audience can understand early, how evidence makes a betrayal visible, and other craft-level patterns. Do not import another creator's transcript, lyrics, distinctive characters, exact plots, scenes, or scripts. Observations must have provenance, rights declaration, explicit approval, and timezone-aware observation time. An attached metric is preserved only if its value, unit, reference, measured time, and `verified=true` are supplied; the tool never estimates popularity.
3. Supply your complete private story history when available (published, drafted, and rejected), including structured plot fields and titles. Compare different stories rather than making minor title/character changes. Incomplete history is flagged. Human review is necessary even with full history because lexical comparisons miss paraphrases.
4. Run the concept gate **before** spending credits or assigning renders. The first two seconds of both episodes must contain a visible physical conflict even without spoken audio. Visual actions should demonstrably cause the next beat. The first episode must leave a precise question; the second must resolve it and supply an earned payoff rather than a fake third part.
5. Convert the candidate to existing `Story Lab` plans with `story_lab_plans()` or `--story-lab`. This adapter retains questions, continuity facts, speaker directions and timing. Every on-screen actor, location, prop, and action must be explicitly supplied. Director capability defaults to `needs_asset`/`needs_motion`; a `ready` declaration requires explicit director evidence, and does **not** prove real rig/mesh readiness. Story Lab intentionally blocks rendering until action capability is ready.
6. Read dialogue aloud with the actual role voices, review original humor and emotional transitions, then align recorded speech and validate the actual render, contact/collision/framing, caption safe zones and platform release. No structural score authorizes publication.

```sh
python -m porchlight.ops.story_intelligence PRIVATE_CANDIDATE.json \
  --history PRIVATE_HISTORY.json --insights PRIVATE_APPROVED_INSIGHTS.json

# Optional paired audit via the existing Story Lab v1 contract
python -m porchlight.ops.story_intelligence PRIVATE_CANDIDATE.json --story-lab

# Only use a real approved matching release slot; do not guess a posting date.
python -m porchlight.ops.story_intelligence PRIVATE_CANDIDATE.json \
  --release-slot PRIVATE_CONFIRMED_PART2_SLOT.json

python -m unittest discover -s tests -p test_ops_story_intelligence.py -v
```

CLI exits `0` on structurally ready-for-human-review, `1` for failed editorial gate or optional blocked Story Lab audit, `2` for malformed I/O. It emits JSON only; no automatic write or publication. API: `evaluate(candidate, history=..., insights=..., release_slot=..., previous_ctas=...)`, `story_lab_plans(candidate)`, `audit_with_story_lab(candidate)`, `release_caption(slot)`, `compare_history(candidate, history)`.

## Candidate contract

The input is an object with:

- `id`, `title`, `format` (Story Lab supports drama/comedy/mystery/other), `original_fiction=true`, `rights_confirmed=true`. The booleans are provenance declarations by the caller, not a substitute for review or platform rights approval.
- `plot`: setting, conflict, mechanism, twist, payoff, each independently described. Optional `premise`, `outcome` supply Story Lab prose.
- `hook`: `silent_visual=true`, `start_ms=0`, `end_ms<=2000`, plus `visible_object`, `observable_action`, `visible_consequence`, `visual_question`. Part 2 repeats its own explicit hook under `episodes[1].hook`.
- `roles`: speaker IDs/names mapped to distinct `voice_profile`, `motivation`, and `wpm` (120–205). `Narrator` may be voice-over only; on-screen protagonist gets a separate role if needed. Optional `voice_key` is a stable editorial identity, not proof of a voice-provider asset.
- `episodes`: exactly parts 1 and 2, each with at least five contiguous beats totaling exactly 60,000 ms. Every episode begins with a `hook` beat ending within two seconds; final Part 1 beat is a `cliffhanger` with `question_id`/`question`, final Part 2 beat a `resolution` that closes the question through `resolves_questions`. `setup` beats supply IDs paid off by later `twist`/`resolution` via `pays_off`. `escalation` increases pressure; `beat` is a neutral bridge. Each beat uses a unique `id`, `start_ms`, `end_ms`, `kind`, integer `stakes` 0–5, `caused_by` earlier beat IDs (first beat P1 empty), `consequence`, `visual`, `action`, and `prop_or_location`. For Story Lab conversion also provide exact `location`, `visible_roles`, `actor`, `prop` (or null), `contact`, positive `action_ms`, optional `action_readiness` and evidence. Dialogue is an array of `{speaker,text,pause_ms}`. Split multi-speaker beats before converting to Story Lab, whose v1 beat supports only one speaker/line.
- Each part is limited to **150 spoken words**, regardless of individual voice WPM. Per-beat speech and action budgets also must fit. Below 75 spoken words triggers a review rather than making the script artificially wordy. Estimates are not audio alignment.
- `cta`: Part 1 type `follow_for_part2` or `return_for_part2`; Part 2 `follow_next_story`, `share`, or `comment`. Give natural distinct text; first part's exact `next_slot_caption` must equal the value returned by `release_caption` if a confirmed slot is supplied; otherwise omit/null. Do not independently embed a time promise in CTA text. Part 2 cannot promise another part.
- `insight_ids` plus `insight_applications`: optional list of approved observation IDs and mapping to each distinct original implementation explanation. Never paste material from the source. `trend_claims` is not accepted as a substitute for measured evidence.

For a confirmed platform-specific slot use an object like `{"confirmed":true,"platform":"YouTube","at":"2027-07-01T22:00:00Z","tz":"America/New_York"}`. If supplied, `part1_at` must be earlier than Part 2. The generated caption uses the correct timezone abbreviation for the date. The timestamp above is a synthetic test example, **not this channel's schedule**. Without confirmed slot, the tool will not invent a release time. Each platform needs its own actual slot; do not apply a YouTube time to TikTok by assumption.

An insight is an object `{id,approved,rights,abstract_only,lesson,source_ref,observed_at,metrics}`. Allowed rights values: `owned`, `licensed`, `user_supplied`, `public_abstract_observation`. Rights declarations mean permission to analyze an abstraction, not to reproduce a protected work. Selected IDs must be uniquely approved. Optional metrics each require `name`, `unit`, nonnegative measured `value`, `source_ref`, `observed_at`, `verified=true`. Unapproved/ambiguous/raw records are excluded.

## Rubric (100 structural points)

| Criterion | Maximum | Checks |
|---|---:|---|
| First visual hook | 15 | A visible object/action/consequence and question within two seconds, in both episodes |
| Causal progression | 15 | Each beat materially changes the situation from an earlier cause |
| Escalation | 12 | Part 1 pressure increases, Part 2 maintains/reaches peak, seeded twists |
| Earned payoff | 13 | Earlier setup IDs and cliffhanger question resolved |
| Specific dialogue | 10 | Distinct character directions, declared speakers, short natural lines |
| Pacing | 12 | Exact 60-second timeline, speech/action fit, hard 150-word maximum |
| Visual specificity | 8 | Concrete prop/location and observable physical action per beat |
| Originality screen | 10 | Stable plot fingerprints, weighted lexical field overlap, partial history warnings |
| Release integrity | 5 | Varied CTA, truthful continuation, confirmed schedule only |

A hard failure wins over a score. The history result explicitly cannot certify catalogue completeness. Originality checks use normalized structured plot fields, comparing mechanism/twist/payoff more heavily than setting; exact title, exact plot, same normalized core, or similarity >=0.70 block. Scores >=0.43 merit human review. These are local editorial thresholds, **not empirical trend metrics or a plagiarism detector**. A partial or missing slate reduces originality points. A high score means the provided plan is structurally coherent, not that the story will perform or that its art is good.

The existing Story Lab remains the downstream source of action capability, continuity and timed animatic work orders. It may report a structurally strong concept as blocked because assets/motion are not built. No private candidate, evidence export, creator history, licensed content, or media should be checked into the source repository.
