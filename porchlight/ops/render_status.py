"""Read-only, bounded worker and frame status collection (standard library)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

STATUS_KEYS = (
    "job_id",
    "state",
    "frame_start",
    "frame_end",
    "frames_present",
    "started_at",
    "finished_at",
    "input_sha256",
    "manifest_sha256",
)


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def memory():
    stats = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, value = line.split(":", 1)
        if name in {"MemTotal", "MemAvailable", "SwapTotal", "SwapFree"}:
            stats[name] = int(value.strip().split()[0]) * 1024
    return stats


def cpu_usage():
    def sample():
        line = Path("/proc/stat").read_text().splitlines()[0]
        seq = list(map(int, line.split()[1:]))
        return sum(seq[:8]), seq[3] + seq[4]

    total, idle = sample()
    time.sleep(0.2)
    total2, idle2 = sample()
    return round(100 * (1 - (idle2 - idle) / max(1, total2 - total)), 1)


def sensor():
    values = []
    for h in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            name = (h / "name").read_text().strip()
            if name in {"ps4_fan", "k10temp", "amdgpu", "coretemp"}:
                values.append({"name": name, "c": int((h / "temp1_input").read_text()) / 1000})
        except (OSError, ValueError):
            continue
    return values


def gpu_memory():
    for p in Path("/sys/class/drm").glob("card*/device"):
        try:
            return {
                "vram_total_bytes": int((p / "mem_info_vram_total").read_text()),
                "vram_used_bytes": int((p / "mem_info_vram_used").read_text()),
            }
        except (OSError, ValueError):
            continue
    return None


def snapshot(root: Path, worker: str, limit=80):
    # Refuse to invent availability when the expected workspace is absent.
    if not root.is_dir():
        raise ValueError("worker job root unavailable")
    entries = []
    for path in root.glob("*/frames-*/status.json"):
        try:
            if path.is_symlink() or path.stat().st_size > 8 * 1024 * 1024:
                continue
            s = json.loads(path.read_text())
            entry = {k: s.get(k) for k in STATUS_KEYS}
            entry["chunk"] = path.parent.name
            entry["modified_at"] = dt.datetime.fromtimestamp(
                path.stat().st_mtime, dt.timezone.utc
            ).isoformat()
            entries.append(entry)
        except (OSError, ValueError, TypeError):
            continue
    entries.sort(key=lambda e: (e["modified_at"], str(e["job_id"])), reverse=True)
    disk = shutil.disk_usage(root)
    extra = {}
    if worker == "dell":
        readings = []
        try:
            for h in Path("/sys/class/hwmon").glob("hwmon*"):
                if (h / "name").read_text().strip() == "coretemp":
                    for f in h.glob("temp*_input"):
                        readings.append({"name": "coretemp", "c": int(f.read_text()) / 1000})
        except (OSError, ValueError):
            readings = []
        try:
            on_ac = Path("/sys/class/power_supply/AC/online").read_text().strip() == "1"
        except OSError:
            on_ac = False
        extra = {"temperature": readings, "on_ac": on_ac}
    return {
        "worker": worker,
        "checked_at": utc_now(),
        "online": True,
        "cpu_cores": os.cpu_count(),
        "cpu_percent": cpu_usage(),
        "memory": memory(),
        "temperature": sensor(),
        "gpu": gpu_memory(),
        "disk": {"total": disk.total, "used": disk.used, "free": disk.free},
        "count": len(entries),
        "validated_chunks": sum(e["state"] == "validated" for e in entries),
        "recent_chunks": entries[:limit],
        "active_chunks": [e for e in entries if e["state"] in {"rendering", "validating"}][:10],
        **extra,
    }


def load_snapshot(path: Path):
    try:
        data = json.loads(path.read_text())
        if data.get("schema") != 1:
            return {"state": "invalid"}
        return data
    except (FileNotFoundError, OSError, ValueError):
        return {"state": "unavailable"}


def collect(
    vps_root: Path,
    output: Path,
    remote_args: list[str] | None = None,
    dell_args: list[str] | None = None,
):
    result = {"schema": 1, "checked_at": utc_now(), "nodes": []}
    result["nodes"].append(snapshot(vps_root, "vps"))
    for worker, args in (("ps4", remote_args), ("dell", dell_args)):
        if not args:
            continue
        try:
            raw = subprocess.run(args, capture_output=True, text=True, check=True, timeout=20).stdout
            data = json.loads(raw)
            if data.get("worker") != worker or data.get("online") is not True:
                raise ValueError("unexpected response")
            result["nodes"].append(data)
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            result["nodes"].append(
                {"worker": worker, "checked_at": utc_now(), "online": False, "state": "unreachable"}
            )
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, indent=2) + "\n")
    os.chmod(tmp, 0o644)
    tmp.replace(output)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["snapshot", "collect"])
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--worker", choices=["vps", "ps4", "dell"], default="vps")
    p.add_argument("--output", type=Path)
    p.add_argument("--remote-argv-json", type=Path)
    p.add_argument("--dell-dispatcher-config", type=Path)
    a = p.parse_args()
    if a.action == "snapshot":
        data = snapshot(a.root, a.worker)
    else:
        if a.output is None:
            p.error("--output required for collect")
        remote = json.loads(a.remote_argv_json.read_text()) if a.remote_argv_json else None
        if remote and (not isinstance(remote, list) or not all(isinstance(v, str) for v in remote)):
            p.error("remote argv must be a list of strings")
        dell_args = None
        if a.dell_dispatcher_config:
            import shlex

            from .dispatcher import config_load, dell_ssh_argv

            cfg = config_load(a.dell_dispatcher_config)
            if "dell" not in cfg["workers"]:
                p.error("Dell is not configured in dispatcher config")
            dell_args = [
                *dell_ssh_argv(cfg["dell_ssh"]),
                shlex.join(
                    [
                        "/usr/bin/env",
                        "PYTHONPATH=" + cfg["workers"]["dell"]["runtime"]["source"],
                        "PYTHONDONTWRITEBYTECODE=1",
                        "/usr/bin/python3",
                        "-B",
                        "-m",
                        "porchlight.ops.render_status",
                        "snapshot",
                        "--root",
                        cfg["workers"]["dell"]["runtime"]["jobs_root"],
                        "--worker",
                        "dell",
                    ]
                ),
            ]
        data = collect(a.root, a.output, remote, dell_args)
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
