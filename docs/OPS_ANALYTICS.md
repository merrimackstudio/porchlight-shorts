# PlotRoar operations: source-separated analytics

This module uses a local SQLite database. No scraping, writes to a platform,
paid service, secret storage, automatic OAuth or account impersonation. It
supplements existing Trend Lab rather than replacing it.

**Production status:** implemented; fixtures and CLI locally tested. No real
account request was made by this implementation, no API key or OAuth access
token was read, and fixture values are synthetic, not actual PlotRoar metrics.

## Data permissions and provenance

- YouTube public Data API: raw official `videos.list` snapshots of selected
  video IDs (views, likes, comments, publication, title). No Shorts guess based
  on duration/vertical hints, no competitor scores or ranking. The API key is
  environment-only. Nonpublic/unknown visibility entries are excluded.
- YouTube creator Analytics: authorized channel only, OAuth access token
  with both `youtube.readonly` and `yt-analytics.readonly`, plus a public
  video-ID ownership check. Daily calendar reports display returned dates
  and fields as-is; processing can lag 48–72 hours and end dates can truncate.
  They are **not** exact first-24-hour or first-7-day snapshots. Query metric
  subsets if the API rejects a combination; no made-up zero values.
- TikTok Display API: explicit approved app, user consent, account identity
  with `user.info.basic` plus `video.list` scope. Authorized video query
  validates video ownership. These are count snapshots, not Studio-only
  retention, follows or monetization stats. Do not use this command until app
  approval/permissions and owner access are verified.
- TikTok Research API is limited to qualifying nonprofit/public-interest
  researchers; not a workaround for commercial creator trend monitoring.
  For TikTok owner insights, use an authorized connector/export if available.
- **YouTube API derived-metrics policy:** direct API data are raw-only here;
  deriving custom analytics or retaining statistics longer requires applicable
  approval, audit and acceptance of additional policy terms. Do not re-label
  API data as owner exports to bypass those requirements. The local scoring
  engine consumes independent creator-owned Studio/Creator Center exports or
  owner-entered lifetime observations only. This is intentionally a narrow
  analytics boundary, not an API approval claim.

