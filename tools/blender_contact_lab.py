"""Create an editable Blender contact animation for a deforming snack bag.

Usage: blender -b -t 5 -P tools/blender_contact_lab.py -- /absolute/output
A new .blend and sampled mesh clearance report are written. No external
assets, voices, music, services or user files are needed.
"""

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from porchlight.art.foil_contact import FoilProfile, PeelCue

OUT = Path(sys.argv[sys.argv.index("--") + 1])
OUT.mkdir(parents=True, exist_ok=True)
FPS = 24
FRAMES = 108
CY = -0.32
TOP = 1.43
BOTTOM = 0.82
HALF = 0.235
L1 = 0.42
L2 = 0.44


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
skin = material("Warm clay skin", (0.48, 0.23, 0.115), 0.48)
sweater = material("Deep teal knit", (0.045, 0.25, 0.24), 0.68)
pants = material("Indigo denim", (0.035, 0.066, 0.10), 0.64)
sole = material("Cream rubber", (0.82, 0.76, 0.61), 0.56)
cuff = material("Ribbed teal cuffs", (0.023, 0.14, 0.13), 0.5)
hair = material("Dark cacao", (0.08, 0.035, 0.02), 0.42)
eye = material("Cream sclera", (0.94, 0.89, 0.72), 0.22)
pupil = material("Espresso pupil", (0.035, 0.023, 0.02), 0.23)
foil = material("Spicy orange foil", (0.85, 0.18, 0.035), 0.24, 0.24)
inside = material("Foil inside", (0.62, 0.65, 0.66), 0.25, 0.63)
chipmat = material("Golden crisp", (0.92, 0.48, 0.13), 0.62)
labelmat = material("Cream label", (0.95, 0.8, 0.46), 0.52)
wood = material("Walnut table", (0.22, 0.105, 0.053), 0.48)
ground = material("Studio midnight", (0.04, 0.08, 0.12), 0.72)

# Actual editable two-bone arm chains. Rest positions are away from the bag.
rest = {}
for side, sign in (("L", -1), ("R", 1)):
    sh = Vector((sign * 0.325, 0.23, 1.67))
    el = sh + Vector((sign * 0.30, -0.12, -0.267)).normalized() * L1
    wr = el + Vector((sign * 0.1, -0.26, -0.33)).normalized() * L2
    end = wr + Vector((0, -0.16, 0))
    rest[side] = (sh, el, wr, end)
armdata = bpy.data.armatures.new("Contact armature")
arm = bpy.data.objects.new("Contact controls", armdata)
bpy.context.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
for side, (sh, el, wr, end) in rest.items():
    upper = armdata.edit_bones.new(side + "_upper")
    upper.head = sh
    upper.tail = el
    lower = armdata.edit_bones.new(side + "_forearm")
    lower.head = el
    lower.tail = wr
    lower.parent = upper
    lower.use_connect = True
    hand = armdata.edit_bones.new(side + "_hand")
    hand.head = wr
    hand.tail = end
    hand.parent = lower
    hand.use_connect = True
bpy.ops.object.mode_set(mode="OBJECT")
arm.show_in_front = True
collision_mesh = []
finger_mesh = {"L": [], "R": []}
for side, (sh, el, wr, end) in rest.items():
    upper = side + "_upper"
    lower = side + "_forearm"
    hand = side + "_hand"
    collision_mesh.append(bind(capsule(side + " upper sleeve", sh, el, 0.112, sweater), arm, upper))
    bind(sphere(side + " embedded shoulder", sh, (0.15, 0.15, 0.15), sweater), arm, upper)
    collision_mesh.append(bind(capsule(side + " forearm", el, wr, 0.088, skin), arm, lower))
    bind(sphere(side + " elbow", el, (0.10, 0.10, 0.10), skin), arm, lower)
    bind(capsule(side + " cuff", el, el + (wr - el) * 0.24, 0.103, cuff), arm, lower)
    bind(capsule(side + " palm", wr, wr + (end - wr) * 0.75, 0.071, skin), arm, hand)
    # Two compact rounded grip pads: fingertips meet the lip without a floating gap.
    for dx in (-0.028, 0.028):
        finger_mesh[side].append(
            bind(
                sphere(side + " finger", end + Vector((dx, 0, 0)), (0.040, 0.046, 0.043), skin),
                arm,
                hand,
            )
        )
    bind(
        sphere(
            side + " thumb",
            wr + (end - wr) * 0.69 + Vector((0.06 if side == "L" else -0.06, 0, 0.026)),
            (0.036, 0.043, 0.037),
            skin,
        ),
        arm,
        hand,
    )

