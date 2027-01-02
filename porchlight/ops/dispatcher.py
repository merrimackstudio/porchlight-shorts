"""Private PlotRoar dispatcher. Observe by default; explicit enable required.

Runs only the installed native worker against pre-staged paths. No AWS billing
API calls, public services, credential copying, or publisher integration.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import math
import os
import pwd
import re
import shlex
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tarfile
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path, PurePosixPath

from . import dell
from .control import claim_gate, process_identity, state_binding, write_gate_status
from .control import read_state as read_control_state
from .controller import (
    Controller,
    ControllerError,
    content_sha,
    dispatch_argv,
    file_sha,
    require,
    validate_capabilities,
    validate_manifest,
)

SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
SHA = re.compile(r"^[a-f0-9]{64}$")
CREDIT_SOURCE = "aws_cloudwatch_cpu_credit_balance"
RECEIPT_LIMIT = 2 * 1024 * 1024
PROBE = r"""
import json,os,socket,shutil,time
from pathlib import Path
engines=[]
for p in Path('/proc').glob('[0-9]*/comm'):
 try:
  n=p.read_text().strip().lower()
  if n in ('blender','ffmpeg','ffprobe'):engines.append(n)
 except OSError:pass
temps=[]
for p in Path('/sys/class/hwmon').glob('hwmon*'):
 try:
  if (p/'name').read_text().strip() in ('ps4_fan','k10temp','amdgpu','coretemp'):
   temps.append(int((p/'temp1_input').read_text())/1000)
 except (OSError,ValueError):pass
print(json.dumps({'host':socket.gethostname(),'observed_at':time.time(),
 'engines_active':engines,'temperature_c':max(temps) if temps else None,
 'blender_present':bool(shutil.which('blender')),
 'ffmpeg_present':bool(shutil.which('ffmpeg')),'ffprobe_present':bool(shutil.which('ffprobe'))}))
"""
VERIFY_STAGE = r"""
import pathlib,hashlib,json,sys
prefix=pathlib.Path(sys.argv[1]).resolve(strict=True)
manifest,blend,root=map(pathlib.Path,sys.argv[2:5])
for q in (manifest,blend,root):
 if q.is_symlink() or (prefix not in q.resolve().parents and q.resolve()!=prefix):sys.exit(3)
if not manifest.is_file() or manifest.stat().st_size>1048576 or not blend.is_file():sys.exit(4)
with manifest.open() as f:m=json.load(f)
h=hashlib.sha256()
with blend.open('rb') as f:
 for b in iter(lambda:f.read(1048576),b''):h.update(b)
