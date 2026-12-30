# ops/ — recovered PlotRoar operational code

This directory holds generic operational code that was running on the FrostWatch VPS and the PS4 render worker but was not previously committed to `merrimackstudio/porchlight-shorts`. It was copied read-only on Dec 30, 2026; nothing on either server was modified. The full file list, with sizes, SHA-256 prefixes and purposes, is in [RECOVERY-MANIFEST.md](RECOVERY-MANIFEST.md).

Private story-specific production scripts, rendered media, frames, audio, `.blend` scene files, job manifests, private keys, and runtime state/databases are excluded from this public repository. Story-specific scripts remain untouched on the servers and are archived in the FrostWatch backup at `/home/ubuntu/plotroar-backups/2026-12-30/`. `ops/productions/` is ignored via `.gitignore`.

## Layout

| Path | Source | What it is |
|---|---|---|
| `render-lane/` | VPS `/home/ubuntu/porchlight-render-lane/` | Lane scripts (`run-lane`, `queue-run-one`, `status`, `transfer-put`, `transfer_guard*.py`, `benchmark.py`) and `RUNBOOK.md`. |
| `deploy/systemd-vps/` | VPS `/etc/systemd/system/` | The six `plotroar-ops-*` units and two drop-ins. |
| `deploy/ssh-vps/` | VPS `/etc/ssh/sshd_config.d/` | `99-plotroar-ps4.conf`: restricted `ps4tunnel` reverse-tunnel account and `ps4files` chrooted SFTP account. |
| `worker/` | VPS `/usr/local/bin/plotroar-render-worker` | Native render worker (identical on VPS and PS4) plus `remote-status-argv.json` (collector SSH argv, paths only). |
| `ps4/bin/` | PS4 `/usr/local/bin/` | `plotroar-dashboard` and its prior backup copy. |
| `ps4/systemd/` | PS4 `/etc/systemd/system/` | `plotroar-firstboot`, `wifi`, `sshd`, `tunnel` (plus pre-v5 copy) and `network-report` units. |
| `ps4/worker/` | PS4 `/home/plotroar/plotroar-worker/` | `worker-status.py` telemetry snapshot and `gpu-smoke.py` benchmark. |

## Sanitization

- `render-lane/transfer-put`: hard-coded private S3 bucket name replaced with `os.environ.get("PLOTROAR_TRANSFER_BUCKET", "REPLACE_WITH_PRIVATE_TRANSFER_BUCKET")`.
- `ps4/systemd/plotroar-tunnel.service` and `.pre-v5`: VPS public IPv4 address replaced with `REPLACE_WITH_VPS_HOST`.
- `render-lane/transfer_guard*.py`: removed a story-specific directory name from the local path allowlist.
- Secret and story-name scans found no passwords, tokens, API keys, private keys, signed URLs, or private story content. Key *paths* (e.g. `/etc/plotroar/tunnel.key`, `/root/.ssh/plotroar-ps4-admin`) are retained as path references only.

## Required environment and host setup

- `PLOTROAR_TRANSFER_BUCKET`: private S3 transfer bucket name used by `transfer-put`.
- `REPLACE_WITH_VPS_HOST`: VPS host/IP for the PS4 reverse SSH tunnel in `plotroar-tunnel.service`.
- Provisioned host key files (not committed): `/etc/plotroar/tunnel.key`, `/etc/plotroar/known_hosts`, `/root/.ssh/plotroar-ps4-admin`, `/root/.ssh/plotroar-ps4-known-hosts`, `/etc/ssh/plotroar-ps4-tunnel.authorized_keys`.
- Runtime private config (not committed): `dispatcher.json`, `cockpit.json`, and `remote-status-argv.json` under the VPS state directory.

## Verification

- All recovered Python scripts compile (`python3 -m py_compile`), and all shell scripts pass `bash -n`.
- `python -m unittest discover` passes (566 tests OK, 19 skipped).
