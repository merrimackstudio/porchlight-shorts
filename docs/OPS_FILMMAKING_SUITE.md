# Filmmaking production suite

Prioritize reusable craft workflows and measurable improvements over installing
unverified plugins. This suite complements the existing story/animation
review and native workers without making paid API calls or changing a live
production service. No music is supplied. Rights-confirmed speech and original
Foley are the only audio inputs to the new dialogue mix workflow.

| Tool | Execution lane | Evidence |
|---|---|---|
| [Motion Rig Lab](OPS_MOTION_RIG_LAB.md) | Cloud Blender | Fixed link lengths, target reachability, contact windows, quaternion continuity, editable baked action |
| [Scene Layout Lab](OPS_SCENE_LAYOUT_LAB.md) | Cloud | Metric sets, support and door/aisle/stair clearance, camera projection; not actual mesh collision certification |
| [Dialogue Mix Lab](OPS_DIALOGUE_MIX_LAB.md) | Cloud or idle VPS | Exact cues, approved speech/Foley hashes, FFmpeg loudness/peak and masking checks |
| [Render efficiency](OPS_RENDER_EFFICIENCY.md) | VPS/cloud | Verified receipt timing, cache identity and bounded advisory estimates |
| [Film assembly](OPS_FILM_ASSEMBLY.md) | Cloud or idle VPS | Identity and frame continuity, exact decoded pixels in lossless review master |

The optional [append-only queue reload](OPS_DISPATCHER_QUEUE_RELOAD.md) is an
operator-enabled dispatcher feature. Test and install it only after the active
worker queue is safely drained; don't restart or replace a live daemon merely
because this source exists. Its strict runtime verification and immutable
allocation constraints remain mandatory.

The [constraint handoff exporter](OPS_CONSTRAINT_HANDOFF.md) independently checks actual Child Of weights, declared grip targets and world-transform jumps, with unknown ownership blocking review.

## Native tool foundations

- Blender native [IK constraints](https://docs.blender.org/manual/en/4.0/animation/constraints/tracking/ik_solver.html), [motion paths](https://docs.blender.org/manual/en/4.0/animation/motion_paths.html), [pose library](https://docs.blender.org/manual/en/4.0/animation/armatures/posing/editing/pose_library.html), and Action/NLA tools provide reusable editing concepts. The custom block geometry rig uses its own explicitly tested solver and native editable actions; it does not require Rigify or any third-party add-on.
- [Rigify](https://docs.blender.org/manual/en/4.0/addons/rigging/rigify/basics.html) is optional for appropriate human rigs. Do not enable it on a render worker just to add another package. Verify the Blender version, license and bundled add-on availability before adopting a new workflow.
- [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html) provide loudness measurements, limiting and sound analysis. Preserve speech timing and evaluate actual audio; no filter proves voice naturalness.

The real Blender tests use a small independent generated fixture. Production
scenes still need the existing animation director/exporter, decoded-media QA,
visual review and rights/approval checks. Review-only outputs never authorize
publishing. Keep private footage, scripts, account identifiers and receipts
out of public source control.
