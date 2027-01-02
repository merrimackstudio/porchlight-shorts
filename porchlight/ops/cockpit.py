"""Authenticated loopback-only cockpit behind verified Tailscale Serve (never Funnel)."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import stat
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import control, dashboard, shot_review, shot_review_web, studio_web, video_library
from .controller import Controller, require

BODY_LIMIT = 8192
LOGIN = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\Z")


def unique_json(data):
    def pairs(xs):
        result = {}
        for k, v in xs:
            require(k not in result, "duplicate JSON key")
            result[k] = v
        return result

    return json.loads(data, object_pairs_hook=pairs)


def validate_config(c):
    require(
        isinstance(c, dict)
        and set(c) - {"shot_review", "autonomous"}
        == {
            "schema",
            "enabled",
            "verified_serve_identity",
            "origin",
            "operators",
            "control_db",
            "dashboard_state",
            "controller_db",
            "dispatcher_gate_status",
        },
        "exact cockpit config required",
    )
    require(
        type(c["schema"]) is int
        and c["schema"] == 1
        and c["enabled"] is True
        and c["verified_serve_identity"] is True,
        "cockpit remains disabled until local Serve identity verification",
    )
    u = urlsplit(c["origin"])
    require(
        u.scheme == "https"
        and u.hostname
        and u.hostname.endswith(".ts.net")
        and u.username is None
        and u.password is None
        and not u.path
        and not u.query
        and not u.fragment
        and c["origin"] == "https://" + u.netloc
        and u.netloc.lower() == u.netloc,
        "exact tailnet HTTPS origin required",
    )
    require(u.port is None or 1 <= u.port <= 65535, "invalid origin port")
    ops = c["operators"]
    require(
        isinstance(ops, list)
        and 0 < len(ops) <= 20
        and all(
            isinstance(x, str) and len(x) <= 254 and LOGIN.fullmatch(x) and x == x.lower() for x in ops
        )
        and len(set(ops)) == len(ops),
        "explicit unique verified operator logins required",
    )
    for k in ("control_db", "dashboard_state", "controller_db", "dispatcher_gate_status"):
        require(
            isinstance(c[k], str)
            and Path(c[k]).is_absolute()
            and ".." not in Path(c[k]).parts
            and not any(ord(x) < 32 for x in c[k]),
            "absolute local path required",
        )
    shot_review_web.validate_config(c.get("shot_review"), c["operators"])
    auto = c.get("autonomous")
    if auto is not None:
        require(isinstance(auto, dict), "autonomous config must be object")
        for k, v in auto.items():
            require(
                k in ("library_db", "prompt_db", "reliability_db")
                and isinstance(v, str)
                and Path(v).is_absolute()
                and ".." not in Path(v).parts,
                "invalid autonomous path",
            )
    return c


def load_config(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        a = os.fstat(f.fileno())
        require(
            stat.S_ISREG(a.st_mode)
            and a.st_uid == os.geteuid()
            and stat.S_IMODE(a.st_mode) & 0o077 == 0
            and a.st_size <= 65536,
            "private operator config required",
        )
        data = f.read(65537)
        b = os.fstat(f.fileno())
        require(
            len(data) == a.st_size
            and (a.st_ino, a.st_dev, a.st_ctime_ns, a.st_mtime_ns, a.st_size)
            == (b.st_ino, b.st_dev, b.st_ctime_ns, b.st_mtime_ns, b.st_size),
            "config changed while reading",
        )
    return validate_config(unique_json(data))


class CSRF:
    def __init__(self, secret=None, clock=time.time):
        self.secret = secret or secrets.token_bytes(32)
        self.clock = clock

    def issue(self, actor, origin):
        stamp = str(int(self.clock()))
        nonce = secrets.token_hex(16)
        raw = stamp + "." + nonce
        sig = hmac.new(
            self.secret, (actor + "\n" + origin + "\n" + raw).encode(), hashlib.sha256
        ).hexdigest()
        return raw + "." + sig

    def verify(self, token, actor, origin):
        try:
            require(isinstance(token, str) and 0 < len(token) <= 120, "bad token")
            stamp, nonce, sig = token.split(".")
            require(
                re.fullmatch("[0-9]{1,12}", stamp)
                and re.fullmatch("[0-9a-f]{32}", nonce)
                and re.fullmatch("[0-9a-f]{64}", sig),
                "bad token",
            )
            require(0 <= self.clock() - int(stamp) <= 900, "expired token")
            want = hmac.new(
                self.secret,
                (actor + "\n" + origin + "\n" + stamp + "." + nonce).encode(),
                hashlib.sha256,
            ).hexdigest()
            return hmac.compare_digest(want, sig)
        except (ValueError, TypeError):
            return False


def actual_status(c, clock=time.time):
    result = {
        "controller": {"state": "unavailable", "jobs": [], "allocations": []},
        "modules": [],
        "workers": [],
        "dispatcher_gate": {"state": "unverified"},
        "schedule": {"state": "not imported", "entries": []},
    }
    try:
        with Controller(c["controller_db"], read_only=True, clock=clock) as ctl:
            s = ctl.status()
            result["controller"] = {
                "state": "ready",
                "jobs": [{"job_id": x["job_id"], "input_sha": x["input_sha"]} for x in s["jobs"]][
                    -200:
                ],
                "allocations": [
                    {
                        k: x[k]
                        for k in (
                            "job_id",
                            "worker",
                            "first",
                            "last",
                            "state",
                            "effective_state",
                            "attempt",
                        )
                    }
                    for x in s["allocations"]
                ][-500:],
            }
    except (OSError, ValueError, sqlite3.Error, KeyError):
        pass
    try:
        s = dashboard.status(Path(c["dashboard_state"]))
        result["modules"] = [
            {k: x.get(k) for k in ("id", "name", "system", "state", "counts")}
            for x in s.get("modules", [])
            if isinstance(x, dict)
        ]
        schedule = s.get("schedule", {})
        if isinstance(schedule, dict):
            entries = []
            for item in schedule.get("entries", [])[:200]:
                if not isinstance(item, dict):
                    continue
                if all(isinstance(item.get(k), str) for k in ("time", "title", "platform", "status")):
                    entries.append(
                        {
                            k: item[k][: 240 if k == "title" else 80]
                            for k in ("time", "title", "platform", "status")
                        }
                    )
            result["schedule"] = {
                "state": "imported" if entries else "not imported",
                "entries": entries,
            }
        nodes = s.get("workers", {}).get("nodes", [])
        for n in nodes:
            if n.get("worker") not in ("ps4", "vps", "dell", "cloud"):
                continue
            x = {
                k: n.get(k)
                for k in ("worker", "online", "state", "checked_at", "cpu_percent", "validated_chunks")
            }
            x["memory"] = {k: n.get("memory", {}).get(k) for k in ("MemTotal", "MemAvailable")}
            x["disk_free"] = n.get("disk", {}).get("free")
            x["temperature_c"] = [t.get("c") for t in n.get("temperature", []) if isinstance(t, dict)]
            x["active_chunks"] = [
                {k: j.get(k) for k in ("job_id", "frame_start", "frame_end", "frames_present")}
                for j in n.get("active_chunks", [])
            ]
            result["workers"].append(x)
    except (OSError, ValueError, TypeError, sqlite3.Error, KeyError, AttributeError):
        pass
    try:
        p = Path(c["dispatcher_gate_status"])
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            require(
                stat.S_ISREG(st.st_mode)
                and st.st_uid == os.geteuid()
                and stat.S_IMODE(st.st_mode) & 0o077 == 0
                and st.st_size <= 8192,
                "private dispatcher status required",
            )
            g = unique_json(f.read(8193))
        require(
            isinstance(g, dict)
            and g.get("schema") == 1
            and type(g.get("observed_at")) in (int, float)
            and 0 <= clock() - g["observed_at"] <= 120,
            "stale dispatcher gate observation",
        )
        require(
            g.get("state_binding") == control.state_binding(c["control_db"])
            and g.get("process") == control.process_identity(g["process"]["pid"]),
            "dispatcher process/state binding not verified",
        )
        result["dispatcher_gate"] = {
            k: g.get(k) for k in ("state", "observed_at", "revision", "paused", "workers")
        }
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        pass
    return result


HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark"><title>PlotRoar Operations</title>
<style nonce="{NONCE}">
:root{color-scheme:dark;--bg:#090d15;--panel:#131e2d;--border:#2c3b50;--text:#f3f6fc;--muted:#a5b3c9;--orange:#ffad65;--green:#67e2a4}*{box-sizing:border-box}body{background:var(--bg);color:var(--text);font:16px system-ui;margin:0}main{max-width:1150px;margin:auto;padding:24px;display:grid;gap:22px}h1,h2,h3,p{margin:0 0 10px}h1{font-size:clamp(28px,6vw,48px);letter-spacing:-.05em}h2{font-size:20px}h3{font-size:15px}.eyebrow{color:var(--orange);font-size:12px;letter-spacing:.13em;font-weight:750}.muted,small{color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}.card{border:1px solid var(--border);background:var(--panel);border-radius:15px;padding:16px;min-width:0;overflow-wrap:anywhere}.actions{display:flex;flex-wrap:wrap;gap:9px}button,input,select{font:inherit;color:var(--text);background:#192638;border:1px solid var(--border);border-radius:9px;padding:11px;min-height:44px}button{cursor:pointer;font-weight:650}button.primary{background:var(--orange);color:#10151b;border-color:var(--orange)}button:disabled{opacity:.45;cursor:wait}button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--orange)}label{display:block;color:var(--muted);margin:9px 0}label input,label select{display:block;width:100%;margin-top:4px}ul{padding-left:18px}li{margin-bottom:7px;overflow-wrap:anywhere}.row{display:flex;gap:12px;flex-wrap:wrap;align-items:center;justify-content:space-between}.badge{font-size:13px;border:1px solid var(--border);padding:6px 10px;border-radius:20px}.good{color:var(--green)}.warn{color:var(--orange)}.error{color:#fca5a5}.metric{font-weight:700;font-size:22px}@media(max-width:600px){main{padding:14px}.grid{grid-template-columns:1fr}.actions button{flex:1;min-width:120px}}
</style></head><body><main><header><div class="eyebrow">PLOTROAR • OPERATOR COCKPIT</div><h1>Story to screen. In control.</h1><p class="muted">Private, authenticated operations · No publishing or destructive commands.</p><div class="badge" id="identity">Verifying…</div></header>
<section><h2>Dispatch control</h2><div class="card"><p id="gate">Checking actual dispatcher gate…</p><p id="desired"></p><p class="muted">Pause and hold affect new claims only. Active renders keep their leases and continue. Resume does not bypass preflight, thermal or credit checks.</p><div class="actions"><button data-action="pause">Pause new claims</button><button class="primary" data-action="resume">Resume new claims</button><button data-worker="ps4">Toggle PS4</button><button data-worker="vps">Toggle VPS</button><button data-worker="dell">Toggle Dell</button></div><p id="feedback" role="status" aria-live="polite"></p></div></section>
<section><h2>Worker telemetry</h2><div id="workers" class="grid"></div></section><section><h2>Production queue</h2><div id="queue" class="grid"></div></section>
<section><h2>Publishing calendar (read-only)</h2><div id="calendar" class="grid"></div></section><section><h2>Production requests (review only)</h2><div class="grid"><form class="card" id="priority"><h3>Priority planning</h3><label>Job ID<input required maxlength="80" name="job_id"></label><label>Requested priority<select name="priority"><option>normal</option><option>high</option><option>urgent</option></select></label><button>Queue planning request</button></form><form class="card" id="qa"><h3>QA review</h3><label>Job ID<input required maxlength="80" name="job_id"></label><label>Exact source SHA256<input required pattern="[a-f0-9]{64}" maxlength="64" name="source_sha256"></label><button>Request QA review</button></form><form class="card" id="media"><h3>Private media review</h3><label>Exact media SHA256<input required pattern="[a-f0-9]{64}" maxlength="64" name="media_sha256"></label><button>Request private review</button></form><form class="card" id="publish"><h3>Publishing plan</h3><label>Exact media SHA256<input required pattern="[a-f0-9]{64}" maxlength="64" name="media_sha256"></label><label>Platform<select name="platform"><option>youtube</option><option>tiktok</option><option>instagram</option></select></label><label>Planned time incl. zone<input required maxlength="40" placeholder="2027-01-01T12:00:00-05:00" name="planned_at"></label><button>Request release plan</button></form></div><p class="muted">These are typed planning requests only; they never reorder active jobs, access media, change accounts or publish.</p></section>
<section><h2>Pending operator review</h2><div class="card"><ul id="plans"></ul></div></section><section><h2>Append-only audit</h2><div class="card"><ul id="audit"></ul></div></section><section><h2>Module health</h2><div class="grid" id="modules"></div></section></main>
<script nonce="{NONCE}">
'use strict'; const $=id=>document.getElementById(id);const el=(tag,text,cls)=>{let e=document.createElement(tag);e.textContent=text??'';if(cls)e.className=cls;return e};let current=null,csrf='',busy=false,pending=null;
const gb=n=>Number.isFinite(n)?(n/1073741824).toFixed(1)+' GB':'Unknown';const show=(id,rows,formatter)=>{let node=$(id);node.replaceChildren();if(!rows.length)node.append(el('li','No verified records'));else rows.forEach(x=>node.append(el('li',formatter(x))))};
function render(j){current=j.control;csrf=j.csrf;$('identity').textContent='Operator: '+j.operator+' · Revision '+current.revision;$('desired').textContent=(current.paused?'Paused':'New claims enabled')+' · PS4 '+(current.workers.ps4?'allowed':'held')+' · VPS '+(current.workers.vps?'allowed':'held')+' · Dell '+(current.workers.dell?'allowed':'held');let g=j.actual.dispatcher_gate;$('gate').textContent=g.state==='enforced'?'Dispatcher verified gate revision '+g.revision+(g.revision!==current.revision?' · waiting for next tick':''):'Dispatcher enforcement: '+g.state;$('gate').className=g.state==='enforced'?'good':'warn';
let w=$('workers');w.replaceChildren();for(let n of j.actual.workers){let c=el('article','','card');c.append(el('h3',n.worker.toUpperCase()),el('p',n.online?'Online':(n.state??'Offline'),n.online?'good':'warn'),el('div',n.cpu_percent==null?'CPU unknown':'CPU '+n.cpu_percent+'%','metric'),el('p','RAM free · '+gb(n.memory?.MemAvailable)+' / '+gb(n.memory?.MemTotal),'muted'),el('p','Disk free · '+gb(n.disk_free),'muted'),el('p','Temps · '+n.temperature_c.join('°C, ')+'°C','muted'));for(let a of n.active_chunks)c.append(el('p',a.job_id+' · '+a.frames_present+' frames'));w.append(c)}if(!w.children.length)w.append(el('div','No verified telemetry','card'));
let cal=$('calendar');cal.replaceChildren();for(let e of j.actual.schedule.entries){let c=el('article','','card');c.append(el('h3',e.title),el('p',e.time,'muted'),el('p',e.platform+' · '+e.status));cal.append(c)}if(!cal.children.length)cal.append(el('div','No verified calendar imported','card'));let q=$('queue');q.replaceChildren();for(let a of j.actual.controller.allocations){let c=el('article','','card');c.append(el('h3',a.job_id),el('p',a.worker+' · '+a.first+'–'+a.last),el('p',a.effective_state,a.effective_state==='validated'?'good':'warn'));q.append(c)}if(!q.children.length)q.append(el('div','No verified queue records','card'));show('plans',current.plans,x=>x.kind+' · '+JSON.stringify(x.payload)+' · Review required, not executed');show('audit',current.audit,x=>'#'+x.revision+' · '+x.action+' · '+x.actor+' · '+new Date(x.observed_at*1000).toLocaleString());let m=$('modules');m.replaceChildren();for(let x of j.actual.modules){let c=el('article','','card');c.append(el('h3',x.name),el('p',x.state),el('small',x.system));m.append(c)}}
async function refresh(){if(busy)return;try{let r=await fetch('/api/control',{cache:'no-store',credentials:'same-origin'});if(!r.ok)throw Error('Access or state unavailable');render(await r.json())}catch(e){current=null;$('gate').textContent='Control status unavailable';$('feedback').textContent=e.message}}function lock(v){busy=v;document.querySelectorAll('button').forEach(b=>b.disabled=v)}
async function submit(action,payload){if(busy||!current)return;if(pending){$('feedback').textContent='An earlier request is unresolved; refresh or retry the exact request.';return}pending={request_id:crypto.randomUUID(),revision:current.revision,action,payload};await sendPending()}
async function sendPending(){if(!pending||busy)return;lock(true);try{let r=await fetch('/api/control',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-PlotRoar-CSRF':csrf},body:JSON.stringify(pending)});let j=await r.json();if(!r.ok){if(r.status===409||r.status===400){pending=null;throw Error(j.error||'Request rejected')}throw Error('Request outcome unknown; retry exact ID')}$('feedback').textContent=j.state.replaceAll('_',' ');pending=null}catch(e){$('feedback').textContent=e.message;if(pending){let b=el('button','Retry exact request');b.addEventListener('click',sendPending);$('feedback').append(' ',b)}}finally{lock(false);await refresh()}}
document.querySelectorAll('[data-action]').forEach(b=>b.addEventListener('click',()=>submit(b.dataset.action,{})));document.querySelectorAll('[data-worker]').forEach(b=>b.addEventListener('click',()=>current&&submit('worker',{worker:b.dataset.worker,enabled:!current.workers[b.dataset.worker]})));for(let [id,a] of [['priority','priority_plan'],['qa','qa_review'],['media','media_review'],['publish','publishing_plan']])$(id).addEventListener('submit',e=>{e.preventDefault();submit(a,Object.fromEntries(new FormData(e.target)))});refresh();setInterval(refresh,6000);
</script></body></html>"""


