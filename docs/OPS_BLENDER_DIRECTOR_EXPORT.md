# Blender animation director evidence exporter

Optional offline bridge from a saved Blender scene to `porchlight.ops.animation_director`. It evaluates the actual scene on every integer frame of the active scene's inclusive playback range. It does not render, modify or save the source, use workers, publish, or grant artistic approval. Verified locally with Blender 4.3.2. Blender must already be installed; normal Python unit tests skip the Blender integration fixture when unavailable.

## Run

From repository root, on a trusted local .blend only:

```sh
blender -b --disable-autoexec --python-exit-code 1 -t 2 path/to/source.blend \
  -P tools/blender_animation_director_export.py -- \
  --contract path/to/shot-contract.json --output path/to/shot-evidence.json
python -m porchlight.ops.animation_director path/to/shot-evidence.json \
  --source path/to/source.blend --output path/to/director-report.json --fail-on-warn
python -m unittest discover -s tests -p test_blender_animation_director_export.py -v
```

The script reloads exact saved disk data with execution of embedded scripts disabled, independently hashes the .blend before/after, and records SHA-256 of the contract. It must run in a dedicated Blender background process; it refuses source or contract overwrite. External dependencies (linked libraries, cache files, textures, Python drivers, simulation state) are not fingerprinted by the .blend hash; archive and review those independently before relying on evidence. Scenes relying on scripted drivers disabled by the tool may not evaluate like production. Supply self-contained reviewed scenes or separate dependency manifests. The contract must cover the complete frame range; no sampling is substituted for full frame coverage. The exporter does not tell the release queue what to do; the director is the next gate.

## Contract

The contract is separate from the exported evidence. It contains the complete `shots` director contract described in [OPS_ANIMATION_DIRECTOR.md](OPS_ANIMATION_DIRECTOR.md), with independent authored intent, time windows, contact allowances and thresholds, plus scene-local geometry mappings:

```json
{
  "scene": "Scene",
  "axes": {
    "stage": {"a": {"object": "AxisA"}, "b": {"object": "AxisB"}}
  },
  "subjects": {"hero": ["HeroMesh", "HeroFace"]},
  "collision_pairs": {
    "open": [
      {"a": "hero", "b": "far", "mesh_a": "HeroMesh", "mesh_b": "Far"},
      {"a": "parcel", "b": "counter", "mesh_a": "ParcelBox", "mesh_b": "CounterBox",
       "method": "exact_axis_aligned_cuboids"}
    ]
  },
  "contact_pairs": {
    "open": [
      {"a": "parcel", "b": "hero.hand", "point": {"object": "Hand", "offset": [0, 0, 0]}, "mesh": "ParcelBox"}
    ]
  },
  "rigs": {
    "hero": {
      "root": {"object": "Rig"},
      "joints": {
        "hip": {"object": "Rig", "bone": "Hip", "endpoint": "head"},
        "knee": {"object": "Rig", "bone": "Thigh", "endpoint": "tail"}
      },
      "feet": {
        "left": {"point": {"object": "LeftSole"},
          "support": "Floor", "support_id": "floor",
          "state_object": "LeftSole", "planted_property": "planted"}
      }
    }
  },
  "prop_owners": {
    "parcel": {"object": "ParcelBox", "method": "parent", "parent_map": {"Hand": "hero.hand"}}
  },
  "shots": []
}
```

The empty shots above is illustrative only and is rejected in actual use. The tests contain a complete working, generated three-frame fixture contract and .blend build script. Names refer to actual evaluated Blender objects in the active scene. Point specifications identify an object pivot with optional local offset or an evaluated pose-bone head/tail; offsets are in Blender scene units. Convert Blender units to metres using the scene's unit scale. Parent mappings use the actual evaluated parent's name, or `ObjectName:BoneName` for bone parenting. A plain parent relationship is the only supported ownership method; constraint-based handoffs need a new explicit evaluator. The independent ownership plan is never used to fill in measured owner values.

## What is measured, and what remains unknown

- **Camera**: uses the active evaluated scene camera each frame and calculates side of the authored XY action axis from actual axis and camera world positions. Axis endpoints are independent scene points; near-collinear side and unsupported projection are unknown. Orthographic and perspective cameras supported.
- **Subject framing**: all evaluated mesh vertices are projected onto normalized top-left canvas bounds; scenes crossing near/far clipping planes are marked unknown, not clamped. Visibility is estimated from four deterministic front-face interior ray samples per evaluated triangle, including tests for actual first-hit mesh identity and point depth. Sample count is included. This is an opaque-geometry, unweighted triangle sample estimate, not rendered-pixel coverage, alpha/transparency, silhouette percentage, motion blur, postprocessing, compositor crops, or guaranteed visibility for complex instancing. Render-only hiding, complex geometry and material effects may differ from raycasts. Always review full-speed video.
- **Collision**: `separation_only` (default) proves separation when evaluated world-space mesh AABBs are disjoint. When boxes overlap, BVH surface triangle overlap count is retained only as a diagnostic; penetration and containment are not inferred from surface hits or bounding overlap. The frame's collision status is incomplete/unknown, and the director fails the missing measurement. For specifically declared `exact_axis_aligned_cuboids`, the tool validates eight unique corner vertices, 12 face triangles, six complete triangulated faces and world-axis alignment before calculating the minimum axis translation that separates the actual cuboids. This handles containment, too. Rotation, deforming/beveled geometry or unsupported meshes become unknown rather than approximating them as boxes. The declared scope should name every pair checked; the exporter does not enumerate all scene pairs, no blanket collision exemption exists, and allowances only come from the independent director shot contract. General arbitrary mesh intersection depths require a stronger production geometry backend later.
- **Contacts**: exact configured point-to-nearest evaluated triangle-surface metric, including the authored hand/sole pivot or bone endpoints. This is not global mesh-to-mesh clearance or proof a point lies outside a solid. Mark anatomically accurate contact points independently, and use collision checks to catch penetrations.
- **Rig**: actual evaluated pose joints and root positions plus sole/support gaps; the animated custom binary `planted` property is a declared rig state, not inferred from speed. A missing property or non-unit support transform leaves foot evidence unknown; support-local displacement is physical metres. Ownership is measured from evaluated parent relation, not proximity. Missing mappings are listed in `unknown_measurements`.
- **Coverage**: every frame has its actual camera, per-frame status and unknowns. Unknown collisions, missing subjects or required contacts cannot be silently replaced with synthetic zeros. A zero measured gap or zero measured collisions is distinct from unmeasured evidence. Unknown source dependencies, unsupported rigs or inaccurate human-authored mappings still need review.

## Real local verification

The test procedurally creates a three-frame .blend with an actual evaluated armature, floor, character mesh, parented parcel, camera, and moving mesh; it executes Blender in two isolated export processes. It asserts exact source hash preservation, frame count, active camera side, projected subject geometry, measured contact, actual pose-bone endpoint, real parent ownership, and a 10 cm planted-foot slide. The general-mesh overlap is correctly UNKNOWN and fails the director; validated cuboid mode measures **0.45 m** minimum separation translation during containment and also fails because no allowlisted collision exists. Both paths are real Blender geometry, not premade audit JSON. No production scene or release was touched.

