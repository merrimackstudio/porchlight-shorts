"""Optional evaluated Blender evidence exporter. No rendering or scene saving.

Usage: blender -b source.blend --disable-autoexec --python-exit-code 1 -P
 tools/blender_animation_director_export.py -- --contract contract.json
 --output evidence.json
"""

import argparse
import hashlib
import itertools
import json
import math
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Quaternion, Vector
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
    def __init__(self, scene, config, previous=None):
        self.scene = scene
        self.config = config
        self.previous = previous or {}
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

    def constraint_owner(self, prop, cfg, shot, row):
        """Resolve actual Child Of constraints; never infer owner from proximity."""
        ob = self.obj(cfg["object"])
        detail = {
            "status": "UNKNOWN",
            "position_m": self.metres(ob.matrix_world.translation),
            "rotation_wxyz": list(ob.matrix_world.to_quaternion().normalized()),
            "scale": list(ob.matrix_world.to_scale()),
            "constraints": [],
        }
        row.setdefault("prop_handoffs", {})[prop] = detail
        if ob.parent is not None:
            raise ValueError("Constraint ownership requires an unparented prop")
        if cfg["mesh"] != cfg["object"] or ob.type != "MESH":
            raise ValueError(
                "Constraint ownership currently requires the exact prop mesh as its constrained object"
            )
        limits = tuple(
            float(cfg[k]) for k in ("max_transition_m", "max_transition_rad", "max_transition_scale")
        )
        if not all(math.isfinite(k) and k >= 0 for k in limits):
            raise ValueError("Invalid transition limits")
        configured = cfg["constraint_map"]
        if not configured or not isinstance(configured, dict):
            raise ValueError("Missing explicit constraint map")
        actual_names = {c.name for c in ob.constraints}
        if not set(configured) <= actual_names:
            raise ValueError("Configured Child Of constraint is absent")
        active = []
        for c in ob.constraints:
            influence = float(c.influence)
            weight = 0.0 if c.mute else influence
            if not math.isfinite(weight) or not 0 <= weight <= 1:
                raise ValueError("Constraint influence is invalid")
            target = getattr(c, "target", None)
            target_name = target.original.name if target else None
            subtarget = getattr(c, "subtarget", "")
            detail["constraints"].append(
                {
                    "name": c.name,
                    "type": c.type,
                    "influence": influence,
                    "muted": bool(c.mute),
                    "target": target_name,
                    "subtarget": subtarget,
                    "effective_influence": weight,
                }
            )
            if weight > 1e-5:
                if c.name not in configured or c.type != "CHILD_OF":
                    raise ValueError("Unknown active transform constraint")
                mapping = configured[c.name]
                if (
                    target_name != mapping["target"]
                    or subtarget != mapping.get("subtarget", "")
                    or not c.is_valid
                ):
                    raise ValueError("Active Child Of target does not match the configured mapping")
                for axis in ("x", "y", "z"):
                    for kind in ("location", "rotation", "scale"):
                        if not getattr(c, f"use_{kind}_{axis}"):
                            raise ValueError(
                                "Partial Child Of transform cannot prove exclusive ownership"
                            )
                active.append((c, mapping, weight))
        if len(active) != 1 or active[0][2] < 1 - 1e-5:
            raise ValueError(
                "Ambiguous Child Of influences; exactly one full-weight active constraint is required"
            )
        constraint, mapping, _ = active[0]
        holder = mapping["holder"]
        if holder is not None and (not isinstance(holder, str) or not holder):
            raise ValueError("Invalid mapped holder")
        endpoint = mapping["contact_endpoint"]
        if not isinstance(endpoint, str) or not endpoint or endpoint == prop:
            raise ValueError("Invalid mapped contact endpoint")
        detail.update(
            {
                "actual_holder": holder,
                "active_constraint": constraint.name,
                "contact_endpoint": endpoint,
            }
        )
        point_spec = mapping["point"]
        if point_spec.get("object") != mapping["target"]:
            raise ValueError("Grip point must be attached to the actual constraint target")
        if mapping.get("subtarget") and point_spec.get("bone") != mapping["subtarget"]:
            raise ValueError("Grip bone must match actual constraint subtarget")
        gap = self.gap(self.point(point_spec), cfg["mesh"])
        detail["grip_gap_m"] = gap
        pair = frozenset((prop, endpoint))
        if any(frozenset((c["a"], c["b"])) == pair for c in row["contacts"]):
            raise ValueError("Duplicate measured contact; omit the static contact pair for this owner")
        row["contacts"].append(
            {
                "a": prop,
                "b": endpoint,
                "gap_m": gap,
                "method": "evaluated active-grip point to nearest prop mesh surface",
            }
        )
        # A different active constraint is evaluated as a handoff even when
        # both target labels intentionally map to the same logical holder.
        prior = self.previous.get("prop_handoffs", {}).get(prop)
        if prior is not None and not (
            self.previous.get("shot_id") != shot["id"]
            and shot.get("cut_intent") in ("time_jump", "scene_change")
        ):
            prev_constraint = prior.get("active_constraint")
            if prev_constraint != constraint.name:
                delta = (Vector(detail["position_m"]) - Vector(prior["position_m"])).length
                r1, r2 = (Quaternion(x) for x in (prior["rotation_wxyz"], detail["rotation_wxyz"]))
                angular = 2 * math.acos(min(1.0, max(0.0, abs(r1.dot(r2)))))
                scale_delta = max(abs(a - b) for a, b in zip(prior["scale"], detail["scale"]))
                detail["transition"] = {
                    "from_constraint": prev_constraint,
                    "to_constraint": constraint.name,
                    "translation_m": delta,
                    "rotation_rad": angular,
                    "scale_change": scale_delta,
                }
                if any(x > limit for x, limit in zip((delta, angular, scale_delta), limits)):
                    detail["status"] = "FAIL"
                    raise ValueError("Observed prop transform jump exceeds declared handoff limits")
                if prev_constraint is None:
                    raise ValueError("Previous ownership was ambiguous; handoff continuity unknown")
        detail["status"] = "PASS"
        return {"holder": holder}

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
        constraint_contacts_complete = True
        constraint_contacts_count = 0
        for prop, cfg in self.config.get("prop_owners", {}).items():

            def ownership():
                if cfg.get("method") == "child_of":
                    return self.constraint_owner(prop, cfg, shot, row)
                ob = self.obj(cfg["object"])
                if cfg.get("method") != "parent":
                    raise ValueError("Unsupported prop ownership method")
                if any(not c.mute and c.influence > 1e-5 for c in ob.constraints):
                    raise ValueError(
                        "Direct parent ownership ambiguous with active transform constraints"
                    )
                if ob.parent is None:
                    return {"holder": None}
                key = ob.parent.original.name
                if ob.parent_type == "BONE":
                    key += ":" + ob.parent_bone
                if key not in cfg["parent_map"]:
                    raise ValueError("Actual parent has no configured owner mapping")
                return {"holder": cfg["parent_map"][key]}

            value = measured("owner:" + prop, ownership)
            if cfg.get("method") == "child_of":
                constraint_contacts_count += 1
                if value is None:
                    constraint_contacts_complete = False
            if value is not None:
                row["prop_owners"][prop] = value["holder"]
        if constraint_contacts_count:
            row["contacts_evaluated"] = constraint_contacts_complete and (
                contact_complete or not contacts
            )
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
        rows.append(Frame(scene, cfg, rows[-1] if rows else None).evaluate(mapping[n], n))
    if digest != sha(source):
        raise ValueError("Source bytes changed during extraction")
    evidence = {
        "schema": SCHEMA,
        "exporter": "blender-animation-director-export/2 Blender " + bpy.app.version_string,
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
            "Child Of ownership uses one exclusive evaluated full-weight target; unsupported/ambiguous constraints and excessive handoff jumps remain unaccepted.",
        ],
    }
    output.write_text(json.dumps(evidence, allow_nan=False, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--contract", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    export(a.contract, a.output)
