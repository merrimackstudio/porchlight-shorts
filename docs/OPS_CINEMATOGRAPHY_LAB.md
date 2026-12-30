# Cinematography Lab

Local metric shot planning driven by declared story beats and measured set/object bounds. It searches concrete camera positions and lenses, preserving motivated cut purpose and exact frame budget rather than selecting a generic pattern. Camera planning complements Scene Layout Lab's scene topology, Animation Director's evaluated frame evidence, and final render/phone review. It does not render, animate, select music, authorize upload, or claim viewership outcomes.

Python 3.10+ standard library, no network or paid services.

```sh
python -m porchlight.ops.cinematography_lab private-story-shot-input.json > private-shot-plan.json
```

A valid report has contiguous inclusive frame numbers (the timeline begins at one), duration and input SHA-256. Exit 2 means invalid input or one or more unplanned cameras; the unresolved frames are kept explicitly as UNPLANNED rather than omitted or silently replaced. WARN means review the listed gaps. PASS means declared planning checks passed, not that a rendered sequence was inspected.

## Schema

The top-level JSON requires integer `fps` (12–120), `units:"m"`, nonempty `rooms`, `objects` and ordered `beats`. Each room/object/beat requires its own unique ID. All physical coordinates are world XYZ meters, Z up. AABB box is `[xmin,ymin,zmin,xmax,ymax,zmax]`. Optional `aspect` defaults to 9/16, `sensor_height_mm` defaults to 36 if portrait, 24 if landscape, and `safe_zone` is normalized [left,top,right,bottom]. Default zones are conservative editorial assumptions, not official platform guarantees; measure actual mobile overlays.

```json
{
  "units":"m", "fps":24, "aspect":0.5625,
  "rooms":[{"id":"cafe","box":[0,0,0,14,12,3.5],
    "axis":[[5,6],[8,6]],"initial_axis_side":1}],
  "objects":[
    {"id":"speaker","room":"cafe","box":[4.7,5.7,0,5.4,6.3,1.8],"camera_blocker":false},
    {"id":"listener","room":"cafe","box":[7.7,5.7,0,8.4,6.3,1.7],"camera_blocker":false},
    {"id":"receipt","room":"cafe","box":[6.26,5.88,0.9,6.44,6.12,0.91],"camera_blocker":false}
  ],
  "beats":[
    {"id":"open","room":"cafe","kind":"establish","duration_frames":72,
      "focus":["speaker","listener"],"intent":"Establish the two opposing actors in the cafe."},
    {"id":"ask","room":"cafe","kind":"dialogue","duration_frames":48,
      "focus":["speaker"],"eyeline":["speaker","listener"],"intent":"The speaker questions the charge."},
    {"id":"proof","room":"cafe","kind":"reveal","duration_frames":60,
      "focus":["speaker"],"evidence":["receipt"],"reaction_target":"listener",
      "intent":"Isolate the receipt, then reveal the listener's reaction."}
  ]
}
```

- `rooms[].axis`: optional measured interaction line of two distinct XY positions; `initial_axis_side` optional +1/-1 lock. Without line geometry, axis cannot be verified and warns. To re-establish a new camera side of the existing line, specify `reset_axis:true` **only** on a wide establish/transition beat; this is explicit permission to choose either side, not an automatic crossing. Separate room lines are independent.
- `objects[].camera_blocker`: explicit whether static envelope should act as camera obstacle. Omission warns and is conservatively treated as blocking. Set false only for nonblocking planning geometry; when an actor/prop itself is a shot target its own box is excluded from blocker checks. Use separate object IDs for head/torso/detail bounds when closer compositions should frame those pieces; full-body envelopes cannot correctly describe close facial coverage.
- Beat kinds: establish, transition, dialogue, action, reveal, reaction, cliffhanger. Each requires nonempty `intent`, exact `duration_frames`, and distinct same-room `focus` IDs. A wide establishes spatial relationship; dialogue centers the designated speaker/targets; action uses medium-wide spatial composition; reveal frames declared evidence, not an invented prop; reaction centers exactly the explicitly supplied reaction target.
- Optional `evidence` IDs are required conceptually for reveal and absence warns. Optional `reaction_target` adds a shot only when the original beat can afford two minimum-length shots; the split is 67/33 with exact frame conservation. Optional `eyeline:[from,to]` plans a center-to-center gaze direction; actual eye orientation remains unmeasured. Dialogue without explicit eyeline warns. Optional movement object `{"start":[x,y,z],"end":[x,y,z],"screen_direction":"left"|"right"|"any"}` uses actual projected displacement; action without it warns. This is directional continuity, not motion path or tracking-camera animation.
- No beat shorter than 0.4 sec (or six frames) is silently padded/merged. Shot duration over seven seconds, three consecutive tight shots, room entry without establish/transition, wide-context lapse >15 seconds, unknown axis/movement/eyeline and missing evidence warn. Adjust thresholds to editorial needs in future versions; timing isn't a universal engagement formula.

## Concrete camera search

Candidate positions are searched around the union of selected measured target envelopes. Preferred focal bands are 20–35 mm wide, 28–65 mm medium, 24–50 mm action medium-wide, 50–100 mm reveal/reaction; cliffhanger 35–85 mm. Candidate distance scales derive from object dimensions, sensor height, aspect and intended frame occupancy rather than hardcoding world positions. Candidate camera must fit inside its room with a 12cm margin and preserve the selected side of explicit interaction axis. Candidate center rays to every target must avoid any declared blocker AABB, using segment/AABB intersection rather than point sampling.

Projection uses actual focal/sensor geometry (vertical FOV (2atan(h_s/(2f)))), camera orientation toward target and world-up Z. All target AABB corners must project in front of near plane and retain at least 92% of their projected rectangle area within specified safe zone. Candidate occupancy must be consistent with motivated shot-size band. Explicit screen travel must maintain its requested projected left/right sign (>2% frame displacement), else camera rejected. The result gives the exact target IDs, focal length, camera position/look-at, FOV, distance, axis side, projected boxes, safe fractions, shot purpose and frame window. A near-identical camera angle is mildly penalized to avoid redundant cutting but not at the expense of continuity. Rejected-camera counts expose impossible framing/blockers rather than making a fallback claim.

### Limits and Blender handoff

The CLi produces a static plan: no visible video or actual camera keyframes. Treat `center_ray_blockers_found=0` *only* as absence of modeled center-line blockers, not partial/full image occlusion, eye-direction proof or wall visibility. It does not simulate lens distortion, edge-of-frame subject overlap, movement interpolation, depth of field, audio synchronization, animation, prop manipulation or camera collision during travel. AABB projection can overestimate silhouettes. Camera position and gaze target can be imported into Blender via local world XYZ, camera lens mm and corresponding sensor-fit/sensor-height configuration; Blender rotation and actual rendered framing must be measured. Use separate Animation Director evidence for all frame-by-frame shots, hand contact, continuous motion, continuity, camera motion and collisions; visually inspect entire final cut.

```sh
python -m unittest discover -s tests -p test_ops_cinematography_lab.py -v
```

Synthetic concrete geometry tests verify an establishing two-character composition, motivated dialogue, receipt insert, explicitly timed reaction and directional action, preserving all 228 frames, 180-degree axis, conservative projection, obstruction rejection and exact CLI hash. A requested screen-direction incompatible with the locked axis or a complete blocker intentionally leaves an unplanned shot. These tests are not production-video inspections.
