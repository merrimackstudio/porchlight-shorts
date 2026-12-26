"""Single-operator review desk. Bind only on loopback or through a private tunnel."""

import hmac
import logging
import secrets
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .analytics import Direction, direct, watch
from .models import ROOT, Strict, read
from .queue import Queue
from .topics import notes
from .youtube import NOTICE, Decision, clean, draft, identity, publish, session

log = logging.getLogger("porchlight")


class Selection(Strict):
    slug: str | None = None


def app(cfg, live=False):
    q = Queue(cfg)
    clean(q)
    csrf = secrets.token_hex(32)
    api = FastAPI(title="Porchlight", docs_url=None, redoc_url=None, openapi_url=None)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @api.middleware("http")
    async def local(request: Request, call_next):
        if request.method != "GET" and (
            not hmac.compare_digest(request.headers.get("X-Review", "").encode(), csrf.encode())
            or urlsplit(request.headers.get("origin", "")).netloc != request.headers.get("host")
        ):
            return JSONResponse({"detail": "Reload your local review desk."}, status_code=403)
        try:
            response = await call_next(request)
        except Exception as e:
            log.warning("Review action stopped (%s)", type(e).__name__)
            return JSONResponse(
                {
                    "detail": str(e)
                    if type(e) in (RuntimeError, ValueError)
                    else "Action stopped. Check credentials, inputs and connectivity."
                },
                status_code=409,
            )
        response.headers.update(
            {
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                "Cache-Control": "no-store",
            }
        )
        return response

    @api.get("/")
    def page():
        return FileResponse(ROOT / "ui" / "index.html")

    @api.get("/assets/{name}")
    def assets(name: str):
        if name in ("app.js", "style.css"):
            return FileResponse(ROOT / "ui" / name)
        if name in ("SpaceGrotesk_700Bold.ttf", "DMMono_400Regular.ttf"):
            return FileResponse(ROOT / "fonts" / name)
        raise HTTPException(404)

    @api.get("/api")
    def jobs():
        clean(q)
        items = q.list()
        for r in items:
            r["step"] = q.steps[r["stage"]].name if r["stage"] < len(q.steps) else "finished"
            p = q.path(r["id"]) / "progress.json"
            if r["step"] == "render" and p.exists():
                r["render"] = read(p)
        return {
            "jobs": items,
            "live": live,
            "csrf": csrf,
            "notice": NOTICE,
            "notes": notes(cfg),
            "style": cfg.style,
            "series": cfg.series,
        }

    @api.post("/api/jobs")
    def enqueue(s: Selection):
        return {"job": q.enqueue(s.slug)}

    @api.post("/api/jobs/{jid}/resume")
    def resume(jid: str):
        q.change(jid, "failed", "queued")
        return {"ok": True}

    @api.get("/api/jobs/{jid}")
    def detail(jid: str):
        r = q.job(jid)
        p = q.path(jid)
        data = {"job": r}
        for name in ("script", "research", "quality", "costs", "board"):
            if (p / f"{name}.json").exists():
                data[name] = read(p / f"{name}.json")
        if r["status"] == "review":
            data["draft"] = draft(p)
            if (p / "approval.json").exists() and (p / "transfer.json").exists():
                data["draft"] = dict(read(p / "approval.json"), confirm=False)
        return data

    @api.get("/media/{jid}/{file}")
    def file(jid: str, file: str):
        if file not in (
            "short.mp4",
            "preview.webm",
            "poster.jpg",
            "words.srt",
            "board.json",
            "research.json",
            "quality.json",
            "costs.json",
        ):
            raise HTTPException(404)
        q.job(jid)
        p = q.path(jid) / file
        if not p.is_file():
            raise HTTPException(404)
        media = {"short.mp4": "video/mp4", "preview.webm": "video/webm", "poster.jpg": "image/jpeg"}
        return FileResponse(p, media_type=media.get(file, "application/octet-stream"))

    def live_only():
        if not live:
            raise HTTPException(403, "Restart with --enable-youtube for live actions.")

    @api.post("/api/channel")
    def channel():
        live_only()
        return identity(session("upload"))

    @api.post("/api/jobs/{jid}/upload")
    def upload(jid: str, decision: Decision):
        live_only()
        return publish(q, jid, decision, live=True)

    @api.post("/api/jobs/{jid}/simulate")
    def simulate(jid: str, decision: Decision):
        return publish(q, jid, decision)

    @api.post("/api/jobs/{jid}/analytics")
    def report(jid: str):
        live_only()
        return watch(q, jid)

    @api.post("/api/notes")
    def save(direction: Direction):
        direct(cfg, direction)
        return {"ok": True}

    return api
