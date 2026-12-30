# PlotRoar private asset catalog
The catalog is a lightweight SQLite index for assets already made or expressly supplied for PlotRoar. It stores metadata and a SHA-256 of each actual file, not the asset bytes. Python 3.10+ standard library only. **Do not put the database, private assets, or production scene manifest in a public repository.** The index has no internet download, source acquisition, rendering, or publishing functionality. No rights are inferred from file extension, technical presence or a URL.

## Usage
From the repository root, configure a private writable database and a private media root that already exists. The following paths and assets are examples; replace them with verified local values using an authorized workspace.

```sh
DB="$HOME/.local/share/plotroar/assets.sqlite"
ROOT="$HOME/plotroar-assets"
mkdir -p "$ROOT"

python -m porchlight.ops.assets --db "$DB" --root "$ROOT" register   props/banana-v2.glb --asset-id banana-v2   --name 'Curved Banana' --kind prop --variant ripe --version 2   --label food --label market --label kitchen   --scale-m 0.25 0.05 0.05 --contact right_hand_grip --rig R15
```

Default rights are unknown and status is review, so this item is discoverable but cannot enter a production manifest. Review provenance and valid rights before explicitly enabling it; the statements below are examples for studio-owned assets and must be truthful for the selected file.

```sh
python -m porchlight.ops.assets --db "$DB" --root "$ROOT" review banana-v2   --source 'PlotRoar original' --license 'Studio-owned'   --rights approved --status active
python -m porchlight.ops.assets --db "$DB" --root "$ROOT" search 'banana market'   --kind prop --rig R15 --approved-only
python -m porchlight.ops.assets --db "$DB" --root "$ROOT" audit
python -m porchlight.ops.assets --db "$DB" --root "$ROOT" manifest kitchen-001 banana-v2
```

Commands emit JSON. Audit returns 2 if any issues exist, including missing/invalid hashes, changed or missing files, unknown/restricted/rejected rights, unknown provenance or non-active status. Manifest returns 2 for a missing, duplicate, unavailable, non-active, changed or non-approved selected asset. Scene planners can use the resulting ordered array of IDs, SHA-256s, variant/version, dimensions, contacts and rig compatibility. A rendering worker should resolve the asset ID in its own authorized private asset locator and independently verify the declared digest before opening the file. Catalog search and manifest deliberately do not disclose private local paths.

## Data conventions
- Kind: character, prop, environment, rig, animation, vfx.
- Asset ID: stable across deployments, unique to a specific version/variant. Use a new ID and version number for a changed file; same-content aliases are rejected to catch duplicates.
- Scale: meters along X/Y/Z, strictly finite and positive; omit if not measured. Contacts: tags naming real interaction anchors (e.g. right_hand_grip, hinge_pin, wheel_contact). Rig compatibility: only manually verified rig names.
- Labels: searchable semantic terms (object, genre, function, environment). Search splits case-insensitive words across separators; results must cover every query term and rank based on names, labels, IDs, kind, variant, contacts and compatible rigs. Optional exact label/type/rig filters and approved-only switch prevent incompatible lookup results.
- Source: a provenance label or public HTTPS URL without credentials, query or fragment. License: a reviewed rights statement or exact license identifier. Never enter credentials, private paths, personal information or presigned links in metadata fields.
- Rights: approved, unknown, restricted, rejected. Status: active, review, retired. Rights must reflect actual authorization, not creative preferences. Studio-produced assets should be recorded as such only on verification. Metadata alone does not prove legal rights.
- Files must be under the configured private root. Symlinks escaping that root are rejected. A root is resolved locally, and only the relative locator sits in SQLite. A newly-created private DB uses mode 0600. Place the DB and its parent directory in private storage and protect backups appropriately.

## Tests and constraints
```sh
python -m unittest discover -s tests -p 'test_ops_assets.py' -v
```
Synthetic fixture files exercise actual hash verification, duplicate handling, version immutability, ranking, rights checks, CLI output and path escape controls. Catalog metadata is supplied by the operator, not inferred from rendered geometry. This module is an index and scene-planning gate, not a Blender import, rig validator, motion verifier, asset file converter or geometry collision checker. Do not represent a metadata entry as a verified 3D asset without a separate visual and technical review.