print(json.dumps({'manifest_sha256':hashlib.sha256(json.dumps(m,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest(),
 'input_sha256':h.hexdigest()}))
"""
READ_RECEIPT = r"""
import pathlib,sys
p=pathlib.Path(sys.argv[1]); lim=int(sys.argv[2])
if p.is_symlink() or not p.is_file() or p.stat().st_size>lim:sys.exit(3)
with p.open('rb') as f:
 b=f.read(lim+1)
 if len(b)>lim:sys.exit(3)
 sys.stdout.buffer.write(b)
"""
REMOTE_TAR = r"""
import json,pathlib,re,sys,tarfile
p=pathlib.Path(sys.argv[1]); entries=json.loads(sys.argv[2]); maxb=int(sys.argv[3])
if not p.is_dir() or p.is_symlink():sys.exit(5)
seen=set(); total=0
for e in entries:
 n=e['name']; expected=e['bytes']
 if not re.fullmatch(r'frame_[0-9]{4}\.png',n) or n in seen:sys.exit(6)
 seen.add(n); q=p/n
 if q.is_symlink() or not q.is_file() or q.stat().st_size != expected:sys.exit(7)
 total+=expected
if total>maxb:sys.exit(8)
with tarfile.open(fileobj=sys.stdout.buffer,mode='w|') as t:
 for e in entries:
  q=p/e['name']; t.add(q,arcname=e['name'],recursive=False)
"""


def timestamp(value):
    if type(value) in (int, float) and math.isfinite(value):
        return float(value)
    require(isinstance(value, str), "invalid timestamp")
    v = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(v.tzinfo is not None, "timezone required")
    return v.timestamp()


def fresh(value, now, max_age):
    return -5 <= now - timestamp(value) <= max_age


def read_small(path, limit=RECEIPT_LIMIT):
    path = Path(path)
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= limit,
        "missing, symlinked, or oversized JSON file",
    )
    with path.open("rb") as f:
        b = f.read(limit + 1)
    require(len(b) <= limit, "oversized JSON")
    return json.loads(b)


def write_atomic(path, value):
    path = Path(path)
    temp = path.with_name("." + path.name + "." + uuid.uuid4().hex)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(value, f, sort_keys=True, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
        parent_fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    finally:
        if temp.exists():
            temp.unlink()


def private_dir(path, create=False):
    path = Path(path)
    if create:
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
    require(path.is_dir() and not path.is_symlink(), "private directory not available")
    require(stat.S_IMODE(path.stat().st_mode) & 0o077 == 0, "directory must be private (0700)")
    return path


def abs_path(value, prefix=None, suffix=None):
    require(
        isinstance(value, str)
        and value.startswith("/")
        and not any(ord(c) < 32 or ord(c) == 127 for c in value),
        "absolute safe path required",
    )
    p = PurePosixPath(value)
    require(".." not in p.parts and "//" not in value, "path traversal forbidden")
    if prefix:
        parent = PurePosixPath(prefix)
        require(parent in p.parents or p == parent, "staged path outside fixed worker prefix")
    if suffix:
        require(value.lower().endswith(suffix), "unexpected staged file suffix")
    return str(p)


def validate_ssh(c):
    require(
        isinstance(c, dict) and set(c) == {"host", "port", "user", "identity_file", "known_hosts_file"},
        "PS4 SSH config keys mismatch",
    )
    require(c["host"] == "127.0.0.1", "PS4 transport must be strict IPv4 loopback")
    require(type(c["port"]) is int and 1 <= c["port"] <= 65535, "invalid local SSH port")
    require(
        isinstance(c["user"], str)
        and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", c["user"])
        and c["user"] != "root",
        "invalid PS4 SSH user",
    )
    abs_path(c["identity_file"])
    abs_path(c["known_hosts_file"])
    return c


def validate_dell_ssh(c):
    require(
        isinstance(c, dict) and set(c) == {"host", "port", "user", "identity_file", "known_hosts_file"},
        "Dell SSH config keys mismatch",
    )
    host = c["host"]
    labels = host.split(".") if isinstance(host, str) else []
    require(
        isinstance(host, str)
        and len(host) <= 253
        and len(labels) >= 3
        and labels[-2:] == ["ts", "net"]
        and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels),
        "invalid configured Dell Tailscale host",
    )
    require(type(c["port"]) is int and 1 <= c["port"] <= 65535, "invalid Dell SSH port")
    require(
        isinstance(c["user"], str)
        and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", c["user"])
        and c["user"] != "root",
        "invalid Dell SSH user",
    )
    abs_path(c["identity_file"])
    abs_path(c["known_hosts_file"])
    return c


def dell_ssh_argv(c):
    c = validate_dell_ssh(c)
    argv = _ssh_options(c)
    return [
        *argv[:-1],
        "-F",
        "/dev/null",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "UpdateHostKeys=no",
        "-o",
        "PasswordAuthentication=no",
        "-o",
        "KbdInteractiveAuthentication=no",
        argv[-1],
    ]


def ssh_argv(c):
    c = validate_ssh(c)
    return _ssh_options(c)


def _ssh_options(c):
    return [
        "/usr/bin/ssh",
        "-p",
        str(c["port"]),
        "-i",
        c["identity_file"],
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "UserKnownHostsFile=" + c["known_hosts_file"],
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=2",
        c["user"] + "@" + c["host"],
    ]


def config_load(path):
    cfg = read_small(path)
    require(
        stat.S_IMODE(Path(path).stat().st_mode) & 0o077 == 0, "dispatcher config must be private (0600)"
    )
    return validate_config(cfg)


def validate_config(cfg):
    require(
        isinstance(cfg, dict) and cfg.get("schema") == 1 and type(cfg.get("enabled")) is bool,
        "invalid dispatcher schema",
    )
    expected = {
        "schema",
        "enabled",
        "database",
        "state_dir",
        "artifact_dir",
        "status_snapshot",
        "credit_sample",
        "workers",
        "jobs",
        "max_transfer_bytes",
        "min_disk_free_bytes",
        "ps4_ssh",
        "snapshot_max_age",
        "credit_max_age",
        "interval_seconds",
        "lease_ttl",
        "max_runtime_seconds",
    }
    require(
        set(cfg) == expected or set(cfg) == expected | {"dell_ssh"},
        "dispatcher config keys mismatch",
    )
    for k in ("database", "state_dir", "artifact_dir", "status_snapshot", "credit_sample"):
        abs_path(cfg[k])
    for k, low, high in (
        ("max_transfer_bytes", 1024, 8 * 1024**3),
        ("min_disk_free_bytes", 0, 100 * 1024**3),
        ("snapshot_max_age", 10, 600),
        ("credit_max_age", 10, 3600),
        ("interval_seconds", 2, 60),
        ("lease_ttl", 30, 3600),
        ("max_runtime_seconds", 60, 86400),
    ):
        require(type(cfg[k]) is int and low <= cfg[k] <= high, f"invalid {k}")
    require(
        cfg["lease_ttl"] >= max(180, cfg["interval_seconds"] * 4 + 20),
        "lease TTL too short for native preflight",
    )
    require(
        isinstance(cfg["workers"], dict)
        and cfg["workers"]
        and set(cfg["workers"]) <= {"ps4", "vps", "dell"},
        "only fixed PS4, VPS and Dell transports supported",
    )
    for name, w in cfg["workers"].items():
        keys = {"prefix", "host", "blender_versions", "engines", "min_credit_headroom"}
        if name == "vps":
            keys.add("run_as")
        if name == "dell":
            keys.add("runtime")
        require(isinstance(w, dict) and set(w) == keys, "bad worker config")
        if name == "vps":
            require(
                isinstance(w["run_as"], str)
                and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", w["run_as"])
                and w["run_as"] != "root",
                "VPS must specify non-root native render user",
            )
        abs_path(w["prefix"])
        require(
            isinstance(w["host"], str) and SAFE.fullmatch(w["host"]), "invalid expected worker hostname"
        )
        if name == "ps4":
            require(w["host"] == "plotroar-ps4", "PS4 hostname must be plotroar-ps4")
        if name == "dell":
            other_hosts = {
                other.get("host")
                for key, other in cfg["workers"].items()
                if key != "dell" and isinstance(other, dict)
            }
            require(w["host"] not in other_hosts, "Dell hostname must differ from other workers")
            runtime = w["runtime"]
            require(
                isinstance(runtime, dict) and set(runtime) == dell.RUNTIME_KEYS,
                "Dell runtime config keys mismatch",
            )
            for value in [w["prefix"], *runtime.values()]:
                abs_path(value, w["prefix"])
                require(
                    "<" not in value and ">" not in value,
                    "replace Dell runtime placeholders before use",
                )
            require(":" not in runtime["python_deps"], "invalid Dell Python dependency path")
            require(
                w["blender_versions"] == [dell.BLENDER_VERSION],
                "Dell must use its existing Blender 4.3.2 runtime",
            )
        require(w["prefix"] != "/", "worker prefix cannot be /")
        # Reuse controller capability schema validation; actual telemetry arrives later.
        validate_capabilities(
            name,
            {
                "blender_versions": w["blender_versions"],
                "engines": w["engines"],
                "ready": False,
                "requires_temperature": name in ("ps4", "dell"),
                "temperature_c": None,
                "max_start_temperature_c": start_temperature_limit(name),
                "budget_mode": "local" if name in ("ps4", "dell") else "credits",
                "credit_remaining": None,
                "min_credit_headroom": w["min_credit_headroom"],
            },
        )
    if "ps4" in cfg["workers"]:
        validate_ssh(cfg["ps4_ssh"])
    else:
        require(cfg["ps4_ssh"] is None, "unused PS4 SSH config must be null")
    if "dell" in cfg["workers"]:
        validate_dell_ssh(cfg.get("dell_ssh"))
        other = cfg.get("ps4_ssh")
        if other is not None:
            require(
                cfg["dell_ssh"]["identity_file"] != other["identity_file"],
                "Dell must use a separate SSH identity from PS4",
            )
    else:
        require(cfg.get("dell_ssh") is None, "unused Dell SSH config must be null")
    require(isinstance(cfg["jobs"], dict), "jobs must be a mapping")
    for job, mappings in cfg["jobs"].items():
        require(isinstance(job, str) and SAFE.fullmatch(job), "invalid job mapping name")
        require(
            isinstance(mappings, dict) and mappings and set(mappings) <= set(cfg["workers"]),
            "worker mapping mismatch",
        )
        for name, stage in mappings.items():
            require(
                isinstance(stage, dict) and set(stage) == {"manifest", "blend", "root"},
                "stage mapping must include manifest, blend, root",
            )
            prefix = cfg["workers"][name]["prefix"]
            abs_path(stage["manifest"], prefix, ".json")
            abs_path(stage["blend"], prefix, ".blend")
            abs_path(stage["root"], prefix)
    return cfg


def read_reload_candidate(path):
    """One bounded, private, regular file descriptor; reject duplicate JSON keys."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(before.st_mode)
            and before.st_uid == os.geteuid()
            and stat.S_IMODE(before.st_mode) & 0o077 == 0,
            "queue reload requires a private regular file owned by dispatcher",
        )
        require(before.st_size <= RECEIPT_LIMIT, "queue reload config exceeds size limit")
        data = stream.read(RECEIPT_LIMIT + 1)
        after = os.fstat(stream.fileno())
        require(
            len(data) == before.st_size <= RECEIPT_LIMIT
            and (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns, before.st_size)
            == (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns, after.st_size),
            "queue reload file changed while reading",
        )

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "duplicate JSON key in queue reload config")
            result[key] = value
        return result

    return validate_config(json.loads(data, object_pairs_hook=unique_pairs))


