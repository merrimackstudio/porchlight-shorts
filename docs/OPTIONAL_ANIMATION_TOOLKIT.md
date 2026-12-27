# Optional animation toolkit

Blender remains the final renderer; FFmpeg handles encoding, muxing and decode QA. Optional tools extend the current engine without changing its default rendering workflow.

## Facial motion
A likely 3D animator skill identified from a public tutorial is [studioigor/3d-animator-skill](https://github.com/studioigor/3d-animator-skill), MIT at reviewed commit `16919e10713107df981f8a45c5ac850de41ebab4`. Its `lipsync.py` accepts an original voice take and word-aligned transcript and emits face-curves/1 tracks. Use the optional `AnimatorCurves.from_record` importer, which validates upstream QA, timebase, lengths and ranges, then samples independent per-actor tracks relative to the original audio. Map channels to the custom rig and visually review speaking, blinking, gaze and head movement. Rule-based pronunciation is approximate; numeric checks do not prove authentic pronunciation or visual sync.

The importer was evaluated with an original timed voice take and 37 channels (32 shapes and 5 angles) at 60 fps. Do not commit private voice files, transcripts or generated facial curves. This optional dependency is not installed or downloaded by the default application.

## Physics rehearsal
[Three.js](https://github.com/mrdoob/three.js) (MIT) and [Ammo.js](https://github.com/kripken/ammo.js) (zlib-style license) support lightweight scene preview and physical rehearsal. Run:

```sh
cd tools/toolkit
npm ci --ignore-scripts --no-audit --no-fund
npm test
```

The pinned Node scene test synchronizes three falling rigid bodies to Three.js meshes for 240 frames, with four physics steps per frame. The three sample boxes settled at rest on the counter; the worst sampled floor overlap was 6.79 mm and final overlap below 0.001 mm. This is a bounded rehearsal, not a guarantee of arbitrary mesh or hand contact, nor a WebGL device render test. Retain actual evaluated mesh/contact checks for production rigs.

Prefer Blender rig constraints for precise hands, eye targets, limb contacts and props. Bake rehearsed trajectories only after visual and numerical review. Do not replace the high-quality renderer with a browser export. Verify licenses per external asset and motion dataset. No paid tools or new subscriptions required.

References: [Blender rigid bodies](https://docs.blender.org/manual/en/4.3/physics/rigid_body/introduction.html), [FFmpeg documentation](https://ffmpeg.org/ffmpeg.html).
