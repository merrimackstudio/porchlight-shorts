# Studio production suite

The six local optional modules bring film-production practices into a small
Blender-first pipeline. They supplement the existing production controller,
not replace it. Rendering contracts, worker thermal/credit rules, private
review and release authorization remain independent.

1. [Storyboard and animatic](OPS_ANIMATIC_STUDIO.md): plan and test the exact
   edit before committing expensive render frames. Real FFmpeg previews and
   optional native OpenTimelineIO interchange.
2. [Character performance library](OPS_PERFORMANCE_LIBRARY.md): reuse
   original poses and native actions, retarget compatible proportions, verify
   scoped foot and hand contacts; non-destructive source preservation.
3. [Shot review ledger](OPS_SHOT_REVIEW.md): exact frames, dependency hashes,
   versioned stages, reviewed corrections and append-only audit.
4. [Lighting and compositing](OPS_LIGHTING_COMPOSITING.md): motivated light,
   AgX color, native passes and measured preview checks, with a separate EXR
   experimentation lane. No change to the current RGB production contract.
5. [Environment factory](OPS_ENVIRONMENT_FACTORY.md): original deterministic
   street and interior blockouts, version-pinned casting, native instancing
   and static clearance.
6. [Simulation cache](OPS_SIMULATION_CACHE.md): bounded native cloth and rigid
   physics proof, exact sample provenance and solver-independent replay
   for the verified fixture.

This is inspired by real open studio workflows including
[Blender Studio](https://studio.blender.org/tools/), [Kitsu](https://kitsu.cg-wire.com/),
[OpenUSD](https://openusd.org/release/intro.html), and
[Academy Software Foundation](https://www.aswf.io/). It is not an install or
claim of integration of those full studio stacks.

Use local synthetic/native proofs first; test the actual production version and
worker architecture before changing render jobs. A result in the dashboard
means the module is available, not that every current shot has applied it or
passed artistic review. Keep production assets, approvals, speech and caches
outside the public source repository.

The optional [authenticated shot-review panel](OPS_SHOT_REVIEW_COCKPIT.md) makes exact-version review decisions and annotations available from the existing owner cockpit.
