"""Opt-in, owner-only YouTube Data API integration. Never run an upload in a generation worker."""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import requests
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from pydantic import Field, StrictBool, model_validator

from .models import Story, Strict, dump, fingerprint, read, sha
from .quality import digest
from .queue import lock
from .voice import CREDIT

ROOT = Path.home() / ".config" / "porchlight"
SCOPE = "https://www.googleapis.com/auth/"
SCOPES = {
    "upload": ["youtube.readonly", "youtube.upload"],
    "analytics": ["youtube.readonly", "yt-analytics.readonly"],
}
API = "https://www.googleapis.com/youtube/v3/"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
NOTICE = (
    "By clicking 'Upload', you certify that the content you are uploading complies with the "
    "YouTube Terms of Service (including the YouTube Community Guidelines) at https://www.youtube.com/t/terms. "
    "Respect everyone’s privacy and copyright. Check that you have permission to publish every element."
)
TERMS = "https://www.youtube.com/t/terms"
PRIVACY = "https://policies.google.com/privacy"


def authorize(purpose, client, *, port=0, open_browser=True):
    """Interactive loopback flow. Request read access separately from upload."""
    if purpose not in SCOPES:
        raise ValueError("Unknown access scope")
    if not 0 <= port <= 65535:
        raise ValueError("Invalid loopback port")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(
        str(client), scopes=[SCOPE + x for x in SCOPES[purpose]], autogenerate_code_verifier=True
    )
    creds = flow.run_local_server(
        host="127.0.0.1",
        port=port,
        open_browser=open_browser,
        timeout_seconds=300,
        access_type="offline",
        prompt="consent",
    )
    if not creds.refresh_token:
        raise ValueError("No offline consent received")
    dump(ROOT / (purpose + ".json"), json.loads(creds.to_json()))


def session(purpose):
    file = ROOT / (purpose + ".json")
    if not file.is_file():
        raise ValueError(f"Connect {purpose} with the auth command first.")
    if file.stat().st_mode & 0o077:
        raise ValueError("Credentials must have owner-only permissions")
    creds = Credentials.from_authorized_user_file(str(file))
    if not creds.valid:
        creds.refresh(Request())
        dump(file, json.loads(creds.to_json()))
    return AuthorizedSession(creds)


def identity(client):
    r = client.get(
        API + "channels",
        params={"part": "snippet", "mine": "true", "fields": "items(id,snippet/title)"},
        timeout=25,
    )
    r.raise_for_status()
    items = r.json()["items"]
    if len(items) != 1:
        raise ValueError("Connect exactly one channel.")
    return {"id": items[0]["id"], "name": items[0]["snippet"]["title"]}


class Decision(Strict):
    title: str = Field(min_length=1, max_length=100)
    description: str
    visibility: Literal["private", "unlisted", "public", "scheduled"]
    publish_at: datetime | None = None
    made_for_kids: StrictBool
    synthetic: StrictBool
    channel: str = Field(min_length=1)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: StrictBool

    @model_validator(mode="after")
    def validate_choice(self):
        if (
            not self.title.strip()
            or "<" in self.title + self.description
            or ">" in self.title + self.description
            or len(self.description.encode()) > 5000
        ):
            raise ValueError("Check the title, description and UTF-8 byte limit.")
        if self.visibility == "scheduled":
            if not self.publish_at or self.publish_at.utcoffset() is None:
                raise ValueError("Include the time zone.")
        elif self.publish_at is not None:
            raise ValueError("Select scheduled before adding a date.")
        if not self.confirm:
            raise ValueError("An affirmative review is required.")
        return self


def metadata(d):
    privacy = "private" if d.visibility == "scheduled" else d.visibility
    status = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": d.made_for_kids,
        "containsSyntheticMedia": d.synthetic,
    }
    if d.publish_at:
        if d.publish_at.timestamp() <= time.time() + 60:
            raise ValueError("Pick a future time, at least a minute ahead.")
        status["publishAt"] = (
            d.publish_at.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        )
    return {
        "snippet": {"title": d.title, "description": d.description, "categoryId": "1"},
        "status": status,
    }


def draft(folder):
    story = Story.model_validate(read(folder / "script.json"))
    report = read(folder / "quality.json")
    return {
        "title": story.title,
        "description": story.description + "\n\n" + CREDIT,
        "visibility": "private",
        "publish_at": None,
        "made_for_kids": None,
        "synthetic": None,
        "confirm": False,
        "digest": report["digest"],
        "channel": "",
    }


def guard(folder, d):
    report = read(folder / "quality.json")
    if (
        read(folder / "check.done")["quality.json"] != sha(folder / "quality.json")
        or not report["passed"]
        or not all(report["checks"].values())
    ):
        raise ValueError("Quality checks are incomplete or changed.")
    if report["digest"] != d.digest or digest(folder) != d.digest:
        raise ValueError("Reviewed materials changed. A fresh review is required.")
    return metadata(d)


