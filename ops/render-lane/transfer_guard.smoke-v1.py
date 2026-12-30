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
    r=d.get(month,{"reserved_bytes_both_directions":0,"reserved_requests":0})
    if r["reserved_bytes_both_directions"]+2*size>2_000_000_000 or r["reserved_requests"]+5>200:
        raise SystemExit("Monthly transfer budget reached")
    r["reserved_bytes_both_directions"]+=2*size;r["reserved_requests"]+=5
    d[month]=r;ledger.write_text(json.dumps(d,indent=2));ledger.chmod(0o600)
    print(json.dumps({"size":size,"month":month,"reservation":r}))
