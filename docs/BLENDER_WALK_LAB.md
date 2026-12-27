# Blender V7: reusable world-space walk contacts

V7 adds a second physical-action lab alongside the V6 foil-contact rig. It provides a deterministic finite walk with two planted feet at the start/end, locked world-space stance anchors, smooth swing arcs, uninterrupted forward pelvis velocity through contacts, lateral balance shift, opposing arm swings and fixed-length analytic two-bone knees/elbows. The walk cue is independent of Blender and can be sampled at any frame rate or mapped into future scene blocks.

## Reproduce

```sh
python -m unittest tests.test_locomotion
blender -b -t 4 -P tools/blender_walk_lab.py -- /tmp/walk-lab
blender -b /tmp/walk-lab/Walk-Lab.blend -t 5 -o /tmp/walk-lab/frames/frame_ -a
```

The builder emits an editable Blender scene, original stylized street set and character, bone-driven meshes and baked poses, portrait tracking camera, and a JSON report. It rejects unreachable limb targets rather than stretching the character.

## Validation boundary

The included demo uses 76 frames at 24 fps, a 1.17-meter four-step walk. The rig evaluates every sampled foot-bone endpoint, checks the real sole vertices for floor penetration and stance contact, and checks selected left/right sole/thigh/shin mesh pairs for intersections using the evaluated mesh BVH. It checks head and ankle focus anchors against portrait-safe framing. It is an authored mechanics proof, not a publishable episode or a universal collision simulator. Fingers, garments, torso contacts and complete-body mesh intersections still require action-specific validation; camera focus anchors do not guarantee that every pixel is inside every platform's changing chrome. The cut intentionally contains no audio. Native test render is 360x640, and a 540x960 review export is an upscale.

The next integration step is to use the locomotion cue with action-specific hand/prop contacts, facial acting and shot continuity in full-story scene blocking. Render/inspect near-contact frames before final high-resolution output; never use a test clip as a finished Short.
