"""Blender-only native bake/sampled replay fixture; invoke in background."""

import hashlib
import json
import random
import sys
from pathlib import Path

import bpy
from mathutils import Quaternion


def save(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, separators=(",", ":"), allow_nan=False)


def mesh_obj(name, verts, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def active(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def bake(source, output):
    spec = json.loads(source.read_text())
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = spec["start"], spec["end"]
    scene.render.fps = spec["fps"]
    scene.gravity = spec["gravity"]
    ground = mesh_obj("Ground", [(-6, -6, 0), (6, -6, 0), (6, 6, 0), (-6, 6, 0)], [(0, 1, 2, 3)])
    ground.modifiers.new("Cloth collider", "COLLISION")
    ground.collision.thickness_outer = 0.005
    active(ground)
    bpy.ops.rigidbody.object_add()
    ground.rigid_body.type = "PASSIVE"
    ground.rigid_body.collision_shape = "MESH"
    ground.rigid_body.use_margin = True
    ground.rigid_body.collision_margin = 0.001
    s = spec["cloth"]
    cols, rows = s["columns"], s["rows"]
    verts = [
        (-3 + c * s["size"] / (cols - 1), -0.7 + r * s["size"] / (rows - 1), 1.05)
        for r in range(rows)
        for c in range(cols)
    ]
    faces = [
        (r * cols + c, r * cols + c + 1, (r + 1) * cols + c + 1, (r + 1) * cols + c)
        for r in range(rows - 1)
        for c in range(cols - 1)
    ]
    cloth = mesh_obj("Banner", verts, faces)
    pins = [r * cols for r in range(rows)]
    vg = cloth.vertex_groups.new(name="Pins")
    vg.add(pins, 1.0, "REPLACE")
    mod = cloth.modifiers.new("Native cloth", "CLOTH")
    mod.settings.vertex_group_mass = vg.name
    mod.settings.quality = s["quality"]
    mod.collision_settings.use_collision = True
    mod.collision_settings.distance_min = 0.008
    mod.point_cache.frame_start, mod.point_cache.frame_end = scene.frame_start, scene.frame_end
    rng = random.Random(spec["seed"])
    rigid = []
    for i in range(spec["rigid"]["count"]):
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=16,
            ring_count=8,
            radius=spec["rigid"]["radius"],
            location=(1 + 0.58 * i, rng.uniform(-0.06, 0.06), 0.65 + 0.25 * i),
        )
        obj = bpy.context.object
        obj.name = f"Debris{i}"
        bpy.ops.rigidbody.object_add()
        obj.rigid_body.collision_shape = "SPHERE"
        obj.rigid_body.restitution = 0.25
        obj.rigid_body.friction = 0.55
        obj.rigid_body.use_margin = True
        obj.rigid_body.collision_margin = 0.001
        rigid.append(obj)
    world = scene.rigidbody_world
    world.substeps_per_frame = spec["rigid"]["steps"]
    world.solver_iterations = spec["rigid"]["iterations"]
    world.point_cache.frame_start, world.point_cache.frame_end = scene.frame_start, scene.frame_end
    scene.frame_set(scene.frame_start)
    # Native point caches are baked before extracting evaluated geometry.
    active(cloth)
    with bpy.context.temp_override(point_cache=mod.point_cache):
        bpy.ops.ptcache.bake(bake=True)
    with bpy.context.temp_override(point_cache=world.point_cache):
        bpy.ops.ptcache.bake(bake=True)
    if not mod.point_cache.is_baked or not world.point_cache.is_baked:
        raise RuntimeError("native bake did not complete")
    samples = []
    for frame in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(frame)
        dep = bpy.context.evaluated_depsgraph_get()
        evaluated = cloth.evaluated_get(dep)
        vertices = [list(evaluated.matrix_world @ v.co) for v in evaluated.data.vertices]
        entries = []
        for obj in rigid:
            matrix = obj.evaluated_get(dep).matrix_world
            entries.append(
                {
                    "name": obj.name,
                    "position": list(matrix.translation),
                    "quaternion": list(matrix.to_quaternion()),
                }
            )
        samples.append({"frame": frame, "cloth": vertices, "rigid": entries})
    save(
        output,
        {
            "schema": "plotroar.simulation.samples.v1",
            "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "native_tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "solver_version": bpy.app.version_string,
            "native_bakes": {"cloth": True, "rigid": True},
            "settings": spec,
            "topology": {"vertex_count": len(verts), "faces": faces, "pins": pins},
            "samples": samples,
        },
    )


def replay(cache, output):
    data = json.loads(cache.read_text())
    # Reconstruct only portable samples. No simulation modifiers or solver.
    topology = data["topology"]
    obj = mesh_obj("CachedBanner", data["samples"][0]["cloth"], topology["faces"])
    results = []
    rigid = []
    for r in data["samples"][0]["rigid"]:
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=16, ring_count=8, radius=data["settings"]["rigid"]["radius"]
        )
        body = bpy.context.object
        body.name = r["name"]
        body.rotation_mode = "QUATERNION"
        rigid.append(body)
    # Deliberately nonsequential to demonstrate order independence.
    for sample in reversed(data["samples"]):
        for vertex, point in zip(obj.data.vertices, sample["cloth"]):
            vertex.co = point
        obj.data.update()
        for body, r in zip(rigid, sample["rigid"]):
            body.location = r["position"]
            body.rotation_quaternion = Quaternion(r["quaternion"])
        bpy.context.view_layer.update()
        results.append(
            {
                "frame": sample["frame"],
                "cloth": [list(v.co) for v in obj.data.vertices],
                "rigid": [
                    {
                        "name": body.name,
                        "position": list(body.location),
                        "quaternion": list(body.rotation_quaternion),
                    }
                    for body in rigid
                ],
            }
        )
    save(output, list(reversed(results)))


args = sys.argv[sys.argv.index("--") + 1 :]
bpy.ops.wm.read_factory_settings(use_empty=True)
if args[0] == "bake":
    bake(Path(args[1]), Path(args[2]))
elif args[0] == "replay":
    replay(Path(args[1]), Path(args[2]))
else:
    raise ValueError("invalid action")
