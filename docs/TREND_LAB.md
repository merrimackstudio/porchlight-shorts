# Trend Lab: local Shorts research and evidence

This is a lightweight, dependency-free alternative to buying another analytics subscription. It does not simulate views, publish posts or promise virality. It is designed for two-part original Roblox-style stories and other Shorts, with comparable 24-hour and 72-hour performance.

## Use it today (no API key)

Create a private CSV, for instance `state/trend-observations.csv`, with this header:

```csv
platform,video_id,creator,title,published_at,observed_at,views,source,url,format,likes,comments,shares,follows,average_percent_viewed,stayed_to_watch,series,part,hook,beat
```

Use `owner_export` for creator-owned reports from YouTube Studio Advanced Mode or TikTok Studio. Use `manual_public` for authorized public observations and `licensed_export` only for data whose license permits your processing. Do not copy third-party API output into this file to evade its limitations. Enter both times with a timezone, use integer counts (not rounded display abbreviations), leave unknown values empty, and use the same `format` across comparable works. `series` is a stable name for the pair; `part` is 1 or 2. `hook` and `beat` are your own short observations, not copied dialogue. Public-only entries must not claim followers gained, private watch percentages or stayed-to-watch. Use distinct platform/account/format groups and enter each observed video once per timestamp. For a 24-hour experiment record a snapshot at approximately 24 hours after each publication, not simply all videos at today's date.

```bash
python -m porchlight.trend_lab report state/trend-observations.csv --age 24 --tolerance 2
python -m porchlight.trend_lab report state/trend-observations.csv --age 72 --tolerance 4
```

The report selects the nearest snapshot per video at the requested age, calculates an earlier-comparable-post median only with three or more samples from the same creator/platform/format, and reports the multiple versus that median. It shows views, share/like/comment/follow rates where their counts exist, provided average percent viewed and stayed-to-watch, and a Part 2 / Part 1 view ratio at the same age. That last ratio is **not** a count of returning viewers. Missing data stays null, zero denominators yield null. Use the notes to test one change per series, not to discover a secret algorithm. No private observations or reports belong in the public repository.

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

Fixture observations are synthetic; the tests validate calculation and error handling, not live API access. The discovery adapter remains unverified against a live API key until the owner supplies one. The local CSV pipeline is functional without credentials. There is no automatic upload or public-facing dashboard.