rounded("Torso", (0, 0.26, 1.42), (0.62, 0.37, 0.74), sweater, 0.13)
rounded("Waist", (0, 0.26, 1.04), (0.56, 0.34, 0.23), pants, 0.085)
for x in (-0.14, 0.14):
    capsule("Denim leg", (x, 0.26, 1.04), (x, 0.24, 0.20), 0.126, pants)
    rounded("Shoe", (x, 0.13, 0.105), (0.26, 0.38, 0.19), hair, 0.075)
    rounded("Shoe sole", (x, 0.13, 0.035), (0.27, 0.39, 0.07), sole, 0.023)

rounded("Collar", (0, 0.24, 1.79), (0.35, 0.31, 0.12), cuff, 0.05)
sphere("Neck", (0, 0.24, 1.86), (0.115, 0.115, 0.17), skin)
head_objects_before = set(bpy.data.objects.keys())
head = sphere("Head", (0, 0.20, 2.105), (0.355, 0.305, 0.365), skin)
for x in (-0.35, 0.35):
    sphere("Ear", (x, 0.20, 2.09), (0.079, 0.073, 0.115), skin)
sphere("Hair cap", (0, 0.235, 2.31), (0.36, 0.305, 0.18), hair)
for j in range(9):
    x = -0.29 + j * 0.072
    sphere("Sculpted curl", (x, 0.02, 2.33 + 0.027 * math.cos(j * 1.2)), (0.079, 0.10, 0.074), hair)
for x in (-0.123, 0.123):
    sphere("Eye", (x, -0.068, 2.12), (0.091, 0.044, 0.088), eye)
    sphere("Pupil", (x, -0.108, 2.095), (0.046, 0.019, 0.052), pupil)
    sphere("Eye glint", (x - 0.015, -0.122, 2.114), (0.012, 0.008, 0.012), eye)
    brow = rounded("Brow", (x, -0.095, 2.23), (0.14, 0.035, 0.035), hair, 0.015)
    brow.rotation_euler.y = -0.13 if x < 0 else 0.13
sphere("Nose", (0, -0.102, 2.04), (0.075, 0.075, 0.065), skin)
rounded("Smile", (0, -0.083, 1.955), (0.175, 0.035, 0.042), hair, 0.016)
head_parts = [o for o in bpy.data.objects if o.name not in head_objects_before]
pivot = bpy.data.objects.new("Head acting pivot", None)
bpy.context.collection.objects.link(pivot)
pivot.location = (0, 0.24, 1.86)
bpy.context.view_layer.update()
for o in head_parts:
    world = o.matrix_world.copy()
    o.parent = pivot
    o.matrix_world = world
for frame, angle in [(1, 0), (24, 0.13), (62, 0.21), (108, 0.06)]:
    pivot.rotation_euler.x = angle
    pivot.keyframe_insert(data_path="rotation_euler", frame=frame)

table = rounded("Table", (0, -0.52, 0.75), (2.05, 0.90, 0.14), wood, 0.06)
for x in (-0.86, 0.86):
    for y in (-0.88, -0.17):
        rounded("Table leg", (x, y, 0.31), (0.12, 0.12, 0.63), wood, 0.025)
