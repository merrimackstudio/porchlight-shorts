# Action-timed effects

These are original small-scale, real-world-space stylized effects, not a downloaded game or video design. Use the existing `VFXRenderer` to display emissive geometry, bloom and limited reactive lighting. The ordinary renderer remains unchanged.

## Ground contact marks

The existing `WalkCue` specifies planted-foot locomotion. Its coordinates use X/lateral, Y/forward and Z/height; this adapter converts to the Stage's X/lateral, Y/up, Z/forward. It emits **exact touchdown events**, not periodic sparks emitted from a moving character. Start stance feet do not count as a step.

```python
from porchlight.art.action_fx import Contact, ContactTimeline, walk_contacts, EnergyCue
from porchlight.art.locomotion import WalkCue

walk = WalkCue(start=.25, step_seconds=.65, steps=4)
contacts = walk_contacts(walk, origin=(1, .2, -2), heading=0,
                         kind="sole", style="electric", life=2.4)
impact = Contact(3.4, (2, .2, 4), kind="impact", style="ember")
timeline = ContactTimeline(contacts + (impact,))
# On each new Stage, after building geometry and placing cameras:
timeline.render(stage, seconds)
```

Available silhouettes: sole with tread, paw with pads, wheel mark, and layered impact without persistent tread. Four coherent palettes: electric, ember, spectral, nature. Choose scale to match the model, and use explicit contacts for non-walk actions (e.g., creature landing, wheel landing, prop falling). Select actual collision point and ground height from the action planner. No claim of automatic collision discovery, physics simulation or sloped-surface fitting.

A contact freezes world position, heading and time. Rings and particles begin at contact, ballistic particles land on the selected horizontal plane and remain there until fading. No running state, random frame order dependence or frame accumulation. A timeline accepts at most 256 cues; it renders the newest 24 active cues at any instant.

## Charge / release / arrival

```python
power = EnergyCue(start=5, release=5.5, arrive=6.4,
                  origin=(1, 1.1, -2), target=(3, .2, 1),
                  style="spectral", scale=.8)
power.render(stage, seconds)
# Surface arrival is deliberately explicit:
ContactTimeline((power.ground_arrival(.2),)).render(stage, seconds)
```

Charge reuses the earlier energy orb; release traverses the given path with a bounded streak; arrival is a separate ground impact only if the target matches the declared floor. This is visual staging, not simulation. Choose charge origin at a hand or prop anchor and hold it through the authored charge span or author a new cue. Scale controls flight and ground impact geometry, not the existing charge orb. Use the camera audit to ensure effects don't obscure faces or important contacts.

Time is seconds, positions metres, heading radians. Nonfinite, out-of-range and unknown values are rejected. Render one freshly constructed Stage per frame. New tests verify timing, coordinate conversion, world lock, deterministic seeking, ground landing, geometry budget, invalid parameters, energy phases and a small real headless VFX before/during/after render.
