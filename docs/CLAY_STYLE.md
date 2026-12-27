# Clay-style narrative toolkit (corrected prototype)
The optional clay renderer adds tessellated round corners, continuous per-vertex normals,
procedural tactile grain, warm highlights and cool night fill. Run in an isolated process
because shader/mesh setup is process-global; the base Lantern Lane renderer remains unchanged.
The house set, four distinct puppets, dog, foil bag, chips, pillow and TV are original models
created from geometry, not purchased or copied reference assets.
## Motion and interaction improvements
* Shoulder caps are embedded in the exact torso frame. Two-link IK solves each arm with
  immutable 0.43m segment lengths; all target reach errors are measured.
* Feet are targeted by a two-link leg solve, using the preplanned stance gait in locomotion;
  seated and crouched actors retain valid ground contact. Smooth continuous poses at 30fps.
* Foil bag has a sealed seam and two separately hinged lips. The same edge-coordinate
  function defines the mesh and wrist anchors, so the hands follow the opening rather than
  sliding past the prop. A dedicated closer shot distinguishes the sealed pull and tear.
* The dog faces the chip and the chip switches from hand to muzzle during the transfer.
* The central table was moved out of the actors' path, the sofa widened, seating and actor
  locations separated, and TV support connected to the floor.
* Broad-phase actor/actor and actor/furniture envelopes are checked for unintended overlaps,
  excluding the intentional sofa-seating contact. This is not a claim of mesh-level collision
  physics for every face, limb, or intentional contact. More detailed swept collision/cloth
  simulation is a future improvement.
The 17 beats are a private original story prototype. The production render audits every
frame for specified body-volume overlaps, arm and foot reach and fixed arm bone lengths,
camera focus and caption safe areas. The earlier source tests remain intact.
