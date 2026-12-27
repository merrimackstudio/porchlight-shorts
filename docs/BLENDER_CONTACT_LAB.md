# Blender contact lab (V6 first production rig)

This is an editable, asset-independent Blender 4.x scene and a reusable
deforming-prop geometry sampler. It addresses clipping and separated hands by
driving the mesh lip and the hand targets from the **same** parametrized
surface. This is a contact mechanics test, not a finished story.

Run from the repository root (Blender 4.3.2 verified):

```sh
blender -b -t 6 -P tools/blender_contact_lab.py -- /absolute/output
```

The tool creates a fresh scene; it never modifies or opens another user's scene.
The six arm bones are baked using fixed-length two-link IK, with armature
modifiers and rigid vertex weights on the actual limb and grip meshes. The foil
mesh has a closed and an opened shape key, solidified foil, co-located side seams,
a packed custom printed material and original chips. A continuous normalized
approach/peel/hold cue drives both hand contact points from the same geometry.
The scene includes a nodding head, posed face, sculpted hair, actual floor
contact, a dolly camera, and a three-light setup. All scene assets are original.

`porchlight.art.foil_contact.FoilProfile` defines panel geometry and lip anchors
for different package dimensions. `PeelCue` validates that fingers reach the
seam before the peel starts. To adjust a scene, set the profile and cue,
recompute the reach/IK (fail on unreachable targets), bake the poses, and
repeat the evaluated-mesh validation before rendering.

The generated `.blend` is editable with Blender, and `contact-qa.json`
contains measurements across every frame: rig endpoint accuracy, evaluated
upper-/forearm triangle intersections against the foil and table, nearest
finger-surface distance to intended lip contacts, and seam gap before/after.
This is **not** a universal collision solver or physically simulated foil:
finger/prop contact is intentional, other scene meshes are not exhaustively
tested, and the deformation is artist-controlled. Use more shape keys and
mesh validation for any additional action or object geometry.

Preview (cycles on CPU; no OIDN required):

```sh
blender -b /absolute/output/Porchlight-BlenderContactLab.blend -t 7 \
  --python-expr "import bpy; s=bpy.context.scene; s.render.engine='CYCLES'; s.cycles.samples=8; s.cycles.use_denoising=False; s.render.resolution_x=360; s.render.resolution_y=640; s.cycles.max_bounces=3" \
  -o /absolute/output/frames/f_ -s 1 -e 108 -a
ffmpeg -framerate 24 -i /absolute/output/frames/f_%04d.png \
  -vf 'hqdn3d=4:3:4:3,scale=540:960:flags=lanczos' -c:v libx264 \
  -crf 20 -pix_fmt yuv420p -movflags +faststart /absolute/output/preview.mp4
```

Use higher native resolution and samples for finished episodes. The preview is
not a publishing cut. No music or narration is needed to validate this rig.
