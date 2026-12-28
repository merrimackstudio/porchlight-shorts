"""Build self-contained GLB assets, manifest and actual engine render catalog."""

import argparse
import hashlib
import json
import struct
from pathlib import Path

import numpy as np

from .plotroar_props import SETS, A, Part, parts, set_parts, transform, triangles


def rounded_box(size, r, lod):
    half = np.array(size) / 2
    r = min(float(r), min(half) * 0.67)
    if r < 0.002 or lod == "low":
        return triangles("box", size, lod)
    result = []
    for axis in range(3):
        u = (axis + 1) % 3
        v = (axis + 2) % 3
        for sign in (-1, 1):

            def vals(j):
                return [-half[j], -half[j] + r, half[j] - r, half[j]]

            def point(x, y):
                p = np.zeros(3)
                p[axis] = sign * half[axis]
                p[u] = x
                p[v] = y
                inner = np.clip(p, -half + r, half - r)
                n = p - inner
                n /= np.linalg.norm(n)
                return (*(inner + r * n), *n)

            for x0, x1 in zip(vals(u), vals(u)[1:]):
                for y0, y1 in zip(vals(v), vals(v)[1:]):
                    q = [point(x0, y0), point(x1, y0), point(x1, y1), point(x0, y1)]
                    if sign < 0:
                        q.reverse()
                    result.extend(q[i] for i in (0, 1, 2, 0, 2, 3))
    return np.array(result, dtype="f")


def raw_geometry(p, lod):
    return rounded_box(p.size, p.bevel, lod) if p.shape == "box" else triangles(p.shape, p.size, lod)


def geometry_rows(id, state=None, variant="default", lod="high"):
    if id in A:
        yield from parts(id, state, variant, lod)
    else:
        cfg = SETS[id]
        for p in set_parts(id):
            if lod != "low" or not p.detail:
                yield p, transform(p.center, p.rotation), p.color
        for num, (name, pos, ry) in enumerate(cfg["assets"]):
            for p, m, c in parts(name, lod=lod):
                yield (
                    Part(
                        f"{num}-{name}-{p.name}",
                        p.shape,
                        p.center,
                        p.size,
                        p.color,
                        p.rotation,
                        p.group,
                        p.detail,
                        p.bevel,
                        p.glow,
                    ),
                    transform(pos, (0, ry, 0)) @ m,
                    c,
                )


def bounds(rows, lod):
    cloud = []
    for p, m, c in rows:
        pos = raw_geometry(p, lod)[:, :3]
        cloud.append(pos @ m[:3, :3].T + m[:3, 3])
    x = np.vstack(cloud)
    return x.min(axis=0), x.max(axis=0)


