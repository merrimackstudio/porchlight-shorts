# Publishing and reporting

This integration is for a single creator's own channel. Read [the local privacy statement](PRIVACY.md), the [YouTube Terms](https://www.youtube.com/t/terms) and [Google Privacy Policy](https://policies.google.com/privacy) before connecting. The application has not been certified or audited by Google. Recheck the linked policies before release. Notes reviewed on 2026-12-26.

For long-lived read-only channel inspection, bounded token refresh and exact metadata review without uploads, see [Durable read-only YouTube connection](OPS_YOUTUBE_OFFLINE.md). The separate owner-bound credential does not replace the upload or analytics authorizations below.

## Connect on your computer

1. In [Google Cloud](https://console.cloud.google.com/), create or choose your project. Enable the YouTube Data API v3. Enable YouTube Analytics API if you want reporting. Configure consent, audience and authorized test users for your circumstances. Create a **Desktop app** OAuth client. Protect the downloaded JSON outside your repository.
2. Start with a simulated release. Read the suggested description, play the entire cut with sound, verify credits and check all sources. The local simulation makes no upload. You can use a private dummy channel name for a CLI simulation.
3. On the machine running the desktop browser, authorize only the features you use. The installed-app flow uses PKCE and a random loopback port. Check the channel name and ID printed after each authorization. External OAuth projects in testing may require renewed consent.
4. Restart the dashboard with live actions explicitly enabled. Use the **Release** tab and verify the intended channel. Choose the title, description, audience, synthetic media answer and visibility. For scheduling select a time in the browser's local timezone and review the final UTC time. The approval confirmation starts a resumable upload to that channel only. Subscriber notifications are off.

~~~bash
porchlight auth upload --client "$HOME/.config/porchlight/desktop.json"
porchlight auth analytics --client "$HOME/.config/porchlight/desktop.json"
porchlight serve --enable-youtube
~~~

The credential directory is private to the operating system user. Keep the client file and tokens out of Git, shell history, screenshots, CI, logs and shared volumes. Transfer URLs are also private. Use **porchlight disconnect** to remove local authorization.

### CLI release

~~~bash
porchlight draft JOB_ID
# Copy decision.example.json from the job directory to your private decision.json.
# Edit all settings. Set confirm true only after review. Set channel to the verified channel ID.
porchlight publish JOB_ID /absolute/path/to/decision.json --dry-run
porchlight publish JOB_ID /absolute/path/to/decision.json --live
porchlight analytics JOB_ID
~~~

Use a complete offset-aware timestamp such as 2027-02-01T18:00:00-05:00 for scheduled visibility. Otherwise keep publish_at null. Upload is blocked when the cut or its review digest changes. After a dropped connection, submit the same reviewed settings to probe the stored session. If completion is ambiguous or the session expired, check YouTube Studio. The software will not silently start over. A successful transfer still requires processing by YouTube. Check the actual publication state there.

## Review rules

- [Upload fields](https://developers.google.com/youtube/terms/required-minimum-functionality) include editable title, description and privacy. The [videos resource](https://developers.google.com/youtube/v3/docs/videos) requires a never-published private video for publishAt. The client explicitly sends privacy on insert, translates dates to UTC and rejects dates in the past. Read the [revision history](https://developers.google.com/youtube/v3/revision_history) for current upload access rules, and check the actual project's [quota](https://developers.google.com/youtube/v3/determine_quota_cost).
- A 1080 × 1920 cut within the [Shorts duration rules](https://support.google.com/youtube/answer/15424877?hl=en) goes through the normal [video upload endpoint](https://developers.google.com/youtube/v3/docs/videos/insert). YouTube classifies it. This project targets 55 seconds or less by default. An active Content ID claim can block a Short longer than one minute. Always clear rights independently.
- [Audience](https://support.google.com/youtube/answer/9528076?hl=en) requires an explicit decision for every video. Review story, tone, likely audience and marketing. Mixed audience child-directed content counts as made for kids. An animated game style alone does not settle the decision. This dashboard is for an adult operator. Developers of child-directed clients have separate obligations.
- [Synthetic media](https://support.google.com/youtube/answer/14328491?hl=en) requires careful review of realistic creations or alterations, synthetic music, voices and potential confusion. A clearly fictional block animation and help with scripts or captions alone generally do not trigger this rule. Evaluate the narration separately. Keep the AI narration credit. The boolean is sent through status.containsSyntheticMedia, separate from status.selfDeclaredMadeForKids. The API may omit disclosure from later reads. Check Studio.
- [Monetization](https://support.google.com/youtube/answer/1311392?hl=en) and [Shorts revenue](https://support.google.com/youtube/answer/12504220?hl=en) depend on original value and eligibility. Rotating stories, new staging, rights records and human review matter. Reject generic output, copied dialogue, misleading metadata and changes limited to swapping names or colors. Avoid [spam](https://support.google.com/youtube/answer/2801973?hl=en) and follow [family content quality principles](https://support.google.com/youtube/answer/10774223?hl=en). No program can guarantee monetization.
- [Resumable protocol](https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol), [native OAuth](https://developers.google.com/identity/protocols/oauth2/native-app), [API terms §9](https://developers.google.com/youtube/terms/api-services-terms-of-service) and [developer policies](https://developers.google.com/youtube/terms/developer-policies) guide the release controls. Before operating a public client, review all current notices, privacy and verification obligations. This checkout is for self-hosted use.

## Learning from releases

See [reports.query](https://developers.google.com/youtube/analytics/reference/reports/query), [channel reports](https://developers.google.com/youtube/analytics/channel_reports) and [metric definitions](https://developers.google.com/youtube/analytics/metrics). The app fetches engaged views, views, average view duration and average view percentage. A separate query requests audienceWatchRatio by elapsedVideoTimeRatio. There may be no data for a new, private or low-volume video. No invented performance scores or model training on API responses.

Compare the shape of the retention report to the scene list. If viewers leave while the courier explains a clue, try showing the clue earlier. Write the next experiment under **Next cut**. Select a topic or lighting direction, and change one creative choice at a time. Keep the original premise, staging and payoff varied across uploads. Publication, engagement and sponsorship decisions remain with the creator.

## VPS worker releases (external native masters)

A renderer that runs outside the standard job queue can prepare a review-bound
release without copying its source project or credentials to GitHub. Keep master,
manifest, approval and release ledger in owner-only storage; do not use shared
folders or expose the dashboard publicly.

```bash
umask 077
porchlight release-manifest /private/job/Master.mp4 /private/job/release.json
# Edit release.json: exact account ID, final title, description, visibility,
# schedule with UTC offset (when used), made_for_kids and synthetic.
porchlight release /private/job/release.json /private/job/Master.mp4 --dry-run
# Play the full native master with sound; verify audio/visual rights and
# check existing posts in the target account (including previous manual posts).
porchlight release-approve /private/job/release.json /private/job/Master.mp4 /private/job/approval.json
porchlight release /private/job/release.json /private/job/Master.mp4 --approval /private/job/approval.json --live
```

The tool never generates an affirmative approval during rendering. The owner
must affirm each exact manifest via its displayed hash after reviewing all fields,
rights, and account history. The manifest pins the MP4's SHA-256, byte count,
dimensions, pixel format, audio/video codecs, measured duration and frame rate.
Only 1080×1920 H.264/yuv420p with AAC audio and 4–180 seconds passes this gate.
Approval of one video does not approve another or approve changed metadata.
A dry run performs no network request or upload. When live, the uploader checks
the authenticated channel and transfers a reverified private snapshot. It retains
a duplicate-protection ledger by platform, account and master hash and resumes
an existing saved transfer instead of making another one. An uncertain
initialization stops for a Studio check. Do not delete or reset the ledger to
retry an ambiguous release. It detects byte-identical masters previously
submitted through this workflow; the creator must also check prior manual or
legacy uploads, which the separate ledger cannot infer.

### Authorize a headless VPS safely

Follow the desktop client setup above. Create the OAuth client through the
official Google Cloud console; the creator must complete OAuth authorization
personally. Keep the VPS credential files private. An SSH loopback tunnel permits
the desktop browser to make the OAuth callback to the remote VPS without
opening a public listener. With an existing authorized SSH connection:

```bash
# On the creator's computer, keep this session open during authorization:
ssh -N -L 8765:127.0.0.1:8765 YOUR_VPS
# On VPS, through a second authorized shell:
umask 077
porchlight auth upload --client /private/desktop.json --loopback-port 8765 --no-browser
```

Open the displayed official Google authorization URL in your browser,
approve the intended channel and check the returned channel ID. The redirect
is to the tunnel's local loopback. Do not paste tokens or client secrets in
chat or logs, open OAuth callback ports to the internet, or use browser
cookies as API credentials. A VPS account without its own authorization
cannot publish. API quotas and platform-level limitations still apply;
check YouTube Studio after transfer and before any manual retry. The API
transfer receipt does not guarantee a public video, processing completion,
or scheduling success.

For TikTok, select `platform: "tiktok"` in a separate manifest for that
account. The exact-cut dry run produces a manual handoff plan. It does not
use an unsupported upload adapter. TikTok's official
[Content Posting API overview](https://developers.tiktok.com/docs/en/content-posting-api-overview)
requires an approved app, creator OAuth authorization and explicit Direct Post
export review (privacy and interaction settings). Direct Post remains private
until the app passes the audit. TikTok's
[content sharing rules](https://developers.tiktok.com/docs/en/content-sharing-guidelines)
must be checked before starting that integration; developer-only account
upload tools may not qualify. Where an approved draft integration exists,
[upload as draft](https://developers.tiktok.com/docs/en/content-posting-api-get-started-upload-content)
requires the creator to finish posting in TikTok. For now use the official app
or existing approved publishing integration with the reviewed native master
and manifest. Do not bypass quotas, restrictions, or platform authorization.
