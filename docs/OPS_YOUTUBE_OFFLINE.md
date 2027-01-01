# Durable read-only YouTube connection

This optional inspection companion builds on the existing [YouTube integration](YOUTUBE.md).
The existing `porchlight auth upload` and `porchlight auth analytics` commands
already use a Google installed-app loopback flow and refreshable credentials.
This new separate purpose is **read-only**. It intentionally does not change
their credentials, upload path, worker, approvals, scheduled videos or
existing connectors. It cannot change video metadata, schedule, profile
picture, consent, billing or any public content. It does not reuse browser
cookies or another application's OAuth grant.

## One-time authorization by the channel owner

No Google project, account, credential, consent request or live service is
created merely by installing this code. Before using it:

1. In your own [Google Cloud console](https://console.cloud.google.com/),
   select an authorized existing project or create one yourself. Enable
   YouTube Data API v3. Review Google's [authorization guide](https://developers.google.com/youtube/data/guides/authentication),
   [API terms](https://developers.google.com/youtube/terms/api-services-terms-of-service)
   and [OAuth production-readiness requirements](https://developers.google.com/identity/protocols/oauth2/production-readiness/brand-verification).
   Check current included quotas and any proposed charges. Stop before
   activating billing, requesting paid resources or changing permissions
   unless separately authorized.
2. Configure the consent screen and choose the intended audience. Google's
   [OAuth token-expiration documentation](https://developers.google.com/identity/protocols/oauth2#expiration)
   specifies that external apps still in **Testing** generally receive
   seven-day refresh tokens when requesting YouTube account access.
   For lasting access, the project must be in the appropriate production
   status and complete required Google verification/policy steps. Do not
   bypass consent-screen warnings, verification or organizational policy.
   Production status is not a guarantee that a token never expires.
3. Create a dedicated **Desktop app** OAuth client and protect its JSON
   in an owner-only directory outside the source checkout, shared volumes,
   cloud-synced folders and backup exports. See the official
   [desktop OAuth flow](https://developers.google.com/identity/protocols/oauth2/native-app).
   Do not paste the JSON, authorization code, secret, refresh token or
   access token into messages, issue trackers or Library.
4. Sign into your official YouTube account on the same trusted desktop
   where the command runs, select the exact intended channel, and confirm
   its channel ID in YouTube Studio. Use a Linux desktop or suitably
   configured Linux/WSL environment with its own working system browser
   and local loopback. A headless remote VPS does not magically get access
   from your phone; this command deliberately does not forward a callback
   or provide a copy/paste-code fallback. Do not expose a public port,
   use an SSH tunnel approval workaround or copy someone else's session.
   A separate server OAuth flow would need its own vetted private
   deployment and owner consent. This source change does not set that up.

Example local commands (replace the illustration with the exact verified
channel ID; this public repository deliberately contains no live account ID):

```sh
# Private local directory, not the project checkout.
chmod 600 "$HOME/.config/porchlight/inspection-client.json"
YT_CHANNEL='YOUR_EXACT_CHANNEL_ID'
python -m porchlight.ops.youtube_offline --expected-channel "$YT_CHANNEL" \
  authorize --client "$HOME/.config/porchlight/inspection-client.json"
```

The explicit owner confirmation is only for the one narrowly scoped feature.
The official OAuth library uses PKCE (S256), state validation, and an ephemeral
listener bound only to `127.0.0.1`, not a public address. The callback URL and
authorization code are not printed. The browser obtains the owner's
actual consent with offline access. The code requires exactly
`https://www.googleapis.com/auth/youtube.readonly` rather than edit/upload,
analytics, full account or Gmail access. The official authenticated
`channels.list(mine=true)` result must contain **one exact intended
channel** before the credential is saved. A different selected channel,
missing refresh token, unexpected explicit scope or failed consent does
not replace an existing credential.

## Private persistence and inspection

The default dedicated directory is
`$HOME/.config/porchlight/youtube-inspection` (or explicit `--store`).
It must be owned by the operating-system account running this CLI, mode
0700, and its credential and lock files must be owner-owned 0600,
regular single-link files. The parent must be OS-user-owned and not writable by other users. Symlink paths and source checkout locations
are refused. Locking serializes concurrent reads and refreshes; token
rotation is written atomically with file and parent-directory fsync.
The store is a private local plaintext credential file protected by
mode/owner checks, **not an encrypted vault**. Use a trusted host, disk
encryption and OS secret storage where available. Do not distribute
this file to render workers. Root/administrator compromise, unlocked
disk access and a malicious owner rewriting their own files are outside
this local threat model.

```sh
# Local readiness only; never claims a valid remote grant.
python -m porchlight.ops.youtube_offline --expected-channel "$YT_CHANNEL" status

# Read-only authenticated channel verification.
python -m porchlight.ops.youtube_offline --expected-channel "$YT_CHANNEL" verify

# Fetch at most 100 of the authenticated owner's uploads; page/batch bounds.
python -m porchlight.ops.youtube_offline --expected-channel "$YT_CHANNEL" list --limit 100

# Get exact currently visible owned video and ETag.
python -m porchlight.ops.youtube_offline --expected-channel "$YT_CHANNEL" video VIDEO_ID
```

Access tokens are refreshed only on demand when absent/near expiry, or on a
single explicit HTTP 401 retry. Google refresh-token rotation is preserved;
if no replacement is returned the previous refresh token is retained.
Credential changes are never made on a malformed/broader-scope response.
Revoked/expired `invalid_grant` and repeated unauthorized responses
set a persistent reauthorization-required marker, so a later run does not
loop on a rejected token. Connection and quota errors are not solved
by purchasing quota or changing routes. The operator sees a safe reason,
not raw provider payload, credential or URL. No automatic background
refresh or scheduled connection is installed.

The inspection and refresh HTTPS calls are limited to the documented token endpoint and
GETs for YouTube's authenticated channel, uploads playlist and videos;
redirects are refused. Each video must belong to the verified exact
channel. The returned `complete` flag is false if pagination was capped
or a video wasn't returned; this is not a guarantee that every Studio
draft, inaccessible resource or processing upload appears in the
uploads playlist. Do not treat a locally saved token as a verified
live account. Inspect output privately and use the official Studio
interface for unresolved state.

Use only the included API quota; actual project quotas/policy vary.
See the official [quota calculator](https://developers.google.com/youtube/data/determine_quota_cost).
The default list limit is 50, maximum 500, with bounded 50-video read batches.
This does not install a poll schedule, spend credits, enable billing,
or bypass a different service's rate limits.

Google may revoke grants, enforce session controls, change scopes, expire
refresh tokens after inactivity or require renewed consent. The owner
always retains the ability to revoke this dedicated app in
[Google Account permissions](https://myaccount.google.com/permissions).
After revocation, remove this tool's local `token.json` and any expired
private output on the authorized host. The earlier `porchlight disconnect`
command manages the other existing authorization files; it does not
control this separate inspection credential. Avoid raw API metadata
exports; follow Google's current data retention/delete/refresh rules
and keep the small temporary private output outside the public repo.

## Exact review-only metadata plan

Use the live `video` read to see the current ETag. Create a private
JSON file with schema 1, the same exact owner channel and video ID,
the current ETag and only the fields you propose to change:

```json
{
  "schema": 1,
  "channel": "YOUR_EXACT_CHANNEL_ID",
  "video_id": "VIDEO_ID",
  "expected_etag": "CURRENT_ETAG_FROM_READ",
  "changes": {
    "title": "A reviewed original title",
    "description": "A reviewed original description",
    "tags": ["original", "animation"]
  }
}
```

```sh
python -m porchlight.ops.youtube_offline --expected-channel "$YT_CHANNEL" \
  plan /private/metadata-plan.json
```

This checks current live read-only channel/video ownership and ETag,
exact change schema and text limits. It returns the affected old/new
fields, current observed privacy/publishAt/audience and unknown
synthetic-media information, plus source and proposal SHA256s. It
cannot create a write payload or send a video update. The command
may refresh its local access token but has no video/platform
write side effect. An ETag is an observation, not future authorization.
Review a fresh snapshot if the metadata changes.

Why intentionally omit writes? Google's
[updated videos.update contract](https://developers.google.com/youtube/data/reference/rest/v3/videos/update)
clears or resets omitted properties of certain included parts.
A naïve update can unintentionally change descriptions, tags,
language, license, embeddability, visibility-related settings or a
scheduled post. The
[video resource contract](https://developers.google.com/youtube/data/reference/rest/v3/videos)
also explains that the synthetic-media disclosure is not returned by
`videos.list`. A missing value is unknown, not false. Use authorized
Studio review to check this; no hidden disclosure or status writes.

The least-scope read-only grant cannot alter metadata. A future editor
would require an explicitly approved broader scope and a separate,
fully tested preservation workflow, including protection of pending
publication, all affected fields and current audience/disclosure.
This feature does not claim that a persistent OAuth token creates a
persistent authenticated YouTube Studio browser session.

## TikTok and other providers

OAuth access is provider- and scope-specific. Existing authorized
TikTok publishing workflows remain separate; TikTok
[Login Kit](https://developers.tiktok.com/products/login-kit) and its
[scope list](https://developers.tiktok.com/docs/en/scopes-overview) describe
basic profile reads and other explicitly granted operations, and its
[Display API](https://developers.tiktok.com/doc/display-api-get-started)
supports reading authorized profile/video information. Content Posting
authorization is not an avatar/profile-edit permission, and no supported
profile-picture or arbitrary post-metadata editor is added here. Use
the official app for controls the available API does not offer.
Likewise, video analytics tools' OAuth and credit quotas stay independent;
a connection cannot supply unsupported actions or reset credits.
No automated browser keepalive, session-cookie capture, paid
subscription or platform account switch is implemented.

## Verification

```sh
python -m unittest tests.test_ops_youtube_offline -v
```

Tests use deliberately fake local credentials and synthetic provider
responses only. They check same-channel verification, exact scope,
actual OAuth library PKCE/state rejection without a network request, mode/symlink/hardlink refusal, real local
CLI status, locked atomic refresh/rotation, revoked-token stop,
read errors, pagination and a safe metadata diff that preserves unknowns.
No real consent, account, API project, platform, public post,
credential transfer or live deployment is tested. The owner must perform
the first official consent on the intended host; actual account
eligibility, configured production status and future token validity
remain unverified until then.

