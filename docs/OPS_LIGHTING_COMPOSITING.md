# Lighting and Compositing Studio

This is an additive, opt-in native Blender review stage. It does not replace the existing RGB production renderer or production rig, change workers, publish, or require any paid service. It creates **separate still-review shot files** using consistent set-relative lighting, a fixed palette, managed color, a restrained scene-linear grade, optional highlight-only glow and native render-pass evidence. It is not a finished animation, full-resolution movie, or automatic guarantee of aesthetic quality.

## Studio references and color contract

The design follows the workflow principles described in [Blender Studio's lighting guide](https://studio.blender.org/tools/pipeline-overview/shot-production/lighting) and [shot assembly guide](https://studio.blender.org/tools/pipeline-overview/shot-production/shot-assembly): set-relative lighting direction, shared color keys, separate lighting stage and separate compositor, rather than flamboyant one-off effects. The pipeline uses original code and an original synthetic robot/workshop fixture, no copied production assets or private scenes.

The intended Blender 4.0-compatible APIs and pass semantics come from the official [Blender 4.0 color management](https://docs.blender.org/manual/en/4.0/render/color_management.html) and [render passes](https://docs.blender.org/manual/en/4.0/render/layers/passes.html) documentation. **The actual local binary verified is Blender 4.3.2**. This version is native-tested; execution on actual 4.0/ARM64 worker builds has not been verified and is not enabled. Its local Debian build lacks OpenImageDenoise; code detects support, disables unavailable denoising and reports it. There are no artificial film-grain nodes. Some native low-sample Cycles noise can still appear, particularly in dark indirect light; do not mislabel sampling noise as an artistic film look. Production-quality shots need separately verified denoising and render budgets.

Color: Blender default built-in **scene-linear OCIO** compositing, `AgX` view transform, `None` look, sRGB display device, gamma 1.0, explicit per-shot exposure. Custom `OCIO` environments are rejected instead of silently applying the wrong transforms. Palette inputs are human-friendly `#RRGGBB` sRGB; the module converts them once to linear RGB for material/light values. Exposure and view transform are applied once to graded/raw display PNG exports. Scene-linear OpenEXR is optional auxiliary data, not display-referred delivery or replacement of the existing RGB workflow. Inspect output on the actual intended displays, and don't reapply AgX to already-view-transformed PNGs.

## Plan and preflight

`porchlight.ops.lighting_compositing.demo_plan()` produces a complete original example; `validate_plan` generates the normalized contract and continuity warnings. No installed external assets are required. A shot declares:

* Unique safe shot ID, continuity group, exact still frame, camera position/target and lens. Camera framing is independent of world lighting; a cut should not randomly relocate the motivated source. An optional source camera name provides data to clone on the review copy, not a request to edit the original rig.
* Three physically located AREA lights with motivation text, area size in meters, bounded watts and references into a shared palette. Key/fill/rim remain distinct. Relative power uses `watts / distance²` only as a cheap continuity proxy; actual illumination depends on surfaces, area size and incidence angle. Warnings surface key/fill ratio outside 1.2–8, same-group key direction changes beyond 20°, exposure difference over half a stop, key-energy proxy difference over one stop, or changed light palette references. Warnings must be reviewed, not automatically re-lit.
* Scene-linear Color Balance node lift/gamma/gain within a modest numeric range, optional native Fog Glow with threshold above normal diffuse light and restrained negative mix. No arbitrary grain, lens distortion, flicker, huge color effects or external LUTs. Grade should serve the scene direction and text legibility, never conceal geometry/contact errors.
* Explicit `render` width/height 64–1280, samples 1–96, 1–4 fixed CPU threads, 1–8 review stills, total ≤55,000,000 pixel-samples, and optional EXR budget. The renderer is CPU Cycles, bounded bounces and fixed seed. These are conservative review limits and **not** a guarantee of elapsed time, CPU RAM or scene complexity; external `.blend` inputs are also restricted via a basic object/base-face count, but evaluated modifiers, external textures, simulations or displaced geometry can exceed those estimates. Monitor an isolated local process and do not use this as unattended production rendering.

## Run actual native original sample

```bash
blender -b --factory-startup --python-exit-code 1 \
  --python tools/blender_lighting_compositing.py -- \
  --demo --output /private/studio-lighting-preview
```

The target directory must not exist. The sample builds an original stylized robot/workshop and practical evidence box with real geometry: wide and reaction cameras, same motivated warm window/key, cool bounced fill and rear practical/rim. The compositor is actual native Blender nodes. Each shot has a configured `review.blend`, a graded RGB `graded.png`, a raw-control RGB PNG from the same render and display transform, and optional actual multilayer OpenEXR. The report has dimensions, preview metrics, mean raw-vs-graded absolute display RGB difference, per-shot renderer/color settings, elapsed wall time, SHA hashes, continuity warnings and human review state. The native files are review copies, not release masters.

## Apply to an authorized original scene copy

Export a customized validated plan from `demo_plan()` after adapting palette, shot framing, light positions/motivations and pass requirements to the actual scene. Example:

```bash
python -B - <<'PY'
import json
from porchlight.ops.lighting_compositing import demo_plan
p=demo_plan()
p['render']['multilayer_exr']=False  # keep optional passes off for ordinary previews
open('/private/lighting-plan.json','w').write(json.dumps(p,indent=2))
PY
blender -b --factory-startup --python-exit-code 1 \
  --python tools/blender_lighting_compositing.py -- \
  --plan /private/lighting-plan.json --source /private/approved-shot.blend \
  --output /private/new-lighting-review
```

The tool opens the exact source file separately for every shot with scripts disabled, clones/creates a camera and writes distinct configured `.blend` files. It hashes the source before and after. It refuses active existing lights or existing compositor nodes by default; if an operator explicitly wants to stage a replacement on an isolated copy, use `--disable-existing-lights --replace-copy-compositor`. This hides old lights **only on the copy** and replaces copy's compositor/world. The original file is never saved to. Linked-library dependencies and asset animation are not intended to be redistributed in a review file; keep them private and inspect authorized source copies first. Source must use one prepared view layer, not a compound shot scene with hidden render-layer assumptions. No automatic change to production files or workers occurs.

## Actual passes and diagnostics

Native compositor Render Layers output emits selected passes from the same scene: beauty, diffuse direct, diffuse indirect, diffuse color, emission, normal and depth. EXR optional File Output node writes a scene-linear multilayer image using ZIP compression. `exr_header` parses the actual EXR channel names and dimensions. `exr_channel_metrics` decodes actual ZIP single-part scanline half/float/uint samples with unit sampling, validating chunk layout and reporting finite/nonzero fractions, min/max/mean for selected channels. It rejects unsupported EXR types instead of inferring content. This detects real populated lighting/emission/normal data, not just declared pass flags. A depth pass may use a large background sentinel, so raw depth mean is not a scene-distance quality metric. Depth/normal data is not color graded or interpreted as display RGB. Direct/indirect/color passes are separate factors; the tool does not claim reconstituting an exact beauty image by simply adding those three channels. Existing production RGB remains untouched.

The preview PNG reader supports Blender RGB/RGBA 8-bit non-interlaced outputs and measures display-code luma (not scene-linear photometry), 5th/95th percentile and near-black/white fractions. Raw and graded images are compared in equal dimensions to verify that the native compositor changes pixels. Whole-frame luma delta across different cameras is a review cue, not a calibrated color match. Review side-by-side: ensure character readability, eye highlights, contact shadows, meaningful foreground/midground/background, restrained highlights, and consistent motivation across the cut. This stage deliberately does not hide clipping or poorly designed geometry with grain/blur.

The local native 64-sample 256×320 two-shot demonstration produced 24-channel EXR files for each shot, with all audited sample channels finite; direct and indirect light each contain real nonzero values, and emission exceeded 1.0 in scene-linear values. Native grade changed matched raw-control display pixels by approximately 0.017 and 0.019 mean absolute normalized RGB. Mean display luma differed by about 0.006 across cameras. Render time was about 10–12 seconds per still on the measured local environment; no extrapolation to workers or final resolution. Both graded images were visually inspected, lighting continuity preserved, and no added grain; minor Cycles noise remains because of the local build's missing denoiser. This is technical sample evidence, not final animated scene quality.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_ops_lighting_compositing.py' -v
```

Focused tests check explicit color contract and conversion, no grain, continuity flags, render budget, known passes, glare caps, safe IDs, motivated light requirement, and native actual Blender two-shot renders with EXR sample decoding. The integration test also reopens an actual `.blend` and creates a new RGB-only review while confirming the exact original SHA remains unchanged. If Blender is unavailable, the native integration test skips; no fake renderer is substituted. On reviewed local 4.3.2 the actual test passed. The preview tool is separate from the existing effects, film assembly and native production renderer.