def create_server(cfg, port=11222, clock=time.time):
    require(os.geteuid() != 0, "cockpit must run as unprivileged operator, never root")
    cfg = validate_config(cfg)
    host = urlsplit(cfg["origin"]).netloc
    csrf = CSRF(clock=clock)
    review_cfg = cfg.get("shot_review")

    class Handler(BaseHTTPRequestHandler):
        server_version = "PlotRoar/1"
        sys_version = ""

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def one(self, name):
            vals = self.headers.get_all(name, [])
            return vals[0] if len(vals) == 1 else None

        def actor(self, post=False):
            if self.client_address[0] != "127.0.0.1" or self.one("Host") != host:
                return None
            login = self.one("Tailscale-User-Login")
            if login not in cfg["operators"]:
                return None
            origins = self.headers.get_all("Origin", [])
            if (post and origins != [cfg["origin"]]) or (
                not post and origins and origins != [cfg["origin"]]
            ):
                return None
            fetch = self.headers.get_all("Sec-Fetch-Site", [])
            if fetch and fetch != ["same-origin"] and (post or fetch != ["none"]):
                return None
            return login

        def respond(self, status, body, kind="application/json", nonce=None):
            data = body if isinstance(body, bytes) else json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            policy = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; connect-src 'self'"
            if nonce:
                policy += f"; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; media-src 'self'"
            self.send_header("Content-Security-Policy", policy)
            self.end_headers()
            self.wfile.write(data)

        def stream_video(self, video_id, download=False):
            paths = studio_web.db_paths(cfg)
            target = video_library.resolve_video_path(
                cfg["dashboard_state"], paths["library_db"], video_id
            )
            if target is None:
                return self.respond(404, {"error": "Video not found"})
            size = target.stat().st_size
            rng = self.one("Range")
            try:
                parsed = video_library.parse_range(rng, size)
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            start, end = parsed if parsed else (0, size - 1)
            length = max(0, end - start + 1)
            self.send_response(206 if parsed else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if parsed:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            if download:
                safe_name = re.sub(r"[^A-Za-z0-9._\-]", "_", target.name)
                self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            with target.open("rb") as f:
                f.seek(start)
                rem = length
                while rem > 0:
                    chunk = f.read(min(65536, rem))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    rem -= len(chunk)

        def do_GET(self):
            actor = self.actor()
            if not actor:
                return self.respond(403, {"error": "Forbidden"})
            parsed_url = urlsplit(self.path)
            path = parsed_url.path
            if path == "/":
                nonce = secrets.token_urlsafe(24)
                page = HTML.replace(
                    "<section><h2>Worker telemetry</h2>",
                    '<section class="card"><h2>Autonomous Studio</h2><p class="muted">Private review video library and priority story prompt queue.</p><div class="actions"><a class="badge" href="/library">Open Video Library</a><a class="badge" href="/prompt-studio">Open Prompt Studio</a></div></section><section><h2>Worker telemetry</h2>',
                    1,
                )
                if shot_review_web.allowed(review_cfg, actor):
                    page = page.replace(
                        "<section><h2>Worker telemetry</h2>",
                        '<section class="card"><h2>Shot review</h2><p>Versioned stages, exact frame notes and corrections.</p><a href="/shot-review">Open private shot review</a></section><section><h2>Worker telemetry</h2>',
                        1,
                    )
                return self.respond(
                    200, page.replace("{NONCE}", nonce).encode(), "text/html; charset=utf-8", nonce
                )
            if path == "/library":
                nonce = secrets.token_urlsafe(24)
                return self.respond(
                    200,
                    studio_web.LIBRARY_HTML.replace("{NONCE}", nonce).encode(),
                    "text/html; charset=utf-8",
                    nonce,
                )
            if path == "/api/library":
                try:
                    return self.respond(
                        200,
                        {
                            "operator": actor,
                            "csrf": csrf.issue(actor, cfg["origin"]),
                            "library": studio_web.library_projection(cfg, now=clock()),
                        },
                    )
                except (OSError, ValueError, sqlite3.Error, TypeError, KeyError):
                    return self.respond(503, {"error": "Video library unavailable"})
            if path.startswith("/api/library/video/"):
                vid = path[len("/api/library/video/") :]
                return self.stream_video(vid, download=("download=1" in parsed_url.query))
            if path == "/prompt-studio":
                nonce = secrets.token_urlsafe(24)
                return self.respond(
                    200,
                    studio_web.PROMPT_STUDIO_HTML.replace("{NONCE}", nonce).encode(),
                    "text/html; charset=utf-8",
                    nonce,
                )
            if path == "/api/prompts":
                try:
                    return self.respond(
                        200,
                        {
                            "operator": actor,
                            "csrf": csrf.issue(actor, cfg["origin"]),
                            "studio": studio_web.prompts_projection(cfg, now=clock()),
                        },
                    )
                except (OSError, ValueError, sqlite3.Error, TypeError, KeyError):
                    return self.respond(503, {"error": "Prompt studio unavailable"})
            if self.path in ("/shot-review", "/api/shot-review"):
                if review_cfg is None:
                    return self.respond(404, {"error": "Not found"})
                if not shot_review_web.allowed(review_cfg, actor):
                    return self.respond(403, {"error": "Forbidden"})
                if self.path == "/shot-review":
                    nonce = secrets.token_urlsafe(24)
                    return self.respond(
                        200,
                        shot_review_web.HTML.replace("{NONCE}", nonce).encode(),
                        "text/html; charset=utf-8",
                        nonce,
                    )
                try:
                    result = {
                        "operator": actor,
                        "csrf": csrf.issue(actor, cfg["origin"]),
                        "review": shot_review_web.projection(review_cfg),
                    }
                    return self.respond(200, result)
                except (OSError, ValueError, sqlite3.Error, TypeError, KeyError):
                    return self.respond(503, {"error": "Shot review unavailable"})
            if self.path != "/api/control":
                return self.respond(404, {"error": "Not found"})
            try:
                state = control.view(cfg["control_db"])
                result = {
                    "operator": actor,
                    "csrf": csrf.issue(actor, cfg["origin"]),
                    "control": state,
                    "actual": actual_status(cfg, clock),
                }
                return self.respond(200, result)
            except (OSError, ValueError, sqlite3.Error, TypeError, KeyError):
                return self.respond(503, {"error": "Control state unavailable"})

        def do_POST(self):
            actor = self.actor(True)
            if not actor or not csrf.verify(self.one("X-PlotRoar-CSRF"), actor, cfg["origin"]):
                return self.respond(403, {"error": "Forbidden"})
            if self.path not in (
                "/api/control",
                "/api/shot-review",
                "/api/library/review",
                "/api/prompts",
            ):
                return self.respond(404, {"error": "Not found"})
            if self.path == "/api/shot-review":
                if review_cfg is None:
                    return self.respond(404, {"error": "Not found"})
                if not shot_review_web.allowed(review_cfg, actor):
                    return self.respond(403, {"error": "Forbidden"})
            try:
                require(not self.headers.get_all("Transfer-Encoding", []), "chunked body forbidden")
                content = self.one("Content-Type")
                require(
                    content in ("application/json", "application/json; charset=utf-8"), "JSON required"
                )
                length = self.one("Content-Length")
                require(
                    isinstance(length, str)
                    and length.isascii()
                    and length.isdigit()
                    and len(length) <= 6,
                    "length required",
                )
                n = int(length)
                require(0 < n <= BODY_LIMIT, "body too large")
                data = self.rfile.read(n)
                require(len(data) == n, "incomplete body")
                r = unique_json(data)
                if self.path == "/api/shot-review":
                    return self.respond(200, shot_review_web.apply(review_cfg, actor, r, now=clock()))
                if self.path == "/api/library/review":
                    return self.respond(
                        200, studio_web.handle_library_review(cfg, actor, r, now=clock())
                    )
                if self.path == "/api/prompts":
                    return self.respond(200, studio_web.handle_prompt_post(cfg, actor, r, now=clock()))
                # Typed plans reference exact known ledger job/source when available;
                # hash-only media requests are still explicitly pending review.
                control.validate_request(r)
                if r["action"] in ("priority_plan", "qa_review"):
                    with Controller(cfg["controller_db"], read_only=True) as ctl:
                        s = ctl.status()
                        job = next(
                            (j for j in s["jobs"] if j["job_id"] == r["payload"]["job_id"]), None
                        )
                        require(job is not None, "unknown job")
                        if r["action"] == "qa_review":
                            require(
                                job["input_sha"] == r["payload"]["source_sha256"],
                                "source hash mismatch",
                            )
                result = control.apply(cfg["control_db"], actor, r, now=clock())
                return self.respond(200, result)
            except (control.Conflict, shot_review.Conflict):
                return self.respond(409, {"error": "Revision changed or request ID conflicts; refresh"})
            except (ValueError, TypeError, KeyError):
                if self.path == "/api/shot-review":
                    return self.respond(
                        400,
                        {
                            "error": "Shot action rejected. Check the exact version, frame, blocking notes and artifact evidence."
                        },
                    )
                return self.respond(400, {"error": "Invalid typed request"})
            except (OSError, sqlite3.Error):
                if self.path == "/api/shot-review":
                    return self.respond(
                        503, {"error": "Shot review state or artifact evidence unavailable"}
                    )
                return self.respond(503, {"error": "Control state unavailable"})

        def do_OPTIONS(self):
            return self.respond(405, {"error": "Unsupported method"})

        def do_PUT(self):
            return self.respond(405, {"error": "Unsupported method"})

        def do_DELETE(self):
            return self.respond(405, {"error": "Unsupported method"})

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", required=True)
    p.add_argument("--port", type=int, default=11222)
    a = p.parse_args(argv)
    try:
        cfg = load_config(a.config)
        require(1024 <= a.port <= 65535, "invalid local port")
        server = create_server(cfg, a.port)
        server.serve_forever()
    except (OSError, ValueError, TypeError, sqlite3.Error) as e:
        p.exit(2, f"cockpit disabled: {e}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