def export_glb(id, file, state=None, variant="default", lod="high"):
    rows = list(geometry_rows(id, state, variant, lod))
    lo, hi = bounds(rows, lod)
    data = {
        "asset": {"version": "2.0", "generator": "PlotRoar Original Prop Kit 1.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [
            {
                "name": id,
                "children": [],
                "extras": {
                    "units": "metres",
                    "axis": "Y-up",
                    "state": state or {},
                    "variant": variant,
                    "lod": lod,
                },
            }
        ],
        "meshes": [],
        "materials": [],
        "accessors": [],
        "bufferViews": [],
        "buffers": [],
    }
    if id in A:
        data["nodes"][0]["extras"].update(
            {"anchors": A[id].anchors, "joints": A[id].joints, "category": A[id].category}
        )
    binary = bytearray()
    matmap = {}
    meshmap = {}
    total_tri = 0
    for p, m, c in rows:
        geo = raw_geometry(p, lod)
        total_tri += len(geo) // 3
        mk = (p.shape, p.size, p.bevel, c, p.glow)
        if c not in matmap:
            matmap[c] = len(data["materials"])
            rgb = [int(c[j : j + 2], 16) / 255 for j in (0, 2, 4)]
            data["materials"].append(
                {
                    "name": "Color-" + c,
                    "pbrMetallicRoughness": {
                        "baseColorFactor": [*rgb, 1.0],
                        "metallicFactor": 0.0,
                        "roughnessFactor": 0.68,
                    },
                    "doubleSided": True,
                }
            )
        if mk not in meshmap:
            indices = []
            for k, t in [("POSITION", geo[:, :3]), ("NORMAL", geo[:, 3:])]:
                while len(binary) % 4:
                    binary.append(0)
                off = len(binary)
                buf = np.ascontiguousarray(t, dtype="<f4").tobytes()
                binary += buf
                bi = len(data["bufferViews"])
                data["bufferViews"].append(
                    {"buffer": 0, "byteOffset": off, "byteLength": len(buf), "target": 34962}
                )
                ai = len(data["accessors"])
                ac = {"bufferView": bi, "componentType": 5126, "count": len(t), "type": "VEC3"}
                if k == "POSITION":
                    ac.update({"min": t.min(0).tolist(), "max": t.max(0).tolist()})
                data["accessors"].append(ac)
                indices.append(ai)
            meshmap[mk] = len(data["meshes"])
            data["meshes"].append(
                {
                    "name": p.shape,
                    "primitives": [
                        {
                            "attributes": {"POSITION": indices[0], "NORMAL": indices[1]},
                            "material": matmap[c],
                            "mode": 4,
                        }
                    ],
                }
            )
        node = {
            "name": p.name,
            "mesh": meshmap[mk],
            "matrix": m.T.flatten().tolist(),
            "extras": {"group": p.group, "bevel_m": p.bevel},
        }
        data["nodes"][0]["children"].append(len(data["nodes"]))
        data["nodes"].append(node)
    data["buffers"] = [{"byteLength": len(binary)}]
    raw = json.dumps(data, separators=(",", ":")).encode()
    raw += b" " * (-len(raw) % 4)
    binary += b"\0" * (-len(binary) % 4)
    file.write_bytes(
        struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(raw) + 8 + len(binary))
        + struct.pack("<I4s", len(raw), b"JSON")
        + raw
        + struct.pack("<I4s", len(binary), b"BIN\0")
        + binary
    )
    return {
        "parts": len(rows),
        "triangles": total_tri,
        "bounds_m": [lo.tolist(), hi.tolist()],
        "bytes": file.stat().st_size,
        "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
    }


def build(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    out = root / "models"
    out.mkdir(exist_ok=True)
    catalog = {}
    for id, a in A.items():
        stats = export_glb(id, out / (id + ".glb"))
        low = export_glb(id, out / (id + "-low.glb"), lod="low")
        entry = {
            "title": a.title,
            "category": a.category,
            "tags": a.tags,
            "pivot": [0, 0, 0],
            "forward": "+Z",
            "anchors": a.anchors,
            "joints": a.joints,
            "variants": list(a.variants),
            "high": stats,
            "low": low,
        }
        if a.joints:
            states = {j: 0.72 for j in a.joints}
            entry["posed"] = export_glb(id, out / (id + "-posed.glb"), state=states)
        catalog[id] = entry
    for id, cfg in SETS.items():
        catalog[id] = {
            "title": cfg["title"],
            "category": "set",
            "tags": id.split("-"),
            "assembly": cfg,
            "high": export_glb(id, out / (id + ".glb")),
        }
    (root / "manifest.json").write_text(
        json.dumps({"version": 1, "units": "metres", "up": "+Y", "assets": catalog}, indent=2)
    )
    print("built", len(A), "props", len(SETS), "sets", len(list(out.glob("*.glb"))), "glbs", flush=True)


def search(query="", category=None):
    terms = query.lower().split()
    for id, a in A.items():
        hay = " ".join((id, a.title, a.category, *a.tags)).lower()
        if (category is None or a.category == category) and all(term in hay for term in terms):
            yield {
                "id": id,
                "title": a.title,
                "category": a.category,
                "tags": a.tags,
                "variants": list(a.variants),
                "joints": list(a.joints),
            }
    for id, cfg in SETS.items():
        if (category is None or category == "set") and all(
            term in (id + " " + cfg["title"]).lower() for term in terms
        ):
            yield {
                "id": id,
                "title": cfg["title"],
                "category": "set",
                "tags": id.split("-"),
                "variants": [],
                "joints": [],
            }


def main():
    parser = argparse.ArgumentParser(description="Search or export the original PlotRoar prop source")
    parser.add_argument("query", nargs="?", default="")
    parser.add_argument("--category")
    parser.add_argument("--export", type=Path, help="Explicit output directory for GLBs and manifest")
    args = parser.parse_args()
    if args.export:
        build(args.export)
    else:
        print(json.dumps(list(search(args.query, args.category)), indent=2))


if __name__ == "__main__":
    main()