def append_queue_mappings(current, candidate, ctl):
    """Check immutable config and ledger; actual worker source/dry-run remains on claim."""
    require(
        content_sha({k: v for k, v in candidate.items() if k != "jobs"})
        == content_sha({k: v for k, v in current.items() if k != "jobs"}),
        "queue reload cannot change core configuration",
    )
    require(
        all(candidate["jobs"].get(job) == stage for job, stage in current["jobs"].items()),
        "queue reload cannot remove or replace existing mappings",
    )
    added = set(candidate["jobs"]) - set(current["jobs"])
    if not added:
        return []
    ledger = ctl.status()
    for job in sorted(added):
        row = ctl.conn.execute(
            "SELECT manifest,manifest_sha,input_sha FROM jobs WHERE job_id=?", (job,)
        ).fetchone()
        require(row is not None, "queue reload references unknown ledger job")
        manifest = json.loads(row["manifest"])
        ranges = validate_manifest(manifest)
        require(
            content_sha(manifest) == row["manifest_sha"]
            and manifest["input_sha256"] == row["input_sha"]
            and manifest["job_id"] == job,
            "queue reload ledger manifest identity mismatch",
        )
        alloc = [a for a in ledger["allocations"] if a["job_id"] == job]
        require(
            alloc and all(a["state"] == "queued" and a["attempt"] == 0 for a in alloc),
            "queue reload new job must contain only untouched queued allocations",
        )
        require(
            sorted((a["first"], a["last"], a["worker"]) for a in alloc) == sorted(ranges),
            "queue reload allocation mismatch",
        )
        require(
            set(candidate["jobs"][job]) == {a["worker"] for a in alloc},
            "queue reload mappings must cover exactly the assigned workers",
        )
        require(
            not any(
                a["job_id"] != job
                and a["job_id"]
                in {j["job_id"] for j in ledger["jobs"] if j["input_sha"] == row["input_sha"]}
                and any(a["first"] <= b["last"] and b["first"] <= a["last"] for b in alloc)
                for a in ledger["allocations"]
            ),
            "queue reload overlaps an existing immutable source range",
        )
    # Never mutate current until all newly staged jobs have been checked. Preserve
    # the cfg object held by Transport and every existing child/process handle.
    current["jobs"] = candidate["jobs"]
    return sorted(added)


def billing_guard(c, now, max_age):
    b = c.get("billing_guard")
    require(
        isinstance(b, dict) and b.get("verified") is True and fresh(b["observed_at"], now, max_age),
        "billing guard absent/stale",
    )
    if b.get("policy") == "standard_no_surplus":
        require(
            b.get("source") == "aws_ec2_credit_specification"
            and b.get("cpu_credit_mode") == "standard",
            "AWS CPU credit mode not verified standard",
        )
    elif b.get("policy") == "usd_budget":
        require(
            b.get("source") in {"aws_console_credit_balance", "verified_aws_billing_credit_balance"}
            and b.get("currency") == "USD",
            "USD billing guard provenance missing",
        )
        remaining, reserve = b.get("remaining_usd"), b.get("reserve_usd")
        require(
            type(remaining) in (int, float)
            and type(reserve) in (int, float)
            and math.isfinite(remaining)
            and math.isfinite(reserve)
            and remaining >= reserve >= 0,
            "USD billing reserve insufficient",
        )
    else:
        raise ControllerError("unknown billing guard policy")


def credit_value(cfg, now):
    try:
        c = read_small(cfg["credit_sample"])
        require(
            stat.S_IMODE(Path(cfg["credit_sample"]).stat().st_mode) & 0o022 == 0,
            "credit sample writable by others",
        )
        require(
            c.get("schema") == 1
            and c.get("verified") is True
            and c.get("source") == CREDIT_SOURCE
            and c.get("unit") == "cpu_credits",
            "credit sample provenance unverified",
        )
        require(fresh(c["observed_at"], now, cfg["credit_max_age"]), "credit sample stale")
        billing_guard(c, now, cfg["credit_max_age"])
        v = c["credit_remaining"]
        require(type(v) in (int, float) and math.isfinite(v) and v >= 0, "invalid credit amount")
        return float(v), None
    except (ControllerError, ValueError, OSError, KeyError, TypeError):
        return None, "verified_credit_sample_missing_or_stale"


