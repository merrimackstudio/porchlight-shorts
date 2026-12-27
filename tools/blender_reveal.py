"""Build the complete silent visual gag: The Mystery Button.

Run blender -b -t 4 -P tools/blender_reveal.py -- /absolute/output
All story rig, props and set artwork are generated locally.
"""

import json
import math
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from porchlight.art.locomotion import WalkCue, two_bone_joint
from porchlight.art.prop_stage import ramp, reveal

OUT = Path(sys.argv[sys.argv.index("--") + 1])
OUT.mkdir(parents=True, exist_ok=True)
FPS = 24
FRAMES = 156


def material(name, color, rough=0.43, metal=0):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1)
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*color, 1)
    p.inputs["Roughness"].default_value = rough
    p.inputs["Metallic"].default_value = metal
    return m


def assign(o, m):
    o.data.materials.append(m)
    return o


def smooth_mesh(o):
    for face in o.data.polygons:
        face.use_smooth = True
    return o


def sphere(name, loc, scale, mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=12, location=loc)
    o = bpy.context.object
    o.name = name
    o.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return smooth_mesh(assign(o, mat))


def rounded(name, loc, scale, mat, bevel=0.04):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object
    o.name = name
    o.dimensions = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    mod = o.modifiers.new("Rounded edge", "BEVEL")
    mod.width = bevel
    mod.segments = 4
    o.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
    return assign(o, mat)


def capsule(name, a, b, r, mat):
    a = Vector(a)
    b = Vector(b)
    d = b - a
    o = sphere(name, (a + b) / 2, (r, r, d.length / 2 + r * 0.70), mat)
    o.rotation_mode = "QUATERNION"
    o.rotation_quaternion = d.to_track_quat("Z", "Y")
    return o


def bind(o, arm, bone):
    # Rigid weights mean the mesh is actually transformed by the editable bone.
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    group = o.vertex_groups.new(name=bone)
    group.add(list(range(len(o.data.vertices))), 1, "REPLACE")
    mod = o.modifiers.new("Armature deformation", "ARMATURE")
    mod.object = arm
    return o


def make_mesh(name, verts, faces, mat):
    mesh = bpy.data.meshes.new(name + " geometry")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    o = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(o)
    return assign(o, mat)


def aim(o, target):
    o.rotation_euler = (Vector(target) - o.location).to_track_quat("-Z", "Y").to_euler()


def area(name, location, power, color, size, target):
    bpy.ops.object.light_add(type="AREA", location=location)
    o = bpy.context.object
    o.name = name
    o.data.energy = power
    o.data.color = color
    o.data.shape = "DISK"
    o.data.size = size
    aim(o, target)


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
skin = material("Warm clay", (0.48, 0.23, 0.115), 0.49)
jacket = material("Rust varsity jacket", (0.62, 0.105, 0.045), 0.66)
trim = material("Cream ribbed trim", (0.85, 0.72, 0.48), 0.60)
pants = material("Indigo denim", (0.044, 0.077, 0.12), 0.65)
shoe_mat = material("Brown leather", (0.10, 0.048, 0.026), 0.57)
hair = material("Cacao hair", (0.055, 0.025, 0.015), 0.45)
eye = material("Sclera", (0.94, 0.87, 0.77), 0.28)
pupil = material("Pupil", (0.018, 0.012, 0.009), 0.23)
floor = material("Warm slate sidewalk", (0.19, 0.24, 0.27), 0.76)
line = material("Pavement joints", (0.045, 0.075, 0.09), 0.82)
wall = material("Midnight facade", (0.045, 0.12, 0.15), 0.79)
window = material("Ochre glass", (0.75, 0.31, 0.09), 0.28)
cue = WalkCue(stride=0.25)

# Actual rest skeleton is a valid bent-leg pose, so meshes follow bones
# without scaling. The foot bone remains independent of the shin angle.
p = cue.sample(0)
rest = {"root": (Vector(p.pelvis), Vector(p.pelvis) + Vector((0, 0, 0.39)))}
for side, sgn, target in (("L", -1, p.left), ("R", 1, p.right)):
    h = Vector(p.pelvis) + Vector((sgn * 0.145, 0, 0))
    a = Vector(target)
    k = Vector(two_bone_joint(h, a, (0, 1, 0), 0.51, 0.51))
    rest[side + "_thigh"] = (h, k)
    rest[side + "_shin"] = (k, a)
    rest[side + "_foot"] = (a, a + Vector((0, 0.22, 0)))
    s = Vector((sgn * 0.29, 0, 1.48))
    w = s + Vector((sgn * 0.12, 0.03, -0.68))
    e = Vector(two_bone_joint(s, w, (sgn, 0.1, 0), 0.36, 0.38))
    rest[side + "_upper"] = (s, e)
    rest[side + "_forearm"] = (e, w)
    rest[side + "_hand"] = (w, w + Vector((0, 0, -0.13)))
