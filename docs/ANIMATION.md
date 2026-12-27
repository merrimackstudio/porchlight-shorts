# Animation is the production priority

The source review workflow remains intact. `animation_engine = "motion_v1"` is opt-in for earlier projects and supported in the supplied configuration alongside the new default motion_v2. The previous engine remains available with `animation_engine = "classic"`; previous rendered files are not edited or silently reapproved.

## Architecture
* `art/motion.py` is a renderer-independent, deterministic pose library: alternating footfall plans, world-locked stance contacts, two-link elbow/knee solve, layered gaze/head/torso action curves (idle/react/reach/wave/crouch), and portrait-camera fitting. No per-story hard-coded clock is required for the motion mathematics.
* `art/cast.py` renders solved limbs and foot contact with reusable pose data. `art/director.py` applies motion to all existing scene categories while preserving composition-specific macro shots. `render.py` records per-frame staging and contact checks. `quality.py` blocks review on invalid actual motion audit data, in addition to its existing media tests.
* `motion_export.py` emits a portable JSON pose clip for Blender or external rendering. A named-pivot mapping is supplied by the scene designer, not bound to a particular actor. Blender bridge bakes it to an independent new file. This first bridge covers legs, root and torso/head; full Blender shot assembly, lip shapes, eye controls and hand attachments are future work.
* Intended workflow: visual premise and board, timing, blocking, contact/physics, secondary animation, camera safe-area audit, render, sound, original caption QA, review, approved release. Rendering cannot grant approval.

## Commands
```bash
python -m porchlight.motion_export --distance 1.5 --duration 2.5 --fps 24 --action react --output /tmp/motion.json
blender -b scene.blend --python tools/blender_motion_bridge.py -- --clip /tmp/motion.json --rig-map rig.json --output /tmp/animated.blend
python -m unittest discover -v
ruff check porchlight tests
ruff format --check porchlight tests
```

Example rig map (names are local to your authored scene; use actual pivot names):
```json
{"origin":[0,0,0],"yaw":0,"scale":0.78,"floor_z":0.255,"root_offset_z":-0.08,"objects":{"root":"Actor","torso":"Torso","head":"Head","left_hip":"LHip","left_knee":"LKnee","left_ankle":"LAnkle","right_hip":"RHip","right_knee":"RKnee","right_ankle":"RAnkle"}}
```
The object hierarchy must be articulated with two linked leg segments and pivots aligned on local -Z. Adapt floor and scale to actual authored proportions. The resulting QA reports target reach; it does not prove full mesh collision freedom or aesthetic quality.

## Evidence and limitations
The motion audit checks sampled projected focus points and planted-ankle target reach from analytic pose data, not full-body silhouettes or live Shorts/TikTok UI. Camera retreat is calculated from focus bounds. Human review is still required for acting, visual story continuity, collision, rhythm, legibility and branding. The review dashboard displays the sampled focus and stance data from the quality report. A script beat may set `motion_action` and `motion_intensity` for authored acting direction; otherwise shot defaults apply. The crouch action currently layers torso/head performance, not a full body kneeling contact rig.
Reference animation principles: [Disney animation process](https://disneyanimation.com/process/animation/); Blender [IK constraints](https://docs.blender.org/manual/en/4.4/animation/constraints/tracking/ik_solver.html) and [F-curve easing](https://docs.blender.org/manual/en/4.0/editors/graph_editor/fcurves/properties.html).


## Motion Engine V2

`motion_v2` is the new opt-in/default for new projects; existing boards retain
their chosen engine. `interaction.py` defines renderer-neutral object-space
grips, smooth approach/contact/release envelopes, and a shared contact-driven
sound timeline. The two-link hand solve evaluates the actual prop and actor
transforms, including actor scale, and reports missed position in world metres.
The original carry/knock shots now use the same geometry for their contact
anchors and rendering. Carrying supports two simultaneous grips. The shared
prop solver also supports different actors; the new reusable exchange shot
pauses the prop during overlapping grip windows, passes ownership without a gap,
and frames both performers. Footstep timing comes from gait landings
and knock timing from contact windows, rather than fixed approximate delays.
The review records locked grip samples and worst target error; the technical
gate rejects errors above 11 mm. This is a positional constraint, not full
hand mesh collision or finger IK. Blender remains on the V1 portable bridge;
the new interaction primitives currently drive the ModernGL renderer.

## Dialogue acting extension

Optional `speaker` on a beat selects `narrator` (default), `mira`, or
`pip`. Explicit dialogue is supported in staged close/medium shots
(`tip` and `portrait` for Mira; `siblings` and `exchange` for both).
The voice stage performs a second PocketSphinx acoustic alignment pass to
derive phone timestamps for spoken dialogue; narration does not generate
actor cues. The board validates ordered, duration-bounded cues.
`art/face.py` uses six mouth forms and a neutral rest pose, with
short continuous coarticulation at actual phone boundaries. The renderer
applies the mouth only to the chosen actor, while eyes/brows and listener
body acting remain independent. This does not create phoneme-perfect
human speech, distinct cloned character voices, or a validated Blender
facial rig; those require further authored character and rig work.

## Cast and environments extension

The `rigs.py` identity profiles share the articulated limb and grip
solver with distinct silhouettes, skin, hair, wardrobe and uniform
scale. The existing courier and Pip remain supported. Nova, Father
and Mother introduce different costumes and ages. A planted crouch
uses the same GaitPose contract, keeping each ankle anchor fixed as
the pelvis lowers and rises. It is not yet a true mesh-constrained
kneeling pose.

`fair.py` adds a reusable mailbox, modular fair booth, banners, ring
prop and eight staging actions: mailbox opening, ring insert, fair
arrival, rolling, crouch-and-retrieve, shared-grip return, proposal
and empty mailbox. New action shots always use the contact-enabled
staging primitives, while the original shot families retain their
configured engine. Fair approach footfalls and handoff impacts are
scheduled from movement. Ring rotation uses nominal band arc length,
rather than a complete rolling-body physics simulation. The gem's
ground contact is stylized. Scene framing and prop/ankle target distances
are sampled automatically; these tests do not prove mesh collision or
a particular physical-device UI. Dialogue can target the visible new
cast; narration remains independent.