References (official docs):
- [YouTube Data API videos.list](https://developers.google.com/youtube/data/reference/rest/v3/videos/list)
- [YouTube Analytics reports.query](https://developers.google.com/youtube/analytics/reference/reports/query)
- [YouTube metric definitions](https://developers.google.com/youtube/analytics/metrics)
- [YouTube Analytics data model](https://developers.google.com/youtube/analytics/data_model)
- [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies/)
- [YouTube additional derived-metrics and storage terms](https://developers.google.com/youtube/terms/derived-metrics-policy)
- [TikTok Display API](https://developers.tiktok.com/doc/display-api-get-started)
- [TikTok authorized video query](https://developers.tiktok.com/docs/en/tiktok-api-v2-video-query)
- [TikTok research eligibility](https://developers.tiktok.com/products/research-api)

## Normalized import schema v1

Input is a JSON array of records. Each must identify platform, source,
owner status, channel/video ID, actual publication and observation timestamps
(time zone required), format (`short`, `long`, `unknown`), geographical
coverage (`worldwide`, `unknown`, or country code), and coverage
(`lifetime` for cumulative from publish to observation or `calendar_range`
with inclusive period_start/period_end ISO dates). Do not fabricate historical
observations from today's lifetime count.

Example **fictional synthetic fixture** (not live PlotRoar data):

```json
[
  {
    "schema_version": 1,
    "source": "youtube_owner_export",
    "platform": "youtube",
    "owned": true,
    "channel_id": "example-channel",
    "video_id": "example-video",
    "published_at": "2026-12-01T17:00:00Z",
    "observed_at": "2026-12-02T17:00:00Z",
    "format": "short",
    "region": "US",
    "coverage": "lifetime",
    "title": "Example fictional original",
    "theme": "town_rule",
    "metrics": {
      "views": 1000,
      "engaged_views": 500,
      "shares": 12,
      "average_view_percentage": 88.5,
      "subscribers_gained": 4
    }
  }
]
```

Allowed sources: `youtube_owner_export`, `tiktok_owner_export`,
`youtube_data_api`, `youtube_analytics_api`, `tiktok_display_api`.
Owner exports must be owned and independent of direct API data.
Count metrics are nonnegative integer counts. Other metrics are finite
nonnegative numbers. Allowed metric names: `views`, `engaged_views`, `likes`,
`comments`, `shares`, `watch_minutes`, `average_view_seconds`,
`average_view_percentage`, `completion_percentage`,
`viewed_vs_swiped_percentage`, `subscribers_gained` (YouTube),
`followers_gained` (TikTok). The optional creator-assigned theme is one of
`town_rule`, `relationship_drama`, `animal_comedy`, `workplace_comedy`,
`mystery`, or blank. No downloaded scripts, comment text, video/audio assets,
tokens, device PII, or credentials in the import. Missing metrics are omitted
or null (not zero); zero means observed zero. Preserve platform definitions and
use comparable view-counter definitions across exports. Average view percentage
may exceed 100 due to repeat viewing; completion and viewed-vs-swiped percentage
cannot. Do not label views as unique viewers or engaged views.

## Commands

Run inside the integrated repo root with Python 3.10+ (standard library only):

```sh
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 import ./owner-export.json
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 score --window 24h
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 report
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 purge
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 delete-channel youtube CHANNEL_ID
```

The fetch commands below are opt-in and use credentials injected via the
environment securely by the operator; do not put them in command-line args,
repo, logs, example files, SQLite or JSON.

```sh
# YOUTUBE_API_KEY configured (existing restricted key; no paid quota changes)
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 youtube-public VIDEO_ID
# YOUTUBE_ANALYTICS_ACCESS_TOKEN configured, scopes granted as above:
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 youtube-owner VIDEO_ID 2026-12-01 2026-12-07
# If engagedViews is supported by the authorized report, request separately:
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 youtube-owner VIDEO_ID 2026-12-01 2026-12-07 --metrics engagedViews
# Approved TikTok app and valid TIKTOK_DISPLAY_ACCESS_TOKEN configured:
python -m porchlight.ops.analytics_ops --db ./analytics.sqlite3 tiktok-owned VIDEO_ID --confirm-display-authorization
```

Raw API results are ingested separately and printed only via `report`.
Queries accept known IDs, batch distinct IDs (50 YouTube/20 TikTok), do not
invent discoverability, do not increase quota or retry rate limits.
No direct API call is necessary to import an owner export.

## Cohort decision model

Use independently obtained owner snapshots at 24±3 and 168±12 hours after
publication in the last 90 days (configurable). Each video gets its nearest
observation to the target age per source/channel/format/region; exact ties
prefer earlier, not the largest number. Reports never pool across platforms,
source, channel, format, geography, metric definitions, or windows.
The candidate's historical baseline excludes self, later videos, and future
observations. The median is per metric: 5 observations minimum, 5–9 low,
10–19 moderate, 20+ higher sample confidence. This is a sample-size heuristic,
not a statistical significance test. Compare engaged views when available,
otherwise observed views, never treating them as interchangeable. If engaged
views exist on the candidate but not its baseline, no fallback score is
manufactured.

Output includes raw counts and calculated shares/subscribers/followers per
1,000 views (and separately per 1,000 engaged views, when available),
engaged views per 1,000 views, retention or completion where supplied,
sample count, median, multiple and confidence at each window. Zero baseline
or denominator is not divided; missing/insufficient values yield null.
At an observed 2x+ primary-metric outlier, a known user-assigned theme can
generate a broad original format suggestion; never copy protected characters,
dialogue, music, or scripts. Try an original concept, then collect more
age-matched observations before judging whether the strategy generalizes.

## Data lifecycle

The SQLite store is idempotent for the same normalized snapshot and rejects
conflicting duplicate payloads transactionally. Snapshots from direct API
sources expire automatically on DB read/ingest, and `purge` explicitly
deletes those older than 30 days. Run purge daily if the store is idle.
Independent owner exports stay until the owner requests deletion.
If OAuth permission is revoked or the user requests deletion, stop fetching
and run `delete-channel` promptly; the calling environment must handle
revocation checks and applicable retention obligations for backups, exports
and logs. No local mechanism can guarantee platform compliance on its own.
Do not commit the DB or extracted account analytics to public repos.
The module does not automatically set up credential refresh or provider access.

### Authorized connector observations

The additional `youtube_vidiq_owned` and `tiktok_vidiq_owned` normalized sources retain the provenance of authorized connector-returned lifetime counts. They are raw-only with the same 30-day retention/purge rules as API observations; do not treat them as independent owner exports or derive cohort scores from them. The connector may charge included credits. Never synthesize exact historical lifetime observations from current values, and do not store temporary cover URLs.
