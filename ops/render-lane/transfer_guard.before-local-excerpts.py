#!/usr/bin/env python3
import sys,json,pathlib,datetime,fcntl
root=pathlib.Path.home()/"porchlight-render-lane"
p=pathlib.Path(sys.argv[1]).resolve()
allowed=[root/"jobs",root/"blender-smoke"]
if not p.is_file() or not any(p.is_relative_to(a) for a in allowed): raise SystemExit("Not an authorized local render artifact")
if p.suffix.lower() not in {".mp4",".png",".jpg",".json",".zip",".blend"}: raise SystemExit("Unapproved artifact type")
size=p.stat().st_size
if not 0<size<=100_000_000: raise SystemExit("Artifact exceeds per-file transfer cap")
month=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m")
ledger=root/"transfer-budget.json"
with (root/"transfer-budget.lock").open("a") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    d=json.loads(ledger.read_text()) if ledger.exists() else {}
    r=d.get(month,{"reserved_outbound_bytes":0,"reserved_upload_bytes":0,"reserved_requests":0})
    # Migrate initial smoke guard's conservative both-direction ledger.
    if "reserved_bytes_both_directions" in r:
        v=r.pop("reserved_bytes_both_directions")//2
        r["reserved_outbound_bytes"]=v;r["reserved_upload_bytes"]=v
    outbound=r["reserved_outbound_bytes"]+size; upload=r["reserved_upload_bytes"]+size; requests=r["reserved_requests"]+5
    # Budget worst case: no free outbound allowance, all uploaded data retained for a full month,
    # all requests charged at the higher Standard PUT rate; this is deliberately conservative.
    ceiling=outbound/1_000_000_000*.09 + upload/1_000_000_000*.023 + requests*.000005
    if outbound>5_000_000_000 or upload>5_000_000_000 or requests>1000 or ceiling>=.90:
        raise SystemExit("Monthly transfer budget reached")
    r["reserved_outbound_bytes"]=outbound;r["reserved_upload_bytes"]=upload;r["reserved_requests"]=requests;r["estimated_worst_case_usd"]=round(ceiling,6)
    d[month]=r;ledger.write_text(json.dumps(d,indent=2));ledger.chmod(0o600)
    print(json.dumps({"size":size,"month":month,"reservation":r}))
