"""A single-host queue. Kernel locks release even on SIGKILL. Checkpoint each stage."""

import fcntl
import logging
import sqlite3
import time
import uuid
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from .models import Seed, Settings, dump, read, sha
from .quality import verify
from .render import render
from .research import investigate
from .storyboard import board
from .topics import choose, discover, notes
from .voice import synthesize
from .writing import compose


@dataclass(frozen=True)
class Step:
    name: str
    run: Callable
    outputs: tuple[str, ...]


STEPS = (
    Step("discover", discover, ("topic.json",)),
    Step("research", investigate, ("research.json",)),
    Step("write", compose, ("script.json",)),
    Step("narrate", synthesize, ("narration.wav", "timing.json", "words.srt")),
    Step("storyboard", board, ("board.json",)),
    Step("render", render, ("mix.wav", "short.mp4", "layout.json", "poster.jpg", "preview.webm")),
    Step("check", verify, ("quality.json",)),
)
log = logging.getLogger("porchlight")


@contextmanager
def lock(path):
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another operation is already in progress.") from None
        yield


@dataclass
class Context:
    cfg: Settings
    dir: Path
    seed: Seed
    direction: dict

    def progress(self, done, total):
        dump(self.dir / "progress.json", {"done": done, "total": total})
        log.info("job=%s frame=%s/%s", self.dir.name, done, total)


class Queue:
    def __init__(self, cfg, steps=STEPS):
        self.cfg = cfg
        self.root = cfg.state.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.steps = steps
        with self.conn() as con:
            con.executescript("""PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS jobs(
                  id TEXT PRIMARY KEY, slug TEXT UNIQUE, idea TEXT, status TEXT,
                  stage INTEGER, tries INTEGER, created REAL, ready REAL,
                  elapsed REAL DEFAULT 0, usd REAL DEFAULT 0, error TEXT DEFAULT '');
                CREATE TABLE IF NOT EXISTS costs(
                  job TEXT, stage TEXT, seconds REAL, usd REAL, outcome TEXT, at REAL);
            """)

    @contextmanager
    def conn(self):
        with closing(sqlite3.connect(self.root / "queue.sqlite", timeout=10)) as con:
            con.row_factory = sqlite3.Row
            with con:
                yield con

    def list(self):
        with self.conn() as con:
            return [dict(r) for r in con.execute("SELECT * FROM jobs ORDER BY created DESC")]

    def job(self, jid):
        with self.conn() as con:
            row = con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
            if not row:
                raise ValueError("Unknown job")
            return dict(row)

    def path(self, jid):
        if not isinstance(jid, str) or len(jid) != 16 or any(i not in "0123456789abcdef" for i in jid):
            raise ValueError("Invalid job ID")
        return self.root / "jobs" / jid

    def context(self, jid):
        p = self.path(jid)
        return Context(
            Settings.model_validate(read(p / "settings.json")),
            p,
            Seed.model_validate(read(p / "input.json")),
            read(p / "direction.json"),
        )

    def enqueue(self, slug=None):
        with lock(self.root / "select.lock"):
            if self.cfg.cpu_hour_usd:
                with self.conn() as con:
                    month = con.execute(
                        "SELECT coalesce(sum(usd),0) FROM costs WHERE at>=strftime('%s','now','start of month')"
                    ).fetchone()[0]
                if month >= self.cfg.budget_usd:
                    raise ValueError("Monthly estimated budget reached. Check the cost ledger.")
            s = choose(self.cfg, self.list(), slug)
            d = notes(self.cfg)
            jid = uuid.uuid4().hex[:16]
            p = self.path(jid)
            p.mkdir(parents=True, mode=0o700)
            config = self.cfg.model_dump(mode="json")
            if d.get("style"):
                config["style"] = d["style"]
            dump(p / "settings.json", Settings.model_validate(config))
            dump(p / "input.json", s)
            dump(p / "direction.json", d)
            with self.conn() as con:
                con.execute(
                    "INSERT INTO jobs(id,slug,idea,status,stage,tries,created,ready) VALUES(?,?,?,'queued',0,0,?,0)",
                    (jid, s.slug, s.idea, time.time()),
                )
            return jid

    def change(self, jid, expect, status):
        with self.conn() as con:
            if not con.execute(
                "UPDATE jobs SET status=?,error='',tries=0,ready=0 WHERE id=? AND status=?",
                (status, jid, expect),
            ).rowcount:
                raise ValueError("Wrong job state")

    def tick(self, jid=None):
        with lock(self.root / "work.lock"):
            with self.conn() as con:
                row = con.execute(
                    """SELECT * FROM jobs WHERE status IN ('queued','retry','working')
                    AND ready<=? AND (? IS NULL OR id=?) ORDER BY created LIMIT 1""",
                    (time.time(), jid, jid),
                ).fetchone()
                if not row:
                    return False
                jid = row["id"]
                con.execute("UPDATE jobs SET status='working' WHERE id=?", (jid,))
            ctx = self.context(jid)
            index = row["stage"]
            step = self.steps[index]
            start = time.monotonic()
            log.info("job=%s stage=%s attempt=%d", jid, step.name, row["tries"] + 1)
            error = ""
            try:
                for prev in self.steps[:index]:
                    receipt = read(ctx.dir / (prev.name + ".done"))
                    if any(sha(ctx.dir / f) != receipt[f] for f in prev.outputs):
                        raise ValueError("Checkpoint changed. Restore it before resuming.")
                step.run(ctx)
                dump(ctx.dir / (step.name + ".done"), {f: sha(ctx.dir / f) for f in step.outputs})
            except Exception as exc:
                error = type(exc).__name__
                # Avoid copying request URLs, credentials or validation payloads into logs.
                if type(exc) is ValueError:
                    error += " " + str(exc)[:200]
                log.warning("job=%s stage=%s error=%s", jid, step.name, error)
            seconds = time.monotonic() - start
            cost = seconds * ctx.cfg.cpu_hour_usd / 3600
            attempts = row["tries"] + 1 if error else 0
            if error:
                status = "failed" if attempts > ctx.cfg.retry_limit else "retry"
            else:
                index += 1
                status = "review" if index == len(self.steps) else "queued"
            with self.conn() as con:
                con.execute(
                    "INSERT INTO costs VALUES(?,?,?,?,?,?)",
                    (jid, step.name, seconds, cost, status, time.time()),
                )
                con.execute(
                    """UPDATE jobs SET status=?,stage=?,tries=?,elapsed=elapsed+?,usd=usd+?,error=?,ready=? WHERE id=?""",
                    (
                        status,
                        index,
                        attempts,
                        seconds,
                        cost,
                        error,
                        time.time() + 2**attempts if error else 0,
                        jid,
                    ),
                )
                costs = [dict(x) for x in con.execute("SELECT * FROM costs WHERE job=?", (jid,))]
            dump(
                ctx.dir / "costs.json",
                {
                    "attempts": costs,
                    "estimated_usd": sum(x["usd"] for x in costs),
                    "metered_services_usd": 0,
                },
            )
            return True

    def run(self, jid=None, forever=False):
        while True:
            if self.tick(jid):
                continue
            if not forever and not any(
                r["status"] == "retry" and (not jid or r["id"] == jid) for r in self.list()
            ):
                break
            time.sleep(0.6)
        if jid and self.job(jid)["status"] == "failed":
            raise RuntimeError(self.job(jid)["error"])