rounded("Floor", (0, 0, -0.06), (40, 40, 0.12), ground, 0.02)
rounded("Set wall", (0, 2.0, 2.2), (7, 0.3, 4.6), ground, 0.06)
# Background details, separated from performer.
for x in (-1.65, 1.65):
    rounded("Panel", (x, 1.75, 1.8), (0.54, 0.08, 2.75), sweater, 0.05)
    for y in range(5):
        rounded("Panel detail", (x, 1.69, 0.74 + y * 0.49), (0.42, 0.04, 0.022), labelmat, 0.008)

# Continuous panel mesh. Shared closed side edge; top opens with one shape key.
# Width/height are fixed; only lip deformation and crinkles are animated.
NX = 24
NZ = 18
profile = FoilProfile(center_y=CY, bottom=BOTTOM, top=TOP, half_width=HALF, nx=NX, nz=NZ)
cue = PeelCue()
panel_pos = profile.point
verts = []
opened = []
faces = []
n = (NX + 1) * (NZ + 1)
for side in (-1, 1):
    for j in range(NZ + 1):
        for i in range(NX + 1):
            verts.append(panel_pos(i, j, side, 0))
            opened.append(panel_pos(i, j, side, 1))
    off = 0 if side == -1 else n
    for j in range(NZ):
        for i in range(NX):
            k = off + j * (NX + 1) + i
            face = (k, k + 1, k + NX + 2, k + NX + 1)
            faces.append(face if side == -1 else tuple(reversed(face)))
bag = make_mesh("Deforming foil bag", verts, faces, foil)
smooth_mesh(bag)
bag.data.materials.append(inside)
base = bag.shape_key_add(name="Sealed")
op = bag.shape_key_add(name="Peel lips apart")
for i, pt in enumerate(opened):
    op.data[i].co = pt
solid = bag.modifiers.new("Foil thickness", "SOLIDIFY")
solid.thickness = 0.003
solid.material_offset = 1
# Rise of top seal forms one continuous textured band; chip geometry sits inside.
for j in range(5):
    y = CY + (0.047 * math.sin(j * 2.1))
    chip = sphere(
        "Curved chip", (0.085 * math.cos(j * 1.7), y, 1.19 + j * 0.031), (0.102, 0.042, 0.027), chipmat
    )
    chip.rotation_euler = (0.5 * j, 0.4 * math.sin(j), j * 0.71)

