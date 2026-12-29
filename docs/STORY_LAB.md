# Story Lab: script first, render second

Story Lab is an offline editorial planning and review stage that complements Trend Lab. It
does not forecast virality, generate dialogue automatically, approve releases, or claim that
a draft has been rendered. Use your own local plan files and private slate; do not commit
private scripts, voice assets, credentials, research exports, media or copyrighted source
material. The current renderer still supports its existing shot library; a plan is **not**
the existing storyboard schema and needs director/renderer adaptation before production.

## Workflow

1. Research patterns with Trend Lab (see `python -m porchlight.trend_lab --help`); compare
   genuine owned-channel observations at matching publication ages and record qualitative
   patterns, without copying another creator's plot, dialogue or visual assets.
2. Outline a new premise, protagonist goal, concrete consequence, escalation, earned reveal
   and emotional payoff. Avoid making surprise itself the plot.
3. Use the JSON contract and create a private document for every episode. The generic sample
   below is only a demonstration of the schema, not a recommended story.
4. Run the structural gate and timed animatic board **before generating narration or spending
   on rendering**. Review the board with the director; if an asset or animation needs
   building, flag it rather than guessing readiness.
5. Review the actual draft aloud (including authentic, natural slang, distinct character
   voices, comprehension and emotional response). Produce a low-resolution visual animatic
   and inspect action-to-dialogue timing, staging, prop continuity, framing, then time actual
   recorded audio. After these gates pass, use the existing animation/release workflow.
   Neither a zero exit code nor a populated storyboard authorizes upload.

```sh
python -m porchlight.story_lab schema
python -m porchlight.story_lab check docs/story-plan-example.json
python -m porchlight.story_lab animatic docs/story-plan-example.json
python -m porchlight.story_lab check PRIVATE_NEW.json --slate PRIVATE_OLD1.json --slate PRIVATE_OLD2.json
python -m porchlight.story_lab check PRIVATE_PART2.json --previous PRIVATE_PART1.json
```

The `check` command emits machine-readable JSON: status, ordered beat timings, concrete blocker codes
and review findings, normalized narrative fingerprint, possible near duplicates, open questions
and established facts. Exit code 2 indicates invalid data or a blocker. Exit 0 means
**editor_review**, never automatic approval. The `animatic` command extends the same report
with the timecoded line, visible characters, location, physical action, its causal links and
required visual checks per beat. It is a lightweight **animatic work order**, not a video.
Save JSON privately if useful. It does not write to or query the network.

Each beat has a location, on-screen actors, an explicit change in story state, a declared
cause from an earlier beat (except opening), and a relative pressure level. Facts are named
continuity keys and questions are stable setup/payoff IDs. The first two seconds should
convey conflict; estimates flag oversized spoken hooks and action budget overruns. Action
capability is a director declaration, not a claim of actual mesh/contact validation.
Parallel timing assumes actions and speech can coexist; sequential timings add action
durations but still allow narration concurrently. Verify actual footage before export.

For paired episodes, use a common series ID. Part one ends with a meaningful open question;
part two inherits questions, established facts and returning voice identities exactly.
Part two must close the questions rather than inventing an unrelated reveal. Specify a
cliffhanger only when the next episode has a genuine resolution. A duplicate check compares
normalized premise/outcome/lines and token shingles against supplied slate documents. It
can miss paraphrased duplication or flag generic phrases; it is not a plagiarism detector.

## Research-grounded editorial principles

- Hook early and visibly, rather than spending the opening explaining the world. YouTube's
  [Shorts deep dive](https://blog.youtube/creator-and-artist-stories/youtube-shorts-deep-dive/)
  discusses the importance of the first second; this is a craft target, not a fixed algorithm rule.
- Causally linked beats and character stakes: Pixar in a Box's
  [story structure](https://www.khanacademy.org/humanities/hass-storytelling/storytelling-pixar-in-a-box/ah-piab-story-structure/a/glossary-structure)
  and [stakes](https://www.khanacademy.org/humanities/hass-storytelling/storytelling-pixar-in-a-box/ah-piab-character/v/stakes?t=0)
  are useful training resources.
- Use owned-channel retention reports after publishing:
  [YouTube audience retention](https://support.google.com/youtube/answer/9314415).
  Treat observed patterns as hypotheses, never fabricate audience retention or attribute
  performance to a single feature. A short's performance cannot be guaranteed by a score.

This gate enforces the declared plan's internal consistency, not human judgment of joke quality,
emotional authenticity, uniqueness across the internet, actual rig capability or legal rights.