def worker_snapshot(cfg, now):
    try:
        data = read_small(cfg["status_snapshot"], 8 * 1024 * 1024)
        require(
            data.get("schema") == 1 and fresh(data["checked_at"], now, cfg["snapshot_max_age"]),
            "snapshot missing or stale",
        )
        nodes = {}
        for n in data["nodes"]:
            name = n.get("worker")
            if (
                name in cfg["workers"]
                and n.get("online") is True
                and fresh(n["checked_at"], now, cfg["snapshot_max_age"])
            ):
                require(name not in nodes, "duplicate worker snapshot")
                nodes[name] = n
        return nodes
    except (ControllerError, ValueError, OSError, KeyError, TypeError):
        return {}


def start_temperature_limit(name):
    if name == "ps4":
        return 71
    if name == "dell":
        # Controller uses an exclusive upper bound; Dell readiness enforces the
        # exact inclusive limit, including equality at resume temperature.
        return dell.GUARDS["resume_c"] + 0.001
    return None


def dell_readiness(cfg, node, probe):
    values = node.get("temperature")
    temps = []
    if isinstance(values, list):
        for x in values:
            if not isinstance(x, dict):
                return False, "dell_temperature_unknown", None
            temps.append(x.get("c"))
    disk = node.get("disk")
    free = disk.get("free") if isinstance(disk, dict) else None
    problem = dell.start_problem(temps, free, node.get("on_ac"), cfg["min_disk_free_bytes"])
    temp = (
        max(temps)
        if temps and not (any(type(t) not in (int, float) or not math.isfinite(t) for t in temps))
        else None
    )
    if problem:
        return False, problem, temp
    if probe is not None:
        if probe.get("host") != cfg["workers"]["dell"]["host"]:
            return False, "worker_host_mismatch", temp
        if probe.get("engines_active") != [] or not all(
            probe.get(k) is True for k in ("blender_present", "ffmpeg_present", "ffprobe_present")
        ):
            return False, "renderer_or_encoder_active_or_unavailable", temp
        measured = probe.get("temperature_c")
        problem = dell.start_problem(
            [measured], probe.get("free_bytes"), probe.get("on_ac"), cfg["min_disk_free_bytes"]
        )
        if problem:
            return False, problem, measured
        temp = max(temp, measured)
    return True, None, temp


def readiness(cfg, worker, nodes, credit, probe=None):
    node = nodes.get(worker)
    if node is None:
        return False, "worker_snapshot_missing_or_stale", None
    if not isinstance(node.get("active_chunks"), list):
        return False, "worker_activity_unknown", None
    if node["active_chunks"]:
        return False, "active_native_chunks", None
    if worker == "dell":
        return dell_readiness(cfg, node, probe)
    values = node.get("temperature")
    temp = None
    if isinstance(values, list):
        valid = [
            x.get("c")
            for x in values
            if isinstance(x, dict) and type(x.get("c")) in (int, float) and math.isfinite(x["c"])
        ]
        temp = max(valid) if valid else None
    if worker == "ps4" and (temp is None or temp >= 71):
        return False, "ps4_thermal_headroom_unknown_or_insufficient", temp
    if worker == "vps" and (credit is None or credit < cfg["workers"][worker]["min_credit_headroom"]):
        return False, "verified_credit_headroom_insufficient", temp
    if probe is not None:
        if probe.get("host") != cfg["workers"][worker]["host"]:
            return False, "worker_host_mismatch", temp
        if probe.get("engines_active") != [] or not all(
            probe.get(k) is True for k in ("blender_present", "ffmpeg_present", "ffprobe_present")
        ):
            return False, "renderer_or_encoder_active_or_unavailable", temp
        measured = probe.get("temperature_c")
        if worker == "ps4" and (
            type(measured) not in (int, float) or not math.isfinite(measured) or measured >= 71
        ):
            return False, "ps4_live_thermal_gate", measured
        if measured is not None:
            temp = measured
    return True, None, temp