# Procedural printed package graphic, UV mapped to the actual foil mesh.
# The texture is embedded in the .blend and never intersects the bag surface.
uv = bag.data.uv_layers.new(name="Package print UV")
for poly in bag.data.polygons:
    for li in poly.loop_indices:
        vi = bag.data.loops[li].vertex_index % n
        uv.data[li].uv = ((vi % (NX + 1)) / NX, (vi // (NX + 1)) / NZ)
im = bpy.data.images.new("Original CRUNCH pack print", width=256, height=256, alpha=True)
glyphs = {
    "C": ["01110", "11001", "11000", "11000", "11000", "11001", "01110"],
    "R": ["11110", "11001", "11001", "11110", "11010", "11001", "11001"],
    "U": ["11001", "11001", "11001", "11001", "11001", "11001", "01110"],
    "N": ["11001", "11101", "11101", "11011", "11011", "11001", "11001"],
    "H": ["11001", "11001", "11001", "11111", "11001", "11001", "11001"],
}
pixels = []
word = "CRUNCH"
for yy in range(256):
    for xx in range(256):
        c = (0.90, 0.29, 0.055)
        if 28 < xx < 228 and 77 < yy < 177:
            c = (0.98, 0.84, 0.47)
        if 35 < xx < 221 and (82 < yy < 88 or 166 < yy < 172):
            c = (0.58, 0.18, 0.07)
        # 5x7 scalable original lettering, integrated into the foil shader.
        gx = (xx - 40) // 5
        gy = (143 - yy) // 5
        if 0 <= gx < 36 and 0 <= gy < 7 and gx % 6 < 5:
            if glyphs[word[gx // 6]][gy][gx % 6] == "1":
                c = (0.12, 0.06, 0.038)
        if 95 < xx < 161 and 100 < yy < 105:
            c = (0.65, 0.22, 0.04)
        pixels.extend((*c, 1))
im.pixels.foreach_set(pixels)
im.pack()
nodes = foil.node_tree.nodes
tex = nodes.new("ShaderNodeTexImage")
tex.image = im
foil.node_tree.links.new(tex.outputs["Color"], nodes.get("Principled BSDF").inputs["Base Color"])
# Wrist targets from the actual same shape-key lip vertex. Use grip index near 0.14m.
# The hand center is offset by 0.037 m from actual foil; pad touches the surface.
grip_i = {"L": 5, "R": 19}


def lip_point(side, val):
    return Vector(panel_pos(grip_i[side], NZ, -1 if side == "L" else 1, val))


def ik(sh, wrist, pole):
    u = wrist - sh
    dist = u.length
    if dist >= L1 + L2 - 1e-5 or dist <= abs(L1 - L2) + 1e-5:
        raise ValueError("Unreachable wrist")
    u.normalize()
    p = pole - u * pole.dot(u)
    p.normalize()
    along = (L1 * L1 - L2 * L2 + dist * dist) / (2 * dist)
    return sh + u * along + p * math.sqrt(max(0, L1 * L1 - along * along))


def orient(pbone, a, b):
    q = (b - a).to_track_quat("Y", "Z")
    pbone.matrix = Matrix.Translation(a) @ q.to_matrix().to_4x4()
    bpy.context.view_layer.update()
    pbone.rotation_mode = "QUATERNION"
    for attr in ("location", "rotation_quaternion", "scale"):
        pbone.keyframe_insert(data_path=attr, frame=scene.frame_current)


targets = []
for f in range(1, FRAMES + 1):
    scene.frame_set(f)
    t = (f - 1) / (FRAMES - 1)
    approach, opening = cue.sample(t)
    op.value = opening
    op.keyframe_insert(data_path="value", frame=f)
    for side, sgn in (("L", -1), ("R", 1)):
        sh = rest[side][0]
        grip = lip_point(side, opening)
        # Approach from opposite exterior faces; grasp during peel, then hold.
        pad_center = grip + Vector((0, -0.020 if side == "L" else 0.020, 0.012))
        end = pad_center + Vector(
            (sgn * 0.12 * (1 - approach), 0.14 * (1 - approach), 0.08 * (1 - approach))
        )
        direction = Vector((-sgn * 0.42, -0.63, -0.31)).normalized()
        wrist = end - direction * 0.16
        joint = ik(sh, wrist, Vector((sgn, 0, -0.1)))
        orient(arm.pose.bones[side + "_upper"], sh, joint)
        orient(arm.pose.bones[side + "_forearm"], joint, wrist)
        orient(arm.pose.bones[side + "_hand"], wrist, end)
        targets.append((f, side, tuple(wrist), tuple(end), tuple(grip), approach))

# Scene framing and lighting. Keep a clean opening silhouette in portrait.
bpy.ops.object.camera_add(location=(2.7, -4.65, 2.72))
cam = bpy.context.object
cam.name = "Portrait dolly"
cam.data.lens = 54
scene.camera = cam
for f, loc in [(1, (2.7, -4.65, 2.72)), (FRAMES, (1.60, -4.45, 2.82))]:
    scene.frame_set(f)
    cam.location = loc
    aim(cam, (0, -0.04, 1.47))
    cam.keyframe_insert(data_path="location")
    cam.keyframe_insert(data_path="rotation_euler")
area("Warm key", (-3, -4, 5), 420, (1, 0.77, 0.50), 4, (0, 0, 1.4))
area("Cool fill", (3, -1, 3), 260, (0.42, 0.72, 1), 3, (0, 0, 1.4))
area("Warm rim", (0, 2, 4), 450, (1, 0.50, 0.24), 2.4, (0, 0, 1.6))
scene.world = bpy.data.worlds.new("Midnight ambient")
scene.world.use_nodes = True
scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.14, 0.20, 0.3, 1)
scene.world.node_tree.nodes["Background"].inputs[1].default_value = 0.25
scene.render.engine = "BLENDER_EEVEE_NEXT"
scene.eevee.taa_render_samples = 12
scene.cycles.samples = 32
scene.cycles.use_denoising = False
scene.render.resolution_x = 432
scene.render.resolution_y = 768
scene.render.resolution_percentage = 100
scene.render.fps = FPS
scene.frame_start = 1
scene.frame_end = FRAMES
scene.render.image_settings.file_format = "PNG"
scene.render.film_transparent = False
scene.view_settings.view_transform = "AgX"


# Evaluated meshes, not just actor AABBs. Intended finger/touch meshes are
# excluded from the arm/foil intersection check, while wrists and anchors are
# independently measured on the evaluated armature across the entire clip.
def mesh_tree(o, deps):
    eo = o.evaluated_get(deps)
    me = eo.to_mesh()
    try:
        return BVHTree.FromPolygons(
            [eo.matrix_world @ v.co for v in me.vertices],
            [tuple(p.vertices) for p in me.polygons],
            all_triangles=False,
        )
    finally:
        eo.to_mesh_clear()


errors = []
grips = []
finger_gaps = []
overlap = []
opening_values = []
table_overlaps = []
byframe = {}
for row in targets:
    byframe.setdefault(row[0], []).append(row)
for f in range(1, FRAMES + 1):
    scene.frame_set(f)
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    fixture = mesh_tree(bag, deps)
    table_tree = mesh_tree(table, deps)
    for o in collision_mesh:
        tree = mesh_tree(o, deps)
        if fixture.overlap(tree):
            overlap.append((f, o.name))
        if table_tree.overlap(tree):
            table_overlaps.append((f, o.name))
    for _, side, w, e, g, approach in byframe[f]:
        pb = arm.evaluated_get(deps).pose.bones[side + "_hand"]
        errors.append((pb.head - Vector(w)).length)
        errors.append((pb.tail - Vector(e)).length)
        if approach > 0.999:
            grips.append((pb.tail - Vector(g)).length)
            finger_gaps.append(
                min(mesh_tree(o, deps).find_nearest(Vector(g))[3] for o in finger_mesh[side])
            )
    delta = (lip_point("L", op.value) - lip_point("R", op.value)).length
    opening_values.append(
        (
            Vector(panel_pos(NX // 2, NZ, -1, op.value)) - Vector(panel_pos(NX // 2, NZ, 1, op.value))
        ).length
    )
report = {
    "frames": FRAMES,
    "fps": FPS,
    "rig_endpoint_samples": len(errors),
    "max_endpoint_error_m": max(errors),
    "grip_pad_center_samples": len(grips),
    "grip_pad_center_offset_m_min": min(grips),
    "grip_pad_center_offset_m_max": max(grips),
    "evaluated_mesh_checks": FRAMES * len(collision_mesh),
    "non_contact_arm_foil_intersection_frames": len(set(x[0] for x in overlap)),
    "overlap_details": overlap[:20],
    "finger_surface_samples": len(finger_gaps),
    "max_finger_surface_gap_m": max(finger_gaps),
    "arm_table_intersections": len(table_overlaps),
    "closed_center_seam_gap_m": opening_values[0],
    "open_center_seam_gap_m": opening_values[-1],
}
(OUT / "contact-qa.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report), flush=True)
scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "Porchlight-BlenderContactLab.blend"))
if report["max_endpoint_error_m"] > 0.002 or overlap or table_overlaps or max(finger_gaps) > 0.005:
    raise RuntimeError("Mesh/rig QA gate failed")
