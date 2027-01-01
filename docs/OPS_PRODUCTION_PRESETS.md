# Deterministic production presets and character review

This is an opt-in bridge across the existing private asset catalog and original
performance/retarget library. It neither changes `porchlight.toml` nor dispatches,
renders, publishes, purchases, or grants rights. The preset is a planning contract
for review; a real production worker must separately prove that it can execute it.

From the repository root:

```sh
python -m porchlight.ops.production_presets list
python -m porchlight.ops.assets --db "$DB" --root "$ROOT" search   --license MIT --source 'PlotRoar original' --approved-only
python -m porchlight.ops.production_presets build   --db "$DB" --root "$ROOT" --scene kitchen-001 --asset actor-v2   --asset parcel-v1 --preset town-review --action offer_parcel   --duration 1.5 --scale 1.2 --output /private/reviews/kitchen-001-v1
python -m porchlight.ops.production_presets verify   --db "$DB" --root "$ROOT" --output /private/reviews/kitchen-001-v1
```

Use real existing private directories and catalog asset IDs. The destination
parent must already exist; the new review directory cannot overwrite existing
work. Registration and rights decisions follow [the existing catalog](OPS_ASSETS.md).

Presets: town-review is 720×1280 at 24 fps, town-master is 1080×1920 at
24 fps. Both define a 60-second/1,440-frame episode contract and native 3D town
art direction. They are explicit version-1 options, not automatic renderer configs.
Extend the validated preset registry deliberately if a different contract is needed.

The deterministic private bundle contains:

- `manifest.json`: preset, scene and ordered verified assets with exact SHA-256
  and reviewed rights metadata; retarget-input SHA-256; evidence and artifact
  SHA-256; explicit no artistic/release approval.
- `performance.json`: exact authored analytic joint samples, contact plans,
  failures and limitations from the existing performance library.
- `performance-contact-sheet.svg`: five evenly sampled front and side skeletal
  sketches projected from those joint coordinates. Red outlines indicate
  failed sampled chain endpoints. Open the SVG locally for quick review.
  This is not a mesh render, character likeness, balance/collision test, or a
  guarantee of motion quality. Use native Blender evaluation and rendered
  footage review independently before committing a production shot.

The `verify` command rebuilds the artifacts from current catalog and preset
inputs, checks byte-for-byte determinism, and fails for changed source hashes,
rights revocation, changed preset semantics or modified files. If a new bundle is
needed, choose a new output version rather than editing the old manifest.
Return code 2 means invalid/changed input or failed planned performance. A failed
performance bundle can still provide useful review evidence; it is not approval.

Catalog search now includes reviewed license terms; optional exact license and
source filters narrow the existing ranked search. License labels are case-insensitive;
source matches exact text (including URL path case). Search is discovery, not
proof of current rights or file integrity; production selection always goes
through the manifest gate. No new external asset sources or licenses are implied.

Run focused tests:

```sh
python -m unittest discover -s tests -p test_ops_production_presets.py -v
```