class Transport:
    """Fixed local or strict authenticated PS4 runner; no arbitrary shell commands."""

    def __init__(self, cfg):
        self.cfg = cfg

    def argv(self, worker, argv):
        require(worker in {"ps4", "vps", "dell"}, "unsupported transport")
        if worker == "dell":
            args = list(argv)
            if args and args[0] == dell.WORKER_EXECUTABLE:
                w = self.cfg["workers"]["dell"]
                runtime = {
                    "prefix": w["prefix"],
                    "host": w["host"],
                    "blender": w["runtime"]["blender"],
                    "python_deps": w["runtime"]["python_deps"],
                }
                args += ["--dell-runtime", json.dumps(runtime, sort_keys=True)]
            return [*dell_ssh_argv(self.cfg["dell_ssh"]), shlex.join(args)]
        if worker == "vps":
            target = self.cfg["workers"]["vps"]["run_as"]
            require(target != "root", "native VPS work cannot run as root")
            if os.geteuid() == 0:
                return ["/usr/sbin/runuser", "-u", target, "--", *argv]
            require(pwd.getpwuid(os.geteuid()).pw_name == target, "unexpected VPS native process user")
            return list(argv)
        # SSH invokes a remote shell by design; quote each argument, never concatenate
        # untrusted fragments or permit arbitrary commands from the queue config.
        return [*ssh_argv(self.cfg["ps4_ssh"]), shlex.join(list(argv))]

    def probe(self, worker):
        r = subprocess.run(
            self.argv(
                worker,
                [
                    "/usr/bin/python3",
                    "-c",
                    dell.probe_source(self.cfg["workers"]["dell"]) if worker == "dell" else PROBE,
                ],
            ),
            capture_output=True,
            text=True,
            timeout=25,
            check=True,
        )
        return json.loads(r.stdout)

    def verify_stage(self, worker, stage, prefix):
        r = subprocess.run(
            self.argv(
                worker,
                [
                    "/usr/bin/python3",
                    "-c",
                    VERIFY_STAGE,
                    prefix,
                    stage["manifest"],
                    stage["blend"],
                    stage["root"],
                ],
            ),
            capture_output=True,
            text=True,
            timeout=90,
            check=True,
        )
        return json.loads(r.stdout)

    def dry_run(self, worker, argv):
        r = subprocess.run(
            self.argv(worker, [*argv, "--dry-run"]),
            capture_output=True,
            text=True,
            timeout=110,
            check=True,
        )
        return json.loads(r.stdout)

    def launch(self, worker, argv, log):
        # The log is private and may contain native worker file locations.
        return subprocess.Popen(
            self.argv(worker, argv),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def execution_id(self, worker, proc):
        # This is an actual local native or SSH-client process identity, **not**
        # an invented remote SSM command ID.
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        raw = Path(f"/proc/{proc.pid}/stat").read_text()
        start = raw.rsplit(")", 1)[1].split()[19]
        return f"{'ssh-client' if worker in ('ps4', 'dell') else 'native'}:{boot}:{proc.pid}:{start}"

    def receipt(self, worker, native_folder):
        p = str(PurePosixPath(native_folder) / "status.json")
        if worker == "vps":
            return read_small(p)
        r = subprocess.run(
            self.argv(worker, ["/usr/bin/python3", "-c", READ_RECEIPT, p, str(RECEIPT_LIMIT)]),
            capture_output=True,
            timeout=35,
            check=True,
        )
        require(len(r.stdout) <= RECEIPT_LIMIT, "oversized status receipt")
        return json.loads(r.stdout)

    def copy_frames(self, worker, native_folder, entries, destination, cap):
        require(not destination.exists(), "artifact staging already exists")
        destination.mkdir(mode=0o700)
        if worker == "vps":
            for e in entries:
                src = Path(native_folder) / e["name"]
                require(
                    src.is_file() and not src.is_symlink() and src.stat().st_size == e["bytes"],
                    "local native file mismatch",
                )
                with src.open("rb") as inp, (destination / e["name"]).open("xb") as out:
                    remaining = e["bytes"]
                    while remaining:
                        block = inp.read(min(1024 * 1024, remaining))
                        require(block, "local source truncated")
                        out.write(block)
                        remaining -= len(block)
                    require(not inp.read(1), "local source grew during transfer")
            return
        # Stream a bounded archive to disk, then safely extract only expected
        # regular member names. No extractall(), no path traversal/symlinks.
        archive = destination.parent / (destination.name + ".tar")
        stderr = destination.parent / (destination.name + ".transfer.log")
        entry_map = {e["name"]: e for e in entries}
        with archive.open("xb") as output, stderr.open("xb") as log:
            proc = subprocess.Popen(
                self.argv(
                    worker,
                    [
                        "/usr/bin/python3",
                        "-c",
                        REMOTE_TAR,
                        native_folder,
                        json.dumps(entries, separators=(",", ":")),
                        str(cap),
                    ],
                ),
                stdout=output,
                stderr=log,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            deadline = time.monotonic() + 180
            max_archive = cap + len(entries) * 4096 + 10240
            try:
                while proc.poll() is None:
                    require(time.monotonic() < deadline, "bounded transfer timed out")
                    require(archive.stat().st_size <= max_archive, "archive exceeded size cap")
                    time.sleep(0.2)
                require(
                    proc.returncode == 0 and archive.stat().st_size <= max_archive,
                    "remote transfer failed or exceeded cap",
                )
            except BaseException:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                raise
        seen = set()
        try:
            with tarfile.open(archive, mode="r:") as bundle:
                for member in bundle:
                    name = member.name
                    require(
                        name in entry_map
                        and name not in seen
                        and member.isfile()
                        and not member.issym()
                        and member.size == entry_map[name]["bytes"],
                        "unsafe or unexpected archive member",
                    )
                    seen.add(name)
                    src = bundle.extractfile(member)
                    require(src is not None, "archive file missing")
                    with src, (destination / name).open("xb") as f:
                        shutil.copyfileobj(src, f, 1024 * 1024)
                    require(
                        (destination / name).stat().st_size == member.size, "truncated archive data"
                    )
            require(seen == set(entry_map), "incomplete archive")
        finally:
            # Native output and failed extraction directories are preserved;
            # remove only this adapter-created transient archive, not worker files.
            archive.unlink(missing_ok=True)


def receipt_entries(claim, receipt, cap, dell_host=None):
    m = claim["manifest"]
    want = {
        "schema": 1,
        "job_id": claim["job_id"],
        "worker": claim["worker"],
        "manifest_sha256": claim["manifest_sha256"],
        "input_sha256": m["input_sha256"],
        "settings": m["settings"],
        "frame_start": claim["first"],
        "frame_end": claim["last"],
    }
    require(
        isinstance(receipt, dict) and all(receipt.get(k) == v for k, v in want.items()),
        "terminal native receipt identity mismatch",
    )
    if claim["worker"] == "ps4":
        require(receipt.get("host") == "plotroar-ps4", "receipt host mismatch")
    if claim["worker"] == "dell":
        require(
            isinstance(dell_host, str) and receipt.get("host") == dell_host,
            "receipt host mismatch",
        )
    state = receipt.get("state")
    if state == "failed":
        require(
            isinstance(receipt.get("error"), str) and receipt["error"].strip(),
            "native failure receipt missing error",
        )
        return None
    require(state == "validated", "native receipt not terminal/validated")
    count = claim["last"] - claim["first"] + 1
    require(
        type(receipt.get("frames_present")) is int and receipt["frames_present"] == count,
        "incomplete worker output",
    )
    rows = receipt.get("outputs")
    require(isinstance(rows, list) and len(rows) == count, "invalid receipt output list")
    names = set()
    entries = []
    total = 0
    for r in rows:
        n = r.get("frame")
        require(type(n) is int and claim["first"] <= n <= claim["last"], "invalid frame number")
        name = f"frame_{n:04d}.png"
        require(
            r.get("name") == name
            and name not in names
            and type(r.get("bytes")) is int
            and 24 < r["bytes"] <= 64 * 1024 * 1024
            and isinstance(r.get("sha256"), str)
            and SHA.fullmatch(r["sha256"]),
            "invalid bounded output entry",
        )
        names.add(name)
        total += r["bytes"]
        require(total <= cap, "artifact total exceeds transfer cap")
        entries.append({"name": name, "bytes": r["bytes"], "sha256": r["sha256"]})
    return entries


class Dispatcher:
    def __init__(
        self,
        cfg,
        enable=False,
        transport=None,
        clock=time.time,
        queue_reload_path=None,
        control_state=None,
    ):
        self.cfg = cfg
        self.enable = enable and cfg["enabled"]
        self.transport = transport or Transport(cfg)
        self.clock = clock
        self.state = Path(cfg["state_dir"])
        self.artifacts = Path(cfg["artifact_dir"])
        self.children = {}
        self.stop_requested = False
        self.control_state = control_state
        self.control_owner = (os.geteuid(), os.getegid())
        if control_state is not None and os.geteuid() == 0:
            try:
                owner = pwd.getpwnam(cfg["workers"]["vps"]["run_as"])
                require(owner.pw_uid > 0, "control owner must be non-root")
                self.control_owner = (owner.pw_uid, owner.pw_gid)
            except (KeyError, ValueError, OSError):
                self.control_owner = None  # fail closed; keep monitoring any prior job
        self.control_status = {"state": "disabled"}
        self.queue_reload_path = queue_reload_path
        self.queue_reload_status = {"state": "disabled" if queue_reload_path is None else "pending"}
        if self.enable:
            private_dir(self.state, create=True)
            private_dir(self.artifacts, create=True)

    @contextmanager
    def lock(self):
        require(self.enable, "observe mode has no dispatch lock")
        with (self.state / "dispatcher.lock").open("a+") as f:
            os.chmod(self.state / "dispatcher.lock", 0o600)
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise ControllerError("dispatcher already running") from e
            yield

    def records(self):
        if not self.state.is_dir():
            return []
        result = []
        for path in sorted(self.state.glob("execution-*.json")):
            try:
                r = read_small(path)
                require(isinstance(r, dict) and r.get("schema") == 1, "invalid record")
                result.append((path, r))
            except (ControllerError, ValueError, OSError, TypeError):
                # Do not launch anything on corrupt state: ambiguous ownership.
                raise ControllerError(
                    "private execution record corrupt; manual reconciliation required"
                )
        return result

    def capability(self, name, temp, credit, ready):
        w = self.cfg["workers"][name]
        return {
            "blender_versions": w["blender_versions"],
            "engines": w["engines"],
            "ready": ready,
            "requires_temperature": name in ("ps4", "dell"),
            "temperature_c": temp,
            "max_start_temperature_c": start_temperature_limit(name),
            "budget_mode": "local" if name in ("ps4", "dell") else "credits",
            "credit_remaining": None if name in ("ps4", "dell") else credit,
            "min_credit_headroom": w["min_credit_headroom"],
        }

    def observe(self):
        now = self.clock()
        nodes = worker_snapshot(self.cfg, now)
        credit, error = credit_value(self.cfg, now)
        with Controller(self.cfg["database"], read_only=True, clock=self.clock) as ctl:
            ledger = ctl.status()
        workers = []
        for name in self.cfg["workers"]:
            good, reason, temp = readiness(self.cfg, name, nodes, credit)
            workers.append(
                {
                    "worker": name,
                    "snapshot_eligible": good,
                    "reason": reason,
                    "temperature_c": temp,
                    "live_probe_performed": False,
                }
            )
        return {
            "schema": 1,
            "mode": "observe",
            "generated_at": now,
            "credit_error": error,
            "workers": workers,
            "ledger": ledger,
        }

    def _native_folder(self, claim, stage):
        return str(
            PurePosixPath(stage["root"])
            / claim["job_id"]
            / f"frames-{claim['first']:04d}-{claim['last']:04d}"
        )

    def _record_path(self, claim):
        return self.state / f"execution-{claim['allocation']}-{claim['attempt']}.json"

    def _finish(self, ctl, path, record, receipt, recovered=False):
        c = record["claim"]
        entries = receipt_entries(
            c,
            receipt,
            self.cfg["max_transfer_bytes"],
            dell_host=self.cfg["workers"].get("dell", {}).get("host"),
        )
        if entries is None:
            ctl.reconcile(c["token"], "failed", "Verified exact terminal native failed receipt")
            record["phase"] = "failed"
            write_atomic(path, record)
            return
        total = sum(e["bytes"] for e in entries)
        spool = private_dir(self.artifacts)
        require(
            shutil.disk_usage(spool).free >= 2 * total + self.cfg["min_disk_free_bytes"],
            "private artifact spool disk guard",
        )
        final = spool / f"{c['job_id']}-{c['allocation']}-{c['attempt']}"
        if not final.exists():
            partial = spool / f".{final.name}.{uuid.uuid4().hex}.partial"
            self.transport.copy_frames(
                c["worker"], record["native_folder"], entries, partial, self.cfg["max_transfer_bytes"]
            )
            for e in entries:
                f = partial / e["name"]
                require(
                    f.is_file()
                    and not f.is_symlink()
                    and f.stat().st_size == e["bytes"]
                    and file_sha(f) == e["sha256"],
                    "central imported frame SHA/size mismatch",
                )
            require(not final.exists(), "artifact destination race")
            os.rename(partial, final)
        # Complete checks actual imported PNGs again; prior partial files remain private.
        if recovered:
            ctl.reconcile(
                c["token"],
                "validated",
                "Recovered exact terminal native receipt and imported frame hashes",
                receipt,
                final,
            )
        else:
            try:
                ctl.complete(c["token"], receipt, final)
            except ControllerError as exc:
                if "expired" not in str(exc):
                    raise
                ctl.reconcile(
                    c["token"],
                    "validated",
                    "Lease expired; actual verified terminal native receipt",
                    receipt,
                    final,
                )
        record["phase"] = "validated"
        record["artifact_path"] = str(final)
        write_atomic(path, record)

    def _uncertain(self, ctl, path, record, reason):
        if record["phase"] == "uncertain":
            return
        try:
            ctl.reconcile(record["claim"]["token"], "unknown", reason)
        except ControllerError:
            pass
        record["phase"] = "uncertain"
        write_atomic(path, record)

    def _monitor(self, ctl):
        for path, record in self.records():
            if record["phase"] in ("validated", "failed", "not_started", "superseded"):
                continue
            c = record["claim"]
            ident = c["allocation"]
            stage = record["stage"]
            prefix = self.cfg["workers"][c["worker"]]["prefix"]
            abs_path(stage["manifest"], prefix, ".json")
            abs_path(stage["blend"], prefix, ".blend")
            abs_path(stage["root"], prefix)
            dispatch_argv(c, stage["manifest"], stage["blend"], stage["root"])
            require(
                record["native_folder"] == self._native_folder(c, stage),
                "execution record destination mismatch",
            )
            proc = self.children.get(ident)
            if proc is not None and proc.poll() is None:
                if self.clock() - record["created_at"] > self.cfg["max_runtime_seconds"]:
                    self._uncertain(
                        ctl,
                        path,
                        record,
                        "Dispatcher max observation runtime exceeded; no automatic redispatch",
                    )
                    # Do not kill the native child; continue to observe it in memory.
                    continue
                try:
                    ctl.heartbeat(c["token"], ttl=self.cfg["lease_ttl"])
                except ControllerError:
                    self._uncertain(ctl, path, record, "Lease unavailable while child still active")
                continue
            if proc is not None:
                record["transport_exit_code"] = proc.returncode
                self.children.pop(ident, None)
            if proc is None:
                ledger = next((a for a in ctl.status()["allocations"] if a["id"] == ident), None)
                require(ledger is not None, "private execution record missing ledger allocation")
                if ledger["attempt"] != c["attempt"]:
                    record["phase"] = "superseded"
                    write_atomic(path, record)
                    continue
                if ledger["state"] in ("validated", "failed", "not_started"):
                    record["phase"] = ledger["state"]
                    write_atomic(path, record)
                    continue
            # On daemon restart there is no trustworthy Popen handle. Do not
            # infer failure or resend just because a PID/SSH client disappeared.
            recovered = record["phase"] == "uncertain" or proc is None
            if proc is None and record["phase"] == "claimed":
                self._uncertain(
                    ctl,
                    path,
                    record,
                    "Restart after private claim; verify remote state before any retry",
                )
                continue
            try:
                receipt = self.transport.receipt(c["worker"], record["native_folder"])
                if receipt.get("state") not in ("failed", "validated"):
                    self._uncertain(ctl, path, record, "No verified terminal native receipt")
                    continue
                if recovered:
                    # Only exact native terminal receipt can resolve uncertain state.
                    self._uncertain(ctl, path, record, "Recovering an actual terminal native receipt")
                elif record["transport_exit_code"] != 0 and receipt.get("state") == "validated":
                    self._uncertain(
                        ctl, path, record, "Transport exit nonzero but native terminal receipt exists"
                    )
                    recovered = True
                self._finish(ctl, path, record, receipt, recovered=recovered)
            except (
                ControllerError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                subprocess.SubprocessError,
                tarfile.TarError,
            ):
                self._uncertain(
                    ctl,
                    path,
                    record,
                    "Native/transport receipt or bounded artifact verification unavailable",
                )

    def _launch(self, ctl, claim, stage):
        path = self._record_path(claim)
        require(not path.exists(), "execution record already exists")
        native_folder = self._native_folder(claim, stage)
        record = {
            "schema": 1,
            "claim": claim,
            "stage": stage,
            "native_folder": native_folder,
            "phase": "claimed",
            "created_at": self.clock(),
        }
        write_atomic(path, record)
        try:
            argv = dispatch_argv(claim, stage["manifest"], stage["blend"], stage["root"])
            exact = self.transport.verify_stage(
                claim["worker"], stage, self.cfg["workers"][claim["worker"]]["prefix"]
            )
            require(
                exact.get("manifest_sha256") == claim["manifest_sha256"]
                and exact.get("input_sha256") == claim["manifest"]["input_sha256"],
                "worker-local staged hashes mismatch",
            )
            # Refresh lease after staged source verification, before native dry-run.
            ctl.heartbeat(claim["token"], ttl=self.cfg["lease_ttl"])
            dry = self.transport.dry_run(claim["worker"], argv)
            require(
                dry.get("state") == "dry-run passed"
                and dry.get("manifest_sha256") == claim["manifest_sha256"]
                and dry.get("settings") == claim["manifest"]["settings"]
                and dry.get("worker") == claim["worker"]
                and dry.get("frame_range") == [claim["first"], claim["last"]]
                and dry.get("destination") == native_folder,
                "native dry-run mismatch",
            )
            # Dry-run verified worker-local manifest, input SHA and scene settings.
            # Re-check live activity just before committing dispatch ownership.
            probe = self.transport.probe(claim["worker"])
            nodes = worker_snapshot(self.cfg, self.clock())
            credit, _ = credit_value(self.cfg, self.clock())
            require(fresh(probe["observed_at"], self.clock(), 30), "stale live dispatch probe")
            good, reason, _ = readiness(self.cfg, claim["worker"], nodes, credit, probe)
            require(good, reason or "worker no longer ready")
            if claim["worker"] == "vps":
                job = next(j for j in ctl.status()["jobs"] if j["job_id"] == claim["job_id"])
                require(
                    credit is not None
                    and credit
                    >= job["required_credit"] + self.cfg["workers"]["vps"]["min_credit_headroom"],
                    "fresh CPU credit reserve insufficient",
                )
            require(not self.stop_requested, "dispatcher stop requested before launch")
        except (ControllerError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            ctl.reconcile(
                claim["token"],
                "not_started",
                "Adapter verified no launch occurred; preflight/readiness failed",
            )
            record["phase"] = "not_started"
            write_atomic(path, record)
            return
        record["phase"] = "dispatching"
        write_atomic(path, record)
        ctl.heartbeat(claim["token"], ttl=self.cfg["lease_ttl"], started=True)
        try:
            logpath = self.state / f"execution-{claim['allocation']}-{claim['attempt']}.log"
            with logpath.open("xb") as log:
                os.chmod(logpath, 0o600)
                proc = self.transport.launch(claim["worker"], argv, log)
            self.children[claim["allocation"]] = proc
            external_id = self.transport.execution_id(claim["worker"], proc)
            record["phase"] = "running"
            record["external_execution_id"] = external_id
            write_atomic(path, record)
            ctl.heartbeat(
                claim["token"],
                ttl=self.cfg["lease_ttl"],
                started=True,
                external_execution_id=external_id,
            )
        except (ControllerError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            self._uncertain(
                ctl, path, record, "Dispatch ownership uncertain; inspect actual native receipt"
            )

    def _control_snapshot(self):
        if self.control_state is None:
            return {"state": "disabled"}
        try:
            require(self.control_owner is not None, "verified control owner unavailable")
            current = read_control_state(self.control_state, self.control_owner[0])
            result = {"schema": 1, "state": "enforced", "observed_at": self.clock(), **current}
        except (ControllerError, OSError, ValueError, TypeError, sqlite3.Error):
            result = {"schema": 1, "state": "held_invalid", "observed_at": self.clock(), "paused": True}
        # A private operator status receipt, not an authoritative control command.
        try:
            require(self.control_owner is not None, "verified control owner unavailable")
            write_gate_status(
                self.control_state,
                result
                | {
                    "process": process_identity(os.getpid()),
                    "state_binding": state_binding(self.control_state),
                },
                self.control_owner[0],
                self.control_owner[1],
            )
        except (OSError, ValueError, IndexError):
            return {
                "schema": 1,
                "state": "held_status_unavailable",
                "observed_at": self.clock(),
                "paused": True,
            }
        return result

    def tick(self):
        if not self.enable:
            return self.observe()
        with Controller(self.cfg["database"], clock=self.clock) as ctl:
            self._monitor(ctl)
            self.control_status = self._control_snapshot()
            if self.control_state is not None and self.control_status.get("paused", True):
                return self.observe() | {
                    "mode": "enabled",
                    "queue_reload": self.queue_reload_status,
                    "control_gate": self.control_status,
                }
            if self.queue_reload_path is not None:
                try:
                    candidate = read_reload_candidate(self.queue_reload_path)
                    added = append_queue_mappings(self.cfg, candidate, ctl)
                    self.queue_reload_status = {
                        "state": "accepted",
                        "added": added,
                        "generation_sha256": content_sha(self.cfg),
                    }
                except (ControllerError, OSError, ValueError, TypeError, KeyError):
                    # Keep all existing children and monitor them on future ticks.
                    # Do not log config content, credentials or paths.
                    self.queue_reload_status = {
                        "state": "held",
                        "reason": "invalid or non-append-only queue config",
                    }
                    return self.observe() | {
                        "mode": "enabled",
                        "queue_reload": self.queue_reload_status,
                        "control_gate": self.control_status,
                    }
            snapshot = ctl.status()
            nodes = worker_snapshot(self.cfg, self.clock())
            credit, _ = credit_value(self.cfg, self.clock())
            for worker in self.cfg["workers"]:
                if self.stop_requested:
                    break
                if worker == "dell" and self.control_state is None:
                    continue  # Dell always requires an explicit operator enable.
                if self.control_state is not None and not self.control_status.get("workers", {}).get(
                    worker, False
                ):
                    continue
                active = [
                    a
                    for a in snapshot["allocations"]
                    if a["worker"] == worker
                    and a["effective_state"] in ("leased", "running", "uncertain")
                ]
                if active:
                    continue
                queued = [
                    a
                    for a in snapshot["allocations"]
                    if a["worker"] == worker and a["state"] == "queued"
                ]
                if not queued:
                    continue
                first = queued[0]
                stage = self.cfg["jobs"].get(first["job_id"], {}).get(worker)
                if stage is None:
                    continue
                ready, reason, temp = readiness(self.cfg, worker, nodes, credit)
                if not ready:
                    continue
                try:
                    probe = self.transport.probe(worker)
                    require(fresh(probe["observed_at"], self.clock(), 30), "stale live worker probe")
                    ready, reason, temp = readiness(self.cfg, worker, nodes, credit, probe)
                except (
                    ControllerError,
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                    subprocess.SubprocessError,
                ):
                    continue
                if not ready:
                    continue
                # Serialize the short claim against an operator pause committed
                # on another HTTP thread/process. Existing claims are unaffected.
                gate = (
                    claim_gate(self.control_state, worker, self.control_owner[0])
                    if self.control_state is not None
                    else nullcontext((True, None))
                )
                try:
                    with gate as (allowed, _revision):
                        if not allowed or self.stop_requested:
                            continue
                        ctl.register(worker, self.capability(worker, temp, credit, True))
                        claim = ctl.claim(
                            worker,
                            ttl=self.cfg["lease_ttl"],
                            telemetry_max_age=self.cfg["snapshot_max_age"],
                        )
                except (ControllerError, OSError, ValueError, TypeError, sqlite3.Error):
                    # If claim fails ambiguously the controller remains authoritative;
                    # don't retry automatically or infer prior launch state.
                    continue
                if not claim["claimed"]:
                    continue
                resolved = self.cfg["jobs"].get(claim["job_id"], {}).get(worker)
                if resolved is None:
                    ctl.reconcile(
                        claim["token"],
                        "not_started",
                        "No explicitly staged path for claimed job; no dispatch",
                    )
                    continue
                self._launch(ctl, claim, resolved)
        return self.observe() | {
            "mode": "enabled",
            "queue_reload": self.queue_reload_status,
            "control_gate": self.control_status,
        }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", required=True)
    p.add_argument("--enable", action="store_true", help="requires config.enabled=true too")
    p.add_argument("--daemon", action="store_true", help="scheduled ticks; enabled mode required")
    p.add_argument(
        "--reload-queue",
        action="store_true",
        help="enabled daemon only; append-only private config reload",
    )
    p.add_argument(
        "--control-state",
        help="optional private operator-control SQLite DB; fail closed on missing/invalid",
    )
    a = p.parse_args(argv)
    try:
        cfg = read_reload_candidate(a.config) if a.reload_queue else config_load(a.config)
        if a.enable:
            require(cfg["enabled"], "dispatcher disabled in private config")
        require(not a.reload_queue or (a.enable and a.daemon), "queue reload requires enabled daemon")
        require(
            not a.control_state or (a.enable and a.daemon), "operator control requires enabled daemon"
        )
        d = Dispatcher(
            cfg,
            enable=a.enable,
            queue_reload_path=a.config if a.reload_queue else None,
            control_state=a.control_state,
        )
        if not a.enable:
            require(not a.daemon, "observe mode is a single read-only tick")
            print(json.dumps(d.observe(), indent=2, sort_keys=True))
            return 0
        # Signal handler stops new dispatch without trying to kill any native jobs.
        stopping = False

        def stop(*_):
            nonlocal stopping
            stopping = True
            d.stop_requested = True

        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGTERM, stop)
        with d.lock():
            while not stopping:
                state = d.tick()
                print(
                    json.dumps(
                        {
                            "mode": "enabled",
                            "generated_at": state["generated_at"],
                            "queue_reload": state.get("queue_reload"),
                            "control_gate": state.get("control_gate"),
                        }
                    ),
                    flush=True,
                )
                if not a.daemon and not d.children:
                    break
                time.sleep(cfg["interval_seconds"])
        return 0
    except (
        ControllerError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        print("ERROR:", str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
