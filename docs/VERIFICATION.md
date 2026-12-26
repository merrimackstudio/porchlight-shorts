# Pilot verification

The local pilot was checked on Linux x86-64 with Python 3.12, Mesa software OpenGL, EGL and FFmpeg. The English narration ran on CPU using the verified non-cloning weights and the Alba embedding. No game capture, soundtrack or stock media is required.

| Measurement | Observed result |
| --- | --- |
| Story | The Tip, 11 timed shots |
| First line | “My tip was a house.” The final word ends at 1.355 s |
| Master | 25.8 s, 772 frames at 30 fps, 1080 × 1920, H.264 with AAC |
| Audio | −16.73 LUFS integrated and −1.96 dBTP measured after encoding |
| Quality | 13 of 13 automated checks passed |
| Metered service fees | $0 using local models, excluding machine costs |

A full queued run reached review. The script, voice timings, storyboard, master, word SRT, layout measurements, billing ledger and sources remain local. The dashboard was exercised at 1370 × 930 and 390 × 844 in an isolated Qt WebEngine test. The WebM copy loaded on a browser without H.264 decoding. The simulated release built a private request and made no network upload. This covers layout at a phone width, not a physical phone or the live Shorts interface.

The automated suite exercises the queue, content and approval checks, disclosure flags, date conversion, media seeking, all shot constructors, real MP4 and WebM encodes, a resumed transfer and read-only analytics. Tests use short fixtures and simulated HTTP responses for external services. The release workflow never needs credentials during tests.

Live channel authorization, a real upload or schedule, channel analytics, public topic queries, and local Ollama inference were outside this pilot run. Docker and hosted CI require separate execution. Tests cannot decide the intended audience, clear rights, verify the truth of every sentence, guarantee correct pronunciation or establish eligibility for monetization. Review those items on the finished cut before release.
