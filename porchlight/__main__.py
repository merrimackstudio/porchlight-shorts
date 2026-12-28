"""Porchlight command line."""

import argparse
import json
import logging
import os
from pathlib import Path

from .analytics import watch
from .models import Settings, dump, read
from .queue import Queue
from .topics import choose
from .youtube import NOTICE, Decision, authorize, clean, draft, identity, publish, session


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(
        prog="porchlight", description="Produce and review original town stories."
    )
    parser.add_argument("--config", default="porchlight.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for c in ("run", "enqueue"):
        p = sub.add_parser(c)
        p.add_argument("--seed")
        p.add_argument(
            "--dry-run",
            action="store_true",
            help="Plan with local signals only. No rendering or external calls.",
        )
    sub.add_parser("list")
    sub.add_parser("worker").add_argument("--once", action="store_true")
    for c in ("resume", "check", "draft", "analytics"):
        sub.add_parser(c).add_argument("job")
    serve = sub.add_parser("serve")
    serve.add_argument("--enable-youtube", action="store_true")
    serve.add_argument(
        "--container", action="store_true", help="Only with a loopback host port mapping"
    )
    serve.add_argument("--port", type=int, default=8787)
    auth = sub.add_parser("auth")
    auth.add_argument("purpose", choices=["upload", "analytics"])
    auth.add_argument("--client", type=Path, required=True)
    sub.add_parser("disconnect")
    sub.add_parser("cleanup")
    p = sub.add_parser("publish")
    p.add_argument("job")
    p.add_argument("decision", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--live", action="store_true")
    manifest = sub.add_parser("release-manifest", help="Inspect an external native master")
    manifest.add_argument("master", type=Path)
    manifest.add_argument("manifest", type=Path)
    approval = sub.add_parser("release-approve", help="Confirm an exact external-master manifest")
    approval.add_argument("manifest", type=Path)
    approval.add_argument("master", type=Path)
    approval.add_argument("approval", type=Path)
    release = sub.add_parser("release", help="Dry-run or upload an explicitly approved master")
    release.add_argument("manifest", type=Path)
    release.add_argument("master", type=Path)
    release.add_argument("--approval", type=Path)
    release_mode = release.add_mutually_exclusive_group(required=True)
    release_mode.add_argument("--dry-run", action="store_true")
    release_mode.add_argument("--live", action="store_true")
    auth.add_argument("--loopback-port", type=int, default=0)
    auth.add_argument("--no-browser", action="store_true")
    a = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = Settings.load(a.config)
    if a.cmd in ("release-manifest", "release-approve", "release"):
        from .releases import release_cli

        if a.cmd == "release" and a.live and a.approval is None:
            raise ValueError("--live requires --approval")
        release_cli(a.cmd, a, cfg)
        return
    q = Queue(cfg)

    def show(x):
        print(json.dumps(x, indent=2, ensure_ascii=False, default=str))

    if a.cmd in ("run", "enqueue"):
        if a.dry_run:
            s = choose(cfg, q.list(), a.seed, dry=True)
            show(
                dict(
                    idea=s.idea,
                    stages=[i.name for i in q.steps],
                    writer=cfg.script_engine,
                    style=cfg.style,
                    network=False,
                    upload=False,
                )
            )
            return
        j = q.enqueue(a.seed)
        print("Queued", j, flush=True)
        if a.cmd == "run":
            q.run(j)
            print("Review at", q.path(j))
    elif a.cmd == "list":
        show(q.list())
    elif a.cmd == "worker":
        q.run(forever=not a.once)
    elif a.cmd == "resume":
        if q.job(a.job)["status"] == "failed":
            q.change(a.job, "failed", "queued")
        if q.job(a.job)["status"] not in ("working", "queued", "retry"):
            raise ValueError("This job has already finished")
        q.run(a.job)
    elif a.cmd == "serve":
        import uvicorn

        from .web import app

        uvicorn.run(
            app(cfg, a.enable_youtube),
            host="0.0.0.0" if a.container else "127.0.0.1",
            port=a.port,
            access_log=False,
        )
    elif a.cmd == "auth":
        print("Read docs/PRIVACY.md and https://www.youtube.com/t/terms before connecting.")
        if input("Type AGREE to accept and authorize " + a.purpose + " access: ") != "AGREE":
            return
        authorize(a.purpose, a.client, port=a.loopback_port, open_browser=not a.no_browser)
        show(identity(session(a.purpose)))
    elif a.cmd == "cleanup":
        clean(q)
    elif a.cmd == "disconnect":
        clean(q, forget=True)
        print("Local authorization and YouTube records removed. Videos remain on YouTube.")
    elif a.cmd == "draft":
        p = q.path(a.job)
        file = p / "decision.example.json"
        dump(file, draft(p))
        print("Complete your own copy of", file)
    elif a.cmd == "publish":
        d = Decision.model_validate(read(a.decision))
        info = publish(q, a.job, d)
        show(info)
        if a.live:
            who = identity(session("upload"))
            if who["id"] != d.channel:
                raise ValueError("Unexpected channel.")
            show(who)
            print("Review file", q.path(a.job) / "short.mp4")
            print("No subscriber notifications requested.", NOTICE)
            if input("To approve this exact upload type UPLOAD " + a.job + ": ") == "UPLOAD " + a.job:
                show(publish(q, a.job, d, live=True))
    elif a.cmd == "analytics":
        show(watch(q, a.job))
    elif a.cmd == "check":
        from .quality import digest, verify

        ctx = q.context(a.job)
        old = read(ctx.dir / "quality.json")
        if old["digest"] != digest(ctx.dir):
            raise ValueError("Artifacts have changed. Do not upload.")
        show(verify(ctx, save=False))


def cli():
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as e:
        why = (
            str(e)
            if type(e) in (ValueError, RuntimeError)
            else "Check input, configuration and network connectivity."
        )
        raise SystemExit(f"{type(e).__name__}: {why}") from None


if __name__ == "__main__":
    cli()
