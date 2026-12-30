# PlotRoar audience intelligence (retention + theme evidence)

An additive read-only reporting layer alongside `analytics_ops`. It accepts
actual, independently obtained owner exports, plus source-separated raw
authorized API or connector observations. It performs no platform request,
scrape, storage write, secret refresh, paid API call, or account action.
The fixtures below and tests are synthetic; no actual audience/retention
claims about PlotRoar result from running them.

## Data provenance and permissions

Supported derived sources: `youtube_owner_export`, `tiktok_owner_export`,
independently created Studio/Creator Center exports or verified owner-entered
measurements, not re-labeled API data. Supported **raw-only** sources:
`youtube_analytics_api`, `tiktok_display_api`, `youtube_vidiq_owned`,
`tiktok_vidiq_owned`, `authorized_connector`. A public Data API observation
does not verify ownership, so it is deliberately outside this owner feature.
Use the existing `analytics_ops` raw public discovery workflow instead.

The YouTube API additional derived-metrics/storage policies require applicable
developer approval; this layer does not assume or grant that approval.
Direct API/connector data are displayed separately without derived estimates,
cohort scoring, comment analysis, or recommendations. Source and ownership
must be genuinely verified by the import operator. The module cannot verify an
operator's export provenance. Never relabel API data to bypass restrictions.
Data older than 30 days from raw API/connector records are omitted from reports
(default actual current cutoff); this is a reporting filter, not a purge of
the file the operator owns. Apply platform-required revocation/deletion and
retention rules in the parent storage system.

