"""Native Blender 4.x adapter; use only with a verified generated JSON plan.

blender --background --factory-startup --python this_script -- \
  --plan local.json --output original.blend --report native-evaluation.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

# Blender script runs independently of installed package metadata.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from porchlight.ops.environment_factory import ASSETS, PALETTE, digest, verify_plan


def build(plan, output, report, preview=None):
    import bpy
    from mathutils import Vector

    plan = verify_plan(plan)
    # Refuse overwrites; adapter starts with factory empty scene, not an artist project.
    for path in [output, report] + ([preview] if preview else []):
        if Path(path).exists():
            raise ValueError("output, report and preview must be new files")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    shell = bpy.data.collections.new("PR_ENV_Structures")
    live = bpy.data.collections.new("PR_ENV_Instanced_Dressing")
    scene.collection.children.link(shell)
    scene.collection.children.link(live)
    materials = {}
    for name, rgb in PALETTE.items():
        m = bpy.data.materials.new("PR_" + name)
        m.diffuse_color = (*rgb, 1)
        materials[name] = m

    # Each original block is a compact dimensioned six-face mesh. Mesh
    # coordinates are created directly rather than relying on applied scaling.
    def mesh_box(name, c, d, material, collection):
        x, y, z = c
        w, h, t = (v / 2 for v in d)
        verts = [
            (x + i * w, y + j * h, z + k * t)
            for i, j, k in [
                (-1, -1, -1),
                (1, -1, -1),
                (1, 1, -1),
                (-1, 1, -1),
                (-1, -1, 1),
                (1, -1, 1),
                (1, 1, 1),
                (-1, 1, 1),
            ]
        ]
        faces = [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        ob = bpy.data.objects.new(name, mesh)
        collection.objects.link(ob)
        ob.data.materials.append(materials[material])
        return ob

    for b in plan["blocks"]:
        ob = mesh_box(b["id"], b["center"], b["dimensions"], b["material"], shell)
        ob["plotroar_planned_box"] = b["box"]
    # Build exactly pinned collections as independent asset datablocks. They
    # are referenced by Collection Info but not duplicated into the scene.
    grouped = {}
    for c in plan["casts"]:
        grouped.setdefault((c["asset_id"], c["version"]), []).append(c)
    evaluated = []
    for (asset_id, version), instances in sorted(grouped.items()):
        spec = ASSETS[asset_id][version]
        collection = bpy.data.collections.new(f"PR_ASSET_{asset_id}_{version}")
        collection.asset_mark()
        collection["plotroar_asset_id"] = asset_id
        collection["plotroar_version"] = version
        collection["plotroar_spec_sha256"] = digest(spec)
        collection.use_fake_user = True
        bounds = [float("inf")] * 3 + [-float("inf")] * 3
        for i, (c, d, m) in enumerate(spec["parts"]):
            ob = mesh_box(f"{asset_id}_{version}_part_{i + 1:02d}", c, d, m, collection)
            for v in ob.data.vertices:
                for j in range(3):
                    bounds[j] = min(bounds[j], v.co[j])
                    bounds[j + 3] = max(bounds[j + 3], v.co[j])
        expected = spec["bounds"]
        if any(
            bounds[i] < expected[i] - 1e-5 or bounds[i + 3] > expected[i + 3] + 1e-5 for i in range(3)
        ):
            raise ValueError(
                f"native original asset exceeds pinned metric envelope: {asset_id}:{version}"
            )
        points = bpy.data.meshes.new(f"PR_POINTS_{asset_id}_{version}")
        points.from_pydata([x["position"] for x in instances], [], [])
        points.update()
        host = bpy.data.objects.new(f"PR_CAST_{asset_id}_{version}", points)
        live.objects.link(host)
        host["plotroar_instance_count"] = len(instances)
        host["plotroar_cast_ids"] = [c["id"] for c in instances]
        host["plotroar_asset_spec_sha256"] = digest(spec)
        ng = bpy.data.node_groups.new(f"PR_GN_CAST_{asset_id}_{version}", "GeometryNodeTree")
        ng.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        ng.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        incoming = ng.nodes.new("NodeGroupInput")
        incoming.location = (-400, 120)
        outgoing = ng.nodes.new("NodeGroupOutput")
        outgoing.location = (340, 120)
        ci = ng.nodes.new("GeometryNodeCollectionInfo")
        ci.location = (-400, -110)
        ci.inputs["Collection"].default_value = collection
        ci.transform_space = "ORIGINAL"
        ci.inputs["Separate Children"].default_value = False
        inst = ng.nodes.new("GeometryNodeInstanceOnPoints")
        inst.location = (-100, 120)
        ng.links.new(incoming.outputs["Geometry"], inst.inputs["Points"])
        ng.links.new(ci.outputs["Instances"], inst.inputs["Instance"])
        ng.links.new(inst.outputs["Instances"], outgoing.inputs["Geometry"])
        mod = host.modifiers.new("PlotRoar pinned collection instances", "NODES")
        mod.node_group = ng
        # Explicitly evaluate a temporary Realize Instances node against
        # this real native graph; audit actual vertices/faces and then restore
        # efficient live instancing for the deliverable.
        realize = ng.nodes.new("GeometryNodeRealizeInstances")
        ng.links.new(inst.outputs["Instances"], realize.inputs["Geometry"])
        ng.links.new(realize.outputs["Geometry"], outgoing.inputs["Geometry"])
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        eval_host = host.evaluated_get(deps)
        evaluated_mesh = eval_host.to_mesh()
        verts, faces = len(evaluated_mesh.vertices), len(evaluated_mesh.polygons)
        world_bounds = [float("inf")] * 3 + [-float("inf")] * 3
        for v in evaluated_mesh.vertices:
            for j in range(3):
                world_bounds[j] = min(world_bounds[j], v.co[j])
                world_bounds[j + 3] = max(world_bounds[j + 3], v.co[j])
        eval_host.to_mesh_clear()
        expected_verts = len(instances) * len(spec["parts"]) * 8
        expected_faces = len(instances) * len(spec["parts"]) * 6
        envelope = [min(c["world_box"][i] for c in instances) for i in range(3)] + [
            max(c["world_box"][i] for c in instances) for i in range(3, 6)
        ]
        if (
            verts != expected_verts
            or faces != expected_faces
            or any(
                world_bounds[i] < envelope[i] - 1e-4 or world_bounds[i + 3] > envelope[i + 3] + 1e-4
                for i in range(3)
            )
        ):
            raise ValueError(
                f"native realized instance evaluation mismatch: {asset_id}:{version}, got {verts}v/{faces}f expected {expected_verts}v/{expected_faces}f"
            )
        ng.nodes.remove(realize)
        ng.links.new(inst.outputs["Instances"], outgoing.inputs["Geometry"])
        evaluated.append(
            {
                "asset_id": asset_id,
                "version": version,
                "spec_sha256": digest(spec),
                "instance_points": len(instances),
                "native_realized_vertices": verts,
                "native_realized_faces": faces,
                "asset_actual_bounds_m": [round(x, 5) for x in bounds],
                "evaluated_world_bounds_m": [round(x, 5) for x in world_bounds],
                "live_geometry_nodes_instance_on_points": True,
            }
        )
    # Editable native text signs. No borrowed trademarks or fonts.
    signs = bpy.data.collections.new("PR_ENV_Original_Signage")
    scene.collection.children.link(signs)
    label_names = {
        "market": "CORNER MARKET",
        "bookshop": "PAGE HOUSE",
        "office": "TOWN OFFICE",
        "cafe": "LANTERN CAFE",
    }
    for b in plan["buildings"]:
        x1, y1, z1, x2, y2, z2 = b["world_bounds"]
        curve = bpy.data.curves.new(b["id"] + "-sign-text", "FONT")
        curve.body = label_names[b["use"]]
        curve.align_x = "CENTER"
        curve.align_y = "CENTER"
        curve.size = 0.27
        curve.extrude = 0.003
        ob = bpy.data.objects.new(b["id"] + "-sign-text", curve)
        signs.objects.link(ob)
        ob.location = ((x1 + x2) / 2, y1 - 0.282, 2.85)
        ob.rotation_euler = (math.pi / 2, 0, 0)
        ob.data.materials.append(materials["cream"])

    def camera(name, pos, target, ortho):
        data = bpy.data.cameras.new(name)
        ob = bpy.data.objects.new(name, data)
        scene.collection.objects.link(ob)
        ob.location = pos
        ob.rotation_euler = (Vector(target) - ob.location).to_track_quat("-Z", "Y").to_euler()
        data.type = "ORTHO"
        data.ortho_scale = ortho
        return ob

    total = plan["street_length_m"]
    overview = camera(
        "PR_PROOF_World_Overview", (total / 2, -21, 23), (total / 2, 5, 0), max(26, total * 1.13)
    )
    camera("PR_PROOF_Interior_Cutaway", (total / 2, 25, 29), (total / 2, 9, 0), max(27, total * 1.18))
    scene.camera = overview
    scene["plotroar_plan_sha256"] = plan["plan_sha256"]
    scene["plotroar_scope"] = (
        "Original editable environment kit, static clearance; placeholders not rigs"
    )
    scene["plotroar_seed"] = plan["seed"]
    # Workbench diagnostic only; no claims this is a production lit rendering.
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = 1000
    scene.render.resolution_y = 600
    scene.render.resolution_percentage = 100
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.show_shadows = True
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = "BOTH"
    scene.display.shading.background_type = "WORLD"
    scene.world = bpy.data.worlds.new("PR_World")
    scene.world.color = (0.14, 0.17, 0.20)
    output = Path(output).resolve()
    report = Path(report).resolve()
    actual_parts = len(plan["blocks"]) + sum(r["native_realized_vertices"] // 8 for r in evaluated)
    actual_vertices = len(plan["blocks"]) * 8 + sum(r["native_realized_vertices"] for r in evaluated)
    actual_faces = len(plan["blocks"]) * 6 + sum(r["native_realized_faces"] for r in evaluated)
    if actual_parts != plan["audit"]["estimated_expanded_parts"] or actual_parts > plan["max_parts"]:
        raise ValueError("native expanded block counts violate planned geometry budget")
    bpy.ops.wm.save_as_mainfile(filepath=str(output), compress=True)
    if preview:
        preview = Path(preview).resolve()
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(preview)
        bpy.ops.render.render(write_still=True)
    data = {
        "status": "PASS",
        "blender_version": bpy.app.version_string,
        "plan_sha256": plan["plan_sha256"],
        "retained_geometry_nodes_groups": len(grouped),
        "asset_versions": evaluated,
        "native_expanded_box_parts": actual_parts,
        "native_expanded_vertices": actual_vertices,
        "native_expanded_faces": actual_faces,
        "native_sign_font_objects": len(plan["buildings"]),
        "live_structure_objects": len(shell.objects),
        "cast_points": len(plan["casts"]),
        "diagnostic_camera_rendered": bool(preview),
        "scope": "Actual native GN realization counts/bounds evaluated, live instances retained; signs reported separately. Workbench preview is diagnostic. No dynamic collision, mesh-level overlap, rig or final render claims.",
    }
    report.write_text(json.dumps(data, indent=2) + "\n")
    return data


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--report", required=True, type=Path)
    p.add_argument("--preview", type=Path)
    if argv is None:
        argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    a = p.parse_args(argv)
    result = build(json.loads(a.plan.read_text()), a.output, a.report, a.preview)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