rest["head"] = (Vector((0, 0, 1.62)), Vector((0, 0, 2.08)))
armdata = bpy.data.armatures.new("Full-body walk armature")
arm = bpy.data.objects.new("Locomotion rig", armdata)
bpy.context.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
for name, (a, b) in rest.items():
    bone = armdata.edit_bones.new(name)
    bone.head = a
    bone.tail = b
    if name == "root":
        continue
    if name == "head":
        bone.parent = armdata.edit_bones["root"]
        continue
    side, part = name.split("_")
    parent = {
        "thigh": "root",
        "shin": side + "_thigh",
        "foot": side + "_shin",
        "upper": "root",
        "forearm": side + "_upper",
        "hand": side + "_forearm",
    }[part]
    bone.parent = armdata.edit_bones[parent]
    bone.use_connect = part in ("shin", "foot", "forearm", "hand")
bpy.ops.object.mode_set(mode="OBJECT")
arm.show_in_front = True


def attach_root(o):
    return bind(o, arm, "root")


attach_root(rounded("Torso", (0, 0, 1.24), (0.58, 0.34, 0.65), jacket, 0.12))
attach_root(rounded("Pelvis", (0, 0, 0.98), (0.48, 0.32, 0.28), pants, 0.09))
attach_root(rounded("Bottom ribbing", (0, 0, 1.00), (0.55, 0.34, 0.10), trim, 0.04))
attach_root(rounded("Zip", (0, 0.174, 1.26), (0.038, 0.025, 0.44), trim, 0.012))
attach_root(rounded("Collar", (0, 0, 1.55), (0.34, 0.28, 0.11), trim, 0.045))
attach_root(sphere("Neck", (0, 0, 1.62), (0.12, 0.11, 0.14), skin))


def attach_head(o):
    return bind(o, arm, "head")


def expression(o, name, center, scale, offset=(0, 0, 0)):
    o.shape_key_add(name="Basis")
    key = o.shape_key_add(name=name)
    c = Vector(center)
    for v in key.data:
        relative = v.co - c
        v.co = c + Vector(tuple(a * b for a, b in zip(relative, scale))) + Vector(offset)
    return key


face_keys = []
attach_head(sphere("Head", (0, 0.02, 1.87), (0.30, 0.27, 0.31), skin))
for x in (-0.30, 0.30):
    attach_head(sphere("Ear", (x, 0.01, 1.86), (0.06, 0.062, 0.087), skin))
attach_head(sphere("Hair cap", (0, 0.01, 2.06), (0.31, 0.27, 0.16), hair))
for j in range(9):
    x = -0.25 + 0.0625 * j
    attach_head(
        sphere("Sculpted curl", (x, 0.16, 2.09 + 0.026 * math.cos(j * 1.6)), (0.069, 0.09, 0.065), hair)
    )
for x in (-0.10, 0.10):
    o = attach_head(sphere("Eye", (x, 0.247, 1.90), (0.072, 0.036, 0.075), eye))
    face_keys.append(("blink", expression(o, "Blink", (x, 0.247, 1.90), (1, 1, 0.06))))
    o = attach_head(sphere("Pupil", (x - 0.008, 0.276, 1.89), (0.038, 0.015, 0.045), pupil))
    face_keys.append(("blink", expression(o, "Blink", (x - 0.008, 0.276, 1.89), (1, 1, 0.05))))
    o = attach_head(rounded("Brow", (x, 0.246, 1.99), (0.12, 0.026, 0.027), hair, 0.009))
    face_keys.append(
        ("reaction", expression(o, "Raise", (x, 0.246, 1.99), (1, 1, 1), (0, -0.009, 0.057)))
    )
