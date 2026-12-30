"""Measure grounded cues and bake native point lights/footprints and a clean box prop.

Optional local Blender background adapter. No rendering, no source overwrite.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from porchlight.ops import effects_lab as lab  # noqa: E402


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def measure_surfaces(scene, config, source_sha, unit):
    evidence = []
    for e in config["events"]:
        if e["kind"] not in ("footprint", "dust", "sparks"):
            continue
        spec = config.get("surface_map", {}).get(e["id"])
        if spec is None:
            continue
        scene.frame_set(e["frame"])
        graph = bpy.context.evaluated_depsgraph_get()
        moving = scene.objects[spec["contact_object"]].evaluated_get(graph)
        point = moving.matrix_world @ Vector(spec.get("offset", [0, 0, 0]))
        # Start slightly above sole point and cast downward, so numerical
        # contact at the surface is still found.
        lift = 0.05 / unit
        origin = point + Vector((0, 0, lift))
        distance = lift + e.get("max_gap_m", 0.02) / unit
        hit, loc, normal, _, ob, _ = scene.ray_cast(
            graph, origin, Vector((0, 0, -1)), distance=distance
        )
        if not hit or ob.original.name != spec["support_object"]:
            continue
        gap = (loc - point).length * unit
        # A slightly buried point is not accepted as a genuine touchdown.
        if loc.z - point.z > 1e-5 / unit:
            continue
        evidence.append(
            {
                "measurement": "evaluated_surface",
                "event_id": e["id"],
                "frame": e["frame"],
                "source_sha256": source_sha,
                "support": ob.original.name,
                "point_m": list(loc * unit),
                "normal": list(normal.normalized()),
                "gap_m": gap,
            }
        )
    return evidence


def make_footprint(scene, event_id, first, unit):
    n = Vector(first["normal"])
    forward = Vector(first["forward"])
    right = forward.cross(n).normalized()
    # Original stylized sole: separated heel and three progressively wide
    # tapered tread bars. Each disconnected tread is a planar quad.
    vertices = []
    faces = []
    for x, y, w, length in (
        (0, -0.09, 0.095, 0.065),
        (0, -0.018, 0.085, 0.05),
        (0, 0.055, 0.12, 0.05),
        (0, 0.116, 0.102, 0.04),
    ):
        base = len(vertices)
        vertices.extend(
            (
                (x - w / 2, y - length / 2, 0),
                (x + w / 2, y - length / 2, 0),
                (x + w / 2, y + length / 2, 0),
                (x - w / 2, y + length / 2, 0),
            )
        )
        faces.append(tuple(range(base, base + 4)))
    mesh = bpy.data.meshes.new("Effects Lab sole treads")
    mesh.from_pydata([tuple(v / unit for v in pt) for pt in vertices], [], faces)
    mesh.update()
    o = bpy.data.objects.new("Effects Lab footprint " + event_id, mesh)
    scene.collection.objects.link(o)
    # World basis: right, forward, normal; true measured support plane.
    o.matrix_world = (
        Matrix.Translation(Vector(first["center_m"]) / unit)
        @ Matrix((right, forward, n)).transposed().to_4x4()
    )
    material = bpy.data.materials.new("Effects Lab emissive sole " + event_id)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (0.04, 0.75, 1.0, 1.0)
    material.node_tree.links.new(emission.outputs[0], out.inputs[0])
    mesh.materials.append(material)
    data = bpy.data.lights.new("Effects Lab support glow " + event_id, "POINT")
    data.color = (0.04, 0.65, 1)
    data.shadow_soft_size = 0.08 / unit
    light = bpy.data.objects.new("Effects Lab support glow " + event_id, data)
    scene.collection.objects.link(light)
    return o, emission, light


def bake_box(scene, config, plan, unit):
    mapped = config.get("drop_object_map", {})
    targets = {}
    for e in config["events"]:
        if e["kind"] != "drop" or e["id"] not in mapped:
            continue
        ob = scene.objects[mapped[e["id"]]]
        if ob.type != "MESH" or ob.parent or ob.constraints or ob.animation_data or ob.modifiers:
            raise ValueError("Drop bake accepts clean unparented, unconstrained, unmodified box only")
        if not all(abs(v - 1) < 1e-6 for v in ob.scale) or Vector(ob.rotation_euler).length > 1e-6:
            raise ValueError("Mapped drop object must have unit scale and no rotation")
        points = [tuple(v.co) for v in ob.data.vertices]
        extents = Vector(e["half_extents_m"]) / unit
        expected = {
            (sx * extents.x, sy * extents.y, sz * extents.z)
            for sx in (-1, 1)
            for sy in (-1, 1)
            for sz in (-1, 1)
        }
        if (
            len(points) != 8
            or len(ob.data.polygons) != 6
            or any(len(p.vertices) != 4 for p in ob.data.polygons)
        ):
            raise ValueError("Box geometry does not match proxy")
        if any(not any((Vector(p) - Vector(q)).length < 1e-6 for q in expected) for p in points):
            raise ValueError("Box half extents/center do not match mapped proxy")
        targets[e["id"]] = (ob, e)
    for row in plan["frames"]:
        n = row["frame"]
        for state in row["props"]:
            if state["id"] not in targets:
                continue
            ob, _ = targets[state["id"]]
            ob.location = Vector(state["center_m"]) / unit
            ob.scale = state["scale_xyz"]
            ob.keyframe_insert(data_path="location", frame=n)
            ob.keyframe_insert(data_path="scale", frame=n)
    for ob, _ in targets.values():
        for fc in ob.animation_data.action.fcurves:
            for key in fc.keyframe_points:
                key.interpolation = "LINEAR"
    measured = []
    for row in plan["frames"]:
        scene.frame_set(row["frame"])
        graph = bpy.context.evaluated_depsgraph_get()
        for state in row["props"]:
            if state["id"] not in targets:
                continue
            ob, e = targets[state["id"]]
            ev = ob.evaluated_get(graph)
            mesh = ev.to_mesh()
            try:
                vertices = [ev.matrix_world @ v.co for v in mesh.vertices]
                gap = min(v.z * unit for v in vertices) - e.get("floor_z_m", 0)
                error = (ev.matrix_world.translation * unit - Vector(state["center_m"])).length
                support = config.get("drop_support_map", {}).get(state["id"])
                support_ok = False
                if support:
                    # Verify the actual named support beneath all four bottom
                    # corners, including when the box is airborne.
                    lo = min(v.z for v in vertices)
                    surface = scene.objects[support].evaluated_get(graph)
                    sm = surface.to_mesh()
                    try:
                        sm.calc_loop_triangles()
                        bvh = BVHTree.FromPolygons(
                            [surface.matrix_world @ v.co for v in sm.vertices],
                            [tuple(t.vertices) for t in sm.loop_triangles],
                            all_triangles=True,
                        )
                        for v in [v for v in vertices if abs(v.z - lo) < 1e-6]:
                            offset = 0.001 / unit
                            loc, _, _, _ = bvh.ray_cast(
                                v + Vector((0, 0, offset)),
                                Vector((0, 0, -1)),
                                max(0.0, gap) / unit + 0.005 / unit,
                            )
                            if loc is not None and abs(loc.z * unit - e.get("floor_z_m", 0)) < 1e-5:
                                support_ok = True
                            else:
                                support_ok = False
                                break
                    finally:
                        surface.to_mesh_clear()
                measured.append(
                    {
                        "event_id": state["id"],
                        "frame": row["frame"],
                        "evaluated_min_floor_gap_m": gap,
                        "expected_center_error_m": error,
                        "named_support_under_corners": support_ok,
                        "status": "PASS"
                        if gap >= -1e-5 and error <= 1e-5 and support_ok
                        else "UNKNOWN",
                    }
                )
            finally:
                ev.to_mesh_clear()
    return measured


def main(a):
    source = Path(bpy.data.filepath)
    if not bpy.app.background or not source.is_file():
        raise ValueError("Saved source in dedicated background Blender required")
    paths = [p.resolve() for p in (source, a.config, a.output, a.report)]
    if len(set(paths)) != 4 or a.output.exists() or a.report.exists():
        raise ValueError("Use distinct new output paths")
    source_sha = sha(source)
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    cfg = json.loads(a.config.read_text())
    scene = bpy.context.scene
    unit = scene.unit_settings.scale_length
    if (
        unit <= 0
        or scene.frame_start != 1
        or scene.frame_end != cfg["frame_count"]
        or scene.render.fps / scene.render.fps_base != cfg["fps"]
    ):
        raise ValueError("Scene FPS/range/unit scale must match effect plan")
    cfg["surface_evidence"] = measure_surfaces(scene, cfg, source_sha, unit)
    plan = lab.build_plan(cfg)
    footprint_ids = {}
    for row in plan["frames"]:
        for e in row["effects"]:
            if e["kind"] == "footprint" and e["id"] not in footprint_ids:
                footprint_ids[e["id"]] = make_footprint(scene, e["id"], e, unit)
    for row in plan["frames"]:
        n = row["frame"]
        effects = {e["id"]: e for e in row["effects"] if e["kind"] == "footprint"}
        lights = {e["id"]: e for e in row["lights"]}
        for key, (ob, emission, light) in footprint_ids.items():
            visible = key in effects
            ob.hide_render = not visible
            ob.keyframe_insert(data_path="hide_render", frame=n)
            emission.inputs["Strength"].default_value = 6 * effects[key]["opacity"] if visible else 0
            emission.inputs["Strength"].keyframe_insert(data_path="default_value", frame=n)
            if key in lights:
                light.location = Vector(lights[key]["position_m"]) / unit
                light.data.energy = lights[key]["power_w"]
            else:
                light.data.energy = 0
            light.data.keyframe_insert(data_path="energy", frame=n)
    box = bake_box(scene, cfg, plan, unit)
    # Inspect actual evaluated footprint vertices, not just intended transform.
    tread_checks = []
    for row in plan["frames"]:
        scene.frame_set(row["frame"])
        graph = bpy.context.evaluated_depsgraph_get()
        for e in row["effects"]:
            if e["kind"] != "footprint":
                continue
            ob, _, light = footprint_ids[e["id"]]
            evaluated = ob.evaluated_get(graph)
            mesh = evaluated.to_mesh()
            hit = e["support_evidence"]
            p = Vector(hit["point_m"])
            normal = Vector(hit["normal"])
            try:
                gaps = [(evaluated.matrix_world @ v.co * unit - p).dot(normal) for v in mesh.vertices]
                tread_checks.append(
                    {
                        "id": e["id"],
                        "frame": row["frame"],
                        "min_plane_gap_m": min(gaps),
                        "max_plane_gap_m": max(gaps),
                        "evaluated_light_w": light.evaluated_get(graph).data.energy,
                        "status": "PASS" if min(gaps) >= -1e-5 and max(gaps) <= 0.004 else "UNKNOWN",
                    }
                )
            finally:
                evaluated.to_mesh_clear()
    if sha(source) != source_sha:
        raise ValueError("Source bytes changed")
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(a.output))
    report = {
        "schema": "plotroar-effects-blender-evidence-v1",
        "source_sha256": source_sha,
        "config_sha256": sha(a.config),
        "output_sha256": sha(a.output),
        "surface_evidence": cfg["surface_evidence"],
        "footprints": tread_checks,
        "drop_checks": box,
        "unknown_events": plan["unknown_events"],
        "unbaked_events": [
            e["id"]
            for e in cfg["events"]
            if e["kind"] != "footprint"
            and (e["kind"] != "drop" or e["id"] not in cfg.get("drop_object_map", {}))
        ],
        "artistic_approval": False,
        "release_authorized": False,
        "collision_status": "UNKNOWN",
        "limitations": [
            "Footprints measured against touchdown plane, not neighboring arbitrary geometry.",
            "Box floor proxy and support rays are scoped; no whole-scene collision proof.",
            "Dust, sparks, energy and hinge remain portable planned effects only.",
        ],
    }
    a.report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("config", "output", "report"):
        p.add_argument("--" + name, type=Path, required=True)
    main(p.parse_args(sys.argv[sys.argv.index("--") + 1 :]))
