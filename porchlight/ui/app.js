"use strict";
const el = id => document.getElementById(id);
const nodes = (element, children) => element.replaceChildren(...children);
const item = (tag, text, cls) => {
  const v = document.createElement(tag);
  v.textContent = text;
  if (cls) v.className = cls;
  return v;
};
let db, id, data, selectedState, timer, noteTimer, channel, initialized=false;
const route = tail => "/api/jobs/"+id+tail;

async function api(url, body) {
  const options = body === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json","X-Review":db.csrf}, body:JSON.stringify(body)};
  const r = await fetch(url,options);
  const result = await r.json();
  if (!r.ok) throw Error(typeof result.detail==="string" ? result.detail : "Check the required fields and time.");
  return result;
}
function toast(text) {
  el("message").hidden = false;
  el("message").textContent = text;
  clearTimeout(noteTimer);
  noteTimer=setTimeout(()=>{el("message").hidden=true;},7000);
}
window.addEventListener("unhandledrejection", e=>toast(e.reason.message));
function tab(name) {
  document.querySelectorAll("[data-tab]").forEach(b=>{
    const active=b.dataset.tab===name;
    b.classList.toggle("active",active);
    el(b.dataset.tab).hidden=!active;
  });
}
document.querySelectorAll("[data-tab]").forEach(b=>b.onclick=()=>tab(b.dataset.tab));