attach_head(sphere("Nose", (0, 0.265, 1.83), (0.060, 0.057, 0.053), skin))
o = attach_head(rounded("Mouth", (0, 0.241, 1.75), (0.13, 0.025, 0.032), hair, 0.012))
face_keys.append(("reaction", expression(o, "Surprise", (0, 0.241, 1.75), (0.66, 1, 3.7))))
hands = {}
arms = {}
feet = {}
legs = {}
for side in ("L", "R"):
    h, k = rest[side + "_thigh"]
    _, a = rest[side + "_shin"]
    legs[side] = [
        bind(capsule(side + " pant thigh", h, k, 0.115, pants), arm, side + "_thigh"),
        bind(capsule(side + " pant calf", k, a, 0.098, pants), arm, side + "_shin"),
    ]
    bind(sphere(side + " knee joint", k, (0.108, 0.109, 0.11), pants), arm, side + "_shin")
    sole = rounded(
        side + " rubber sole", a + Vector((0, 0.082, -0.074)), (0.225, 0.34, 0.048), trim, 0.018
    )
    feet[side] = bind(sole, arm, side + "_foot")
    bind(
        rounded(side + " shoe", a + Vector((0, 0.083, -0.01)), (0.213, 0.32, 0.118), shoe_mat, 0.046),
        arm,
        side + "_foot",
    )
    for yy in (0.05, 0.10, 0.15):
        bind(
            rounded(side + " lace", a + Vector((0, yy, 0.053)), (0.12, 0.012, 0.012), trim, 0.004),
            arm,
            side + "_foot",
        )
    s, e = rest[side + "_upper"]
    _, w = rest[side + "_forearm"]
    _, end = rest[side + "_hand"]
    attach_root(sphere(side + " embedded shoulder", s, (0.14, 0.14, 0.14), jacket))
    arms[side] = [
        bind(capsule(side + " sleeve", s, e, 0.112, jacket), arm, side + "_upper"),
        bind(capsule(side + " sleeve forearm", e, w, 0.086, jacket), arm, side + "_forearm"),
    ]
    bind(sphere(side + " elbow", e, (0.095, 0.096, 0.096), jacket), arm, side + "_forearm")
    hands[side] = bind(capsule(side + " hand", w, end, 0.064, skin), arm, side + "_hand")

rounded("Sidewalk", (0, 0.8, -0.06), (9, 10, 0.12), floor, 0.015)
for j in range(-4, 8):
    rounded("Pavement seam", (0, j * 0.75, 0.001), (9, 0.015, 0.004), line, 0.001)
rounded("Street wall", (-1.7, 0.8, 1.85), (0.25, 10, 3.7), wall, 0.03)
for j in (-1.6, 0.15, 1.9, 3.65):
    rounded("Window inset", (-1.55, j, 1.70), (0.09, 0.85, 1.28), hair, 0.045)
    for yy in (-0.20, 0.20):
        rounded("Warm panes", (-1.49, j + yy, 1.70), (0.045, 0.35, 1.09), window, 0.028)
    rounded("Window sill", (-1.45, j, 1.04), (0.19, 0.90, 0.10), trim, 0.02)
rounded("Curb", (1.12, 0.7, 0.035), (0.16, 10, 0.13), line, 0.025)


# A real hinged, hollow mystery box.  The plunger and hand share the
# same animated contact point; the spring toy cannot emerge until lid clearance.
brass = material("Brushed brass", (0.39, 0.25, 0.08), 0.29, 0.55)
paint = material("Petrol lacquer", (0.025, 0.23, 0.22), 0.33)
red = material("Coral plunger", (0.83, 0.071, 0.038), 0.37)
yellow = material("Toy saffron", (0.95, 0.56, 0.06), 0.42)
cream = material("Ivory", (0.92, 0.85, 0.63), 0.48)
base = rounded("Pedestal", (0, 1.55, 0.45), (0.75, 0.62, 0.90), wall, 0.09)
top = rounded("Pedestal top", (0, 1.55, 0.89), (0.96, 0.72, 0.09), brass, 0.03)
box_parts = [
    rounded("Box bottom", (-0.18, 1.61, 0.977), (0.44, 0.42, 0.07), paint, 0.02),
    rounded("Box left", (-0.38, 1.61, 1.105), (0.045, 0.42, 0.25), paint, 0.015),
    rounded("Box right", (0.02, 1.61, 1.105), (0.045, 0.42, 0.25), paint, 0.015),
    rounded("Box front", (-0.18, 1.42, 1.105), (0.40, 0.045, 0.25), paint, 0.015),
    rounded("Box back", (-0.18, 1.80, 1.105), (0.40, 0.045, 0.25), paint, 0.015),
]
hinge = bpy.data.objects.new("Lid hinge", None)
bpy.context.collection.objects.link(hinge)
hinge.location = (-0.18, 1.82, 1.245)
lid = rounded("Box lid", (-0.18, 1.61, 1.245), (0.46, 0.44, 0.055), brass, 0.018)
bpy.context.view_layer.update()
lid.parent = hinge
lid.matrix_parent_inverse = hinge.matrix_world.inverted()
button_base = rounded("Switch housing", (0.29, 1.31, 1.04), (0.22, 0.23, 0.20), paint, 0.04)
button = rounded("Moving button", (0.29, 1.28, 1.18), (0.17, 0.17, 0.095), red, 0.035)
toy = bpy.data.objects.new("Spring mascot control", None)
bpy.context.collection.objects.link(toy)
toy.location = (-0.18, 1.61, 1.06)
bpy.context.view_layer.update()
toy_meshes = []


