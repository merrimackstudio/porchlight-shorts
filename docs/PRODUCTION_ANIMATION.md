# Production animation standard (V8)

Animation is the primary deliverable, not a slideshow with moving cameras.
Each story shot must be staged around a visible performance or prop action.

## Actor and prop choreography

* Author a beat sheet: anticipation, action, contact, transfer, release, reaction,
  follow-through, and settle. Generate timed actions from the beat sheet rather
  than animating character and object independently.
* Use fixed-length skeletons, planted world-space feet, independent head and
  face animation, and bone-driven skin meshes. Keep shoulder seams connected.
* Use a shared world-space contact point for a hand and any held, pushed, or
  transferred prop. Model moving mechanisms as separate articulated objects.
  Intentional touch is not penetration; explicitly identify allowed contacts.
* Pose facial reactions to the event, not the camera. Preserve head-bone roll
  across vertical-angle changes. Include blink, gaze, brow and mouth acting.
* Frame important actions clear of vertical player overlays; use shot changes
  for story comprehension, not to hide failed animation.
* Give each action sound where appropriate (foot plants, button click,
  mechanism release, spring bounce). Voice and sound follow the action timing.
* Gate rendering on evaluated armature and mesh checks, then inspect actual
  rendered opening, contact, climax and recovery. Review the encoded video at
  speed on a phone before publication. Never treat green geometric counters as
  proof of editorial quality or universal collision clearance.

## Mystery Button scene

The original 6.5-second silent visual gag implements a reusable walk,
approach, reach, button depression, release, hinged lid, spring mascot reveal,
facial reaction and recovery. The button and wrist share a sampled contact
coordinate. The figure compresses in the box and expands only after the lid
opens. A fixed-roll head skeleton avoids orientation flips near vertical.
Original procedural Foley is independent of any outside clip or song.

```sh
blender -b -t 8 -P tools/blender_reveal.py -- /absolute/output
blender -b /absolute/output/Mystery-Button.blend -t 8 -o /absolute/output/frames/f -F PNG -a
python tools/reveal_foley.py /absolute/output/foley.wav
```

The Blender generator writes the evaluated-frame QA JSON and refuses to save
a scene if selected collision, contact, framing, floor or head-pose checks
fail. This is a reusable scene and production reference, not yet integrated
into the automatic narrative episode queue. This report covers the registered
mesh pairs and anchor points, not every surface or all possible story props.

### Independent output motion gate

```sh
blender -b /absolute/output/Mystery-Button.blend -t 4 -P tools/audit_reveal_motion.py -- /absolute/output/prop-motion-qa.json
```

The independent reader samples the saved rig and actual prop transforms,
checks every required track has samples in every frame, confirms physical
motion during the intended interval, and rejects abrupt displacement outside
the intended interval as well. Use `MotionSpan` and `audit_motion` for new
props; register each required actor/prop in the story's action plan. It must
not silently accept a static or omitted asset.

Implementation references:
* [Blender 4.4 inverse kinematics constraint](https://docs.blender.org/manual/en/4.4/animation/constraints/tracking/ik_solver.html)
* [Roblox Creator Hub: inverse kinematics](https://create.roblox.com/docs/animation/inverse-kinematics)
* [Roblox Creator Hub: animation events](https://create.roblox.com/docs/animation/events)
* [Roblox Creator Hub: curve editor](https://create.roblox.com/docs/animation/curve-editor)

These are engineering references, not third-party scene assets. The scene and
all its models, motion data and Foley are original.

### Prop ownership and transfer as a reusable primitive (V9)

`porchlight.art.ownership.HandoffPlan` describes the shared world-space
prop position and both actors' grip weights. Its timing has a real overlap
period and a stationary meeting pose, with zero-velocity smoothstep
transitions before and after contact. The handoff is not two independent
pose curves.

`audit_ownership` checks evaluated frame positions, declared contact
errors for every owner, consecutive samples, continuous ownership, and
maximum per-frame displacement. A direct owner switch or unowned float
fails. A deliberate throw or fall must have explicitly declared free-motion
frames. Use these in future 3D scenes with actual mesh anchor samples; the
pure-function tests alone do not prove every production scene has integrated
this contract. The checkout episode supplies independently sampled prop-motion
and limb checks; it uses its own handoff staging and does not yet claim a full
mesh-level ownership audit.

## Precision-prop acceptance gate (V10)

The checkout episode's banana is a single closed swept surface with asymmetric tapered
stem, blossom cap, and five longitudinal ridges. The key assembly uses closed torus
rings, two interlocking links, a cut blade with teeth and a labeled fob. The scanner
has a recessed window and trigger; the juice carton has a folded top and bent straw.
These are original models, not downloaded assets. Native polygon meshes share the
same pose and shadow renderer with the previously registered animation tracks.

For each future scene, identify **all** story-relevant props before animation. Record
dimensions relative to the character, distinctive silhouette and surface details,
material and joint/hinge/attachment points, rest orientation, held orientation,
and any animated state. Inspect isolated front, side and three-quarter views at
final delivery size; reject disconnected parts, floating items and unreadable
silhouettes. Check transformed extents against the safe camera region. Use shared
grip anchors for interacting items and test the movement through the complete shot,
not just the endpoints. For rigid parts, forbid drift from joints and false
penetration; intentional mating surfaces should be documented. For deforming props,
verify seam/hinge attachment continuity and closed topology as applicable. Background
props must also look plausible at their visible scale. Review encoded frames, not
only viewport previews. General topology tests are not a substitute for shot-specific
contact and collision validation. No film-grain shader in checkout rendering.
