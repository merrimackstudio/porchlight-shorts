# Animation Director: shot-by-shot motion evidence gate

The director independently validates **explicit measurements** from the evaluated animation against a shot contract. It audits every declared production frame, rather than equating a scene-level zero-collision count or a good-looking still image with finished animation. It complements `porchlight.art.collision`, `framing_audit`, `prop_audit`, rig checks, and `porchlight.ops.media_qc`; it does not replace them. It never runs Blender, renders, calls a network service, consumes credits, modifies the source, approves artwork, or publishes. `artistic_approval` and `release_authorized` are always `false`.

## Run

From repository root, Python 3.10+ (stdlib only):

```bash
python -m porchlight.ops.animation_director shot-evidence.json \
  --source actual-animation-source.blend --output director-report.json --fail-on-warn
python -m unittest discover -s tests -p test_ops_animation_director.py -v
```

Exit 1 means FAIL, or WARN if `--fail-on-warn`; default WARN exit is 0. The report always contains a verdict and per-shot checks, frame ranges, intent, counts of missing measurements, warning/failure examples (up to 20 each check), and measurement/frame coverage fractions. Coverage describes the declared checks actually evaluated, not the fraction of all possible defects found. Missing source file or hash mismatch fails when `--source` is supplied; when absent the report warns that the source hash is unverified. Both the evidence file hash and supplied source verification are recorded. A supplied corrupt/malformed evidence file fails; duplicate/out-of-range/missing frames never become PASS. There is no state change to the release queue.

## Input schema and coordinate rules

Use one JSON object, `schema: "plotroar-animation-evidence-v1"`, `exporter` (measuring tool identity/version), `source_sha256` (lowercase SHA-256 of exact original source), `fps`, inclusive `first_frame` and `last_frame`, contiguous ordered exhaustive `shots`, and complete `frames` records. All world/relative positions and gaps are metres; bounds are normalized top-left coordinates (x right, y down) independent of resolution. The following deliberately tiny example describes synthetic measurements, not actual production results. The test's `fixture()` contains a complete two-shot example with a handoff.

```json
{
  "schema": "plotroar-animation-evidence-v1",
  "exporter": "local-evaluated-geometry-export/1",
  "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "fps": 24, "first_frame": 1, "last_frame": 1,
  "shots": [{
    "id": "establish", "start": 1, "end": 1,
    "scene": "market", "axis_id": "counter-axis", "camera_side": 1, "camera_id": "wide-camera",
    "intent": "Establish the parcel and the counter", "cut_intent": "open", "cut_reason": "Set geography",
    "collision_scope": "Actual evaluated rig, floor and parcel surface pairs; no solid containment test",
    "rigs": {"hero": {
      "bones": [{"parent": "shoulder", "child": "elbow", "length_m": 0.3, "tolerance_m": 0.01}],
      "feet": ["left"], "plant_windows": [{"foot": "left", "support": "floor"}],
      "foot_slip_m": 0.025, "foot_support_gap_m": 0.015,
      "root_speed_mps": 8.0, "joint_speed_mps": 8.0
    }},
    "collision_allowances": [{"a": "parcel", "b": "hero.hand", "max_depth_m": 0.005, "reason": "Intended grip"}],
    "required_contacts": [{"a": "parcel", "b": "hero.hand", "max_gap_m": 0.02}],
    "subjects": [{"id": "hero", "safe_zone": [0.08, 0.10, 0.82, 0.78], "min_visible_fraction": 0.9,
                  "min_in_zone_fraction": 0.85, "min_screen_area": 0.05, "max_screen_area": 0.5}],
    "ownership_plan": [{"prop": "parcel", "holder": "hero.hand", "contact_endpoint": "hero.hand", "max_gap_m": 0.02}],
    "transfers": []
  }],
  "frames": [{
    "frame": 1, "shot_id": "establish",
    "camera": {"id": "wide-camera", "axis_id": "counter-axis", "side": 1},
    "collision_evaluated": true, "collisions": [{"a": "hero.hand", "b": "parcel", "depth_m": 0.001}],
    "contacts_evaluated": true, "contacts": [{"a": "hero.hand", "b": "parcel", "gap_m": 0.002}],
    "rigs": {"hero": {"root_m": [0, 0, 0.85], "joints_m": {"shoulder": [0, 0, 1.3], "elbow": [0.3, 0, 1.3]},
                     "feet": {"left": {"planted": true, "support": "floor", "support_local_m": [0, 0, 0], "support_gap_m": 0.001}}}},
    "subject_boxes": {"hero": {"bbox": [0.3, 0.2, 0.6, 0.7], "visible_fraction": 0.98}},
    "prop_owners": {"parcel": "hero.hand"}
  }]
}
```