def toy_part(o):
    o.parent = toy
    o.matrix_parent_inverse = toy.matrix_world.inverted()
    toy_meshes.append(o)
    return o


toy_part(sphere("Mascot body", (-0.18, 1.61, 1.10), (0.126, 0.101, 0.12), yellow))
toy_part(sphere("Mascot head", (-0.18, 1.61, 1.23), (0.13, 0.115, 0.12), yellow))
toy_part(sphere("Mascot beak", (-0.18, 1.732, 1.205), (0.065, 0.055, 0.035), red))
for x in (-0.23, -0.13):
    toy_part(sphere("Mascot eye", (x, 1.708, 1.26), (0.020, 0.024, 0.028), pupil))
for x in (-0.297, -0.063):
    toy_part(sphere("Mascot wing", (x, 1.61, 1.11), (0.038, 0.075, 0.075), cream))
# Start entirely inside the hollow enclosure, with the spring visible on reveal.
spring_curve = bpy.data.curves.new("Coil geometry", "CURVE")
spring_curve.dimensions = "3D"
spring_curve.bevel_depth = 0.014
spring_curve.bevel_resolution = 3
spline = spring_curve.splines.new("POLY")
spline.points.add(95)
for i, pt in enumerate(spline.points):
    a = i / 95
    pt.co = (0.061 * math.cos(a * 8 * math.pi), 0.061 * math.sin(a * 8 * math.pi), a, 1)
spring = bpy.data.objects.new("Expanding spring", spring_curve)
bpy.context.collection.objects.link(spring)
spring_curve.materials.append(brass)
spring.location = (-0.18, 1.61, 1.00)


def orient(name, a, b):
    bone = arm.pose.bones[name]
    q = (b - a).to_track_quat("Y", "Z")
    bone.matrix = Matrix.Translation(a) @ q.to_matrix().to_4x4()
    bpy.context.view_layer.update()
    bone.rotation_mode = "QUATERNION"
    for attr in ("location", "rotation_quaternion", "scale"):
        bone.keyframe_insert(data_path=attr, frame=scene.frame_current)


