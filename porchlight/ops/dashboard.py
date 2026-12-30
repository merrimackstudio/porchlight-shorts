"""Private, read-only PlotRoar operations dashboard."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .render_status import load_snapshot

MODULES = {
    "controller": ("Production controller", "VPS", "controller.sqlite"),
    "analytics": ("Performance analytics", "Cloud + VPS", "analytics.sqlite"),
    "qc": ("Quality control", "Cloud + VPS", None),
    "assets": ("Asset library", "VPS", "assets.sqlite"),
    "publishing": ("Release control", "VPS + authorized platforms", "publishing.sqlite"),
    "repurpose": ("Content repurposing", "Cloud", None),
    "story_intelligence": ("Story intelligence", "Cloud", None),
    "animation_director": ("Animation director", "Cloud + VPS", None),
    "audience_intelligence": ("Retention and audience themes", "Cloud + VPS", None),
    "thumbnail_lab": ("Thumbnail lab", "Cloud + VPS", None),
    "localization": ("Localization review", "Cloud", None),
    "recovery_finance": ("Recovery and financial guard", "VPS + Cloud", None),
    "motion_rig_lab": ("Reusable motion rig lab", "Cloud", None),
    "scene_layout_lab": ("Scene layout and set audit", "Cloud", None),
    "dialogue_mix_lab": ("Dialogue and Foley mix lab", "Cloud + VPS", None),
    "render_efficiency": ("Render budget and cache planning", "VPS + Cloud", None),
    "film_assembly": ("Verified frame assembly", "Cloud + VPS", None),
    "lip_sync_lab": ("Lip sync and facial performance", "Cloud", None),
    "caption_studio": ("Word-timed caption studio", "Cloud + VPS", None),
    "cinematography_lab": ("Cinematography and shot planning", "Cloud", None),
    "effects_lab": ("Grounded effects and prop dynamics", "Cloud", None),
    "archive_integrity": ("Versioned archive and provenance", "Cloud + VPS", None),
    "animatic_studio": ("Storyboard and animatic editor", "Cloud + VPS", None),
    "performance_library": ("Character pose and performance library", "Cloud", None),
    "shot_review": ("Shot tracking and exact-frame review", "VPS", None),
    "lighting_compositing": ("Lighting, color and compositing", "Cloud", None),
    "environment_factory": ("Procedural environments and versioned casting", "Cloud", None),
    "simulation_cache": ("Deterministic simulation and baked replay", "Cloud", None),
}
TABLES = {
    "jobs",
    "workers",
    "chunks",
    "tasks",
    "assignments",
    "runs",
    "leases",
    "events",
    "assets",
    "asset_versions",
    "observations",
    "videos",
    "metrics",
    "snapshots",
    "posts",
    "publications",
    "reservations",
    "receipts",
    "releases",
    "analytics_snapshots",
    "trend_observations",
    "allocations",
    "executions",
    "ops_analytics_snapshots",
    "publishing_assets",
    "publishing_receipts",
    "publishing_drafts",
    "publishing_snapshots",
    "publishing_drift",
}


def db_summary(path: Path):
    if not path.is_file():
        return {"state": "not initialized"}
    try:
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1) as conn:
            names = {
                row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            } & TABLES
            counts = {
                table: conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                for table in sorted(names)
            }
        return {"state": "ready", "counts": counts}
    except sqlite3.Error:
        return {"state": "unavailable"}


def read_json(path: Path):
    try:
        if path.stat().st_size > 2_000_000:
            return None
        data = json.loads(path.read_text())
        return data
    except (OSError, ValueError):
        return None


def status(state: Path):
    modules = []
    evidence = read_json(state / "module-health.json")
    if not isinstance(evidence, dict):
        evidence = {}
    for key, (label, host, name) in MODULES.items():
        data = db_summary(state / name) if name else {"state": "available"}
        report = evidence.get(key)
        modules.append(
            {
                "id": key,
                "name": label,
                "system": host,
                **data,
                # Only specific explicitly generated public-safe status text.
                "evidence": str(report)[:300] if report else None,
            }
        )
    schedule = read_json(state / "schedule-preview.json")
    if not isinstance(schedule, dict):
        schedule = {"state": "not imported", "entries": []}
    raw = load_snapshot(state / "worker-status.json")
    for node in raw.get("nodes", []):
        # A disconnected or stale reader must not claim that a worker is alive.
        try:
            age = (
                dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(node["checked_at"])
            ).total_seconds()
            if age > 120:
                node["online"] = False
                node["state"] = "stale"
        except (KeyError, ValueError, TypeError):
            node["online"] = False
            node["state"] = "unknown"
    return {"schema": 1, "modules": modules, "workers": raw, "schedule": schedule}


HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PlotRoar Production Control</title>
<style>
:root{color-scheme:dark;--bg:#080c13;--panel:#111925;--line:#263346;--ink:#f4f6fa;--muted:#95a6bb;--accent:#ff9c50;--green:#60e6a4}
*{box-sizing:border-box}body{background:var(--bg);color:var(--ink);font:15px system-ui;margin:0}main{max-width:1280px;margin:auto;padding:24px;display:grid;gap:24px}
header{display:flex;justify-content:space-between;gap:18px;align-items:start}h1{font-size:clamp(26px,4vw,42px);margin:0;letter-spacing:-.045em}
.eyebrow{color:var(--accent);font-size:11px;letter-spacing:.17em;text-transform:uppercase;font-weight:800}
small,.muted{color:var(--muted)}h2{font-size:18px;margin:0 0 12px;letter-spacing:-.02em}.badge{border:1px solid var(--line);padding:6px 10px;border-radius:30px;font-size:12px;white-space:nowrap}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:15px;padding:17px;min-width:0}
.card h3{margin:0 0 7px;font-size:17px}.value{font-size:28px;font-weight:800;letter-spacing:-.035em}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px}.bar{height:7px;background:#29384b;border-radius:9px;overflow:hidden;margin:6px 0 13px}.bar > i{display:block;height:100%;background:var(--accent);border-radius:9px}
.ok{color:var(--green)}.warn{color:var(--accent)}.meta{font-size:12px;color:var(--muted);margin:6px 0 10px}.schedule{display:grid;gap:7px}
.entry{display:grid;grid-template-columns:130px 1fr 100px;gap:12px;align-items:center;padding:14px;background:var(--panel);border:1px solid var(--line);border-radius:10px}
.entry b{overflow-wrap:anywhere}.entry .right{text-align:right}.job{font-size:13px;overflow-wrap:anywhere;margin:8px 0}
@media(max-width:600px){main{padding:16px;gap:18px}header{flex-direction:column}.grid{grid-template-columns:1fr}.entry{grid-template-columns:1fr;gap:4px}.entry .right{text-align:left}}
</style></head><body><main><header><div><div class="eyebrow">PLOTROAR • CONTROL CENTER</div><h1>From story to screen.</h1><div class="muted">Private production intelligence · Read-only</div></div><div class="badge" id="stamp">Connecting…</div></header>
<section><h2>Render workers</h2><div class="grid" id="workers"></div></section>
<section><h2>Automation modules</h2><div class="grid" id="modules"></div></section>
<section><h2>Publishing calendar</h2><div class="schedule" id="schedule"></div></section>
</main><script>
const $=id=>document.getElementById(id);const el=(tag,text,klass)=>{const e=document.createElement(tag);e.textContent=text??'';if(klass)e.className=klass;return e};
function meter(p,label,num,percent){p.append(el('div',label+' · '+num,'meta'));const b=el('div','','bar');const i=el('i');i.style.width=Math.max(0,Math.min(100,percent??0))+'%';b.append(i);p.append(b)}
const gb=n=>n==null?'Unknown':(n/1073741824).toFixed(1)+' GB';
function workers(d){const w=$('workers');w.replaceChildren();for(const node of d.nodes??[]){const c=el('article','','card');c.append(el('h3',node.worker.toUpperCase()),el('div',node.online?'● Online':'● '+(node.state??'Offline'),node.online?'ok':'warn'));if(node.online){const m=node.memory??{};meter(c,'CPU',node.cpu_percent==null?'Unknown':node.cpu_percent+'%',node.cpu_percent);meter(c,'RAM',gb(m.MemTotal-m.MemAvailable)+' / '+gb(m.MemTotal),m.MemTotal?100*(m.MemTotal-m.MemAvailable)/m.MemTotal:null);if(node.gpu){meter(c,'GPU memory',gb(node.gpu.vram_used_bytes)+' / '+gb(node.gpu.vram_total_bytes),100*node.gpu.vram_used_bytes/node.gpu.vram_total_bytes)}c.append(el('div',(node.temperature??[]).map(x=>x.name+' '+x.c.toFixed(1)+'°C').join(' · ')||'Temperature unavailable','meta'));c.append(el('div',gb(node.disk?.free)+' disk free','meta'),el('div',String(node.validated_chunks??0)+' validated render chunks','value'));for(const j of node.active_chunks??[]){const f=(j.frame_end??0)-(j.frame_start??0)+1;c.append(el('div',j.job_id+' · '+j.chunk,'job'));meter(c,'Frames',(j.frames_present??0)+' / '+f,100*(j.frames_present??0)/Math.max(1,f))}if(!(node.active_chunks??[]).length)c.append(el('small','No active render in latest snapshot'))}w.append(c)}if(!w.children.length)w.append(el('div','Waiting on verified status','card'))}
function modules(rows){const m=$('modules');m.replaceChildren();for(const x of rows){const c=el('article','','card');c.append(el('h3',x.name),el('div',x.system,'meta'),el('div',x.state,x.state==='ready'||x.state==='available'?'ok':'warn'));if(x.counts){c.append(el('div',Object.entries(x.counts).map(([k,v])=>k.replaceAll('_',' ')+': '+v).join(' · '),'meta'))}if(x.evidence)c.append(el('small',x.evidence));m.append(c)}}
function schedule(s){const p=$('schedule');p.replaceChildren();p.append(el('div',s.summary??'No verified calendar imported yet.','muted'));for(const x of s.entries??[]){const r=el('div','','entry');r.append(el('div',x.time,'muted'),el('b',x.title),el('div',x.platform+' · '+x.status,'right'));p.append(r)}}
async function refresh(){try{const res=await fetch('/api/status',{cache:'no-store'});if(!res.ok)throw Error('status');const j=await res.json();workers(j.workers);modules(j.modules);schedule(j.schedule);$('stamp').textContent='Updated '+new Date().toLocaleTimeString()}catch(e){$('stamp').textContent='Status unavailable'}}refresh();setInterval(refresh,10000);
</script></body></html>"""


def serve(state: Path, port: int):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                body = HTML.encode()
                kind = "text/html; charset=utf-8"
            elif self.path == "/api/status":
                body = json.dumps(status(state)).encode()
                kind = "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state", required=True, type=Path)
    p.add_argument("--port", type=int, default=11221)
    p.add_argument("--snapshot", action="store_true")
    a = p.parse_args()
    if a.snapshot:
        print(json.dumps(status(a.state), indent=2))
    else:
        serve(a.state, a.port)


if __name__ == "__main__":
    main()
