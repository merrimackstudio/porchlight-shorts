# Recovered VPS/PS4 operational code: manifest

Recovered read-only from FrostWatch (VPS) and, over the existing reverse SSH tunnel, from the PS4 on Dec 30, 2026. Originals on the servers were not modified.

## Private story scripts (not included)

Story-specific production, repair and audit scripts are intentionally excluded from this public repository. They remain untouched on the servers and are preserved in the FrostWatch backup at `/home/ubuntu/plotroar-backups/2026-12-30/`. `ops/productions/` is listed in `.gitignore`.

## deploy (9 files, 3246 bytes)

| Path under ops/ | Bytes | SHA-256 | Purpose |
|---|---:|---|---|
| `deploy/ssh-vps/99-plotroar-ps4.conf` | 664 | `c6107d0a4e6c614e` | OpenSSH Match rules for ps4tunnel (reverse port 18122) and ps4files (chroot SFTP). |
| `deploy/systemd-vps/plotroar-ops-analytics-purge.service` | 340 | `ba4ff5f762139847` | Enforce PlotRoar raw API analytics 30-day retention |
| `deploy/systemd-vps/plotroar-ops-analytics-purge.timer` | 120 | `c663fdb65905f05b` | Daily raw analytics expiry |
| `deploy/systemd-vps/plotroar-ops-collector.service` | 480 | `6345bdccd42f94f2` | PlotRoar read-only worker telemetry collection |
| `deploy/systemd-vps/plotroar-ops-collector.timer` | 184 | `3dcd4317e4a54372` | Refresh private PlotRoar worker telemetry |
| `deploy/systemd-vps/plotroar-ops-dashboard.service` | 455 | `717883e1c7d3cd75` | Private PlotRoar read-only dashboard |
| `deploy/systemd-vps/plotroar-ops-dashboard.service.d/growth-release.conf` | 223 | `edd7a108448c87bb` | Systemd drop-in pointing plotroar-ops-dashboard at studio-v1 cockpit. |
| `deploy/systemd-vps/plotroar-ops-dispatcher.service` | 467 | `fc110c09de3bc1c8` | PlotRoar private dispatch controller |
| `deploy/systemd-vps/plotroar-ops-dispatcher.service.d/filmmaking-release.conf` | 313 | `6929b6ea4a5bcdcd` | Systemd drop-in pointing plotroar-ops-dispatcher at control-v1 with --reload-queue. |

## ps4 (10 files, 34963 bytes)

| Path under ops/ | Bytes | SHA-256 | Purpose |
|---|---:|---|---|
| `ps4/bin/plotroar-dashboard` | 17682 | `1101413768889bc0` | PlotRoar fullscreen PS4 console. Stdlib, local reads only, no render edits. |
| `ps4/bin/plotroar-dashboard.backup-20261229T234823` | 8560 | `5947c62ed71aa89b` | Local-only PlotRoar dashboard; standard library, no network requests. |
| `ps4/systemd/plotroar-firstboot.service` | 303 | `ef0de72222dccca9` | Initialize dedicated PlotRoar worker (local packages, Wi-Fi, host keys) |
| `ps4/systemd/plotroar-network-report.service` | 221 | `6ad0d2bdf125c5bc` | PlotRoar local network diagnostic report |
| `ps4/systemd/plotroar-sshd.service` | 453 | `f445c1213f7e8729` | PlotRoar private loopback SSH daemon |
| `ps4/systemd/plotroar-tunnel.service` | 690 | `b97ea2e1bdcc6bff` | Private PS4-to-VPS management connection |
| `ps4/systemd/plotroar-tunnel.service.pre-v5` | 648 | `e716627095426278` | Private PS4-to-VPS management connection |
| `ps4/systemd/plotroar-wifi.service` | 263 | `4df0b2ece28daca7` | Join locally configured Wi-Fi |
| `ps4/worker/gpu-smoke.py` | 573 | `82e6ecc59d424781` | Minimal Blender GPU/EEVEE smoke benchmark script on PS4. |
| `ps4/worker/worker-status.py` | 5570 | `c70311c0a5ae33cb` | Read-only, bounded worker and frame status collection (standard library). |

## render-lane (9 files, 15560 bytes)

| Path under ops/ | Bytes | SHA-256 | Purpose |
|---|---:|---|---|
| `render-lane/RUNBOOK.md` | 2581 | `82c79a042858991b` | Porchlight ARM64 VPS rendering lane |
| `render-lane/benchmark.py` | 741 | `d378617d20973125` | Minimal Porchlight renderer smoke benchmark on ARM64 VPS. |
| `render-lane/queue-run-one` | 1930 | `5949350a3823eb5e` | Consume one explicitly prepared private render job; never publish. |
| `render-lane/run-lane` | 3352 | `860e5cc9357c6ac7` | ARM64 VPS render lane runner (review/production profiles, locks, FFmpeg/ffprobe checks). |
| `render-lane/status` | 655 | `7cd33c8b0486d289` | Print render lane repo commit, host resources, job status and transfer budget. |
| `render-lane/transfer-put` | 1053 | `b8f7d89555b236cf` | Refuse any transfer to a different service/bucket/prefix. |
| `render-lane/transfer_guard.before-local-excerpts.py` | 1993 | `954df6fa7a06f354` | Prior snapshot of transfer_guard.py. |
| `render-lane/transfer_guard.py` | 1993 | `954df6fa7a06f354` | Monthly S3 transfer budget guard (5 GB/1000 requests cap). |
| `render-lane/transfer_guard.smoke-v1.py` | 1262 | `330a6d468f54b47e` | Initial smoke version of transfer_guard.py. |

## worker (2 files, 13086 bytes)

| Path under ops/ | Bytes | SHA-256 | Purpose |
|---|---:|---|---|
| `worker/plotroar-render-worker` | 12699 | `5ebc5f8aa839f667` | PlotRoar: audited, local-only manifest renderer (Linux Python 3.10+). |
| `worker/remote-status-argv.json` | 387 | `13c2ceedad4b09de` | SSH argv used by plotroar-ops-collector to fetch PS4 worker-status snapshot. |
