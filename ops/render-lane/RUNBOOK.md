# Porchlight ARM64 VPS rendering lane
Private per-user job folders only. Do not publish assets, narration, credentials or release manifests to the public source repository.

Source: a clean stable GitHub main checkout in src; versioned older snapshots retained for reproducibility. Each lane-run.txt records exact commit.
Tools: Python 3.12 isolated venv; pinned repo packages, ModernGL 5.13.0 native ARM64, Mesa EGL software rendering (llvmpipe); FFmpeg 6.1.1; Ubuntu Blender 4.0.2 CPU Cycles. Cloud Blender is newer; repo EEVEE Next contact lab ran through an isolated compatibility copy and passed 108-frame mesh QA + native CPU smoke render. Official upstream Linux ARM64 builds are not yet parity with modern Linux x86 releases.
Workflow:
1. Prepare original story, per-speaker MP3 assets authorized through cloud ElevenLabs MCP, segments_source.json with real word timing, reviewed render.py and job-manifest.json in jobs/JOB_ID. Never place API credentials in job files. Keep private approved job source only.
2. Run blocking/pose QA on the story, then ./run-lane JOB_ID production. Native 1080x1920, 24fps, 3 bounded workers, resource checks, single-job lock, 30-min timeout. Review profile is 360x640/24fps and is not upload-ready.
3. Validate all motion/contact/framing checks, full FFmpeg decode, measured streams, SHA-256 and audio headroom. Save source + audit with native master. Review required; rejected jobs never publish.
4. Transfer the approved private artifact via short-lived scoped signed S3 HTTPS PUT (pass URL on stdin to ./transfer-put path); cloud makes signed GET, verifies size/hash and deletes only the specific object. Bucket has all public access blocked, bucket-owner enforcement, AES256 SSE-S3, HTTPS-only, no versioning, 1-day lifecycle backstop. Hard monthly transfer guard 5GB outbound, 5GB upload, 1000 requests, worst-case <$0.90; per artifact <=100MB. Never log signed URLs or use permanent AWS access keys.
5. Generate exact release manifest and dry-run through versioned Porchlight release CLI. Live YouTube requires owner-only OAuth consent for target channel plus exact hash/metadata/visibility/audience/disclosure approval; do not auto-publish. TikTok direct requires the authorized creator OAuth application and platform audit; no direct public upload adapter yet. Use cloud connected publishing only with exact owner approval and dedup.
Other user workloads paused on owner instruction. Restart inventory preserved in pause-manifest-20261228; restart only when requested. SSH/Tailscale/SSM remain active. No extra compute instances.

