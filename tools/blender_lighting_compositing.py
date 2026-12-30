"""Blender-background native review studio; original scene is reopened read-only per shot."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from mathutils import Vector

from porchlight.ops.lighting_compositing import (
    PASS_FLAGS,
    PASS_SOCKETS,
    LightingError,
    compare_png,
    demo_plan,
    digest,
    exr_channel_metrics,
    exr_header,
    image_metrics,
    validate_plan,
)


def collection(scene, name):
    if bpy.data.collections.get(name) is not None:
        raise LightingError("reserved review collection already exists")
    c = bpy.data.collections.new(name)
    scene.collection.children.link(c)
    return c


def move_object(obj, target):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    target.objects.link(obj)


def material(name, color, metal=0, rough=0.5, emission=0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*color, 1)
    p.inputs["Metallic"].default_value = metal
    p.inputs["Roughness"].default_value = rough
    if emission:
        p.inputs["Emission Color"].default_value = (*color, 1)
        p.inputs["Emission Strength"].default_value = emission
    return m


def box(col, name, loc, scale, mat, bevel=0.08):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object
    o.name = name
    o.dimensions = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(mat)
    if bevel:
        b = o.modifiers.new("Soft edges", "BEVEL")
        b.width = bevel
        b.segments = 3
        o.modifiers.new("Weighted shade normals", "WEIGHTED_NORMAL")
    move_object(o, col)
    return o


def demo_scene(plan):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    col = collection(scene, "ReviewSet_Original")
    pal = plan["palette_linear"]

    def p(n):
        return pal[n]

    floor = material("Charcoal concrete", [0.14, 0.19, 0.22], rough=0.74)
    wall = material("Blue plaster", p("background"), rough=0.82)
    metal = material("Muted teal metal", p("surface"), metal=0.42, rough=0.35)
    actor = material("Burnt orange enamel", p("actor"), metal=0.14, rough=0.36)
    rubber = material("Dark visor", [0.025, 0.04, 0.05], metal=0.28, rough=0.22)
    light = material("Practical amber", p("accent"), rough=0.25, emission=5.0)
    window = material("Window glass glow", p("key"), rough=0.35, emission=1.15)
    pale = material("Ivory label", [0.66, 0.62, 0.53], rough=0.65)
    box(col, "Concrete floor", (0, 0, -0.11), (12, 12, 0.2), floor, 0.04)
    box(col, "Rear wall", (0, 4, 2.5), (12, 0.25, 5), wall, 0.02)
    box(col, "Side wall", (-5, 0, 2.5), (0.25, 8, 5), wall, 0.02)
    # A physical warm window and practical rear lamp motivate the fixed setup across both angles.
    box(col, "Window recess", (-4.84, -0.7, 3.0), (0.08, 2.8, 1.9), rubber, 0.04)
    box(col, "Warm window", (-4.77, -0.7, 3.0), (0.045, 2.5, 1.62), window, 0.025)
    for y in (-1.46, 0.06):
        box(col, "Window mullion", (-4.72, y, 3.0), (0.08, 0.08, 1.68), metal, 0.015)
    box(col, "Work bench", (0.55, 0.85, 0.78), (3.0, 1.4, 0.16), metal, 0.065)
    for x in (-0.72, 1.82):
        for y in (0.35, 1.35):
            box(col, "Bench leg", (x, y, 0.37), (0.13, 0.13, 0.74), metal, 0.025)
    box(col, "Crate", (2.25, 1.5, 0.42), (0.75, 0.72, 0.84), metal, 0.07)
    box(col, "Crate latch", (2.25, 1.12, 0.50), (0.20, 0.06, 0.09), pale, 0.02)
    box(col, "Lamp housing", (1.80, 3.77, 3.12), (1.0, 0.20, 0.34), metal, 0.05)
    box(col, "Amber practical", (1.80, 3.65, 3.12), (0.82, 0.06, 0.19), light, 0.025)
    # Original stylized small robot and evidence object; no external models/textures.
    box(col, "Robot torso", (-0.65, -0.38, 1.15), (0.82, 0.64, 0.9), actor, 0.13)
    box(col, "Robot head", (-0.65, -0.38, 1.93), (0.86, 0.66, 0.60), actor, 0.12)
    box(col, "Robot visor", (-0.65, -0.725, 1.96), (0.66, 0.07, 0.29), rubber, 0.06)
    for x in (-0.83, -0.47):
        box(col, "Eye", (x, -0.777, 1.98), (0.13, 0.035, 0.075), light, 0.02)
    for x in (-0.91, -0.39):
        box(col, "Robot leg", (x, -0.38, 0.49), (0.21, 0.28, 0.67), metal, 0.06)
        box(col, "Robot foot", (x, -0.47, 0.13), (0.32, 0.47, 0.19), rubber, 0.06)
    box(col, "Robot left upper arm", (-1.2, -0.38, 1.24), (0.22, 0.26, 0.64), metal, 0.07)
    box(col, "Robot right upper arm", (-0.10, -0.38, 1.39), (0.22, 0.25, 0.42), metal, 0.07)
    box(col, "Robot right forearm", (-0.10, -0.07, 1.48), (0.21, 0.55, 0.20), actor, 0.06)
    box(col, "Evidence box", (0.45, 0.82, 0.99), (0.60, 0.49, 0.29), rubber, 0.045)
    box(col, "Evidence indicator", (0.45, 0.56, 1.02), (0.44, 0.025, 0.11), light, 0.025)
    box(col, "Evidence label", (0.45, 0.82, 1.15), (0.38, 0.28, 0.02), pale, 0.022)
    box(col, "Tall cabinet", (-2.7, 2.85, 1.2), (1.1, 0.83, 2.4), metal, 0.07)
    box(col, "Cabinet pull", (-2.4, 2.40, 1.2), (0.12, 0.08, 0.31), pale, 0.02)
    return scene


def setup(scene, plan, shot, folder, disable_existing=False, replace_compositor=False):
    if bpy.app.version < (4, 0, 0):
        raise LightingError("Blender 4.0+ required")
    if os.environ.get("OCIO"):
        raise LightingError(
            "custom OCIO config is not covered by the built-in scene-linear/AgX contract"
        )
    old = [o for o in scene.objects if o.type == "LIGHT" and not o.hide_render]
    if old and not disable_existing:
        raise LightingError("existing lights need explicit --disable-existing-lights on the copy")
    for o in old:
        o.hide_render = True
    if scene.use_nodes and scene.node_tree and len(scene.node_tree.nodes) and not replace_compositor:
        raise LightingError(
            "existing compositor requires explicit --replace-copy-compositor on the copy"
        )
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = plan["render"]["samples"]
    # Debian Blender builds can omit OIDN entirely; never ask the renderer to use unavailable kernels.
    import _cycles

    denoise_available = bool(getattr(_cycles, "with_openimagedenoise", False))
    scene.cycles.use_denoising = denoise_available
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.seed = 13
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.render.threads_mode = "FIXED"
    scene.render.threads = plan["render"]["threads"]
    scene.render.resolution_x = plan["render"]["width"]
    scene.render.resolution_y = plan["render"]["height"]
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.use_compositing = True
    scene.render.use_sequencer = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.color_management = "FOLLOW_SCENE"
    scene.display_settings.display_device = "sRGB"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = shot["exposure"]
    scene.view_settings.gamma = 1.0
    if scene.view_settings.view_transform != "AgX":
        raise LightingError("AgX unavailable")
    # Replace the copy's world with one controlled color source; original .blend bytes are never saved.
    w = bpy.data.worlds.new("ReviewWorld")
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (*plan["palette_linear"]["background"], 1)
    bg.inputs["Strength"].default_value = 0.25
    scene.world = w
    col = collection(scene, "ReviewLighting_" + shot["shot_id"])
    target = Vector(shot["target"])
    for role, v in shot["lights"].items():
        light_data = bpy.data.lights.new("Review_" + role.upper(), "AREA")
        light_data.energy = v["power_w"]
        light_data.color = v["rgb_linear"]
        light_data.shape = "DISK"
        light_data.size = v["size_m"]
        obj = bpy.data.objects.new("Review_" + role.upper(), light_data)
        col.objects.link(obj)
        obj.location = v["position"]
        obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()
        obj["motivation"] = v["motivation"]
    if shot["camera_name"] is not None:
        existing = scene.objects.get(shot["camera_name"])
        if existing is None or existing.type != "CAMERA":
            raise LightingError("camera binding missing on source copy")
        # Clone data and world transform rather than altering the source rig or camera.
        cam = existing.copy()
        cam.data = existing.data.copy()
        col.objects.link(cam)
        cam.name = "ReviewCamera_" + shot["shot_id"]
        cam.parent = None
    else:
        cam = bpy.data.objects.new(
            "ReviewCamera_" + shot["shot_id"], bpy.data.cameras.new("ReviewCameraData")
        )
        col.objects.link(cam)
    cam.location = shot["camera_position"]
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = shot["lens_mm"]
    scene.camera = cam
    layer = scene.view_layers[0]
    # Only one view layer in review so compositor socket semantics and pass names are explicit.
    if len(scene.view_layers) != 1:
        raise LightingError("source copy needs a separately prepared one-view-layer lighting scene")
    layer.use_pass_combined = True
    for key, flag in PASS_FLAGS.items():
        if not hasattr(layer, flag):
            raise LightingError("requested pass unavailable in native Blender")
        setattr(layer, flag, key in plan["render"]["passes"])
    scene.use_nodes = True
    tree = scene.node_tree
    tree.nodes.clear()
    rl = tree.nodes.new("CompositorNodeRLayers")
    rl.layer = layer.name
    rl.location = (-500, 100)
    grade = tree.nodes.new("CompositorNodeColorBalance")
    grade.name = "ReviewSceneLinearGrade"
    grade.location = (-220, 100)
    grade.correction_method = "LIFT_GAMMA_GAIN"
    for k in ("lift", "gamma", "gain"):
        setattr(grade, k, shot["grade"][k])
    tree.links.new(rl.outputs["Image"], grade.inputs["Image"])
    last = grade.outputs["Image"]
    if shot["glare"]["enabled"]:
        glow = tree.nodes.new("CompositorNodeGlare")
        glow.name = "ReviewHighlightFogGlow"
        glow.glare_type = "FOG_GLOW"
        glow.quality = "MEDIUM"
        glow.threshold = shot["glare"]["threshold"]
        glow.mix = shot["glare"]["mix"]
        glow.size = shot["glare"]["size"]
        glow.location = (0, 100)
        tree.links.new(last, glow.inputs["Image"])
        last = glow.outputs["Image"]
    out = tree.nodes.new("CompositorNodeComposite")
    out.location = (240, 100)
    tree.links.new(last, out.inputs["Image"])
    # The raw display preview is a control image saved with the same view transform, no compositor grade.
    raw = tree.nodes.new("CompositorNodeOutputFile")
    raw.name = "ReviewRawControlPNG"
    raw.base_path = str(folder)
    raw.format.file_format = "PNG"
    raw.format.color_mode = "RGB"
    raw.format.color_depth = "8"
    raw.save_as_render = True
    raw.file_slots[0].path = "raw-control-"
    raw.location = (-200, -180)
    tree.links.new(rl.outputs["Image"], raw.inputs[0])
    if plan["render"]["multilayer_exr"]:
        exr = tree.nodes.new("CompositorNodeOutputFile")
        exr.name = "ReviewLinearPassesEXR"
        exr.format.file_format = "OPEN_EXR_MULTILAYER"
        exr.format.color_depth = "16"
        exr.format.exr_codec = "ZIP"
        exr.base_path = str(folder / "passes-")
        exr.location = (0, -200)
        exr.layer_slots.clear()
        for name in plan["render"]["passes"]:
            socket = rl.outputs.get(PASS_SOCKETS[name])
            if socket is None or not socket.enabled:
                raise LightingError(f"native render pass missing: {name}")
            exr.layer_slots.new(name)
            tree.links.new(socket, exr.inputs[-1])
    scene.render.filepath = str(folder / "graded.png")
    scene.frame_set(shot["frame"])
    return {
        "blender_version": bpy.app.version_string,
        "view_transform": scene.view_settings.view_transform,
        "display_device": scene.display_settings.display_device,
        "look": scene.view_settings.look,
        "exposure": scene.view_settings.exposure,
        "gamma": scene.view_settings.gamma,
        "enabled_pass_sockets": [s.name for s in rl.outputs if s.enabled],
        "compositor_nodes": [n.bl_idname for n in tree.nodes],
        "original_lights_disabled_in_copy": len(old),
        "grain_nodes": 0,
        "oidn_available": denoise_available,
        "denoising_enabled": scene.cycles.use_denoising,
    }


def run(plan, output, source=None, disable_existing=False, replace_compositor=False):
    p = validate_plan(plan)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    parent = Path(source).resolve() if source else None
    old_hash = digest(parent) if parent else None
    report = {
        "project": p["project"],
        "review_only": True,
        "production_approved": False,
        "render": p["render"],
        "warnings": p["warnings"],
        "color_contract": p["color_contract"],
        "shots": [],
        "source_sha256_before": old_hash,
    }
    (output / "validated_plan.json").write_text(json.dumps(p, indent=2) + "\n")
    for shot in p["shots"]:
        folder = output / shot["shot_id"]
        folder.mkdir()
        if parent:
            bpy.ops.wm.open_mainfile(filepath=str(parent), load_ui=False, use_scripts=False)
            scene = bpy.context.scene
            if (
                len(scene.objects) > 1000
                or sum(len(o.data.polygons) for o in scene.objects if o.type == "MESH") > 1_000_000
            ):
                raise LightingError("source exceeds base-mesh preview complexity budget")
        else:
            scene = demo_scene(p)
        settings = setup(scene, p, shot, folder, disable_existing, replace_compositor)
        # A copy of the actual configured native shot, never an overwrite or export of the original source.
        bpy.ops.wm.save_as_mainfile(filepath=str(folder / "review.blend"), copy=True)
        start = time.monotonic()
        bpy.ops.render.render(write_still=True)
        elapsed = time.monotonic() - start
        png = folder / "graded.png"
        raws = list(folder.glob("raw-control-*.png"))
        if not png.is_file() or len(raws) != 1:
            raise LightingError("graded/raw actual PNG control output not found")
        graded = image_metrics(png)
        raw = image_metrics(raws[0])
        delta = compare_png(png, raws[0])
        passes = []
        if graded["width"] != p["render"]["width"] or graded["height"] != p["render"]["height"]:
            raise LightingError("native output dimension mismatch")
        if p["render"]["multilayer_exr"]:
            exrs = list(folder.glob("passes-*.exr"))
            if len(exrs) != 1:
                raise LightingError("expected actual multilayer EXR output")
            hdr = exr_header(exrs[0])
            names = [c["name"] for c in hdr["channels"]]
            if (hdr["width"], hdr["height"]) != (graded["width"], graded["height"]) or any(
                not any(c.startswith(name + ".") for c in names) for name in p["render"]["passes"]
            ):
                raise LightingError("EXR missing declared native channels")
            wanted = [
                next(c for c in names if c.startswith(name + ".") and c.endswith((".R", ".V", ".Z")))
                for name in p["render"]["passes"]
            ]
            samples = exr_channel_metrics(exrs[0], wanted)
            passes = {
                "file": exrs[0].name,
                "bytes": exrs[0].stat().st_size,
                "sha256": digest(exrs[0]),
                **hdr,
                "decoded_sample_metrics": samples,
            }
        report["shots"].append(
            {
                "shot_id": shot["shot_id"],
                "elapsed_render_seconds": round(elapsed, 3),
                "native": settings,
                "graded": graded,
                "raw_control": raw,
                "grade_mean_abs_rgb_delta": delta,
                "multilayer_exr": passes,
                "native_blend_sha256": digest(folder / "review.blend"),
            }
        )
    report["source_sha256_after"] = digest(parent) if parent else None
    report["source_unchanged"] = report["source_sha256_after"] == old_hash
    if not report["source_unchanged"]:
        raise LightingError("source file changed unexpectedly")
    matches = []
    for a, b in zip(report["shots"], report["shots"][1:]):
        matches.append(
            {
                "previous": a["shot_id"],
                "next": b["shot_id"],
                "mean_display_luma_delta": round(
                    abs(a["graded"]["mean_display_luma"] - b["graded"]["mean_display_luma"]), 5
                ),
                "note": "Image-content difference is a review cue, not a color calibration or matching pass/fail.",
            }
        )
    report["shot_match_metrics"] = matches
    report["human_visual_review_required"] = True
    (output / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true")
    group.add_argument("--plan", type=Path)
    ap.add_argument("--source", type=Path)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--disable-existing-lights", action="store_true")
    ap.add_argument("--replace-copy-compositor", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
    if a.demo and a.source:
        ap.error("demo cannot modify source")
    if not a.demo and not a.source:
        ap.error("explicit source .blend required with external plan")
    result = run(
        demo_plan() if a.demo else json.loads(a.plan.read_text()),
        a.output,
        a.source,
        a.disable_existing_lights,
        a.replace_copy_compositor,
    )
    print(
        "LIGHTING_STUDIO_REPORT",
        json.dumps(
            {
                "shots": len(result["shots"]),
                "source_unchanged": result["source_unchanged"],
                "review_only": True,
            }
        ),
    )


if __name__ == "__main__":
    main()
