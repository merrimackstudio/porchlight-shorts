"""Optional evaluated Blender evidence exporter. No rendering or scene saving.

Usage: blender -b source.blend --disable-autoexec --python-exit-code 1 -P
 tools/blender_animation_director_export.py -- --contract contract.json
 --output evidence.json
"""

import argparse
import hashlib
import itertools
import json
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from mathutils.bvhtree import BVHTree

SCHEMA = "plotroar-animation-evidence-v1"


def exact_box(vertices, tris):
    """Verify axis-aligned cuboid mesh rather than assume AABB is its shape."""
    if len(vertices) != 8 or len(tris) != 12:
        raise ValueError("Exact box mode requires eight vertices and twelve triangles")
    lo = [min(v[i] for v in vertices) for i in range(3)]
    hi = [max(v[i] for v in vertices) for i in range(3)]
    if min(high - low for low, high in zip(lo, hi)) <= 1e-7:
        raise ValueError("Degenerate cuboid")
    corners = []
    for v in vertices:
        bits = []
        for i in range(3):
            if abs(v[i] - lo[i]) <= 1e-7:
                bits.append(0)
            elif abs(v[i] - hi[i]) <= 1e-7:
                bits.append(1)
            else:
                raise ValueError("Mesh is not axis-aligned")
        corners.append(tuple(bits))
    if set(corners) != set(itertools.product((0, 1), repeat=3)):
        raise ValueError("Mesh is not an exact cuboid")
    faces = {}
    for tri in tris:
        fixed = [(i, corners[tri[0]][i]) for i in range(3) if len({corners[j][i] for j in tri}) == 1]
        if len(fixed) != 1 or len(set(tri)) != 3:
            raise ValueError("Triangle does not belong to one cuboid face")
        faces.setdefault(fixed[0], []).append(set(tri))
    if len(faces) != 6 or any(
        len(ts) != 2
        or len(ts[0] | ts[1]) != 4
        or sum(corners[a][i] != corners[b][i] for a, b in [tuple(ts[0] & ts[1])] for i in range(3)) != 2
        for ts in faces.values()
    ):
        raise ValueError("Cuboid faces are not completely triangulated")
    return lo, hi


