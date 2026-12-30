"""Authenticated Video Library and Prompt Studio web views for the PlotRoar cockpit."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import prompt_studio, reliability, video_library
from .controller import require


def db_paths(cfg: dict[str, Any]) -> dict[str, Path]:
    base = Path(cfg["control_db"]).parent
    auto = cfg.get("autonomous") or {}
    return {
        "library_db": Path(auto.get("library_db", base / "library.sqlite")),
        "prompt_db": Path(auto.get("prompt_db", base / "prompt-studio.sqlite")),
        "reliability_db": Path(auto.get("reliability_db", base / "reliability.sqlite")),
    }


def library_projection(cfg: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
    paths = db_paths(cfg)
    videos = video_library.sync_index(cfg["dashboard_state"], paths["library_db"], now=now)
    alerts = (
        reliability.list_alerts(paths["reliability_db"]) if paths["reliability_db"].exists() else []
    )
    return {
        "videos": videos,
        "count": len(videos),
        "alerts": alerts,
        "publish_allowed": False,
    }


def handle_library_review(
    cfg: dict[str, Any], actor: str, body: dict[str, Any], *, now: float | None = None
) -> dict[str, Any]:
    require(isinstance(body, dict), "JSON object required")
    paths = db_paths(cfg)
    updated = video_library.record_review(
        paths["library_db"],
        body.get("video_id", ""),
        actor,
        body.get("decision", ""),
        body.get("notes", ""),
        now=now,
    )
    return {"video": updated, "publish_allowed": False}


def prompts_projection(cfg: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
    paths = db_paths(cfg)
    prompts = prompt_studio.list_prompts(paths["prompt_db"])
    settings = prompt_studio.get_settings(paths["prompt_db"])
    alerts = (
        reliability.list_alerts(paths["reliability_db"]) if paths["reliability_db"].exists() else []
    )
    whealth = (
        reliability.worker_health_summary(paths["reliability_db"], now=now)
        if paths["reliability_db"].exists()
        else []
    )
    return {
        "prompts": prompts,
        "settings": settings,
        "alerts": alerts,
        "worker_health": whealth,
    }


def handle_prompt_post(
    cfg: dict[str, Any], actor: str, body: dict[str, Any], *, now: float | None = None
) -> dict[str, Any]:
    require(isinstance(body, dict), "JSON object required")
    action = body.get("action")
    paths = db_paths(cfg)
    if action == "submit":
        created = prompt_studio.submit_prompt(
            paths["prompt_db"], actor, body.get("payload") or body, source="manual", now=now
        )
        return {"prompt": created, "prompts": prompt_studio.list_prompts(paths["prompt_db"])}
    if action in ("pause", "resume", "cancel", "retry", "reorder"):
        updated = prompt_studio.transition(
            paths["prompt_db"],
            body.get("prompt_id", ""),
            actor,
            action,
            priority=body.get("priority"),
            sort_order=body.get("sort_order"),
            now=now,
        )
        return {"prompt": updated, "prompts": prompt_studio.list_prompts(paths["prompt_db"])}
    if action == "update_settings":
        updated = prompt_studio.update_settings(
            paths["prompt_db"], actor, body.get("settings") or {}, now=now
        )
        return {"settings": updated}
    if action == "ack_alert":
        aid = body.get("alert_id")
        require(type(aid) is int and aid > 0, "invalid alert_id")
        ok = reliability.acknowledge_alert(paths["reliability_db"], aid)
        return {"acknowledged": ok}
    raise ValueError("unknown prompt studio action")


_SHARED_CSS = """
:root{color-scheme:dark;--bg:#090d15;--panel:#131e2d;--border:#2c3b50;--text:#f3f6fc;--muted:#a5b3c9;--orange:#ffad65;--green:#67e2a4;--red:#fca5a5}
*{box-sizing:border-box}body{background:var(--bg);color:var(--text);font:16px system-ui;margin:0}
main{max-width:1150px;margin:auto;padding:24px;display:grid;gap:20px}
h1,h2,h3,p{margin:0 0 10px}h1{font-size:clamp(26px,6vw,42px);letter-spacing:-.04em}h2{font-size:20px}
a{color:var(--orange);text-decoration:none}a:hover{text-decoration:underline}
.eyebrow{color:var(--orange);font-size:12px;letter-spacing:.13em;font-weight:750}.muted,small{color:var(--muted)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:14px}
.card{border:1px solid var(--border);background:var(--panel);border-radius:15px;padding:16px;min-width:0;overflow-wrap:anywhere}
.actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
button,input,select,textarea{font:inherit;color:var(--text);background:#192638;border:1px solid var(--border);border-radius:9px;padding:10px;min-height:44px}
textarea{width:100%;min-height:110px;resize:vertical}
button{cursor:pointer;font-weight:650}button.primary{background:var(--orange);color:#10151b;border-color:var(--orange)}
button.good{border-color:var(--green);color:var(--green)}button.bad{border-color:var(--red);color:var(--red)}
label{display:block;color:var(--muted);margin:8px 0}label input,label select,label textarea{display:block;width:100%;margin-top:4px}
video{width:100%;max-height:460px;border-radius:11px;background:#000;margin:10px 0}
.badge{display:inline-block;font-size:12px;border:1px solid var(--border);padding:4px 9px;border-radius:16px}
.nav{display:flex;flex-wrap:wrap;gap:14px;align-items:center}
@media(max-width:600px){main{padding:14px}.grid{grid-template-columns:1fr}.actions button{flex:1;min-width:110px}}
"""

LIBRARY_HTML = (
    """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark"><title>PlotRoar Video Library</title>
<style nonce="{NONCE}">"""
    + _SHARED_CSS
    + """</style></head><body><main>
<header><div class="nav"><a href="/">← Cockpit</a><a href="/prompt-studio">Prompt Studio</a></div>
<div class="eyebrow">PLOTROAR • VIDEO LIBRARY</div><h1>Finished Animations</h1>
<p class="muted">Private review library · Approve or reject is review-only and never publishes.</p>
<div class="badge" id="status">Loading…</div></header>
<section id="alerts"></section>
<section><div id="videos" class="grid"></div></section>
<script nonce="{NONCE}">
let csrf='';const $=id=>document.getElementById(id);
function el(t,txt,cls){const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e;}
async function load(){
  const r=await fetch('/api/library',{credentials:'same-origin'});
  if(!r.ok){$('status').textContent='Unavailable ('+r.status+')';return;}
  const j=await r.json();csrf=j.csrf;
  $('status').textContent=j.operator+' · '+j.library.count+' videos indexed';
  const a=$('alerts');a.replaceChildren();
  for(const al of j.library.alerts||[]){const c=el('div',al.severity.toUpperCase()+': '+al.message,'card');a.append(c);}
  const g=$('videos');g.replaceChildren();
  for(const v of j.library.videos||[]){
    const c=el('article','','card');
    c.append(el('h3',v.title));
    const meta=[v.width&&v.height?v.width+'×'+v.height:'',v.duration_s?v.duration_s+'s':'',(v.size_bytes/1048576).toFixed(1)+' MB','State: '+v.review_state].filter(Boolean).join(' · ');
    c.append(el('div',meta,'muted'));
    const vid=document.createElement('video');vid.controls=true;vid.playsInline=true;vid.preload='metadata';
    vid.src='/api/library/video/'+encodeURIComponent(v.video_id);c.append(vid);
    if(v.metadata&&v.metadata.prompt){c.append(el('p','Prompt: '+v.metadata.prompt,'muted'));}
    const notes=document.createElement('input');notes.placeholder='Review notes (optional)';notes.value=v.review_notes||'';c.append(notes);
    const act=el('div','','actions');
    const mkBtn=(label,dec,cls)=>{const b=el('button',label,cls);b.onclick=()=>review(v.video_id,dec,notes.value);return b;};
    act.append(mkBtn('Approve','approved','good'),mkBtn('Reject','rejected','bad'),mkBtn('Request revision','revision_requested',''));
    const dl=el('a','Download MP4','badge');dl.href='/api/library/video/'+encodeURIComponent(v.video_id)+'?download=1';act.append(dl);
    c.append(act);g.append(c);
  }
}
async function review(video_id,decision,notes){
  const r=await fetch('/api/library/review',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-PlotRoar-CSRF':csrf},body:JSON.stringify({video_id,decision,notes})});
  if(r.ok)load();else alert('Review failed: '+r.status);
}
load();
</script></main></body></html>"""
)

PROMPT_STUDIO_HTML = (
    """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark"><title>PlotRoar Prompt Studio</title>
<style nonce="{NONCE}">"""
    + _SHARED_CSS
    + """</style></head><body><main>
<header><div class="nav"><a href="/">← Cockpit</a><a href="/library">Video Library</a></div>
<div class="eyebrow">PLOTROAR • PROMPT STUDIO</div><h1>Story &amp; Animation Studio</h1>
<p class="muted">Manual prompts always take priority over autonomous stories. Validated as creative text only.</p>
<div class="badge" id="status">Loading…</div></header>
<section class="card"><h2>Submit Story Prompt</h2>
<form id="pform">
<label>Story / Animation Prompt<textarea name="prompt_text" required minlength="10" maxlength="4000" placeholder="Create a cinematic animated story about..."></textarea></label>
<div class="grid">
<label>Mode<select name="mode"><option value="complete_video">Complete video</option><option value="script_only">Script only</option><option value="storyboard_only">Storyboard only</option></select></label>
<label>Duration (sec)<input type="number" name="duration_s" value="60" min="15" max="180"></label>
<label>Genre<input name="genre" value="suspense"></label>
<label>Style<input name="style" value="cinematic-3d"></label>
<label>Aspect Ratio<select name="aspect_ratio"><option value="9:16">9:16 (Vertical)</option><option value="16:9">16:9 (Widescreen)</option><option value="1:1">1:1 (Square)</option></select></label>
<label>Priority (1-100)<input type="number" name="priority" value="80" min="1" max="100"></label>
<label>Series Mode<select name="series_mode"><option value="single">Single episode</option><option value="multi_part">Multi-part series</option></select></label>
<label>Voice<input name="voice" value="natural"></label>
</div>
<label>Characters<input name="characters" placeholder="Optional character preferences"></label>
<label>Environment<input name="environment" placeholder="Optional setting / lighting"></label>
<div class="actions"><button class="primary" type="submit">Add to Priority Queue</button></div>
<p id="pmsg" role="status" class="muted"></p>
</form></section>
<section class="card"><h2>Prompt Queue</h2><div id="queue" class="grid"></div></section>
<section class="card"><h2>Autonomous Production Settings</h2>
<form id="sform"><div class="grid">
<label><input type="checkbox" name="autonomous_enabled"> Enable autonomous 24/7 generation</label>
<label><input type="checkbox" name="render_paused"> Pause all rendering</label>
<label>Quality<select name="quality"><option value="production">Production (1080×1920)</option><option value="review">Review (360×640)</option></select></label>
<label>Daily Target<input type="number" name="daily_target" min="1" max="24" value="3"></label>
<label>Min Free Disk (GiB)<input type="number" step="0.5" name="min_disk_free_gb" min="10" value="10.5"></label>
<label>Preferred Genres<input name="preferred_genres" value="suspense,mystery,drama"></label>
</div><div class="actions"><button type="submit">Save Settings</button></div><p id="smsg" class="muted"></p></form></section>
<script nonce="{NONCE}">
let csrf='';const $=id=>document.getElementById(id);
function el(t,txt,cls){const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e;}
async function post(body){
  const r=await fetch('/api/prompts',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-PlotRoar-CSRF':csrf},body:JSON.stringify(body)});
  const j=await r.json().catch(()=>({error:'request failed'}));
  return {ok:r.ok,status:r.status,data:j};
}
async function load(){
  const r=await fetch('/api/prompts',{credentials:'same-origin'});
  if(!r.ok){$('status').textContent='Unavailable ('+r.status+')';return;}
  const j=await r.json();csrf=j.csrf;
  const st=j.studio;
  $('status').textContent=j.operator+' · '+st.prompts.length+' prompts · autonomous '+(st.settings.autonomous_enabled?'ON':'OFF');
  const sf=$('sform');
  sf.autonomous_enabled.checked=!!st.settings.autonomous_enabled;
  sf.render_paused.checked=!!st.settings.render_paused;
  sf.quality.value=st.settings.quality;sf.daily_target.value=st.settings.daily_target;
  sf.min_disk_free_gb.value=st.settings.min_disk_free_gb;sf.preferred_genres.value=st.settings.preferred_genres;
  const q=$('queue');q.replaceChildren();
  for(const p of st.prompts){
    const c=el('article','','card');
    c.append(el('div',p.source.toUpperCase()+' · P'+p.priority+' · '+p.state,'badge'));
    c.append(el('p',p.prompt_text));
    c.append(el('small',p.mode+' · '+p.duration_s+'s · '+p.genre+' · '+p.aspect_ratio,'muted'));
    const act=el('div','','actions');
    const b=(lbl,actName,extra)=>{const btn=el('button',lbl);btn.onclick=async()=>{await post({action:actName,prompt_id:p.prompt_id,...(extra||{})});load();};return btn;};
    if(p.state==='queued')act.append(b('Pause','pause'),b('Boost +10','reorder',{priority:Math.min(100,p.priority+10)}),b('Cancel','cancel'));
    if(p.state==='paused')act.append(b('Resume','resume'),b('Cancel','cancel'));
    if(p.state==='failed'||p.state==='canceled')act.append(b('Retry','retry'));
    c.append(act);q.append(c);
  }
}
$('pform').onsubmit=async e=>{
  e.preventDefault();const fd=new FormData(e.target);
  const payload={prompt_text:fd.get('prompt_text'),mode:fd.get('mode'),duration_s:Number(fd.get('duration_s')),genre:fd.get('genre'),style:fd.get('style'),aspect_ratio:fd.get('aspect_ratio'),priority:Number(fd.get('priority')),series_mode:fd.get('series_mode'),voice:fd.get('voice'),characters:fd.get('characters'),environment:fd.get('environment')};
  const res=await post({action:'submit',payload});
  $('pmsg').textContent=res.ok?'Queued '+res.data.prompt.prompt_id:(res.data.error||'Rejected');
  if(res.ok){e.target.reset();load();}
};
$('sform').onsubmit=async e=>{
  e.preventDefault();const f=e.target;
  const res=await post({action:'update_settings',settings:{autonomous_enabled:f.autonomous_enabled.checked,render_paused:f.render_paused.checked,quality:f.quality.value,daily_target:Number(f.daily_target.value),min_disk_free_gb:Number(f.min_disk_free_gb.value),preferred_genres:f.preferred_genres.value}});
  $('smsg').textContent=res.ok?'Saved':(res.data.error||'Rejected');
  if(res.ok)load();
};
load();
</script></main></body></html>"""
)