bpy.ops.object.camera_add(location=(3.0, 5.0, 2.45))
cam = bpy.context.object
cam.name = "Tracking portrait camera"
cam.data.lens = 46
scene.camera = cam
targets = []
for f in range(1, FRAMES + 1):
    scene.frame_set(f)
    seconds = (f - 1) / FPS
    pose = cue.sample(seconds)
    root = Vector(pose.pelvis)
    dr = root - rest["root"][0]
    act = reveal(seconds)
    # Body weight shifts back on the reveal while feet stay planted.
    root.z -= 0.025 * act.look + 0.045 * act.reaction
    root.y -= 0.055 * act.reaction
    dr = root - rest["root"][0]
    orient("root", root, root + Vector((0, 0, 0.39)))
    head_origin = rest["head"][0] + dr
    tilt = -0.29 * act.look + 0.17 * act.reaction
    # Keep the rest-bone roll fixed. Track-quaternion from a nearly vertical
    # direction otherwise flips the face by 180 degrees as tilt crosses zero.
    head_bone = arm.pose.bones["head"]
    head_bone.matrix = (
        Matrix.Translation(head_origin)
        @ Matrix.Rotation(-0.22 * act.reaction, 4, "Z")
        @ Matrix.Rotation(tilt, 4, "X")
        @ head_bone.bone.matrix_local.to_3x3().to_4x4()
    )
    bpy.context.view_layer.update()
    head_bone.rotation_mode = "QUATERNION"
    for attr in ("location", "rotation_quaternion", "scale"):
        head_bone.keyframe_insert(data_path=attr, frame=f)
    for attr, key in face_keys:
        key.value = getattr(act, attr)
        key.keyframe_insert(data_path="value", frame=f)
    button.location.z = 1.18 - 0.055 * act.press
    button.keyframe_insert(data_path="location")
    hinge.rotation_euler.x = -act.lid_angle
    hinge.keyframe_insert(data_path="rotation_euler")
    toy.location.z = 1.06 + 0.45 * act.rise
    toy.scale = (1, 1, 1)
    toy.scale *= 0.45 + 0.55 * ramp(seconds, 4.46, 4.80)
    toy.keyframe_insert(data_path="scale")
    toy.rotation_euler.y = act.wobble
    toy.keyframe_insert(data_path="location")
    toy.keyframe_insert(data_path="rotation_euler")
    spring.scale.z = max(0.02, toy.location.z - spring.location.z + 0.04)
    spring.keyframe_insert(data_path="scale")

    for side, sign, target in (("L", -1, pose.left), ("R", 1, pose.right)):
        hip = root + Vector((sign * 0.145, 0, 0))
        ankle = Vector(target)
        knee = Vector(two_bone_joint(hip, ankle, (0, 1, 0), 0.51, 0.51))
        orient(side + "_thigh", hip, knee)
        orient(side + "_shin", knee, ankle)
        orient(side + "_foot", ankle, ankle + Vector((0, 0.22, 0)))
        # Counter-swing from the other foot, faded to a relaxed pose at start/end.
        amount = math.sin(math.pi * pose.phase) ** 2 if pose.swing else 0
        direction = -1 if pose.swing == side else 1
        shoulder = rest[side + "_upper"][0] + dr
        wrist = shoulder + Vector((sign * 0.12, 0.03 + direction * 0.20 * amount, -0.66))
        if side == "R":
            contact = Vector((0.29, 1.28, button.location.z + 0.0475 + 0.1748))
            wrist = wrist.lerp(contact, act.reach * (1 - act.release))
            wrist = wrist.lerp(shoulder + Vector((0.30, 0.18, -0.25)), act.reaction * 0.85)
        else:
            wrist = wrist.lerp(shoulder + Vector((-0.25, 0.17, -0.29)), act.reaction * 0.85)
        elbow = Vector(two_bone_joint(shoulder, wrist, (sign, 0.05, 0), 0.36, 0.38))
        orient(side + "_upper", shoulder, elbow)
        orient(side + "_forearm", elbow, wrist)
        orient(side + "_hand", wrist, wrist + Vector((0, 0, -0.13)))
    targets.append((f, pose))
    approach = ramp(seconds, 2.2, 3.15)
    cam.location = (
        3.6 - 0.42 * approach,
        5.6 + root.y * 0.32 - 0.30 * approach,
        2.72 - 0.20 * approach,
    )
    aim(cam, (0, 0.49 + root.y * 0.59, 1.15 + 0.13 * approach))
    cam.keyframe_insert(data_path="location")
    cam.keyframe_insert(data_path="rotation_euler")

area("Sunset key", (1.3, 4.6, 4.5), 620, (1, 0.76, 0.54), 4, (0, 0.8, 1.2))
area("Cool street bounce", (3, -2, 3), 300, (0.45, 0.75, 1.0), 3, (0, 0.8, 1.2))
area("Warm rim", (-0.9, -2, 3.3), 260, (1.0, 0.40, 0.12), 2.0, (0, 0.8, 1.2))
scene.world = bpy.data.worlds.new("Dusk")
scene.world.use_nodes = True
scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.15, 0.22, 0.32, 1)
scene.world.node_tree.nodes["Background"].inputs[1].default_value = 0.28
scene.render.engine = "CYCLES"
scene.cycles.samples = 12
scene.cycles.max_bounces = 3
scene.cycles.use_denoising = False
scene.render.resolution_x = 480
scene.render.resolution_y = 854
scene.render.resolution_percentage = 100
scene.render.fps = FPS
scene.frame_start = 1
scene.frame_end = FRAMES
scene.render.image_settings.file_format = "PNG"
scene.view_settings.view_transform = "AgX"


