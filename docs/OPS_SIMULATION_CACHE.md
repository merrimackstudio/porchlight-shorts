# Native simulation cache lab

Small, original set-dressing simulations belong in a reproducible shot asset,
not in expensive, repeated render jobs. This optional offline lab uses Blender's
native cloth and rigid-body solvers and stores evaluated world-space samples
rather than pretending a formula is physics. It complements, and does not
change, the frame-rendering pipeline.

## Run from repository root

```sh
python -m porchlight.ops.simulation_cache fixture /tmp/source.json --frames 48 --seed 17
python -m porchlight.ops.simulation_cache bake /tmp/source.json /tmp/cache.json
python -m porchlight.ops.simulation_cache verify /tmp/source.json /tmp/cache.json
python -m porchlight.ops.simulation_cache replay /tmp/source.json /tmp/cache.json
```

Requirements: Blender with native cloth and Bullet rigid bodies, Python 3.11+.
No network, assets, sound, API or publishing. Use trusted project-local native
script only; the wrapper creates the scene from bounded numeric JSON, never
opens arbitrary blend files or imports external scripts. The default fixture
has an 81-vertex flag draping toward a passive plane, one pinned side, and three
falling spherical props spatially separated from cloth. The seed determines
their lateral initial jitter. Duration 24–120 frames, exact integer frame 1 to
end inclusive at 24 fps; the verification also requires actual floor contact,
so a short requested duration can legitimately fail. Maximum 32 MiB per JSON
file, 1024 cloth vertices, 3 fixed props, two Blender CPU threads, 180-second
process timeout. Outputs are non-overwriting; a failed bake or validation
does not commit its output cache.

The cache includes exact source-file SHA-256 and exact native producer script
SHA-256, the Blender solver version, explicit settings/seed, stable quad
topology and pin indices, complete ordered integer frames, cloth vertices in
world coordinates and rigid body positions and WXYZ quaternions. Renderers can
read a selected verified sample directly without advancing the solver. This is
a **sampled mesh/transform cache**, not the native point-cache format or a
general-purpose physics editor. Both native caches must report `is_baked`
before the tool records samples. The verification command rejects incomplete
frames, changed topology, non-finite or out-of-bounds coordinates, invalid
quaternions, drifted pins, below-floor contacts and rigid sphere overlap beyond
configured tolerances; it also checks for observed motion and ground contact.
Record the returned cache digest alongside the shot asset revision. Producer
SHA and bake flags are provenance fields, not cryptographic attestation of who
ran Blender.

Replay opens a fresh Blender process with no physics modifiers, reconstructs
the cloth mesh and spheres in reverse order, and compares all reconstructed
vertices and transforms to the stored samples exactly. This decouples frame
sampling order from simulation, but does not establish cross-version native
solver determinism, subframe motion, render pixel equality or aesthetic quality.
The fixture checks only sampled ground, pins and rigid sphere pair clearance:
not continuous collision detection, self-intersection, arbitrary meshes,
cloth/prop interactions, fractures or artistic approval. A production shot
still needs its own topology, collider and visual reviews.

## Observed local proof

Blender 4.3.2, default 48-frame/2-second fixture, 81 vertices and 3 rigid props:
two independent native bakes produced the identical complete JSON SHA-256
`25104d0501fadb7ce0920be813332ed503c83ed52b8718e8f8016c26a8ccbcd7`
(before unrelated source wrapper formatting). Both native cache flags passed.
Observed maximum pin drift 0, cloth minimum Z 0.0116873 m, rigid floor
clearance minimum -0.00378313 m (within 0.025 m tolerance), rigid pair clearance
minimum 0.220294 m, maximum cloth displacement 1.98477 m and rigid displacement
0.973783 m. Reverse-order native replay matched every sampled value. The same
checks run in optional native tests when Blender is installed.

## Primary workflow references

- Blender Studio, [Effects](https://studio.blender.org/tools/artist-guide/shot-production/effects):
  use explicit effect assets and bounded native caches where needed; not all
  effects require simulation.
- Blender 4.0, [Cloth cache](https://docs.blender.org/manual/en/4.0/physics/cloth/settings/cache.html):
  define frame range, bake, and invalidate after mesh changes.
- Blender 4.0, [Rigid Body World](https://docs.blender.org/manual/en/4.0/physics/rigid_body/world.html):
  solver world collection and cache configuration.