Platform definitions:
- [YouTube Analytics metrics](https://developers.google.com/youtube/analytics/metrics)
- [YouTube Analytics report combinations](https://developers.google.com/youtube/analytics/channel_reports)
- [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies/)
- [YouTube derived metrics and retention terms](https://developers.google.com/youtube/terms/derived-metrics-policy)
- [TikTok Display Video Object](https://developers.tiktok.com/docs/en/tiktok-api-v2-video-object)

TikTok Display API does not provide retention curves; the normalizer rejects
such a claim. Creator Analytics calendar reports are raw and date-scoped,
not first-24-hour lifetime data. Direct connector metrics may also have
limited availability. Unknown data is not filled in.

## Input record (schema v1)

The JSON input is an array. It can extend existing `analytics_ops` owner
normalized rows with actual duration and retention/timeline/comments.
Existing `metrics` keys are supported (alias `aggregate_metrics`);
optional analytics title/theme are not emitted. Use actual publication,
observation, platform, channel, video, format and region; timestamps include
timezone. Coverage `lifetime` means measured from actual publication until
observation. `calendar_range` requires inclusive ISO dates and is not eligible
for age matching. Format/region `unknown` are not silently coerced.

Synthetic example (fictional):

```json
[
  {
    "schema_version": 1,
    "source": "youtube_owner_export",
    "platform": "youtube",
    "owned": true,
    "channel_id": "example-channel",
    "video_id": "example-video",
    "published_at": "2026-12-01T12:00:00Z",
    "observed_at": "2026-12-02T12:00:00Z",
    "format": "short",
    "region": "US",
    "coverage": "lifetime",
    "duration_seconds": 60,
    "metrics": {"views": 1000, "engaged_views": 800},
    "retention": {
      "metric": "retained_viewers_percent",
      "denominator": "engaged_views",
      "sample_count": 800,
      "points": [
        {"at_seconds": 0, "value": 100},
        {"at_seconds": 3, "value": 82},
        {"at_seconds": 5, "value": 80}
      ]
    },
    "timeline": [
      {"event_id": "hook-1", "kind": "hook", "start_seconds": 0, "end_seconds": 3},
      {"event_id": "shot-1", "kind": "shot", "start_seconds": 0, "end_seconds": 3,
        "shot_type": "wide", "caption_present": true},
      {"event_id": "caption-1", "kind": "caption", "start_seconds": 0, "end_seconds": 3}
    ],
    "comments": [
      {"local_id": "random-local-0001", "themes": ["pacing_slow"]}
    ]
  }
]
```

Do not convert views, unique viewers, average percentage viewed, average
view duration, completion, likes, or other aggregates into a time-series.
A curve requires true source-provided timestamped values. If a source returns
elapsedVideoTimeRatio, map it into seconds using **actual** media duration
without pretending it represents per-second sampled points.

Supported retention metrics:
- `retained_viewers_percent`: genuine percentage of an explicitly identified
  retained cohort, values 0–100. Verify that the denominator is as specified.
- `absolute_audience_watch_ratio`: observed ratio of watched portions to the
  declared view basis; may exceed 1 due to repeat viewing. The change in
  ratio expressed as percentage points is **not** a count of unique viewers
  who left. Do not infer unique viewers or causality.
- `relative_retention_index`: source-supplied 0–1 comparison index. Retained
  raw, not interpreted as absolute viewer loss or compared to percent/ratio.

Allowed denominator labels: `views`, `engaged_views`, `start_events`,
`viewers`, `unknown`; use only the actual defined denominator, not inference.
`sample_count` is the actual known underlying denominator observation count,
not total lifetime views from a different interval. Unknown is omitted/null.
Without known sample and denominator this layer returns raw measured points
with no timed-drop hypotheses.

The local shot timeline is not a transcript. Optional typed events: shot,
caption, reveal, hook, payoff, CTA (lowercase IDs), with actual seconds.
Shot types: wide, medium, close, insert, reaction, transition, unknown.
No dialogue or lyric reconstruction, copyrighted reference audio or raw
caption text; event metadata is sufficient for alignment. No image/audio files.

Comment themes are preclassified offline from an independently obtained
authorized owner sample. Only using locally generated opaque dedup IDs and
allowed theme tags; never include real account IDs, names, handles, comment
text, links, or sensitive personal data. Tag vocabulary: hook_confusing,
pacing_slow, plot_confusing, caption_hard_to_read, audio_hard_to_hear,
animation_clipping, character_likeable, twist_liked, part_two_requested.
Count each distinct comment once per theme, not likes or replies as voters.
A comment sample can include neutral entries with an empty tags list.
Do not use a reused local ID for a different commenter/message.

## Decision model

Historical cohorts match existing Analytics Ops: 24±3h, 7d±12h, nearest
observation per source/platform/channel/video/format/region; ties prefer
earlier data, no cherry picking. Default 90-day observation lookback;
only prior published videos with observations available at candidate
observation time enter baseline. Skipped: API data, unknown format/region,
calendar ranges, different metrics and denominator definitions.

For retention hypotheses require at least 100 actually observed denominator
events. Examine actual adjacent points no more than 5 seconds or 12% of runtime
apart, whichever is smaller, and an observed decrease ≥5 percentage points.
Match historical same-cohort videos of 70–130% duration within ±2.5 percentage
points of normalized timeline progress at both interval edges. No interpolation.
Use one nearest interval per other video. Five comparable baseline videos
minimum; 5–9 low, 10–19 moderate, 20+ higher sample confidence, not statistical
confidence intervals. Flag a drop ≥3 percentage points above the matched
baseline median only when the baseline is sufficient. Even without sufficient
baseline, an actual observed drop may suggest a review of that exact interval
but never a claim of unusual performance. Up to the three strongest observed
drops are shown, with aligned real shot/caption events and an explicit
unverified hypothesis. Thresholds are heuristic, not conclusions or causal
attribution. A gap, replay, or audience change may explain a drop.

Comment themes require at least 10 distinct deduplicated classified comments
and ≥3 distinct comments tagging that theme. A theme count is not a fraction
of all viewers or evidence of a creator-wide trend. A clear hypothesis can
inform a distinct original story experiment, without copying plots/characters,
dialogue, assets or music. Test one purposeful edit/format change with the
same age matched measurements; avoid claiming uplift before new observations.

## Running

From the integrated repository:

```sh
python -m porchlight.ops.audience_intelligence owner-observations.json
python -m porchlight.ops.audience_intelligence owner-observations.json --as-of 2026-12-29T00:00:00Z --lookback-days 90
python -m unittest discover -s tests -p test_ops_audience_intelligence.py -v
```

Stdout JSON isolates raw observations and derived owner export reports.
Exact duplicate rows are idempotent, conflicting duplicate observations
fail; duplicate point/event/comment IDs are deduplicated or conflicts fail.
No comment IDs are emitted. Unknown measures have explicit noncomparable
status. Report requires real inputs; if no actual retention data has been
provided, there is no curve to analyze. No input is modified, no network
request is made. Use private local report files if storing output; never commit
creator data, IDs or credentials to a public repository.