def coords(o, deps):
    e = o.evaluated_get(deps)
    m = e.to_mesh()
    try:
        return [e.matrix_world @ v.co for v in m.vertices]
    finally:
        e.to_mesh_clear()


def tree(o, deps):
    e = o.evaluated_get(deps)
    m = e.to_mesh()
    try:
        return BVHTree.FromPolygons(
            [e.matrix_world @ v.co for v in m.vertices], [tuple(p.vertices) for p in m.polygons]
        )
    finally:
        e.to_mesh_clear()


contact_gaps = []
prop_overlaps = []
head_forward = []
endpoint_errors = []
floor_penetration = []
stance_gaps = []
collisions = []
safe_errors = []
for frame, pose in targets:
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    ea = arm.evaluated_get(deps)
    for side, target in (("L", pose.left), ("R", pose.right)):
        endpoint_errors.append((ea.pose.bones[side + "_foot"].head - Vector(target)).length)
        low = min(v.z for v in coords(feet[side], deps))
        floor_penetration.append(max(0, -low))
        if pose.support in (side, "both"):
            stance_gaps.append(abs(low))
    for left_mesh in [feet["L"], *legs["L"]]:
        for right_mesh in [feet["R"], *legs["R"]]:
            if tree(left_mesh, deps).overlap(tree(right_mesh, deps)):
                collisions.append([frame, left_mesh.name, right_mesh.name])
    act = reveal((frame - 1) / FPS)
    head_deform = ea.pose.bones["head"].matrix @ ea.pose.bones["head"].bone.matrix_local.inverted()
    head_forward.append((head_deform.to_3x3() @ Vector((0, 1, 0))).y)
    # Check actual evaluated hand/prop meshes, not just authored controls.
    hand_tree = tree(hands["R"], deps)
    if act.reach >= 0.999 and act.release <= 0.001:
        hand_low = min(v.z for v in coords(hands["R"], deps))
        button_top = max(v.z for v in coords(button, deps))
        contact_gaps.append(abs(hand_low - button_top))
    for mesh in (top, *box_parts, lid):
        for actor in (hands["L"], hands["R"], *arms["L"], *arms["R"]):
            if tree(actor, deps).overlap(tree(mesh, deps)):
                prop_overlaps.append([frame, actor.name, mesh.name])
    for mesh in toy_meshes:
        for obstacle in [lid, *box_parts]:
            if tree(mesh, deps).overlap(tree(obstacle, deps)):
                prop_overlaps.append([frame, mesh.name, obstacle.name])
    for point in (Vector(pose.pelvis) + Vector((0, 0, 1.23)), Vector(pose.left), Vector(pose.right)):
        uv = world_to_camera_view(scene, cam, point)
        if not (0.12 <= uv.x <= 0.88 and 0.12 <= uv.y <= 0.92):
            safe_errors.append(frame)
report = {
    "frames": FRAMES,
    "bone_endpoint_samples": len(endpoint_errors),
    "max_endpoint_error_m": max(endpoint_errors),
    "max_floor_penetration_m": max(floor_penetration),
    "stance_samples": len(stance_gaps),
    "max_stance_gap_m": max(stance_gaps),
    "selected_left_right_mesh_tests": FRAMES * 9,
    "left_right_overlaps": collisions,
    "unsafe_focus_samples": safe_errors,
    "walk_distance_m": cue.distance,
    "contact_samples": len(contact_gaps),
    "max_button_gap_m": max(contact_gaps, default=1),
    "prop_overlaps": prop_overlaps,
    "min_head_forward": min(head_forward),
}
(OUT / "reveal-qa.json").write_text(json.dumps(report, indent=2))
if (
    max(endpoint_errors) > 0.0001
    or max(floor_penetration) > 0.004
    or max(stance_gaps) > 0.004
    or collisions
    or safe_errors
    or prop_overlaps
    or min(head_forward) < 0.75
    or max(contact_gaps, default=1) > 0.015
):
    raise RuntimeError("Walk geometry check failed: " + str(report))
scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "Mystery-Button.blend"))
print("WALK QA:", json.dumps(report))
