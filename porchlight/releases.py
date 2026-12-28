"""Review-bound release workflow for an independently rendered MP4 master."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import Field, StrictBool, model_validator

from .models import Strict, dump, fingerprint, read, sha
from .queue import lock
from .youtube import Decision, identity, metadata, session, transmit

HEX = r"^[a-f0-9]{64}$"


class Master(Strict):
    sha256: str = Field(pattern=HEX)
    bytes: int = Field(gt=0)
    width: Literal[1080]
    height: Literal[1920]
    video_codec: Literal["h264"]
    audio_codec: Literal["aac"]
    pixel_format: Literal["yuv420p"]
    duration_ms: int = Field(gt=4000, le=180000)
    fps: float = Field(ge=12, le=60)


class Release(Strict):
    version: Literal[1]
    platform: Literal["youtube", "tiktok"]
    account: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(max_length=5000)
    visibility: Literal["private", "unlisted", "public", "scheduled"]
    publish_at: datetime | None
    made_for_kids: StrictBool
    synthetic: StrictBool
    master: Master

    @model_validator(mode="after")
    def valid_release(self):
        if not self.account.strip() or not self.title.strip():
            raise ValueError("Account and title required")
        if self.visibility == "scheduled":
            if self.publish_at is None or self.publish_at.utcoffset() is None:
                raise ValueError("Scheduled release needs an offset-aware time")
        elif self.publish_at is not None:
            raise ValueError("Immediate release cannot specify a time")
        if self.platform == "youtube":
            self.youtube_decision()
        return self

    def youtube_decision(self):
        return Decision(
            title=self.title,
            description=self.description,
            visibility=self.visibility,
            publish_at=self.publish_at,
            made_for_kids=self.made_for_kids,
            synthetic=self.synthetic,
            channel=self.account,
            digest=self.master.sha256,
            confirm=True,
        )

    @property
    def ticket(self):
        return fingerprint(self.model_dump(mode="json"))

    @property
    def dedup(self):
        return fingerprint([self.platform, self.account, self.master.sha256])


class Approval(Strict):
    manifest_sha256: str = Field(pattern=HEX)
    exact_cut_reviewed: StrictBool
    audio_visual_rights_confirmed: StrictBool
    account_history_checked: StrictBool
    confirmed: StrictBool

    @model_validator(mode="after")
    def affirm(self):
        if not all(
            (
                self.exact_cut_reviewed,
                self.audio_visual_rights_confirmed,
                self.account_history_checked,
                self.confirmed,
            )
        ):
            raise ValueError("All release review statements must be affirmed")
        return self


def inspect_master(path: Path):
    if not path.is_file() or path.suffix.lower() != ".mp4":
        raise ValueError("Select the native MP4 master")
    before = sha(path)
    output = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        timeout=30,
    )
    data = json.loads(output)
    v = [s for s in data["streams"] if s["codec_type"] == "video"]
    a = [s for s in data["streams"] if s["codec_type"] == "audio"]
    if len(v) != 1 or len(a) != 1:
        raise ValueError("Expected exactly one video and one audio stream")
    if v[0].get("disposition", {}).get("attached_pic") or not a[0].get("sample_rate"):
        raise ValueError("Select a playable audiovisual master")
    if sha(path) != before:
        raise ValueError("Master changed during inspection")
    return Master(
        sha256=before,
        bytes=path.stat().st_size,
        width=v[0]["width"],
        height=v[0]["height"],
        video_codec=v[0]["codec_name"],
        audio_codec=a[0]["codec_name"],
        pixel_format=v[0]["pix_fmt"],
        duration_ms=round(float(data["format"]["duration"]) * 1000),
        fps=float(Fraction(v[0]["avg_frame_rate"])),
    )


def check_master(release, path):
    if inspect_master(path) != release.master:
        raise ValueError("Master or technical properties changed; review again")


def manifest_example(path):
    return {
        "version": 1,
        "platform": "youtube",
        "account": "",
        "title": "",
        "description": "",
        "visibility": "private",
        "publish_at": None,
        "made_for_kids": None,
        "synthetic": None,
        "master": inspect_master(path).model_dump(mode="json"),
    }


def private_file(path):
    if (
        not path.is_file()
        or path.is_symlink()
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o077
    ):
        raise ValueError("Manifest and approval must be owner-only files")
    return read(path)


def approve(manifest, master, output):
    if output.exists():
        raise ValueError("Do not overwrite an existing approval")
    r = Release.model_validate(private_file(manifest))
    check_master(r, master)
    print(json.dumps(r.model_dump(mode="json"), indent=2))
    print("Play the exact master. Verify all rights, metadata, audience, disclosure, timing,")
    print("visibility and the platform account history to prevent a duplicate upload.")
    phrase = "APPROVE " + r.ticket
    if input(f"To approve this exact release type {phrase}: ") != phrase:
        raise ValueError("No affirmative approval")
    dump(
        output,
        {
            "manifest_sha256": r.ticket,
            "exact_cut_reviewed": True,
            "audio_visual_rights_confirmed": True,
            "account_history_checked": True,
            "confirmed": True,
        },
    )


def plan(release):
    body = (
        metadata(release.youtube_decision())
        if release.platform == "youtube"
        else {
            "caption": release.description,
            "title": release.title,
            "visibility": release.visibility,
            "publish_at": release.publish_at,
            "audience_review": release.made_for_kids,
            "synthetic": release.synthetic,
        }
    )
    return {
        "platform": release.platform,
        "account": release.account,
        "manifest_sha256": release.ticket,
        "master_sha256": release.master.sha256,
        "dedup_key": release.dedup,
        "upload": False,
        "requested": body,
        "adapter": "youtube-resumable" if release.platform == "youtube" else "manual-handoff",
    }


def release_master(release, master, ledger, *, approval=None, live=False, client=None):
    check_master(release, master)
    result = plan(release)
    if not live:
        return result
    if approval is None or approval.manifest_sha256 != release.ticket:
        raise ValueError("Exact owner approval required")
    if release.platform != "youtube":
        raise ValueError(
            "TikTok requires an approved Content Posting API client; use the reviewed handoff"
        )
    ledger = ledger.resolve()
    ledger.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ledger.stat().st_mode & 0o077:
        raise ValueError("Release ledger must be owner-only")
    record = ledger / (release.dedup + ".json")
    transfer = ledger / (release.dedup + ".transfer.json")
    with lock(ledger / (release.dedup + ".lock")):
        if record.exists():
            saved = read(record)
            if saved["ticket"] != release.ticket:
                raise ValueError("This platform/account/master already has a release record")
            if saved.get("video"):
                return {**result, "status": "already-uploaded", "video": saved["video"]}
            if not transfer.exists():
                raise ValueError("Uncertain previous initialization; check YouTube Studio before retry")
        client = client or session("upload")
        if identity(client)["id"] != release.account:
            raise ValueError("Wrong authorized YouTube channel")
        # Transfer a verified private snapshot, not an export still being written
        # by the renderer. Snapshot is removed on normal exit or exception.
        with tempfile.TemporaryDirectory(dir=ledger) as tmp:
            snapshot = Path(tmp) / "approved.mp4"
            shutil.copyfile(master, snapshot)
            snapshot.chmod(0o400)
            check_master(release, snapshot)
            if not record.exists():
                dump(record, {"ticket": release.ticket, "status": "initializing"})
            video = transmit(client, snapshot, result["requested"], transfer, release.ticket)
        dump(record, {"ticket": release.ticket, "video": video, "status": "uploaded"})
        return {**result, "upload": True, "status": "transfer-complete", "video": video}


def release_cli(action, args, cfg):
    if action == "release-manifest":
        if args.manifest.exists():
            raise ValueError("Do not overwrite an existing manifest")
        dump(args.manifest, manifest_example(args.master))
        print("Draft written; edit privately and approve the exact release.")
    elif action == "release-approve":
        approve(args.manifest, args.master, args.approval)
        print("Approved exact manifest; retain approval privately.")
    else:
        r = Release.model_validate(private_file(args.manifest))
        approval = Approval.model_validate(private_file(args.approval)) if args.live else None
        print(
            json.dumps(
                release_master(
                    r, args.master, cfg.state / "releases", approval=approval, live=args.live
                ),
                indent=2,
                default=str,
            )
        )
