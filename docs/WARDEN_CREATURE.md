# Original Warden transformation

An authored, mechanical fantasy creature morph with explicit articulated
shoulder, elbow, wrist, hip, knee and ankle anchors. No third-party assets are
used. It is not a replica of any game or reference character.

```python
from porchlight.art.warden import WardenCue
from porchlight.art.effects import VFXRenderer

cue = WardenCue(start=2, duration=2.6, origin=(0, 0, 2),
                heading=0, palette="ruby")
# On each fresh Stage, after constructing the environment:
pose = cue.render(stage, seconds)
```

- Time is absolute seconds; heading is radians; origin is ground height, metres.
- Compact and extended poses use the same named joints. Both ankle targets
  and shoe positions remain fixed throughout. Limb segments intentionally
  lengthen during this fantasy morph; an analytic two-link solve preserves
  the authored length of each segment at every sample.
- Stable link orientation keeps layered armour from flipping as the hinge
  moves; torso and chest panels expand with the root joints.
- Three eye palettes: ruby, cyan, amber. Eye lights ramp only after the
  morph passes 55% progress. Two local lights originate at the actual visible
  eye positions with 0.95 m radius in world coordinates, using the existing
  VFX renderer's bounded light response; plain Renderer draws visible eyes
  but not their local illumination.
- No downloaded models, textures, private media or added dependencies.

Tested 121 time samples for length and fixed-foot contact, continuity,
orientation stability and centreline clearance from torso, invalid parameters,
deterministic seeks and real 96×170 software-rendered frame differences.
The model is procedural engine geometry, not a skinned Blender mesh or a
Roblox constraint rig. No full mesh collision, floor slope handling, walking
during morph, volumetric fog or cast light occlusion is claimed. Eye lights
are analytic local illumination rather than shadow-casting point lights.
