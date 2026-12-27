# Evidence-backed editorial planning

This offline workflow ranks original short-video ideas, not the platforms' hidden recommendation algorithms.

1. Collect dated public observations from independent creators. Record platform, video ID, creator, upload and observation timestamps, narrative mechanism, views, and a measured breakout ratio. Do not treat one creator's repeated uploads as independent evidence.
2. Score original pitches on originality, clarity, acting opportunities, shareability and feasibility (1–5 each). Require a visible conflict, state change, payoff and distinct relevant props. Discard derivative pitches.
3. Run `python -m tools.trend_board path/to/private-board.json` from the project root. The schema is in the `Signal` and `Pitch` classes in `porchlight/trend_strategy.py`. The board includes `observed_at` (timezone-aware ISO timestamp), `signals`, and `pitches`. The output labels pattern evidence and editorial grades; it does not predict views.
4. After release, compare same-platform observations at comparable ages (24, 72, 168 hours) and similar durations. Three independent peers are required for directional median comparisons. Missing metrics remain unknown.
5. Visual QA: original distinct cast and setting, physically credible props, intentional gaze and facial acting, clear action, smooth poses, planted contacts, safe portrait framing, clean final video. Keep the release review separate from the research loop.

Official reading:
- https://support.google.com/youtube/answer/11914225
- https://support.tiktok.com/en/using-tiktok/exploring-videos/how-tiktok-recommends-content

Actual creative slates, unpublished scripts and private analytics stay outside the public repository. No automatic engagement, hidden ranking-weight claims or copying of reference videos.
