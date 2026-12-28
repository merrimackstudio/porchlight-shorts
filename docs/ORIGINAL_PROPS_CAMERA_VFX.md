# Original modular props, camera QA and opt-in VFX
These three reusable modules support new original short-form shots. They are not automatically applied to existing stories or renders. No generated videos, audio, private scripts, or external asset downloads belong in this repository.

## Prop catalog
Search with `python -m porchlight.art.prop_catalog checkout` or `python -m porchlight.art.prop_catalog baby --category event`. Generate portable model files only to an explicit directory: `python -m porchlight.art.prop_catalog --export ./private/props`. This creates a JSON manifest and 88 GLBs: 34 original props, low-detail versions, 16 baked joint poses, and four complete set assemblies. The GLBs are static exports, not physics or animation rigs. The parametric assembly source has articulation metadata and selectable palettes; Blender imports have been tested externally, Roblox Studio import and physics remain unverified.

```python
from porchlight.art import engine, plotroar_props as props
stage = engine.Stage()
pose = engine.tr(1, 0, 0)
contacts = props.emit(stage, "self-checkout", pose)
props.emit(stage, "snack-bag", engine.tr(0, 1.2, .3),
           state={"lip_left": .7, "lip_right": .7}, variant="blue")
grip = props.group_point("snack-bag", "lip_left",
                         props.A["snack-bag"].anchors["grip_left"], .7,
                         engine.tr(0, 1.2, .3))
props.emit_set(stage, "baby-shower", engine.tr(0, 0, 0))
```
Metres, Y-up, +Z front. Contact points are located in the prop's closed local frame. Use group_point for moving grips, and scene-specific physical/collision and screen-space audits for real actors. Low LOD reduces detail and tessellation. Use distinct scene kits for grocery, home, school, baby shower; extend via model definitions rather than installing arbitrary third-party scripts. All geometry and colors are original, generic and non-branded.

Public context used to prioritize categories (not individual asset sales): [Roblox 2026 Replay](https://about.roblox.com/newsroom/2026/12/the-2026-roblox-replay-what-players-searched-wore-and-watched-and-what-comes-next) identifies roleplay/social genres and top played experiences; [Brookhaven](https://www.roblox.com/games/4924922222/Brookhaven-RP) describes houses, street exploration, cars, school and friends; [Adopt Me](https://www.roblox.com/games/920587237/Adopt-Me) describes pets and homes. Consult [Creator Hub modeling](https://create.roblox.com/docs/art/modeling) and [Importer](https://create.roblox.com/docs/studio/importer) for Studio-specific model setup. No copyrighted meshes, logos, or downloaded props included.

## Camera diagnostics
`framing_audit.sample_stage(stage)` classifies camera framing only from actual projected actor geometry in `stage.audit_groups` whose names occur in `stage.headframes`. Labels distinguish ensemble wide, full body, medium, tight, and insert/empty; `summarize(rows)` produces time-weighted distributions. It is a diagnostic, not an editorial approval, collision audit, or proof of occlusion. Evaluate deliberate inserts separately, and inspect rendered contact sheets. Invalid or degenerate projections fail to report geometry rather than overflowing.

## Visual effects
Use `effects.VFXRenderer(width,height,style)` only for shots requiring intentional world-space effects. Existing Renderer instances retain their original shader; VFX shader strings are supplied to the subclass constructor and never overwrite globals. The original VFX kit includes ground-bound footprints, sparks, an energy orb, portal, shockwave, and up to eight nearby local lights. Effects are elapsed-time based; seeded particle paths and independent local-light uniforms make frame-by-frame evaluation deterministic. Avoid bright overlays in realistic dialogue shots; effects should support the story beat and never obscure faces or subtitles.
```python
from porchlight.art import effects, engine
stage=engine.Stage()
effects.footprint(stage, (0,0,0), age=.2, seed=4)
renderer=effects.VFXRenderer(270,480,"lantern")
try:
    frame=renderer.render(stage)
finally:
    renderer.close()
```
No new runtime dependency. All original source and tests are covered by the repository license. Tests exercise GLB metadata, geometry, only-on-request rendering, separate shaders, cleared local lights and camera input validation.