def box_penetration(a, b):
    """Shortest axis translation to separate two exact axis-aligned cuboids."""
    l1, h1 = exact_box(*a[:2])
    l2, h2 = exact_box(*b[:2])
    return max(0, min(min(h1[i] - l2[i], h2[i] - l1[i]) for i in range(3)))


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class Frame:
    def __init__(self, scene, config):
        self.scene = scene
        self.config = config
        self.graph = bpy.context.evaluated_depsgraph_get()
        self.scale = scene.unit_settings.scale_length
        if self.scale <= 0:
            raise ValueError("Invalid scene metre scale")
        self.meshes = {}
        self.unknown = []

    def obj(self, name):
        ob = self.scene.objects.get(name)
        if ob is None:
            raise ValueError(f"Object not in active scene: {name}")
        return ob.evaluated_get(self.graph)

    def point(self, spec):
        obj = self.obj(spec["object"])
        if "bone" in spec:
            bone = obj.pose.bones[spec["bone"]]
            endpoint = spec.get("endpoint", "head")
            if endpoint not in ("head", "tail"):
                raise ValueError("Bone endpoint must be head or tail")
            return obj.matrix_world @ getattr(bone, endpoint)
        return obj.matrix_world @ Vector(spec.get("offset", [0, 0, 0]))

    def metres(self, point):
        return list(point * self.scale)

    def mesh(self, name):
        if name not in self.meshes:
            ob = self.obj(name)
            if ob.type != "MESH" or ob.hide_render:
                raise ValueError(f"Expected visible mesh: {name}")
            me = ob.to_mesh()
            try:
                me.calc_loop_triangles()
                vertices = [ob.matrix_world @ v.co for v in me.vertices]
                tris = [tuple(t.vertices) for t in me.loop_triangles]
                if not vertices or not tris:
                    raise ValueError(f"Empty evaluated mesh: {name}")
                self.meshes[name] = (
                    vertices,
                    tris,
                    BVHTree.FromPolygons(vertices, tris, all_triangles=True),
                )
            finally:
                ob.to_mesh_clear()
        return self.meshes[name]

    def gap(self, point, mesh):
        result = self.mesh(mesh)[2].find_nearest(point)
        if result[0] is None:
            raise ValueError("No surface distance")
        return result[3] * self.scale

    def axis(self, shot):
        cfg = self.config["axes"][shot["axis_id"]]
        a, b = self.point(cfg["a"]), self.point(cfg["b"])
        cam = self.obj(self.scene.camera.name)
        offset = cam.matrix_world.translation - a
        side = (b - a).cross(offset).z
        if abs(side) < 1e-8:
            raise ValueError("Camera on action axis")
        return {
            "id": cam.name.removesuffix("_eval"),
            "axis_id": shot["axis_id"],
            "side": 1 if side > 0 else -1,
        }

    def box(self, names):
        cam = self.obj(self.scene.camera.name)
        if cam.data.type not in ("PERSP", "ORTHO"):
            raise ValueError("Unsupported camera projection")
        projected, visible, total = [], 0, 0
        camera_origin = cam.matrix_world.translation
        forward = -(cam.matrix_world.to_quaternion() @ Vector((0, 0, 1)))
        for name in names:
            vertices, tris, _ = self.mesh(name)
            xy = [world_to_camera_view(self.scene, cam, v) for v in vertices]
            if any(v.z <= cam.data.clip_start or v.z >= cam.data.clip_end for v in xy):
                raise ValueError("Mesh crosses camera clip plane; bounds unknown")
            projected.extend(xy)
            for tri in tris:
                a, b, c = [vertices[i] for i in tri]
                normal = (b - a).cross(c - a)
                center = (a + b + c) / 3
                toward = camera_origin - center if cam.data.type == "PERSP" else -forward
                if normal.dot(toward) <= 0:
                    continue
                # Stratified four sample points per front-facing triangle.
                for wa, wb, wc in (
                    (1 / 3, 1 / 3, 1 / 3),
                    (0.6, 0.2, 0.2),
                    (0.2, 0.6, 0.2),
                    (0.2, 0.2, 0.6),
                ):
                    target = wa * a + wb * b + wc * c
                    uv = world_to_camera_view(self.scene, cam, target)
                    total += 1
                    if not (0 <= uv.x <= 1 and 0 <= uv.y <= 1):
                        continue
                    origin = (
                        camera_origin
                        if cam.data.type == "PERSP"
                        else target - forward * ((target - camera_origin).dot(forward))
                    )
                    ray = target - origin
                    epsilon = max(1e-6, ray.length * 1e-6)
                    hit, loc, _, _, hit_obj, _ = self.scene.ray_cast(
                        self.graph, origin, ray.normalized(), distance=ray.length + epsilon
                    )
                    if hit and hit_obj.original.name == name and (loc - target).length <= epsilon * 4:
                        visible += 1
        if not projected or not total:
            raise ValueError("No projected front-facing mesh samples")
        return {
            "bbox": [
                min(v.x for v in projected),
                1 - max(v.y for v in projected),
                max(v.x for v in projected),
                1 - min(v.y for v in projected),
            ],
            "visible_fraction": visible / total,
            "visibility_sample_count": total,
            "visibility_method": "front-face stratified ray samples, opaque geometry estimate",
        }

    def evaluate(self, shot, n):
        row = {
            "frame": n,
            "shot_id": shot["id"],
            "collision_evaluated": False,
            "collisions": [],
            "contacts_evaluated": False,
            "contacts": [],
            "rigs": {},
            "subject_boxes": {},
            "prop_owners": {},
        }

        def measured(label, fn):
            try:
                return fn()
            except (
                KeyError,
                ValueError,
                RuntimeError,
                AttributeError,
                TypeError,
                ZeroDivisionError,
            ) as e:
                self.unknown.append({"measurement": label, "reason": str(e)})
                return None

        if self.scene.camera:
            camera = measured("camera", lambda: self.axis(shot))
            if camera:
                camera["id"] = self.scene.camera.name
                row["camera"] = camera
        else:
            self.unknown.append({"measurement": "camera", "reason": "No active camera"})
        for subject in shot.get("subjects", []):
            sid = subject["id"]
            value = measured("subject:" + sid, lambda: self.box(self.config["subjects"][sid]))
            if value is not None:
                row["subject_boxes"][sid] = value
        pairs = self.config.get("collision_pairs", {}).get(shot["id"], [])
        if not pairs:
            self.unknown.append({"measurement": "collision", "reason": "No scoped collision pairs"})
        else:
            complete = True
            for pair in pairs:

                def collision():
                    m1 = self.mesh(pair["mesh_a"])
                    m2 = self.mesh(pair["mesh_b"])
                    v1, _, b1 = m1
                    v2, _, b2 = m2
                    if pair.get("method") == "exact_axis_aligned_cuboids":
                        depth = box_penetration(m1, m2) * self.scale
                        if depth > 1e-7:
                            row["collisions"].append(
                                {
                                    "a": pair["a"],
                                    "b": pair["b"],
                                    "depth_m": depth,
                                    "method": "validated cuboid minimum separation translation",
                                }
                            )
                        return True
                    if pair.get("method", "separation_only") != "separation_only":
                        raise ValueError("Unsupported collision measurement method")
                    # Disjoint AABBs prove no overlap or containment. For overlapping
                    # AABBs, BVH overlap is diagnostic only, never a depth estimate.
                    separated = any(
                        max(v[i] for v in v1) < min(v[i] for v in v2)
                        or max(v[i] for v in v2) < min(v[i] for v in v1)
                        for i in range(3)
                    )
                    if separated:
                        return True
                    overlaps = b1.overlap(b2)
                    raise ValueError(
                        f"Overlapping bounds; {len(overlaps)} surface triangle pairs intersect; penetration/containment depth unresolved"
                    )

                ok = measured("collision:" + pair["a"] + "/" + pair["b"], collision)
                complete = complete and ok is True
            row["collision_evaluated"] = complete
        contacts = self.config.get("contact_pairs", {}).get(shot["id"], [])
        contact_complete = bool(contacts)
        for pair in contacts:
            gap = measured(
                "contact:" + pair["a"] + "/" + pair["b"],
                lambda: self.gap(self.point(pair["point"]), pair["mesh"]),
            )
            if gap is None:
                contact_complete = False
            else:
                row["contacts"].append(
                    {
                        "a": pair["a"],
                        "b": pair["b"],
                        "gap_m": gap,
                        "method": "evaluated mapped point to nearest mesh surface",
                    }
                )
        row["contacts_evaluated"] = contact_complete
        for rid in shot.get("rigs", {}):

            def rig():
                cfg = self.config["rigs"][rid]
                result = {
                    "root_m": self.metres(self.point(cfg["root"])),
                    "joints_m": {name: self.metres(self.point(p)) for name, p in cfg["joints"].items()},
                    "feet": {},
                }
                for fid, foot in cfg.get("feet", {}).items():

                    def foot_state():
                        source = self.obj(foot["state_object"])
                        state = source.get(foot["planted_property"])
                        if type(state) not in (int, bool, float) or state not in (0, 1):
                            raise ValueError("Planted state missing or not binary")
                        if not state:
                            return {"planted": False}
                        p = self.point(foot["point"])
                        support = foot["support"]
                        ob = self.obj(support)
                        # Strip support scale; preserve world-metric displacement
                        # in its rotating/translating coordinate frame.
                        if any(abs(s - 1) > 1e-5 for s in ob.matrix_world.to_scale()):
                            raise ValueError(
                                "Non-unit support scale; physical local coordinates unresolved"
                            )
                        return {
                            "planted": True,
                            "support": foot["support_id"],
                            "support_local_m": self.metres(ob.matrix_world.inverted() @ p),
                            "support_gap_m": self.gap(p, support),
                        }

                    val = measured("foot:" + rid + "/" + fid, foot_state)
                    if val is not None:
                        result["feet"][fid] = val
                return result

            data = measured("rig:" + rid, rig)
            if data is not None:
                row["rigs"][rid] = data
        for prop, cfg in self.config.get("prop_owners", {}).items():

            def ownership():
                ob = self.obj(cfg["object"])
                if cfg.get("method") != "parent":
                    raise ValueError("Only actual evaluated parent relationship is supported")
                if ob.parent is None:
                    return {"holder": None}
                key = ob.parent.original.name
                if ob.parent_type == "BONE":
                    key += ":" + ob.parent_bone
                if key not in cfg["parent_map"]:
                    raise ValueError("Actual parent has no configured owner mapping")
                return {"holder": cfg["parent_map"][key]}

            value = measured("owner:" + prop, ownership)
            if value is not None:
                row["prop_owners"][prop] = value["holder"]
        row["unknown_measurements"] = self.unknown
        return row


