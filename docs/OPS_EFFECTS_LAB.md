# Effects Lab: evaluated ground cues and bounded prop dynamics

An additive original-effects planning tool, complementing the existing art/action_fx.py and art/effects.py render primitives. The older module already supports deterministic renderer-native touchdown effects, glowing sole/paw marks, particles and charge cues. Effects Lab is a separate Blender-coordinate, evidence-aware authoring layer: measured-ground contact binding; plane-oriented marks and softened inverse-square-relative light; scoped continuous particle obstruction/occlusion; phased energy trails; fixed-pivot hinge motion; multi-flight prop bounce with anchored secondary squash and resting persistence. No external asset, music, paid generation or physics engine installation.

## Portable planner

    python -m porchlight.ops.effects_lab effects-config.json --output effects-plan.json

The contract contains integer fps 12–60 and frame_count 1–3601. Each event has a unique id, kind, frame (1-based), life_s and optional priority 0–100 / integer seed. Positions are finite world XYZ metres, +Z up, +Y forward. Up to 128 events and 128 authored static obstacle axis-aligned boxes (min_m/max_m) per plan. Optional camera_m is a static world point. max_active, max_particles, max_lights and max_props are independently bounded; effect budgets use deterministic priority/event/frame tie-breaking, with explicit budget_omissions for suppressed work. Props persist even after their cue lifetime, independent of the visual FX budget; exceeding persistent prop budget is rejected rather than silently removing geometry.

Example:

    {
      "fps":24, "frame_count":48,
      "events":[
        {"id":"step", "kind":"footprint", "frame":1, "life_s":0.8, "heading":[0,1,0], "power_w":30},
        {"id":"box","kind":"drop","frame":1,"life_s":2,
         "center_m":[1,1,1], "half_extents_m":[0.1,0.1,0.2],
         "floor_z_m":0, "restitution":0.45, "velocity_mps":[0.1,0,0]},
        {"id":"lid","kind":"hinge","frame":1,"life_s":1.5,
         "pivot_m":[2,0,0.4],"center_offset_m":[0.2,0,0],
         "axis":[0,1,0],"angle_rad":1.57,"overshoot_rad":0.08}
      ],
      "surface_evidence":[
        {"measurement":"evaluated_surface","event_id":"step","frame":1,
         "source_sha256":"<exact 64 lowercase hex source SHA-256>",
         "support":"Floor","point_m":[0,0,0],"normal":[0,0,1],"gap_m":0.001}
      ]
    }

The above placeholder hash is deliberately not valid: use the actual source hash plus actual evaluated surface hit. No grounded footprint, dust or sparks is silently emitted without matching cue frame/ID, source-hash metadata, valid support identity and normal, and contact gap within tolerance. The plain Python planner checks the evidence shape, not the external source bytes or scene; independent producer verification is required. Native Blender adapter below derives actual evidence from the saved geometry.

- **Footprints** freeze the measured ground hit in world coordinates and orient the mark tangent to support normal and heading, with small normal offset. Native point light power decays with age; softened inverse-square relative probe value is not rendered lux.
- **Dust/sparks** have deterministic distinct velocity/size styles; sparks emit timed streak tails, dust soft motes. Continuous quadratic flight history is analytically tested against expanded declared obstacle AABBs, permanently suppressing a particle once it intersects a box. A camera-to-particle proxy ray gives scoped occlusion. Missing camera yields UNKNOWN, not clear. Obstacle proxies are conservative and static, not real animated geometry, glass/alpha or full rendered occlusion; author bounds independently and exclude the intended supporting plane from obstruction proxies.
- **Energy** requires origin_m and target_m, optional charge_fraction (0.05–0.95); anchored charge, eased travel and timed tail data; declared obstacle intersection suppresses the current trail segment. Not a simulated projectile or physics/collision response.
- **Drop** uses an analytic gravity trajectory with coefficient of restitution and explicit horizontal support plane. Assumes centered axis-aligned box, no rotation, finite release, bounded hops, damped horizontal travel and settle. Volume-preserving impact squash begins/ends smoothly, with lowest face anchored to its computed floor gap. After motion settles the prop stays present. Arbitrary mesh collisions or nonhorizontal support are UNKNOWN.
- **Hinge** maintains a fixed pivot, axis, distance and C2 opening/overshoot/settle timing; no automatic swept mesh containment proof.

## Optional native Blender bridge

    blender -b --disable-autoexec --python-exit-code 1 -t 2 source.blend       -P tools/blender_effects_lab.py -- --config effects-config.json --output effects-baked.blend --report evaluated-effects.json

Use a trusted saved scene with frame range/FPS matching the contract; no source overwrite. Add mappings:

    "surface_map": {"step":{"contact_object":"LeftSoleMarker","support_object":"Floor","offset":[0,0,0]}},
    "drop_object_map": {"box":"ParcelBox"},
    "drop_support_map": {"box":"Floor"}

The actual dependency graph is raycast downward from slightly above the configured sole marker. The hit must be the named support object and not above/bury the sole. The source's SHA-256 and actual contact data replace supplied evidence. Offsets are scene-local units. Native footprint tread quads are created from original procedural geometry, oriented to actual support normal, with animated emission and a real Blender POINT light. Material/lighting is not rendered for review. The mark is intentionally frozen in touchdown world coordinates; moving, curved or deforming supports require additional per-frame real mesh audits.

Box bake accepts only clean, unparented, unconstrained, unmodified axis-aligned cuboid mesh with exact matching half extents and unit scale. It writes keyed location and squash scale channels into a **new** .blend, then checks actual evaluated world vertices and all bottom corner rays to the named support mesh. It reports measured gap, center error and support hit; native smoke/dust, sparks, energy and hinges are **not** baked by this adapter and are explicitly listed as unbaked planned events. No arbitrary-mesh collision or whole-scene containment status is claimed. No artistic/release approvals.

Run the original director exporter and media QC on actual production output separately. All tests are offline and source-preserving.

## Tests

    python -m unittest discover -s tests -p test_ops_effects_lab.py -v

Seven tests verify source-shape binding, falloff, deterministic collision/occlusion proxy, analytic bounce floor gap/squash volume and settled persistence, fixed hinge pivot, explicit budgets, CLI, and an optional Blender 4.3.2 fixture. The real fixture creates a local plane cuboid, sole marker and clean box and tests actual support at the sole (1 mm gap), 12 footprint frames and animated light decay, 48 evaluated bounce frames and four bottom-corner support rays on each. Synthetic evidence does not establish finished production quality. Blender integration is explicitly skipped when Blender is unavailable.
