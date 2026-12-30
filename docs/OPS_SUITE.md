# Distributed creator operations

An optional additive toolset for an operator-controlled animation studio. The
existing Porchlight story, authoring, rendering, review and publishing paths
remain unchanged. All runtime databases, media, credentials, platform
receipts, source manifests and deployment configuration are private and
excluded from source control. No module buys credits or automatically
publishes.

| Component | Preferred host | Entry point |
| --- | --- | --- |
| Production allocation and recovery | Control VPS | [Controller](OPS_CONTROLLER.md), [Dispatcher](OPS_DISPATCHER.md) |
| Render telemetry and private dashboard | Control VPS, worker snapshots on each node | `porchlight.ops.render_status`, `porchlight.ops.dashboard` |
| Source-separated analytics and creator export cohorts | VPS, editorial/cloud analysis | [Analytics](OPS_ANALYTICS.md) |
| Technical media checks and animation evidence | Cloud or idle VPS | [Media QC](OPS_MEDIA_QC.md) |
| Indexed original/authorized asset library | VPS, private storage | [Assets](OPS_ASSETS.md) |
| Release receipts, calendar and approval gates | VPS, authorized native platforms | [Publishing](OPS_PUBLISHING.md) |
| Editorially selected clips and actual cover frames | Cloud or idle VPS | [Repurposing](OPS_REPURPOSE.md) |

The PS4-compatible render worker is intentionally single-process until a
representative benchmark establishes safe throughput and consistency.
Keep workload-specific thermal and credit limits in verified runtime
configuration. Use contiguous non-overlapping frame ranges, exact source
digests, and real receipts, not inferred completion. A dispatcher may
offer new work only after the operator has reviewed a source, staged the
same manifest and compatible Blender on each worker, and authorized the
job. Expired leases are uncertain, not an invitation to duplicate work.

The dashboard runs a read-only HTTP service bound to loopback. Access
it through an authenticated private tunnel or network; never publish the
service to the internet. The dashboard reports raw worker telemetry,
private ledger counts, and manually imported schedule summaries. It
does not replace the platform's native scheduling confirmation or the
creator's review.

```bash
python -m porchlight.ops.render_status snapshot --root /private/worker/jobs --worker ps4
python -m porchlight.ops.dashboard --state /private/ops/state --port 11221
python -m unittest discover -s tests -p 'test_ops_*.py' -v
```

A raw snapshot must not contain secrets, source media, private viewer
identities or fictional measurement data. A successful technical check
does not establish artistic quality or rights; inspect actual footage and
obtain exact platform authorization before any upload.