`start` and `end` on per-shot allowances, contacts, subject, ownership, transfer and plant-window declarations are inclusive; omitted means full shot. Narrow the windows to the actual planned action. The director does not infer ownership or contact from proximity without the explicit evidence. A frame with zero measured collisions must still declare `collision_evaluated: true` and `collisions: []`; do not use that as a generic placeholder if geometry was never measured. A measured contact of zero gap is distinct from a missing contact measurement. Held prop `holder` must equal the contact endpoint; for free/laid-down props use explicit `holder: null` and optionally require the prop's support endpoint. An intended transfer is `{ "start": 56, "end": 58, "prop": "parcel", "from": "hero.hand", "to": "other.hand", "reason": "Hand-off" }`; their new owner must match the ownership window at the actual transition and physical hold must be measured. A non-observed declared transfer fails.

## Director checks

- **Coverage** requires each exact frame and shot ID; shot ranges may not overlap or leave gaps. Sparse contact sheets are helpful manual evidence but are not sufficient here.
- **Collision** uses provided actual pair IDs and measured penetration depth. An allowed touch is exact pair, explicit time interval, maximum depth, and reason; every overlapping allowance must accept the measured depth. Unlisted or too-deep collisions fail. There are no blanket exclusions for touching characters. Scope and evaluation marks are required on every frame; incomplete collision scope does not prove exhaustive mesh or containment checks.
- **Contact and prop ownership** check required pair gap, declared owner, physical holder contact, actual versus declared ownership changes (including across continuous shots), and missing handoffs. Undeclared changes and measured gaps over tolerance fail.
- **Foot planting** measures cumulative displacement from the beginning of the current planted interval, in the **support object's local coordinate system** so a moving platform can be handled without world-space false positives. Continuity is maintained across continuous cuts in the same scene. A planted support cannot change without lifting; surface gap and authored plant windows are tested. A missing authored plant schedule warns because supplied `planted` flags alone cannot tell whether a stance was intended. Unknown foot data does not count as a passed test.
- **Limb integrity** compares actual world joint-to-joint lengths to rig specifications, root motion speed to a declared cap, and relative limb displacement rates. An abrupt joint motion warns so a deliberate fast gesture can be reviewed; a bone length deviation or extreme root motion fails. This checks skeleton/pivot consistency, not skin mesh topology, shoulder seams, muscle deformation, or lip-sync.
- **Camera/subject framing** compares actual evaluated camera identity, axis and side with the shot plan. It checks projected bounding rectangles, fraction inside declared safe zone, screen area range and separately supplied estimated actual visibility. Cropped or obscured important subjects fail their specific shot plan; an intentionally tight prop insert should declare the correct subject/small region, rather than weakening every frame's coverage. No rendered-image saliency or object recognition is performed. If actual visibility cannot be measured, don't copy frame bounds as a substitute; the gap must be resolved by exporter/reviewer.
- **Cut intent and continuity** require a descriptive new-information purpose, authorized cut category and rationale. Categories: `open`, `continuous`, `establish`, `reverse`, `insert`, `axis_reestablish`, `time_jump`, `scene_change`. Same scene/action-axis shots must preserve camera side except a documented re-establishing/temporal cut. Changed scene requires explicit scene/temporal cut. Continuous adjacent frames are examined for shared character root jumps and prop ownership discontinuities; temporal cut intents explicitly reset spatial comparisons and should be reviewed editorially. The tool validates declared consistency, not whether a joke lands or a cut tells enough new information.

## Feeding real evidence from the existing production pipeline

The existing `porchlight.motion_export` produces **planned** gait/acting samples (`porchlight.motion.v1`); it does not contain actual evaluated collision meshes, camera screen boxes, ownership, pose-bone positions or full shot frame evidence. The existing `tools/blender_motion_bridge.py` bakes named object pivots and reports aggregate stance errors, while `tools/audit_reveal_motion.py` performs existing saved-scene audits. Those aggregate reports are useful separate evidence, but must **not** be silently re-labeled as per-frame director evidence.

For future integration, a producer-owned Blender or renderer exporter should sample each *evaluated* frame (Blender `scene.frame_set(frame)`, dependency graph evaluated objects/rig transforms), use exact geometry IDs/pair depths from the existing collision system or an independently documented surface measurement, compute actual contact gaps prior to rounding, emit feet relative to support transforms and real world joint positions, project subject bounds to a top-left normalized camera canvas, and provide actual occlusion visibility only if measured. The older `framing_audit.project` uses y-up projection, so convert to y-down when exporting boxes; its in-frame coverage alone is not actual occlusion visibility. Bind exported evidence to the exact source hash and preserve the unmodified original audit reports separately. Feed planned cut/ownership/contact windows from the script/storyboard independently of actual measurements. Review wide, mid and close/reaction cuts and full-speed shot continuity alongside these quantitative checks. None of the production source files available in the restored main code checkout contains this complete per-frame evaluated schema, so there is no verified production director PASS in this change.

Then run `media_qc` separately on the exact rendered master for decoded duration/count, audio and caption signal quality and cryptographic render-bound collision provenance. This director's report is explicitly not the `plotroar-collision-evidence-v1` master manifest used by `media_qc`; an approved producer may link both original reports in a separate release artifact. Never turn synthetic fixtures into production quality evidence.
