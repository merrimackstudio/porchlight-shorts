# Trend Lab: local Shorts research and evidence

This is a lightweight, dependency-free alternative to buying another analytics subscription. It does not simulate views, publish posts or promise virality. It is designed for two-part original Roblox-style stories and other Shorts, with configurable age-matched performance windows.

## Use it today (no API key)

Create a private CSV, for instance `state/trend-observations.csv`, with this header:

```csv
platform,video_id,creator,title,published_at,observed_at,views,source,url,format,likes,comments,shares,follows,average_percent_viewed,stayed_to_watch,series,part,hook,beat
```

Use `owner_export` for creator-owned reports from YouTube Studio Advanced Mode or TikTok Studio. Use `manual_public` for authorized public observations and `licensed_export` only for data whose license permits your processing. Do not copy third-party API output into this file to evade its limitations. Enter both times with a timezone, use integer counts (not rounded display abbreviations), leave unknown values empty, and use the same `format` across comparable works. `series` is a stable name for the series; `part` is an integer 1–99. `hook` and `beat` are your own short observations, not copied dialogue. Public-only entries must not claim followers gained, private watch percentages or stayed-to-watch. Use distinct platform/account/format groups and enter each observed video once per timestamp. For a 24-hour experiment record a snapshot at approximately 24 hours after each publication, not simply all videos at today's date.

```bash
python -m porchlight.trend_lab report state/trend-observations.csv --age 24 --tolerance 2
python -m porchlight.trend_lab report state/trend-observations.csv --age 72 --tolerance 4
```

The report selects the nearest snapshot per video at the requested age, calculates an earlier-comparable-post median only with three or more samples from the same creator/platform/format, and reports the multiple versus that median. It shows views, share/like/comment/follow rates where their counts exist, provided average percent viewed and stayed-to-watch, and adjacent-series part view ratios at the same age. That last ratio is **not** a count of returning viewers. Missing data stays null, zero denominators yield null. Use the notes to test one change per series, not to discover a secret algorithm. No private observations or reports belong in the public repository.

## Optional official YouTube discovery

The official Data API supports public searches with an API key. Enable it in a legitimate Google Cloud project only if the owner accepts the setup; no paid service or free trial is required by this code. Keep the key in the environment and restrict it to the YouTube Data API. No key is bundled or stored. The one-shot request sends one search and, when matches exist, one video-detail request for at most 50 IDs. It prints the source metrics unchanged and does not store them. Short-duration search is not proof that a result is a Short; verify the format. This intentionally does not create derived analytics from YouTube API data without the required policy approval. Use official quota guidance and stop when quota expires.

```bash
python -m porchlight.trend_lab youtube-discover 'Roblox animated town story part 1' --after 2026-09-28T00:00:00Z --limit 25
```

TikTok's free public Creative Center can help discover trends. Its Research API is restricted to eligible researchers, not a general commercial competitor API, and its Display API requires approved app/user authorization for the account's own videos. This tool does not bypass either requirement. Use public pages with normal access, creator analytics and permitted sources; do not collect private viewer identities or attempt automated anti-bot evasion.

## Official sources

- [YouTube Data API overview and quotas](https://developers.google.com/youtube/data/getting-started)
- [YouTube API authorization](https://developers.google.com/youtube/data/guides/authentication)
- [YouTube additional derived metrics policy](https://developers.google.com/youtube/terms/derived-metrics-policy)
- [YouTube Advanced Mode export](https://support.google.com/youtube/answer/9717005)
- [TikTok Creative Center](https://ads.tiktok.com/creative/creativeCenter/trends?region=US)
- [TikTok Research API eligibility](https://developers.tiktok.com/products/research-api)
- [TikTok Display API](https://developers.tiktok.com/docs/en/display-api-get-started)

## Verification

```bash
python -m unittest tests.test_trend_lab -v
```

Fixture observations are synthetic; the tests validate calculation and error handling, not live API access. This unit-test suite uses mocked discovery; a separately authorized, secure live key check may be made without storing provider data. The local CSV pipeline is functional without credentials. There is no automatic upload or public-facing dashboard.

## Advanced owner workflow

Generate the current canonical header (the original header still works):

```bash
umask 077
python -m porchlight.trend_lab template > state/trend-template.csv
```

Optional evidence fields are `evidence_ref`, `views_basis`,
`duration_seconds` and `audience_region`. Use a stable metric definition such
as `views` or `engaged_views`, consistently across comparable observations.
The default `reported_views` means unspecified historical/manual view-count
definition; do not mix changed platform definitions under that default.
Use a two-letter audience region only when the metric actually describes that
region. No inference from the search region. Evidence references are your
private export reference or hash; licensed exports require a license reference.
Do not put viewer identifiers or secrets in the CSV. Treat imported CSV as text,
not executable spreadsheet formulas.

Normalize your own cumulative Studio export (from publication through the
specified observed timestamp), never a third-party API response:

```bash
python -m porchlight.trend_lab import-owner studio-export.csv \
  --platform youtube --creator "My channel" --format short \
  --observed-at 2026-12-28T12:00:00Z --views-basis views \
  --confirm-owner-export --confirm-cumulative > state/normalized.csv
```

The normalizer recognizes common labels such as Video ID, Content, Video title,
Views, Average percentage viewed (%) and Published at. If your export has
different column names, supply `--mapping mapping.json` with explicit field to
column associations (e.g. `{"video_id":"Content","published_at":"Published at"}`).
Do not use date-only publication times; supply exact timezone-aware timestamps
from your own publication records before importing. The tool rejects ambiguous
or missing required columns rather than guessing. TikTok exports must include
the actual video URL; YouTube URLs can be constructed from the video ID.
A content hash of the original owner export is preserved in every row as
provenance, and aggregate total rows without video IDs do not become fake videos.
Keep one header and append later normalized data snapshots without duplicating
rows. Record hook categories with consistent short labels, not copied scripts.

```bash
python -m porchlight.trend_lab report state/observations.csv \
  --windows 1:0.25,24:2,72:4 --markdown > state/trend-report.md
python -m porchlight.trend_lab report state/observations.csv \
  --age 24 --tolerance 2 --platform youtube --format short --views-basis engaged_views
```

Output is JSON by default; `--markdown` creates a readable video/series/cohort
report. `--creator`, `--hook`, `--source`, `--format`, `--platform` and
`--views-basis` are optional pre-comparison filters, so a narrow filter can
reduce baseline evidence. Nearest age ties use the earlier observation, then
output is sorted independent of CSV row order. Comparison cohorts require the
same creator, platform, format, source, views definition and audience region
and only earlier publications; the baseline's sample size and observed range
are displayed. Hook cohorts stay separated along those same dimensions,
with known/unknown counts and medians/ranges only at three or more measured
values; the results are descriptive, not causal or predicted performance.
A meaningful experiment keeps the story and visual quality high and varies
one editorial factor at a time.

Series may have up to 99 parts. Each adjacent pair must be uniquely identified,
correctly ordered, age-matched and compatible. Missing or ambiguous intermediate
parts are diagnostics, not invented values. The legacy JSON property
`part2_to_part1_view_ratio` is the adjacent **later/earlier view-count ratio**,
with `from_part` and `to_part` identifying the actual parts. It is never a
returning-viewer count or retention metric.

For the isolated one-shot official API discovery, optionally set
`--before`, `--region`, `--language` and
`--order relevance|date|viewCount`. These are ordinary provider search filters;
the results remain raw provider fields, not a measured local data set. The
API credentials, payloads and outputs must stay out of GitHub. The owner
analytics pipeline above must never be used to launder API-returned data into
derived metrics without applicable approval.
