# Evaluated constraint-driven prop handoff

Additive enhancement to the existing Blender Animation Director exporter. It supports a single mesh prop moving from hand A to hand B to a table through native, animated Child Of constraints. It emits measured geometry for the existing director schema; it never edits, saves or renders a production scene.

## Contract extension

Keep the independent shot ownership_plan, transfers, required_contacts and collision_allowances exactly as in OPS_ANIMATION_DIRECTOR.md. The new method for a prop in the export contract is:

    "prop_owners": {
      "parcel": {
        "method": "child_of",
        "object": "Parcel", "mesh": "Parcel",
        "max_transition_m": 0.05,
        "max_transition_rad": 0.10,
        "max_transition_scale": 0.01,
        "constraint_map": {
          "GripA": {
            "target": "HandA", "holder": "actor_a.hand",
            "contact_endpoint": "actor_a.hand",
            "point": {"object": "HandA", "offset": [0.10, 0, 0]}
          },
          "GripB": {
            "target": "HandB", "holder": "actor_b.hand",
            "contact_endpoint": "actor_b.hand",
            "point": {"object": "HandB", "offset": [0.10, 0, 0]}
          },
          "SetDown": {
            "target": "Table", "holder": null,
            "contact_endpoint": "table",
            "point": {"object": "Table", "offset": [0, 0, 0.05]}
          }
        }
      }
    }

Offsets above are illustrative scene units and must be authored to the real grip/contact geometry. A null holder denotes set down/free from any hand; it still requires the active table constraint and measured support endpoint. Bone subtargets can be mapped by providing subtarget plus the same bone in point (head/tail), though only object-target constraints are independently tested here. Contact measurement uses the evaluated target point and nearest triangle surface of the exact constrained mesh. Do not add duplicate static contact pairs for dynamically measured owner endpoints.

Use an independent ownership_plan in each shot with inclusive frame windows, holder, physical endpoint and gap threshold. Describe each transition (old→new owner) in transfers. A handoff to the table uses to:null and the table's declared required physical contact. Collision scope/pair mappings, contact tolerances and narrow allowed penetrations remain independently configured in the director. Never add a broad allowance just because an object is attached. The exporter retains original disjoint-AABB/validated cuboid collision measurements; unresolved arbitrary mesh intersections stay unknown.

## Actual evidence and limits

The exporter reads evaluated animation constraint names, types, mute states, target object/subtarget and influence from the dependency graph each frame. Only a single known, valid, complete-transform Child Of constraint at full influence (within 1e-5) proves exclusive ownership. Other active transform constraints, missing mapped constraints/targets, invalid or partial-axis constraints, parent-plus-constraint mixes, 0.5/0.5 overlaps or zero active constraints are UNKNOWN. The older parent mode rejects active constraint mixtures as ambiguous rather than guessing.

Each prop emits prop_handoffs diagnostics: evaluated world translation in metres, world quaternion, scale, active constraints and effective influences, resolved actual holder when available, active grip point-to-surface gap, and transfer translation/rotation/scale differences when the active constraint changes from the previous consecutive frame. Explicit time/scene cuts reset spatial comparison at their boundary. Transition bounds are producer-authored tolerances, not universal artistic laws. If the measured jump exceeds any bound, mark handoff FAIL and withhold accepted owner from the director's regular prop_owners record. Unknown states likewise omit the accepted owner. The unaccepted owner/contact records cause the existing director to fail under its corresponding required ownership/contact plan. Recovery from an ambiguous preceding frame cannot prove continuity, so it remains unknown at that transition. Measured details stay in diagnostic output for repair, without bypassing failure.

This is evidence for scoped constraint transfer and active-grip-point geometry only. It does not infer ownership from proximity, prove simultaneous multi-hand choreography, solve soft blend weights, measure global mesh clearance, deform grip fingers, guarantee contact pressure, anti-slip, or cinematic quality. Object-target single-mesh Child Of mode is tested; don't claim untested bone-target or multi-mesh support. It checks full sampled frame range, not subframe shutter motion. Continue using the original independent director, actual mesh collision/visibility checks and media QC.

## Run

    blender -b --disable-autoexec --python-exit-code 1 -t 2 source.blend -P tools/blender_animation_director_export.py -- --contract handoff-contract.json --output evidence.json
    python -m porchlight.ops.animation_director evidence.json --source source.blend --output director-report.json --fail-on-warn

    python -m unittest discover -s tests -p test_blender_constraint_handoff.py -v

The optional integration test creates native six-frame Child Of fixtures with two hand targets and real table mesh, uses actual evaluated Blender 4.3.2 geometry for all frames, and checks file SHA preservation. Valid motion switches A→B→table with 0.02 m steps and zero-within-tolerance grip gaps and no table penetration. Deliberate 0.5/0.5 blended ownership yields UNKNOWN and director FAIL; the deliberate 0.4 m jump reports the measured discontinuity and director FAIL. Overall successful fixture may still WARN for unrelated omitted character rig and framing contracts; scoped contact, collision and ownership should PASS. No Blender 4.0.x runtime test is claimed, although native Child Of, dependency graph, Quaternion and BVH APIs are established Blender features.
