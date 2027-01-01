"""Owner-bound, read-only YouTube OAuth continuity. No video or channel writes."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import stat
import time
from contextlib import contextmanager
from datetime import UTC
from pathlib import Path

import requests
from google_auth_oauthlib.flow import InstalledAppFlow

READ_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URLS = {
    "https://accounts.google.com/o/oauth2/auth",
    "https://accounts.google.com/o/oauth2/v2/auth",
}
API = "https://www.googleapis.com/youtube/v3/"
DEFAULT = Path.home() / ".config" / "porchlight" / "youtube-inspection"
CHANNEL = re.compile(r"UC[A-Za-z0-9_-]{22}\Z")
VIDEO = re.compile(r"[A-Za-z0-9_-]{11}\Z")
PLAYLIST = re.compile(r"[A-Za-z0-9_-]{10,100}\Z")
FIELDS = {
    "schema",
    "channel",
    "scope",
    "client_id",
    "client_secret",
    "refresh_token",
    "access_token",
    "expires_at",
    "reauthorization_required",
}
MAX_JSON = 1024 * 1024


class OfflineError(ValueError):
    """Error safe for operator display; never contains a token or response body."""


def need(ok, msg):
    if not ok:
        raise OfflineError(msg)


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def parse_json(data):
    def pairs(rows):
        out = {}
        for k, v in rows:
            need(k not in out, "Duplicate JSON key")
            out[k] = v
        return out

    try:
        return json.loads(data, object_pairs_hook=pairs)
    except (ValueError, TypeError, UnicodeError):
        raise OfflineError("Invalid private JSON") from None


def valid_id(value, pattern, msg):
    need(isinstance(value, str) and pattern.fullmatch(value), msg)
    return value


def opaque(value, *, optional=False):
    return (optional and value == "") or (
        isinstance(value, str)
        and 0 < len(value) <= 8192
        and not any(ord(c) < 33 or ord(c) > 126 for c in value)
    )


def validate(record, channel):
    need(
        isinstance(record, dict) and set(record) == FIELDS and record["schema"] == 1,
        "Invalid inspection credential schema",
    )
    need(record["channel"] == channel and CHANNEL.fullmatch(channel), "Credential channel mismatch")
    need(record["scope"] == READ_SCOPE, "Only exact read-only scope is permitted")
    need(
        opaque(record["client_id"]) and record["client_id"].endswith(".apps.googleusercontent.com"),
        "Invalid desktop client identity",
    )
    need(
        opaque(record["client_secret"], optional=True)
        and opaque(record["refresh_token"])
        and opaque(record["access_token"], optional=True),
        "Invalid credential data",
    )
    need(
        type(record["expires_at"]) is int
        and 0 <= record["expires_at"] < 4102444800
        and type(record["reauthorization_required"]) is bool,
        "Invalid token expiry or readiness",
    )
    return record


def checked_stat(st, *, directory=False):
    kind = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)
    need(
        kind
        and st.st_uid == os.getuid()
        and stat.S_IMODE(st.st_mode) == (0o700 if directory else 0o600),
        "Credential storage must be owner-only (directory 0700, file 0600)",
    )
    if not directory:
        need(st.st_nlink == 1 and st.st_size <= MAX_JSON, "Unsafe credential file")


class Store:
    """Dedicated POSIX private path; lock serializes refresh, no inherited credentials."""

    def __init__(self, root, channel, *, create=False):
        self.root = Path(root).absolute()
        self.channel = valid_id(channel, CHANNEL, "Exact intended YouTube channel ID required")
        if create:
            # Do not accept symlinked ancestors or an existing insecure parent.
            need(self.root.resolve() == self.root, "Credential path must not contain symlinks")
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        need(
            self.root.is_dir() and self.root.resolve() == self.root,
            "Private inspection store not configured",
        )
        parent = self.root.parent.stat()
        need(
            parent.st_uid == os.getuid() and not (parent.st_mode & 0o022),
            "Credential store parent must be owned and not writable by other users",
        )
        # Don't place real secret material inside any checkout.
        need(
            not any((p / ".git").exists() for p in (self.root, *self.root.parents)),
            "Credential store must be outside source control",
        )
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            checked_stat(os.fstat(fd), directory=True)
        finally:
            os.close(fd)

    @contextmanager
    def locked(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        lock = None
        try:
            checked_stat(os.fstat(fd), directory=True)
            lock = os.open("token.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            checked_stat(os.fstat(lock))
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield fd
        finally:
            if lock is not None:
                os.close(lock)
            os.close(fd)

    def load(self, fd, *, optional=False):
        try:
            f = os.open("token.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        except FileNotFoundError:
            if optional:
                return None
            raise OfflineError("One-time owner consent has not been configured") from None
        with os.fdopen(f, "rb") as handle:
            checked_stat(os.fstat(handle.fileno()))
            data = handle.read(MAX_JSON + 1)
        need(len(data) <= MAX_JSON, "Credential file too large")
        return validate(parse_json(data), self.channel)

    def save(self, fd, record):
        validate(record, self.channel)
        # Validate any replaced credential rather than replacing a symlink or hardlink.
        self.load(fd, optional=True)
        data = canonical(record)
        need(len(data) <= MAX_JSON, "Credential record too large")
        temp = ".token-" + secrets.token_hex(18) + ".tmp"
        f = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(f, "wb") as handle:
                checked_stat(os.fstat(handle.fileno()))
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, "token.json", src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
        finally:
            try:
                os.unlink(temp, dir_fd=fd)
            except FileNotFoundError:
                pass


def desktop_config(client):
    p = Path(client).absolute()
    need(p.resolve() == p and p.is_file(), "Local owner-only desktop client JSON required")
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        checked_stat(os.fstat(handle.fileno()))
        raw = handle.read(MAX_JSON + 1)
    need(len(raw) <= MAX_JSON, "Desktop client file too large")
    config = parse_json(raw)
    need(isinstance(config, dict) and set(config) == {"installed"}, "Use a Google Desktop app client")
    c = config["installed"]
    need(
        isinstance(c, dict)
        and c.get("auth_uri") in AUTH_URLS
        and c.get("token_uri") == TOKEN_URL
        and opaque(c.get("client_id"))
        and c["client_id"].endswith(".apps.googleusercontent.com")
        and opaque(c.get("client_secret", ""), optional=True),
        "Unexpected Google desktop OAuth config",
    )
    return config


def response_json(response):
    # Never call raise_for_status / display response text or headers.
    try:
        value = response.json()
    except (ValueError, TypeError, UnicodeError):
        raise OfflineError("Invalid provider response; retry manually later") from None
    need(isinstance(value, dict), "Invalid provider response")
    return value


def refresh(record, http, now):
    need(not record["reauthorization_required"], "Google owner consent must be renewed")
    data = {
        "client_id": record["client_id"],
        "refresh_token": record["refresh_token"],
        "grant_type": "refresh_token",
    }
    if record["client_secret"]:
        data["client_secret"] = record["client_secret"]
    try:
        response = http.post(TOKEN_URL, data=data, timeout=25, allow_redirects=False)
    except requests.RequestException:
        raise OfflineError("Google token request failed; retry manually later") from None
    if response.status_code != 200:
        if response.status_code in (400, 401):
            value = response_json(response)
            if value.get("error") == "invalid_grant":
                # Persist only a nonsecret stop marker, never loop on revoked tokens.
                return {**record, "reauthorization_required": True}
        raise OfflineError("Google token refresh denied; check local provider access or quota")
    value = response_json(response)
    scope = value.get("scope")
    if scope is not None:
        need(
            isinstance(scope, str) and set(scope.split()) == {READ_SCOPE},
            "Provider returned unexpected scope",
        )
    expires = value.get("expires_in")
    need(
        type(expires) is int
        and 60 <= expires <= 86400
        and str(value.get("token_type", "")).lower() == "bearer"
        and opaque(value.get("access_token")),
        "Incomplete Google refresh response",
    )
    rotated = value.get("refresh_token", record["refresh_token"])
    need(opaque(rotated), "Invalid rotated refresh token")
    return validate(
        {
            **record,
            "refresh_token": rotated,
            "access_token": value["access_token"],
            "expires_at": int(now()) + expires,
        },
        record["channel"],
    )


def raw_get(http, token, endpoint, params):
    need(endpoint in {"channels", "playlistItems", "videos"}, "Unsupported read endpoint")
    try:
        return http.get(
            API + endpoint,
            headers={"Authorization": "Bearer " + token},
            params=params,
            timeout=25,
            allow_redirects=False,
        )
    except requests.RequestException:
        raise OfflineError("YouTube read failed; retry manually later") from None


def read_result(response):
    need(response.status_code == 200, "YouTube read denied; check account, authorization or quota")
    return response_json(response)


def one_channel(get, expected):
    data = get(
        "channels",
        {
            "part": "snippet,contentDetails",
            "mine": "true",
            "fields": "nextPageToken,items(id,snippet/title,contentDetails/relatedPlaylists/uploads)",
            "maxResults": 50,
        },
    )
    items = data.get("items")
    need(
        isinstance(items, list) and len(items) == 1 and not data.get("nextPageToken"),
        "Authenticate exactly one YouTube channel",
    )
    c = items[0]
    try:
        need(c["id"] == expected, "Connected channel does not match intended channel")
        uploads = valid_id(
            c["contentDetails"]["relatedPlaylists"]["uploads"],
            PLAYLIST,
            "Invalid uploads playlist identity",
        )
        name = c["snippet"]["title"]
        need(isinstance(name, str), "Invalid channel response")
    except (KeyError, TypeError):
        raise OfflineError("Incomplete channel response") from None
    return {"id": expected, "name": name, "uploads_playlist": uploads}


def authorize(store, client, http, *, flow_factory=InstalledAppFlow.from_client_config, now=time.time):
    config = desktop_config(client)
    # Validate existing ownership/mode before initiating any fresh OAuth grant.
    with store.locked() as fd:
        store.load(fd, optional=True)
    # The existing google-auth-oauthlib dependency manages state verification and PKCE.
    # Silence callback + token diagnostics; the local browser handles consent itself.
    old_levels = {}
    for name in ("google_auth_oauthlib", "oauthlib", "requests_oauthlib", "urllib3", "google.auth"):
        logger = logging.getLogger(name)
        old_levels[name] = logger.level
        logger.setLevel(logging.CRITICAL + 1)
    try:
        flow = flow_factory(config, scopes=[READ_SCOPE], autogenerate_code_verifier=True)
        cred = flow.run_local_server(
            host="127.0.0.1",
            port=0,
            open_browser=True,
            timeout_seconds=300,
            access_type="offline",
            prompt="consent",
            authorization_prompt_message="",
            success_message="Consent received. Return to the local terminal.",
        )
        requested = set(cred.scopes or [])
        granted = cred.granted_scopes
        need(
            requested == {READ_SCOPE} and (granted is None or set(granted) == {READ_SCOPE}),
            "Read-only scope consent did not match",
        )
        need(opaque(cred.refresh_token) and opaque(cred.token), "Google did not issue offline consent")
        expiry = cred.expiry
        need(expiry is not None, "Google did not provide token expiry")
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        c = config["installed"]
        record = validate(
            {
                "schema": 1,
                "channel": store.channel,
                "scope": READ_SCOPE,
                "client_id": c["client_id"],
                "client_secret": c.get("client_secret", ""),
                "refresh_token": cred.refresh_token,
                "access_token": cred.token,
                "expires_at": int(expiry.timestamp()),
                "reauthorization_required": False,
            },
            store.channel,
        )
        need(record["expires_at"] > now(), "Google issued expired consent")
        identity = one_channel(
            lambda p, q: read_result(raw_get(http, record["access_token"], p, q)), store.channel
        )
        with store.locked() as fd:
            store.save(fd, record)
        return {
            "status": "verified_read_only_offline",
            "channel": identity,
            "live_write_enabled": False,
        }
    except OfflineError:
        raise
    except Exception:
        # Never disclose exceptions from OAuth libraries or callback URLs.
        raise OfflineError("Local Google consent did not complete; no credential was saved") from None
    finally:
        for name, level in old_levels.items():
            logging.getLogger(name).setLevel(level)


class Inspector:
    def __init__(self, store, http, *, now=time.time):
        self.store, self.http, self.now = store, http, now

    def readiness(self):
        with self.store.locked() as fd:
            r = self.store.load(fd)
            return {
                "status": "renew_consent"
                if r["reauthorization_required"]
                else "configured_not_verified",
                "channel": self.store.channel,
                "read_only": True,
                "offline_token_present": True,
                "access_expiring": r["expires_at"] <= self.now() + 120,
                "live_write_enabled": False,
                "network_used": False,
            }

    def get(self, endpoint, params):
        with self.store.locked() as fd:
            r = self.store.load(fd)
            need(not r["reauthorization_required"], "Google owner consent must be renewed")
            refreshed = False
            if not r["access_token"] or r["expires_at"] <= self.now() + 120:
                r = refresh(r, self.http, self.now)
                self.store.save(fd, r)
                refreshed = True
                need(not r["reauthorization_required"], "Google owner consent must be renewed")
            response = raw_get(self.http, r["access_token"], endpoint, params)
            if response.status_code == 401 and not refreshed:
                r = refresh(r, self.http, self.now)
                self.store.save(fd, r)
                need(not r["reauthorization_required"], "Google owner consent must be renewed")
                response = raw_get(self.http, r["access_token"], endpoint, params)
            if response.status_code == 401:
                self.store.save(fd, {**r, "reauthorization_required": True})
                raise OfflineError("Google owner consent must be renewed")
            return read_result(response)

    def identity(self):
        return one_channel(self.get, self.store.channel)

    def _videos(self, ids):
        need(ids and len(ids) <= 50 and len(ids) == len(set(ids)), "Invalid video batch")
        for v in ids:
            valid_id(v, VIDEO, "Invalid video ID")
        data = self.get(
            "videos", {"part": "snippet,status,contentDetails", "id": ",".join(ids), "maxResults": 50}
        )
        raw = data.get("items")
        need(isinstance(raw, list), "Invalid videos response")
        rows = {}
        for item in raw:
            try:
                vid, snippet, status = item["id"], item["snippet"], item["status"]
                need(
                    vid in ids and vid not in rows and snippet["channelId"] == self.store.channel,
                    "Video ownership differs from the verified channel",
                )
                need(isinstance(item["etag"], str) and item["etag"], "Missing exact video ETag")
                need(isinstance(status, dict) and isinstance(snippet, dict), "Invalid video data")
                rows[vid] = {
                    "id": vid,
                    "etag": item["etag"],
                    "snippet": snippet,
                    "status": status,
                    "contentDetails": item.get("contentDetails", {}),
                }
            except (KeyError, TypeError):
                raise OfflineError("Incomplete YouTube video data") from None
        return rows

    def video(self, vid):
        valid_id(vid, VIDEO, "Exact video ID required")
        self.identity()
        rows = self._videos([vid])
        need(vid in rows, "Requested video not visible in verified channel")
        return rows[vid]

    def list(self, limit):
        need(type(limit) is int and 1 <= limit <= 500, "List limit must be 1 to 500")
        channel = self.identity()
        ids, seen_pages = [], set()
        page = None
        exhausted = False
        for _ in range(10):
            params = {
                "part": "contentDetails",
                "playlistId": channel["uploads_playlist"],
                "maxResults": min(50, limit - len(ids)),
                "fields": "items(contentDetails/videoId),nextPageToken",
            }
            if page is not None:
                params["pageToken"] = page
            data = self.get("playlistItems", params)
            items = data.get("items")
            need(
                isinstance(items, list) and len(items) <= params["maxResults"],
                "Invalid uploads playlist page",
            )
            for item in items:
                try:
                    vid = valid_id(item["contentDetails"]["videoId"], VIDEO, "Invalid uploads video ID")
                except (KeyError, TypeError):
                    raise OfflineError("Invalid uploads playlist item") from None
                need(vid not in ids, "Uploads playlist changed during read")
                ids.append(vid)
            page = data.get("nextPageToken")
            if page is None:
                exhausted = True
                break
            need(
                opaque(page) and len(page) <= 1024 and page not in seen_pages,
                "Invalid uploads page token",
            )
            seen_pages.add(page)
            if len(ids) == limit:
                break
        rows = {}
        for i in range(0, len(ids), 50):
            rows.update(self._videos(ids[i : i + 50]))
        missing = [v for v in ids if v not in rows]
        return {
            "channel": channel,
            "videos": [rows[v] for v in ids if v in rows],
            "unavailable_video_ids": missing,
            "complete": exhausted and not missing,
            "limit": limit,
            "publication_authorized": False,
        }


def checked_text(value, *, max_chars, max_bytes, required=False, multiline=False):
    need(
        isinstance(value, str)
        and (not required or bool(value.strip()))
        and len(value) <= max_chars
        and len(value.encode("utf-8")) <= max_bytes
        and not any(c in value for c in "<>")
        and not any(ord(c) < 32 and not (multiline and c in "\n\t") for c in value),
        "Invalid proposed metadata text",
    )
    return value


def metadata_plan(inspector, plan):
    need(
        isinstance(plan, dict)
        and set(plan) == {"schema", "channel", "video_id", "expected_etag", "changes"}
        and plan["schema"] == 1
        and plan["channel"] == inspector.store.channel,
        "Exact intended channel metadata plan required",
    )
    need(
        isinstance(plan["expected_etag"], str) and 0 < len(plan["expected_etag"]) <= 512,
        "Expected current exact ETag required",
    )
    changes = plan["changes"]
    need(
        isinstance(changes, dict) and changes and not set(changes) - {"title", "description", "tags"},
        "Only title, description and tags are reviewable; no status or schedule edits",
    )
    if "title" in changes:
        checked_text(changes["title"], max_chars=100, max_bytes=400, required=True)
    if "description" in changes:
        checked_text(changes["description"], max_chars=5000, max_bytes=5000, multiline=True)
    if "tags" in changes:
        tags = changes["tags"]
        need(isinstance(tags, list) and len(tags) <= 100, "Invalid proposed tags")
        for tag in tags:
            checked_text(tag, max_chars=100, max_bytes=400, required=True)
        # Spaces consume quotes in YouTube's tag-length calculation.
        count = sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)
        need(count <= 500 and len(set(tags)) == len(tags), "Proposed tags too long or duplicated")
    current = inspector.video(plan["video_id"])
    need(current["etag"] == plan["expected_etag"], "Metadata changed; re-read and review exact version")
    before = {k: current["snippet"].get(k) for k in changes}
    need(any(before[k] != value for k, value in changes.items()), "No proposed metadata change")
    # This is a diff, NOT a videos.update body. Status is never modified.
    st = current["status"]
    return {
        "status": "private_review_only",
        "channel": plan["channel"],
        "video_id": current["id"],
        "etag": current["etag"],
        "snapshot_sha256": hashlib.sha256(canonical(current)).hexdigest(),
        "plan_sha256": hashlib.sha256(canonical(plan)).hexdigest(),
        "before": before,
        "proposed": changes,
        "observed_privacy": st.get("privacyStatus"),
        "observed_publish_at": st.get("publishAt"),
        "observed_audience": st.get("selfDeclaredMadeForKids"),
        "observed_synthetic_media": st.get("containsSyntheticMedia"),
        "synthetic_media_readback_authoritative": False,
        "must_preserve_all_other_fields": True,
        "live_write_enabled": False,
        "publication_authorized": False,
    }


def cli(argv=None, *, http=None, ask=input, now=time.time):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=DEFAULT)
    parser.add_argument("--expected-channel", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    a = sub.add_parser("authorize", help="One-time owner consent on local desktop")
    a.add_argument("--client", type=Path, required=True)
    sub.add_parser("status", help="Local credential status, no network")
    sub.add_parser("verify", help="Verify authenticated channel with Google")
    a = sub.add_parser("list", help="List owned uploads and current read-only metadata")
    a.add_argument("--limit", type=int, default=50)
    a = sub.add_parser("video", help="Inspect exact owned video")
    a.add_argument("video_id")
    a = sub.add_parser("plan", help="Read current metadata; dry-run diff only")
    a.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    valid_id(args.expected_channel, CHANNEL, "Exact intended YouTube channel ID required")
    if args.command == "authorize":
        print("Intended read-only channel:", args.expected_channel)
        if (
            ask("Type AUTHORIZE READ ONLY to connect this exact channel in your local browser: ")
            != "AUTHORIZE READ ONLY"
        ):
            raise OfflineError("Owner consent not started")
    store = Store(args.store, args.expected_channel, create=args.command == "authorize")
    # No proxy/transport workaround; standard HTTPS session and verified TLS.
    owned_http = http is None
    if owned_http:
        http = requests.Session()
    try:
        if args.command == "authorize":
            result = authorize(store, args.client, http, now=now)
        else:
            inspector = Inspector(store, http, now=now)
            if args.command == "status":
                result = inspector.readiness()
            elif args.command == "verify":
                result = {
                    "status": "verified_read_only",
                    "channel": inspector.identity(),
                    "live_write_enabled": False,
                }
            elif args.command == "list":
                result = inspector.list(args.limit)
            elif args.command == "video":
                result = inspector.video(args.video_id)
            else:
                need(
                    args.file.is_file()
                    and not args.file.is_symlink()
                    and args.file.stat().st_size <= MAX_JSON,
                    "Private metadata plan file required",
                )
                result = metadata_plan(inspector, parse_json(args.file.read_bytes()))
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return result
    finally:
        if owned_http:
            http.close()


def main():
    try:
        cli()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except OfflineError as e:
        raise SystemExit(str(e)) from None
    except Exception:
        raise SystemExit(
            "Inspection failed safely; check private storage and provider connectivity"
        ) from None


if __name__ == "__main__":
    main()
