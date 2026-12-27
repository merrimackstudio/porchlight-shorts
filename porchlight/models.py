"""Stable on-disk contracts for the replaceable stages."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).parent
Shot = Literal[
    "tip",
    "run",
    "lot",
    "receipt",
    "door",
    "knock",
    "build",
    "welcome",
    "bike",
    "siblings",
    "home",
    "town",
    "portrait",
    "shop",
    "key",
    "window",
    "exchange",
    "mailbox_open",
    "ring_reveal",
    "fair_arrival",
    "ring_roll",
    "ring_rescue",
    "ring_return",
    "proposal",
    "mailbox_empty",
    "bus_stop",
    "town_search",
    "town_ask",
    "town_point",
    "town_reunion",
    "vip_hook",
    "vip_price",
    "vip_objection",
    "vip_pitch",
    "vip_pizza",
    "vip_water",
    "vip_queue",
    "vip_arrival",
    "vip_departure",
    "vip_stranded",
    "vip_phone",
    "vip_payoff",
]
Style = Literal["lantern", "sunny", "neon"]


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json")
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False, encoding="utf8") as tmp:
        json.dump(obj, tmp, ensure_ascii=False, indent=2, allow_nan=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def read(p: Path):
    return json.loads(p.read_text(encoding="utf8"))


def sha(p: Path):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Settings(Strict):
    series: str = "Lantern Lane"
    niche: str = "Roblox town stories"
    language: Literal["en"] = "en"
    width: int = Field(1080, ge=270, le=1080)
    height: int = Field(1920, ge=480, le=1920)
    fps: int = Field(30, ge=12, le=60)
    max_seconds: int = Field(55, ge=10, le=180)
    style: Style = "lantern"
    animation_engine: Literal["classic", "motion_v1", "motion_v2"] = "classic"
    script_engine: Literal["editor", "ollama"] = "editor"
    model: str = "qwen3:4b"
    seeds: Path = Path("stories")
    state: Path = Path("state")
    trends: Literal["local", "youtube"] = "local"
    budget_usd: float = Field(0, ge=0)
    cpu_hour_usd: float = Field(0, ge=0)
    retry_limit: int = Field(2, ge=0, le=6)

    @model_validator(mode="after")
    def size(self):
        if self.width * 16 != self.height * 9 or self.width % 2 or self.height % 2:
            raise ValueError("Use an even 9:16 frame.")
        return self

    @classmethod
    def load(cls, path="porchlight.toml"):
        return cls.model_validate(tomllib.loads(Path(path).read_text()))


class Source(Strict):
    url: str = Field(pattern=r"^https://\S+$")
    note: str = Field(min_length=5)
    supports: list[str] = []


class Beat(Strict):
    shot: Shot
    line: str = Field(min_length=2, max_length=150)
    tail: float = Field(default=0.12, ge=0, le=1.6)
    # Editorial acting choices remain optional for existing scripts.
    motion_action: (
        Literal[
            "idle", "react", "reach", "wave", "crouch", "search", "worry", "point", "relief", "listen"
        ]
        | None
    ) = None
    motion_intensity: float = Field(1.0, ge=0, le=1.2)
    speaker: Literal["narrator", "mira", "pip", "nova", "father", "mother"] = "narrator"

    @model_validator(mode="after")
    def visible_speaker(self):
        visible = {
            "tip": {"mira"},
            "portrait": {"mira"},
            "siblings": {"mira", "pip"},
            "exchange": {"mira", "pip"},
            "mailbox_open": {"nova"},
            "fair_arrival": {"nova", "father"},
            "ring_rescue": {"nova"},
            "ring_return": {"nova", "father"},
            "proposal": {"father", "mother"},
            "bus_stop": {"nova"},
            "town_search": {"nova"},
            "town_ask": {"nova", "mira"},
            "town_point": {"nova", "mira"},
            "town_reunion": {"nova", "pip"},
        }
        if self.speaker != "narrator" and self.speaker not in visible.get(self.shot, set()):
            raise ValueError("Dialogue requires a shot with the named speaker visible")
        return self


class Story(Strict):
    title: str = Field(min_length=3, max_length=100)
    description: str = Field(min_length=10, max_length=2800)
    note: str = Field(default="KNOCK TWICE", max_length=18, min_length=2)
    beats: list[Beat] = Field(min_length=5, max_length=18)

    @model_validator(mode="after")
    def variety(self):
        if len(self.beats[0].line.split()) > 7:
            raise ValueError("Keep hook under eight words")
        if len({b.shot for b in self.beats}) < 5:
            raise ValueError("Provide at least five distinct shots.")
        return self


class Seed(Strict):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")
    idea: str = Field(min_length=10)
    tags: list[str] = Field(min_length=1)
    continuity: list[str] = Field(min_length=1)
    sources: list[Source] = []
    claims: list[str] = []
    story: Story | None = None


class Word(Strict):
    text: str
    start: float
    end: float


class Phone(Strict):
    phone: str = Field(pattern=r"^[A-Z0-9<>]+$")
    start: float = Field(ge=0)
    end: float = Field(gt=0)

    @model_validator(mode="after")
    def interval(self):
        if self.end <= self.start:
            raise ValueError("Phone must have positive duration")
        return self


class Scene(Beat):
    start: float
    end: float
    words: list[Word]
    direction: str
    phones: list[Phone] = Field(default_factory=list)

    @model_validator(mode="after")
    def dialogue_timing(self):
        if self.speaker == "narrator":
            if self.phones:
                raise ValueError("Narration must not drive character mouth poses")
        elif not self.phones:
            raise ValueError("Dialogue needs acoustic phone alignment")
        last = self.start
        for cue in self.phones:
            if cue.start < last - 1e-5 or cue.end > self.end + 1e-5:
                raise ValueError("Phone timing overlaps or exceeds its dialogue scene")
            last = cue.end
        return self
