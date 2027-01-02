"""Configured Dell worker identity and conservative guard profile.

The Dell remains opt-in through private dispatcher configuration and the operator
control gate. This module has no network or process side effects.
"""

import math
from types import MappingProxyType

GIB = 1024**3
NAME = "dell"
BLENDER_VERSION = "4.3.2"
RUNTIME_KEYS = {"blender", "python_deps", "source", "jobs_root"}
WORKER_EXECUTABLE = "/usr/local/bin/plotroar-render-worker"

GUARDS = MappingProxyType(
    {
        "sensor": "coretemp",
        "max_cores": 2,
        "throttled_cores": 1,
        "throttle_c": 65.0,
        "pause_c": 68.0,
        "resume_c": 64.0,
        "hard_limit_c": 70.0,
        "min_free_bytes": int(10.5 * GIB),
        "require_ac": True,
        "sample_seconds": 0.25,
        "frame_cooldown_seconds": 0.5,
        "chunk_frames": 120,
    }
)


def _finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def start_problem(temperatures, free_bytes, on_ac, min_disk_free_bytes=0):
    """Return a refusal reason unless a new Dell chunk may start safely."""
    if not temperatures or any(
        not _finite(t) or not -30 <= t <= 180 for t in temperatures
    ):
        return "dell_temperature_unknown"
    if max(temperatures) > GUARDS["resume_c"]:
        return "dell_thermal_gate"
    required = max(GUARDS["min_free_bytes"], min_disk_free_bytes)
    if type(free_bytes) is not int or free_bytes < required:
        return "dell_disk_unknown_or_below_floor"
    if on_ac is not True:
        return "dell_ac_power_required"
    return None


def probe_source(worker):
    """Return the read-only probe for the configured Dell worker."""
    return r"""
import json,os,socket,shutil,time
from pathlib import Path
engines=[]
for p in Path('/proc').glob('[0-9]*/comm'):
 try:
  n=p.read_text().strip().lower()
  if n in ('blender','ffmpeg','ffprobe'):engines.append(n)
 except OSError:pass
temps=[]
try:
 for h in Path('/sys/class/hwmon').glob('hwmon*'):
  if (h/'name').read_text().strip()=='coretemp':
   for f in h.glob('temp*_input'):
    temps.append(int(f.read_text())/1000)
 temperature=max(temps) if temps else None
except (OSError,ValueError):
 temperature=None
try:
 on_ac=Path('/sys/class/power_supply/AC/online').read_text().strip()=='1'
except OSError:
 on_ac=False
try:
 free=shutil.disk_usage(%r).free
except OSError:
 free=None
blender=Path(%r)
print(json.dumps({'host':socket.gethostname(),'observed_at':time.time(),
 'engines_active':engines,'temperature_c':temperature,'free_bytes':free,'on_ac':on_ac,
 'blender_present':blender.is_file() and os.access(blender,os.X_OK),
 'ffmpeg_present':bool(shutil.which('ffmpeg')),'ffprobe_present':bool(shutil.which('ffprobe'))}))
""" % (worker["prefix"], worker["runtime"]["blender"])


def split_chunks(first, last, workers=("vps", "ps4", "dell")):
    """Create disjoint inclusive native-manifest segments for a new job."""
    if type(first) is not int or type(last) is not int or not 1 <= first <= last <= 9999:
        raise ValueError("native frame range must be within 1..9999")
    workers = list(workers)
    if (
        not workers
        or len(set(workers)) != len(workers)
        or any(w not in ("vps", "ps4", "dell") for w in workers)
    ):
        raise ValueError("invalid workers")
    segments = []
    for i, start in enumerate(range(first, last + 1, GUARDS["chunk_frames"])):
        segments.append(
            {
                "worker": workers[i % len(workers)],
                "start": start,
                "end": min(last, start + GUARDS["chunk_frames"] - 1),
            }
        )
    return segments