def export(contract, output):
    source = Path(bpy.data.filepath)
    if not bpy.app.background or not source.is_file():
        raise ValueError("Open a saved source .blend in a dedicated background process")
    digest = sha(source)
    # Blender can mark a freshly loaded file dirty due to version migration or
    # startup settings. Reload exact disk bytes here, with scripts disabled,
    # rather than relying on that flag or any pre-existing in-memory state.
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    if output.resolve() in (source.resolve(), contract.resolve()):
        raise ValueError("Refusing to overwrite input file")
    cfg = json.loads(contract.read_text())
    scene = bpy.context.scene
    if cfg.get("scene") != scene.name:
        raise ValueError("Contract scene must match active Blender scene")
    first, last = scene.frame_start, scene.frame_end
    if not 0 <= first <= last or last - first > 36000:
        raise ValueError("Invalid/overlarge scene frame range")
    shots = cfg["shots"]
    mapping = {}
    for shot in shots:
        for n in range(shot["start"], shot["end"] + 1):
            if n in mapping or not first <= n <= last:
                raise ValueError("Shot overlap or range outside scene")
            mapping[n] = shot
    if set(mapping) != set(range(first, last + 1)):
        raise ValueError("Contract must cover full scene range")
    rows = []
    for n in range(first, last + 1):
        scene.frame_set(n)
        rows.append(Frame(scene, cfg).evaluate(mapping[n], n))
    if digest != sha(source):
        raise ValueError("Source bytes changed during extraction")
    evidence = {
        "schema": SCHEMA,
        "exporter": "blender-animation-director-export/1 Blender " + bpy.app.version_string,
        "source_sha256": digest,
        "contract_sha256": sha(contract),
        "fps": scene.render.fps / scene.render.fps_base,
        "first_frame": first,
        "last_frame": last,
        "shots": shots,
        "frames": rows,
        "measurement_limitations": [
            "Scoped disjoint AABB separation is proven; exact validated cuboids support measured minimum separation translation; general mesh overlap stays unknown.",
            "Visibility uses estimated geometry ray samples, not rendered pixels. Contact gap is configured point-to-surface only.",
        ],
    }
    output.write_text(json.dumps(evidence, allow_nan=False, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--contract", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    export(a.contract, a.output)