def safe_location(url):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or u.hostname not in {"www.googleapis.com", "youtube.googleapis.com", "content.googleapis.com"}
        or u.username
        or u.password
        or u.port not in (None, 443)
    ):
        raise ValueError("Unexpected resumable upload destination.")
    return url


def transmit(client, path, body, record, token):
    """Persist the session before sending bytes. Probe it after each interruption."""
    size = path.stat().st_size
    if record.exists():
        saved = read(record)
        if saved["ticket"] != token:
            raise ValueError("Approval changed during transfer.")
        if "video" in saved:
            return saved["video"]
        if time.time() - saved["created"] > 86400:
            raise ValueError("Old upload. Check YouTube Studio before further action.")
        url = safe_location(saved["url"])
        probe = True
    else:
        r = client.post(
            UPLOAD,
            params={"uploadType": "resumable", "part": "snippet,status", "notifySubscribers": "false"},
            headers={"X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
            json=body,
            timeout=30,
            allow_redirects=False,
        )
        if r.status_code not in (200, 201):
            raise RuntimeError(f"Upload initialization failed ({r.status_code})")
        url = safe_location(r.headers["Location"])
        dump(record, {"url": url, "ticket": token, "created": time.time()})
        probe = False
    at = 0
    failures = 0
    with path.open("rb") as f:
        while failures < 5:
            try:
                if probe:
                    bounds = "*"
                    chunk = b""
                else:
                    f.seek(at)
                    chunk = f.read(8 * 1024 * 1024)
                    if not chunk:
                        raise RuntimeError("Ambiguous upload. Check Studio.")
                    bounds = f"{at}-{at + len(chunk) - 1}"
                r = client.put(
                    url,
                    data=chunk,
                    headers={
                        "Content-Length": str(len(chunk)),
                        "Content-Type": "video/mp4",
                        "Content-Range": f"bytes {bounds}/{size}",
                    },
                    timeout=90,
                    allow_redirects=False,
                )
                if r.status_code in (200, 201):
                    vid = r.json()["id"]
                    if not re.fullmatch(r"[\w-]{11}", vid):
                        raise RuntimeError("Check video ID in Studio.")
                    dump(record, {"video": vid, "ticket": token, "created": time.time()})
                    return vid
                if r.status_code == 308:
                    reported = r.headers.get("Range", "")
                    m = re.fullmatch(r"bytes=0-(\d+)", reported)
                    if reported and not m:
                        raise RuntimeError("Unknown resumable range")
                    new = int(m[1]) + 1 if m else 0
                    if not 0 <= new < size:
                        raise RuntimeError("Confirm completion in YouTube Studio.")
                    failures = failures + 1 if new <= at and not probe else failures
                    if new > at:
                        failures = 0
                    at, probe = new, False
                    continue
                if r.status_code not in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"Transfer stopped ({r.status_code}). Check YouTube Studio.")
            except (requests.ConnectionError, requests.Timeout):
                pass
            probe = True
            failures += 1
            time.sleep(2**failures)
    raise RuntimeError("Interrupted. Retry the same approved session.")


def publish(q, jid, d, *, live=False, client=None):
    folder = q.path(jid)
    with lock(folder / "publish.lock"):
        if q.job(jid)["status"] != "review":
            raise ValueError("Only a video awaiting review can be uploaded.")
        body = guard(folder, d)
        if not live:
            return body
        client = client or session("upload")
        if identity(client)["id"] != d.channel:
            raise ValueError("Channel changed. Review again.")
        approval = d.model_dump(mode="json")
        token = fingerprint(approval)
        record = folder / "transfer.json"
        if record.exists() and read(record)["ticket"] != token:
            raise ValueError("Resume only the approved version.")
        dump(folder / "approval.json", approval)
        vid = transmit(client, folder / "short.mp4", body, record, token)
        q.change(jid, "review", "uploaded")
        return {"video": vid, "status": "uploaded", "requested": body["status"]}


def clean(q, forget=False):
    """Remove stale API records and protect uncertain uploads from being repeated."""
    for p in (q.root / "jobs").glob("*/"):
        for name in ("transfer.json", "approval.json"):
            path = p / name
            if path.exists() and (forget or time.time() - path.stat().st_mtime > 28 * 86400):
                with lock(p / "publish.lock"):
                    if name == "transfer.json" and q.job(p.name)["status"] == "review":
                        q.change(p.name, "review", "check_studio")
                    path.unlink(missing_ok=True)
    if forget:
        for purpose in SCOPES:
            f = ROOT / (purpose + ".json")
            if f.exists():
                try:
                    requests.post(
                        "https://oauth2.googleapis.com/revoke",
                        data={"token": read(f)["refresh_token"]},
                        timeout=10,
                    ).raise_for_status()
                except requests.RequestException:
                    print("Confirm revocation at https://myaccount.google.com/permissions")
                finally:
                    f.unlink(missing_ok=True)