async function refresh(chosen) {
  clearTimeout(timer);
  db=await api("/api");
  el("series").textContent=db.series;
  el("mode").textContent=db.live ? "YouTube enabled" : "Dry run";
  if(!initialized){
    for(const [key,value] of Object.entries({style:db.style,...db.notes})){
      if(el("direction").elements[key])el("direction").elements[key].value=value;
    }
    initialized=true;
  }
  const jid=chosen||id||db.jobs[0]?.id;
  nodes(el("jobs"),db.jobs.map(job=>{
    const b=item("button",job.slug.replaceAll("-"," "),"job"+(job.id===jid?" selected":""));
    b.append(item("small",job.status+" · "+job.step));
    b.onclick=()=>refresh(job.id);
    return b;
  }));
  if (!jid) return;
  const row=db.jobs.find(j=>j.id===jid);
  const key=[jid,row.status,row.stage].join("-");
  if(row.render)el("wait").textContent="Rendering frame "+row.render.done+" of "+row.render.total;
  if(key!==selectedState) {
    const detail=await api("/api/jobs/"+jid);
    if(id!==jid)tab("story");
    id=jid; data=detail; selectedState=key;
    display(row);
  }
  if(db.jobs.some(j=>["working","queued","retry"].includes(j.status))) timer=setTimeout(refresh,3500);
}
function display(row) {
  el("empty").hidden=true; el("episode").hidden=false;
  el("title").textContent=data.script?.title||row.slug;
  el("state").textContent=row.status==="review"?"In review":row.status;
  el("stats").textContent=[data.quality?data.quality.duration.toFixed(1)+" s":"",row.elapsed.toFixed(1)+" s work","$"+row.usd.toFixed(3)].filter(Boolean).join(" · ");
  const ready=!!data.quality;
  el("video").hidden=!ready; el("wait").hidden=ready;
  const player=el("video");
  player.pause();
  player.onerror=null;
  player.removeAttribute("poster");
  player.removeAttribute("src");
  if (ready) {
    const root="/media/"+id+"/";
    player.poster=root+"poster.jpg";
    const formats=player.canPlayType('video/mp4; codecs="avc1.640028,mp4a.40.2"') ?
      ["short.mp4","preview.webm"] : ["preview.webm","short.mp4"];
    const load=()=>{
      if (!formats.length) {
        toast("Preview unavailable. Download short.mp4 in Story to review the video.");
        return;
      }
      const file=formats.shift();
      player.src=root+file;
      el("previewNote").hidden=file!=="preview.webm";
    };
    player.onerror=load;
    load();
  } else {
    el("previewNote").hidden=true;
    player.load();
    el("wait").textContent=row.step+" · "+row.status+" "+row.error;
  }
  const checks=el("checks");
  checks.replaceChildren();
  if (data.quality) {
    const q=data.quality;
    const testList=Object.entries(q.checks);
    checks.append(item("strong",testList.filter(([,v])=>v).length+" / "+testList.length+" technical checks passed",q.passed?"pass":""));
    checks.append(item("div",q.lufs+" LUFS  ·  "+q.true_peak+" dBTP  ·  "+q.hook_seconds.toFixed(2)+" s hook","time"));
    if(q.motion_audit) {
      const m=q.motion_audit;
      checks.append(item("strong","Motion engine: grounded acting","pass"));
      checks.append(item("div",m.sampled_frames+" frames · "+m.projected_points+" projected focus points · "+m.unsafe_frames+" unsafe frames","time"));
      checks.append(item("div",m.stance_samples+" planted stance samples · max error "+(1000*m.max_contact_error_m).toFixed(2)+" mm","time"));
      if (m.grip_samples !== undefined) checks.append(item("div",m.grip_samples+" locked grip samples · max error "+(1000*m.max_grip_error_m).toFixed(2)+" mm","time"));
      checks.append(item("p","Projected focus and mathematical contact checks; review actual acting and mobile player overlays."));
    }
    for(const [test,ok] of testList)if(!ok)checks.append(item("p","Review "+test));
  }
  if(row.status==="failed") {
    const b=item("button","Retry failed stage");
    b.onclick=async()=>{await api(route("/resume"),{});await refresh();};
    checks.append(item("p",row.error),b);
  }
  nodes(el("lines"),(data.board?.scenes||data.script?.beats||[]).map((sc,i)=>{
    const b=item("button","","beat");
    b.disabled=!ready;
    b.append(item("span",sc.start===undefined?"#"+(i+1):sc.start.toFixed(1)+"s","stamp"));
    const detail=item("span",sc.line);
    detail.append(item("small",(sc.direction||sc.shot)+(sc.motion_action?" · Acting: "+sc.motion_action+" ×"+sc.motion_intensity:"")));
    b.append(detail);
    b.onclick=()=>{el("video").currentTime=sc.start;el("video").play();};
    return b;
  }));
  el("sources").replaceChildren();
  for (const line of data.research?.continuity||[])el("sources").append(item("p",line));
  for (const source of data.research?.sources||[]) {
    const a=item("a",new URL(source.url).hostname);
    a.href=source.url;a.target="_blank";a.rel="noopener noreferrer";
    el("sources").append(a,item("p",source.note));
  }
  nodes(el("downloads"),(ready?["short.mp4","words.srt","board.json","research.json","quality.json","costs.json"]:[]).map(file=>{
    const a=item("a",file);a.href="/media/"+id+"/"+file;a.download=file;return a;
  }));
  el("report").replaceChildren();
  el("watch").disabled=!(db.live && row.status==="uploaded");
  const show=!!data.draft;
  el("release").hidden=!show;el("blocked").hidden=show;
  if(!show){
    el("blocked").textContent=row.status==="uploaded"?"Upload complete. Check visibility and processing in YouTube Studio.":"Complete the quality checks before review.";
    return;
  }
  el("response").textContent="";
  const f=el("release");
  f.reset();
  const d=data.draft;
  for(const k of ["title","description","visibility"])f.elements[k].value=d[k];
  for(const k of ["synthetic","made_for_kids"])f.elements[k].value=d[k]===null?"":d[k]?"yes":"no";
  if(d.publish_at){
    const date=new Date(d.publish_at);
    f.elements.publish_at.value=new Date(+date-date.getTimezoneOffset()*60000).toISOString().slice(0,16);
  }
  f.elements.visibility.onchange=()=>{
    const scheduled=f.elements.visibility.value==="scheduled";
    el("schedule").hidden=!scheduled;f.elements.publish_at.required=scheduled;
  };
  f.elements.visibility.onchange();
  el("notice").textContent=db.notice;
  channel=null;
  el("upload").hidden=true;
  el("channel").textContent="Offline simulation only. No upload will be sent.";
  if(db.live) {
    const b=item("button","Verify YouTube channel");b.type="button";
    b.onclick=async()=>{
      channel=await api("/api/channel",{});
      el("channel").textContent="YouTube · "+channel.name+" ("+channel.id+")";
      el("upload").hidden=false;
      f.elements.confirm.checked=false;
    };
    nodes(el("channel"),[b]);
  }
}
el("release").oninput=e=>{
  if(e.target.name!=="confirm")el("release").elements.confirm.checked=false;
};
el("release").onsubmit=async e=>{
  e.preventDefault();
  const live=e.submitter===el("upload");
  const f=e.currentTarget.elements;
  if(live&&(!channel||!db.live))return;
  const body={title:f.title.value,description:f.description.value,visibility:f.visibility.value,
    publish_at:f.visibility.value==="scheduled"?new Date(f.publish_at.value).toISOString():null,
    made_for_kids:f.made_for_kids.value==="yes",synthetic:f.synthetic.value==="yes",confirm:f.confirm.checked,
    channel:channel?.id||"offline",digest:data.draft.digest};
  const target=route(live?"/upload":"/simulate");
  if(live&&!window.confirm("Upload this video to "+channel.name+"? Visibility: "+body.visibility+" "+(body.publish_at||"")))return;
  el("simulate").disabled=el("upload").disabled=true;
  try{
    const result=await api(target,body);
    el("response").textContent=JSON.stringify(result,null,2);
    if(live){toast("Upload received by YouTube");await refresh();}
    else toast("Dry run passed. Nothing was sent.");
  }finally{
    el("simulate").disabled=el("upload").disabled=false;
  }
};
el("queue").onclick=async()=>{
  const next=await api("/api/jobs",{});await refresh(next.job);
};
el("direction").onsubmit=async e=>{
  e.preventDefault();
  await api("/api/notes",Object.fromEntries(new FormData(e.currentTarget)));
  toast("Saved for the next episode.");
};
el("watch").onclick=async()=>{
  const report=await api(route("/analytics"),{});
  const out=el("report");
  out.replaceChildren(item("p",report.period));
  for(const v of [report.summary,report.retention]){
    const details=item("details","");
    details.append(item("summary",v.columns.join(", ")||"Data pending"));
    const lines=v.rows.map(r=>r.join(" · "));
    details.append(item("pre",lines.join("\n")||"Waiting for YouTube data"));
    out.append(details);
  }
};
refresh();
