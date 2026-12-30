"""Restricted owner cockpit projection of the private shot-review ledger."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from . import shot_review
from .controller import require

ACTIONS = {"submit", "approve", "annotate", "request_correction", "reopen"}


def validate_config(value, operators):
    if value is None:
        return None
    require(
        isinstance(value, dict)
        and set(value) == {"enabled", "database", "artifact_root", "owners"}
        and value["enabled"] is True,
        "exact opt-in shot review config required",
    )
    owners = value["owners"]
    require(
        isinstance(owners, list)
        and 0 < len(owners) <= len(operators)
        and all(isinstance(x, str) and x in operators for x in owners)
        and len(set(owners)) == len(owners),
        "shot review requires explicit owner subset of verified operators",
    )
    for key in ("database", "artifact_root"):
        x = value[key]
        require(
            isinstance(x, str)
            and Path(x).is_absolute()
            and str(Path(x)) == x
            and ".." not in Path(x).parts
            and not any(ord(c) < 32 for c in x),
            "exact absolute local path required",
        )
    require(value["database"] != value["artifact_root"], "ledger and artifact root must be distinct")
    return value


def allowed(config, actor):
    return config is not None and actor in config["owners"]


def verify_root(config):
    p = Path(config["artifact_root"])
    require(
        p.resolve(strict=True) == p and p.is_dir() and not p.is_symlink(),
        "private artifact root unavailable",
    )
    st = p.stat()
    require(
        st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o700,
        "private owner-only artifact root required",
    )
    return p


def projection(config):
    s = shot_review.status(config["database"])
    result = {
        "schema": 1,
        "revision": s["revision"],
        "stages": s["stages"],
        "artifact_bytes_verified_on_actions_only": True,
        "publication_authorized": False,
        "render_authorized": False,
    }
    for table, fields in {
        "episodes": ("id", "title", "fps"),
        "sequences": ("id", "episode_id", "first", "last"),
        "shots": ("id", "sequence_id", "first", "last"),
        "versions": (
            "id",
            "shot_id",
            "stage",
            "number",
            "source_sha256",
            "artifact_sha256",
            "state",
            "effective_state",
            "superseded_by",
        ),
        "assets": ("id", "version", "kind", "sha256"),
        "version_deps": ("version_id", "dependency_id"),
        "version_assets": ("version_id", "asset_id", "asset_version"),
        "annotations": (
            "id",
            "version_id",
            "artifact_sha256",
            "frame",
            "severity",
            "note",
            "episode_timecode",
            "shot_relative_frame",
            "revision",
        ),
        "corrections": (
            "id",
            "version_id",
            "artifact_sha256",
            "frame",
            "note",
            "annotation_ids",
            "episode_timecode",
            "shot_relative_frame",
            "revision",
        ),
    }.items():
        result[table] = [{k: r[k] for k in fields} for r in s[table]]
    try:
        verify_root(config)
        result["artifact_root_ready"] = True
    except (OSError, ValueError):
        result["artifact_root_ready"] = False
    result["shot_progress"] = s["shot_progress"]
    result["audit"] = [{k: r[k] for k in ("revision", "action", "observed_at")} for r in s["audit"]]
    require(
        len(result["shots"]) <= 300
        and len(result["versions"]) <= 3000
        and len(json.dumps(result, allow_nan=False).encode()) <= 2 * 1024**2,
        "ledger too large for cockpit; use local CLI",
    )
    return result


def apply(config, actor, request, now=None):
    require(allowed(config, actor), "shot reviewer not authorized")
    require(
        isinstance(request, dict) and request.get("action") in ACTIONS, "unsupported shot review action"
    )
    # No artifact root, filename, source file or arbitrary job action may be
    # supplied by browser. Exact version ID/hash and typed fields are checked
    # inside the local ledger, which rehashes files from the fixed private root.
    root = verify_root(config)
    return shot_review.apply(config["database"], actor, request, root, now=now)


HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark"><title>PlotRoar Shot Review</title><style nonce="{NONCE}">
:root{color-scheme:dark;--bg:#090d15;--panel:#132032;--border:#2c3b50;--text:#f3f6fc;--muted:#adbcd0;--orange:#ffad65;--green:#67e2a4}*{box-sizing:border-box}body{background:var(--bg);color:var(--text);font:16px system-ui;margin:0}main{max-width:1020px;margin:auto;padding:22px;display:grid;gap:18px}h1,h2,h3,p{margin:0 0 10px}h1{font-size:clamp(30px,6vw,48px);letter-spacing:-.04em}h2{font-size:20px}h3{font-size:15px}a{color:var(--orange);display:inline-block;padding:12px 0}.muted,small,label{color:var(--muted)}.eyebrow{color:var(--orange);font-size:12px;letter-spacing:.13em;font-weight:750}.card{border:1px solid var(--border);border-radius:15px;background:var(--panel);padding:16px;min-width:0;overflow-wrap:anywhere}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(225px,1fr));gap:12px}.stages{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:7px}.stage{border:1px solid var(--border);border-radius:10px;padding:10px;min-width:0}.good{color:var(--green)}.warn{color:var(--orange)}.actions{display:flex;flex-wrap:wrap;gap:9px}input,select,textarea,button{font:inherit;color:var(--text);background:#192638;border:1px solid var(--border);border-radius:9px;padding:12px;min-height:44px}select,input,textarea{width:100%;min-width:0}textarea{resize:vertical;min-height:88px}button{cursor:pointer;font-weight:650}button.primary{background:var(--orange);color:#111820;border-color:var(--orange)}button:disabled{opacity:.45;cursor:wait}button:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible{outline:2px solid var(--orange)}label{display:block;margin:8px 0}label input,label select,label textarea{display:block;margin-top:4px}label.check{display:flex;align-items:start;gap:8px}label.check input{width:22px;min-height:22px;margin-top:2px}.hash{font:12px monospace;overflow-wrap:anywhere}.badge{font-size:13px;border:1px solid var(--border);padding:7px 9px;border-radius:20px}ul{padding-left:20px}li{margin:8px 0;overflow-wrap:anywhere}.row{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}[hidden]{display:none!important}@media(max-width:600px){main{padding:14px}.grid{grid-template-columns:1fr}.stages{grid-template-columns:repeat(2,minmax(0,1fr))}.actions button{flex:1;min-width:120px}}
</style></head><body><main><header><a href="/">← Back to production cockpit</a><div class="eyebrow">PLOTROAR • SHOT REVIEW</div><h1>Precision, frame by frame.</h1><p class="muted">Private exact-version review. Open the checked artifact separately in your private player. This panel never serves media, renders, publishes, or changes files.</p><div class="row"><span id="stamp" class="badge">Loading…</span><button id="refresh">Refresh ledger</button></div></header><section class="card"><h2>Choose an episode and shot</h2><div class="grid"><label>Episode<select id="episode"></select></label><label>Shot<select id="shot"></select></label></div><p id="shotinfo" class="muted"></p><div id="stages" class="stages"></div></section><section class="card"><h2>Exact stage version</h2><label>Version<select id="version"></select></label><div id="version-info"></div><div id="action-buttons" class="actions"></div><label class="check" id="confirmrow" hidden><input type="checkbox" id="exact-confirm">I have reviewed this exact artifact version in my private player.</label></section><section id="annotation-section" class="card" hidden><h2>Frame annotation</h2><form id="annotate"><div class="grid"><label>Absolute episode frame<input name="frame" type="number" step="1" required></label><label>Severity<select name="severity"><option>note</option><option>minor</option><option>major</option><option>blocker</option></select></label></div><label>Precise note<textarea name="note" maxlength="1000" required></textarea></label><button class="primary">Save frame annotation</button></form></section><section id="correction-section" class="card" hidden><h2>Targeted correction</h2><form id="correct"><label>Absolute episode frame<input name="frame" type="number" step="1" required></label><label>Correction request<textarea name="note" maxlength="1000" required></textarea></label><div id="annotation-choices"></div><button>Request changes</button></form></section><section id="reopen-section" class="card" hidden><h2>Reopen approved version</h2><form id="reopen"><label>Reason<textarea name="reason" maxlength="1000" required></textarea></label><button>Reopen (invalidates downstream)</button></form></section><section class="card"><h2>Annotations on this version</h2><ul id="annotations"></ul><h2>Correction history</h2><ul id="corrections"></ul></section><section class="card"><h2>Recent review actions</h2><ul id="audit"></ul></section><div id="feedback" role="status" aria-live="polite"></div></main>
<script nonce="{NONCE}">
'use strict';const $=id=>document.getElementById(id);const el=(tag,value,cls)=>{let e=document.createElement(tag);e.textContent=value??'';if(cls)e.className=cls;return e};let data=null,csrf='',busy=false,pending=null;const appendOption=(node,value,label)=>{let o=el('option',label);o.value=value;node.append(o)};const list=(id,rows,fn)=>{let e=$(id);e.replaceChildren();if(!rows.length)e.append(el('li','No records'));for(let r of rows)e.append(el('li',fn(r)))};
const episode=()=>data?.episodes.find(x=>x.id===$('episode').value);const shot=()=>data?.shots.find(x=>x.id===$('shot').value);const version=()=>data?.versions.find(x=>x.id===$('version').value);function options(node,rows,prev,fn){node.replaceChildren();for(let x of rows)appendOption(node,x.id,fn(x));if(rows.some(x=>x.id===prev))node.value=prev}
function renderEpisodes(){let previous=$('episode').value;options($('episode'),data.episodes,previous,x=>x.title+' · '+x.fps+'fps');renderShots()}
function renderShots(){let ep=episode();let seq=new Set(data.sequences.filter(s=>s.episode_id===ep?.id).map(s=>s.id));let previous=$('shot').value;options($('shot'),data.shots.filter(s=>seq.has(s.sequence_id)),previous,s=>s.id+' · frames '+s.first+'–'+s.last);renderVersions()}
function renderVersions(){let s=shot();let prog=data.shot_progress.find(x=>x.shot_id===s?.id);$('shotinfo').textContent=s?('Frames '+s.first+'–'+s.last+' · '+prog.fps+'fps · '+prog.approved_stages+'/7 approved'):'No shot selected';let stages=$('stages');stages.replaceChildren();for(let p of prog?.stages??[]){let c=el('div','','stage');c.append(el('h3',p.stage),el('p',p.state,p.state==='approved'?'good':'warn'));stages.append(c)}let previous=$('version').value;let rows=data.versions.filter(v=>v.shot_id===s?.id).sort((a,b)=>data.stages.indexOf(a.stage)-data.stages.indexOf(b.stage)||b.number-a.number);options($('version'),rows,previous,v=>v.stage+' v'+v.number+' · '+v.effective_state);renderVersion()}
function actionButton(label,action,primary=false){let b=el('button',label,primary?'primary':'');b.type='button';b.addEventListener('click',()=>{let v=version();if(!v)return;if(action==='approve'&&!$('exact-confirm').checked){$('feedback').textContent='Confirm review of this exact artifact first.';return}submit(action,{version_id:v.id,artifact_sha256:v.artifact_sha256})});return b}
function renderVersion(){let v=version(),s=shot(),info=$('version-info'),buttons=$('action-buttons');info.replaceChildren();buttons.replaceChildren();$('exact-confirm').checked=false;$('confirmrow').hidden=true;$('annotate').elements.note.value='';$('correct').elements.note.value='';$('reopen').elements.reason.value='';for(let id of ['annotation-section','correction-section','reopen-section'])$(id).hidden=true;let notes=v?data.annotations.filter(x=>x.version_id===v.id):[];let corrections=v?data.corrections.filter(x=>x.version_id===v.id):[];list('annotations',notes,x=>x.severity+' · frame '+x.frame+' · '+x.episode_timecode+' · '+x.note);list('corrections',corrections,x=>'Frame '+x.frame+' · '+x.episode_timecode+' · '+x.note);if(!v){info.append(el('p','No version available. Register a verified stage artifact in the local pipeline first.','muted'));return}info.append(el('h3',v.id+' · '+v.effective_state),el('p','Exact artifact SHA256','muted'),el('p',v.artifact_sha256,'hash'),el('p','Source SHA256','muted'),el('p',v.source_sha256,'hash'));let dep=data.version_deps.filter(x=>x.version_id===v.id),assets=data.version_assets.filter(x=>x.version_id===v.id);if(dep.length)info.append(el('p','Pinned prior versions · '+dep.map(x=>x.dependency_id).join(', '),'muted'));if(assets.length){info.append(el('p','Pinned assets','muted'));for(let a of assets){let x=data.assets.find(r=>r.id===a.asset_id&&r.version===a.asset_version);info.append(el('p',a.asset_id+' v'+a.asset_version+' · '+(x?.sha256??'Unknown'),'hash'))}}if(!data.artifact_root_ready){info.append(el('p','Private artifact evidence root unavailable; read-only until restored.','warn'));return}if(v.superseded_by){info.append(el('p','Superseded by '+v.superseded_by+' · historical, no writes','warn'));return}if(v.effective_state==='draft')buttons.append(actionButton('Submit exact version','submit'));if(v.state==='in_review'){ $('annotation-section').hidden=false;$('correction-section').hidden=false;if(v.effective_state==='in_review'){let blocked=notes.some(x=>x.severity==='major'||x.severity==='blocker');if(blocked)info.append(el('p','Major/blocker annotation: corrected successor required.','warn'));else{$('confirmrow').hidden=false;buttons.append(actionButton('Approve exact version','approve',true))}}}if(v.state==='approved'){$('reopen-section').hidden=false;$('correction-section').hidden=false}if(v.effective_state==='stale_dependency')info.append(el('p','Upstream approval changed; create an exact corrected successor through the local pipeline.','warn'));for(let id of ['annotate','correct']){let f=$(id).elements.frame;f.min=s.first;f.max=s.last;f.value=s.first}let choices=$('annotation-choices');choices.replaceChildren();for(let n of notes){let l=el('label','','check');let c=document.createElement('input');c.type='checkbox';c.name='annotation_ids';c.value=n.id;l.append(c,el('span','Link '+n.severity+' frame '+n.frame+' · '+n.note));choices.append(l)}}
function lock(v){busy=v;document.querySelectorAll('button,select,input,textarea').forEach(b=>b.disabled=v)}async function refresh(){if(busy)return;try{let r=await fetch('/api/shot-review',{cache:'no-store',credentials:'same-origin'});if(!r.ok)throw Error('Shot ledger unavailable');let j=await r.json();data=j.review;csrf=j.csrf;$('stamp').textContent='Revision '+data.revision+' · '+j.operator;renderEpisodes();list('audit',data.audit,x=>'#'+x.revision+' · '+x.action+' · '+new Date(x.observed_at*1000).toLocaleString())}catch(e){data=null;$('stamp').textContent='Review unavailable';$('feedback').textContent=e.message}}
async function submit(action,payload){if(busy||!data)return;if(pending){$('feedback').textContent='Earlier request unresolved; retry exact request before making another.';return}pending={request_id:crypto.randomUUID(),revision:data.revision,action,payload};await sendPending()}
async function sendPending(){if(!pending||busy)return;lock(true);try{let r=await fetch('/api/shot-review',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-PlotRoar-CSRF':csrf},body:JSON.stringify(pending)});let j=await r.json();if(!r.ok){if(r.status===409||r.status===400){pending=null;throw Error(j.error||'Request rejected')}throw Error('Request outcome unknown; retry same ID')} $('feedback').textContent='Saved · '+(j.state??j.version_id??'review action')+' · revision '+j.revision;pending=null}catch(e){$('feedback').textContent=e.message;if(pending){let b=el('button','Retry exact request');b.addEventListener('click',sendPending);$('feedback').append(' ',b)}}finally{lock(false);await refresh()}}
$('episode').addEventListener('change',renderShots);$('shot').addEventListener('change',renderVersions);$('version').addEventListener('change',renderVersion);$('refresh').addEventListener('click',refresh);$('annotate').addEventListener('submit',e=>{e.preventDefault();let v=version(),f=new FormData(e.target);if(v)submit('annotate',{version_id:v.id,artifact_sha256:v.artifact_sha256,frame:Number(f.get('frame')),severity:f.get('severity'),note:f.get('note')})});$('correct').addEventListener('submit',e=>{e.preventDefault();let v=version(),f=new FormData(e.target);if(v)submit('request_correction',{version_id:v.id,artifact_sha256:v.artifact_sha256,frame:Number(f.get('frame')),note:f.get('note'),annotation_ids:f.getAll('annotation_ids')})});$('reopen').addEventListener('submit',e=>{e.preventDefault();let v=version(),f=new FormData(e.target);if(v&&confirm('Reopen '+v.id+' and invalidate downstream approvals?'))submit('reopen',{version_id:v.id,artifact_sha256:v.artifact_sha256,reason:f.get('reason')})});refresh();
</script></body></html>"""
