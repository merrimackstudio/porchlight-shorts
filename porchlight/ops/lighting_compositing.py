"""Studio-style shot lighting/color contracts, continuity and preview/pass diagnostics."""

from __future__ import annotations

import hashlib
import math
import re
import statistics
import struct
import zlib
from pathlib import Path


class LightingError(ValueError):
    pass


LIGHT_ROLES = ("key", "fill", "rim")
PASS_SOCKETS = {
    "beauty": "Image",
    "diffuse_direct": "DiffDir",
    "diffuse_indirect": "DiffInd",
    "diffuse_color": "DiffCol",
    "emission": "Emit",
    "normal": "Normal",
    "depth": "Depth",
}
PASS_FLAGS = {
    "diffuse_direct": "use_pass_diffuse_direct",
    "diffuse_indirect": "use_pass_diffuse_indirect",
    "diffuse_color": "use_pass_diffuse_color",
    "emission": "use_pass_emit",
    "normal": "use_pass_normal",
    "depth": "use_pass_z",
}


def number(value, label, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise LightingError(f"{label} must be {low}..{high}")
    return float(value)


def integer(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise LightingError(f"{label} must be integer {low}..{high}")
    return value


def string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise LightingError(f"{label} is required")
    return value.strip()


def identifier(value, label):
    value = string(value, label)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise LightingError(f"{label} is not a safe identifier")
    return value


def vec(value, label, low=-100, high=100):
    if not isinstance(value, list) or len(value) != 3:
        raise LightingError(f"{label} needs exactly 3 values")
    return [number(x, label, low, high) for x in value]


def srgb_to_linear(value):
    """Design palette expressed as sRGB hex, converted once to scene-linear values."""
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise LightingError("palette entry must be #RRGGBB")

    def f(x):
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    return [f(int(value[i : i + 2], 16) / 255) for i in (1, 3, 5)]


def _distance(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _angle(a, b):
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    cos = sum(x * y for x, y in zip(a, b)) / (na * nb)
    return math.degrees(math.acos(max(-1, min(1, cos))))


def validate_plan(data):
    if not isinstance(data, dict):
        raise LightingError("plan object required")
    if data.get("grain", False) is not False:
        raise LightingError("film grain is not supported by this clean preview studio")
    project = identifier(data.get("project"), "project")
    color = data.get("color_contract", {})
    if (
        color.get("view_transform") != "AgX"
        or color.get("display_device") != "sRGB"
        or color.get("working_space") != "scene_linear"
        or color.get("look") != "None"
    ):
        raise LightingError(
            "explicit Blender-default OCIO scene_linear / AgX / None / sRGB contract required"
        )
    if color.get("gamma", 1) != 1:
        raise LightingError("display gamma must be 1.0; grade in compositor")
    color = dict(
        working_space="scene_linear",
        view_transform="AgX",
        display_device="sRGB",
        look="None",
        gamma=1.0,
    )
    palette = data.get("palette")
    if not isinstance(palette, dict) or not 1 <= len(palette) <= 24:
        raise LightingError("bounded palette required")
    palette = {
        identifier(k, "palette color"): v.upper() for k, v in palette.items() if isinstance(v, str)
    }
    linear = {k: srgb_to_linear(v) for k, v in palette.items()}
    if not {"background", "key", "fill", "rim", "accent"} <= set(palette):
        raise LightingError("named background/key/fill/rim/accent palette entries required")
    render = data.get("render", {})
    width = integer(render.get("width"), "width", 64, 1280)
    height = integer(render.get("height"), "height", 64, 1280)
    samples = integer(render.get("samples"), "samples", 1, 96)
    exr = render.get("multilayer_exr", False)
    if type(exr) is not bool:
        raise LightingError("multilayer_exr must be explicit Boolean")
    threads = integer(render.get("threads", 2), "threads", 1, 4)
    if render.get("engine", "CYCLES_CPU") != "CYCLES_CPU":
        raise LightingError("testable CPU Cycles only; production renderer unchanged")
    shots = data.get("shots")
    if not isinstance(shots, list) or not 1 <= len(shots) <= 8:
        raise LightingError("one to eight still review shots required")
    if width * height * samples * len(shots) > 55_000_000:
        raise LightingError("preview pixel-sample budget exceeded")
    passes = render.get(
        "passes",
        [
            "beauty",
            "diffuse_direct",
            "diffuse_indirect",
            "diffuse_color",
            "emission",
            "normal",
            "depth",
        ],
    )
    if (
        not isinstance(passes, list)
        or len(set(passes)) != len(passes)
        or "beauty" not in passes
        or any(x not in PASS_SOCKETS for x in passes)
    ):
        raise LightingError("known render passes and beauty required")
    # Budget additional float-channel storage roughly, not a renderer memory guarantee.
    if exr and width * height * len(passes) * 4 * 4 * len(shots) > 384_000_000:
        raise LightingError("multilayer pass storage budget exceeded")
    settings = {
        "width": width,
        "height": height,
        "samples": samples,
        "threads": threads,
        "engine": "CYCLES_CPU",
        "multilayer_exr": exr,
        "passes": passes,
        "estimated_pixel_samples": width * height * samples * len(shots),
    }
    normalized = []
    seen = set()
    warnings = []
    previous = {}
    for shot in shots:
        if not isinstance(shot, dict):
            raise LightingError("shot row must be object")
        sid = identifier(shot.get("shot_id"), "shot_id")
        if sid in seen:
            raise LightingError("duplicate shot_id")
        seen.add(sid)
        group = identifier(shot.get("continuity_group"), "continuity_group")
        target = vec(shot.get("target"), "light target")
        cam = vec(shot.get("camera_position"), "camera position")
        if _distance(target, cam) < 0.5:
            raise LightingError("camera too close to target")
        cam_name = shot.get("camera_name")
        if cam_name is not None:
            cam_name = string(cam_name, "camera_name")
        lens = number(shot.get("lens_mm", 45), "lens_mm", 20, 85)
        exposure = number(shot.get("exposure", 0), "exposure", -1.5, 1.5)
        lights = shot.get("lights")
        if not isinstance(lights, dict) or set(lights) != set(LIGHT_ROLES):
            raise LightingError("exactly key/fill/rim area lights required")
        lout = {}
        for role in LIGHT_ROLES:
            row = lights[role]
            if not isinstance(row, dict):
                raise LightingError("light row must be object")
            pos = vec(row.get("position"), f"{role} position")
            d = _distance(pos, target)
            if d < 0.75:
                raise LightingError("light too close to target")
            power = number(row.get("power_w"), f"{role} power", 5, 3000)
            size = number(row.get("size_m"), f"{role} area size", 0.25, 8)
            name = row.get("palette_color")
            if name not in palette:
                raise LightingError("light color not in shared palette")
            lout[role] = {
                "position": pos,
                "power_w": power,
                "size_m": size,
                "palette_color": name,
                "rgb_linear": linear[name],
                "motivation": string(row.get("motivation"), f"{role} motivation"),
                "relative_power_proxy": power / (d * d),
            }
        ratio = lout["key"]["relative_power_proxy"] / lout["fill"]["relative_power_proxy"]
        if not 1.2 <= ratio <= 8:
            warnings.append({"shot": sid, "code": "key_fill_ratio_review", "proxy": round(ratio, 3)})
        grade = shot.get("grade", {})
        corrected = {
            k: vec(grade.get(k, [1, 1, 1]), "grade " + k, 0.85, 1.15) for k in ("lift", "gamma", "gain")
        }
        glare = shot.get("glare", {})
        enabled = glare.get("enabled", False)
        if type(enabled) is not bool:
            raise LightingError("glare enabled must be Boolean")
        glow = {
            "enabled": enabled,
            "threshold": number(glare.get("threshold", 1.5), "glare threshold", 1, 5),
            "mix": number(glare.get("mix", -0.75), "glare mix", -1, -0.25),
            "size": integer(glare.get("size", 7), "glare size", 6, 8),
        }
        out = {
            "shot_id": sid,
            "continuity_group": group,
            "target": target,
            "camera_position": cam,
            "camera_name": cam_name,
            "lens_mm": lens,
            "exposure": exposure,
            "lights": lout,
            "grade": corrected,
            "glare": glow,
            "frame": integer(shot.get("frame", 1), "frame", 1, 100000),
        }
        if group in previous:
            prior = previous[group]
            a = [x - y for x, y in zip(prior["lights"]["key"]["position"], prior["target"])]
            b = [x - y for x, y in zip(lout["key"]["position"], target)]
            angle = _angle(a, b)
            delta = exposure - prior["exposure"]
            energy = math.log2(
                lout["key"]["relative_power_proxy"] / prior["lights"]["key"]["relative_power_proxy"]
            )
            if angle > 20:
                warnings.append(
                    {"shot": sid, "code": "key_direction_continuity", "degrees": round(angle, 3)}
                )
            if abs(delta) > 0.5:
                warnings.append({"shot": sid, "code": "exposure_continuity", "stops": round(delta, 3)})
            if abs(energy) > 1:
                warnings.append(
                    {"shot": sid, "code": "key_energy_continuity", "proxy_stops": round(energy, 3)}
                )
            if any(
                lout[k]["palette_color"] != prior["lights"][k]["palette_color"] for k in LIGHT_ROLES
            ):
                warnings.append({"shot": sid, "code": "palette_continuity"})
        previous[group] = out
        normalized.append(out)
    return {
        "project": project,
        "color_contract": color,
        "palette": palette,
        "palette_linear": linear,
        "render": settings,
        "shots": normalized,
        "warnings": warnings,
        "review_only": True,
        "grain": False,
    }


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def exr_header(path):
    """Read real OpenEXR single-part channel/dimension metadata without external dependencies."""
    with Path(path).open("rb") as f:
        magic, version = struct.unpack("<II", f.read(8))
        if magic != 20000630 or version & 0x1000:
            raise LightingError("unsupported/non-single-part EXR")

        def name():
            b = bytearray()
            while True:
                c = f.read(1)
                if not c or len(b) > 255:
                    raise LightingError("invalid EXR header")
                if c == b"\0":
                    return bytes(b).decode("ascii")
                b.extend(c)

        attrs = {}
        for _ in range(512):
            k = name()
            if not k:
                break
            typ = name()
            length = struct.unpack("<I", f.read(4))[0]
            if length > 2_000_000:
                raise LightingError("oversized EXR header")
            payload = f.read(length)
            if len(payload) != length:
                raise LightingError("truncated EXR header")
            attrs[k] = (typ, payload)
        else:
            raise LightingError("EXR header too long")
    ch = attrs.get("channels")
    if not ch or ch[0] != "chlist":
        raise LightingError("EXR channels missing")
    channels = []
    data = ch[1]
    idx = 0
    while idx < len(data) and data[idx] != 0:
        end = data.index(0, idx)
        channel = data[idx:end].decode("ascii")
        idx = end + 1
        if idx + 16 > len(data):
            raise LightingError("truncated EXR channel")
        pixel_type = struct.unpack_from("<i", data, idx)[0]
        channels.append(
            {
                "name": channel,
                "pixel_type": {0: "UINT", 1: "HALF", 2: "FLOAT"}.get(pixel_type, "unknown"),
            }
        )
        idx += 16
    if idx >= len(data) or not channels:
        raise LightingError("invalid EXR channel list")
    dw = attrs.get("dataWindow")
    if dw is None or len(dw[1]) != 16:
        raise LightingError("missing EXR data window")
    x0, y0, x1, y1 = struct.unpack("<iiii", dw[1])
    return {"width": x1 - x0 + 1, "height": y1 - y0 + 1, "channels": channels}


def exr_channel_metrics(path, wanted=None):
    """Audit decoded samples for Blender ZIP/scanline, unit-sampling EXR only.

    Header-only metadata is not evidence of actual populated render passes. This
    intentionally supports the narrow native exporter contract and refuses other
    formats instead of guessing.
    """
    path = Path(path)
    if path.stat().st_size > 384_000_000:
        raise LightingError("EXR exceeds bounded review storage")
    with path.open("rb") as f:
        magic, version = struct.unpack("<II", f.read(8))
        if magic != 20000630 or version & 0x1A00:
            raise LightingError("unsupported EXR part/layout")

        def cstr():
            b = bytearray()
            while True:
                c = f.read(1)
                if not c or len(b) > 255:
                    raise LightingError("invalid EXR header")
                if c == b"\0":
                    return b.decode("ascii")
                b.extend(c)

        attrs = {}
        for _ in range(512):
            k = cstr()
            if not k:
                break
            typ = cstr()
            n = struct.unpack("<I", f.read(4))[0]
            if n > 2_000_000:
                raise LightingError("oversized EXR header")
            b = f.read(n)
            if len(b) != n:
                raise LightingError("truncated EXR header")
            attrs[k] = (typ, b)
        else:
            raise LightingError("oversized EXR header")
        if attrs.get("compression", ("", b""))[1] != bytes([3]) or attrs.get("lineOrder", ("", b""))[
            1
        ] != bytes([0]):
            raise LightingError("only increasing-scanline ZIP EXR supported by pixel audit")
        x0, y0, x1, y1 = struct.unpack("<iiii", attrs["dataWindow"][1])
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if w <= 0 or h <= 0 or w * h > 2_000_000:
            raise LightingError("EXR dimensions invalid")
        channels = []
        ch = attrs["channels"][1]
        i = 0
        while i < len(ch) and ch[i]:
            e = ch.index(0, i)
            name = ch[i:e].decode("ascii")
            i = e + 1
            kind, _, xs, ys = struct.unpack_from("<iB3xii", ch, i)
            i += 16
            if kind not in (0, 1, 2) or xs != 1 or ys != 1:
                raise LightingError("unsupported EXR channel representation")
            channels.append((name, {0: "I", 1: "e", 2: "f"}[kind], 2 if kind == 1 else 4))
        selected = set(wanted or [name for name, _, _ in channels])
        if not selected <= set(x[0] for x in channels):
            raise LightingError("requested EXR pixel channel missing")
        accum = {k: [0, 0, 0.0, None, None] for k in selected}
        nblocks = (h + 15) // 16
        offsets = struct.unpack("<" + "Q" * nblocks, f.read(8 * nblocks))
        seen = set()
        row_bytes = w * sum(size for _, _, size in channels)
        for offset in offsets:
            f.seek(offset)
            y, count = struct.unpack("<iI", f.read(8))
            block = min(16, y1 - y + 1)
            if y < y0 or y > y1 or (y - y0) % 16 or y in seen or count > row_bytes * block:
                raise LightingError("invalid EXR scanline chunk")
            seen.add(y)
            packed = f.read(count)
            expected = row_bytes * block
            if len(packed) != count:
                raise LightingError("truncated EXR scanline chunk")
            if count == expected:
                raw = packed
            else:
                tmp = bytearray(zlib.decompress(packed))
                if len(tmp) != expected:
                    raise LightingError("ZIP EXR decoded length mismatch")
                for k in range(1, len(tmp)):
                    tmp[k] = (tmp[k - 1] + tmp[k] - 128) & 255
                half = (len(tmp) + 1) // 2
                raw = bytearray(len(tmp))
                raw[::2] = tmp[:half]
                raw[1::2] = tmp[half:]
            pos = 0
            for _ in range(block):
                for name, fmt, size in channels:
                    length = w * size
                    if name in accum:
                        a = accum[name]
                        for (v,) in struct.iter_unpack("<" + fmt, raw[pos : pos + length]):
                            if not math.isfinite(v):
                                continue
                            a[0] += 1
                            a[1] += int(abs(v) > 1e-6)
                            a[2] += v
                            a[3] = v if a[3] is None else min(a[3], v)
                            a[4] = v if a[4] is None else max(a[4], v)
                    pos += length
            if pos != expected:
                raise LightingError("EXR sample layout mismatch")
    return {
        k: {
            "finite_fraction": round(a[0] / (w * h), 6),
            "nonzero_fraction": round(a[1] / (w * h), 6),
            "mean": round(a[2] / a[0], 6) if a[0] else None,
            "min": a[3],
            "max": a[4],
        }
        for k, a in sorted(accum.items())
    }


def png_rgb(path):
    """Decode PNG RGB/RGBA 8-bit non-interlaced review images (Blender output contract)."""
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise LightingError("PNG required")
    idx = 8
    chunks = []
    width = height = channels = 0
    while idx + 12 <= len(data):
        length = struct.unpack_from(">I", data, idx)[0]
        typ = data[idx + 4 : idx + 8]
        chunk = data[idx + 8 : idx + 8 + length]
        if len(chunk) != length:
            raise LightingError("truncated PNG")
        if typ == b"IHDR":
            width, height, depth, ctype, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk)
            if (
                depth != 8
                or ctype not in (2, 6)
                or comp
                or filt
                or interlace
                or width * height > 2_000_000
            ):
                raise LightingError("unsupported PNG contract")
            channels = 3 if ctype == 2 else 4
        elif typ == b"IDAT":
            chunks.append(chunk)
        elif typ == b"IEND":
            break
        idx += length + 12
    if not (width and height and channels and chunks):
        raise LightingError("incomplete PNG")
    raw = zlib.decompress(b"".join(chunks))
    stride = width * channels
    if len(raw) != (stride + 1) * height:
        raise LightingError("PNG scanline length mismatch")
    rows = []
    prev = bytearray(stride)

    def paeth(a, b, c):
        p = a + b - c
        pa = abs(p - a)
        pb = abs(p - b)
        pc = abs(p - c)
        return a if pa <= pb and pa <= pc else b if pb <= pc else c

    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        row = bytearray(raw[start + 1 : start + stride + 1])
        if kind > 4:
            raise LightingError("unknown PNG filter")
        for i in range(stride):
            a = row[i - channels] if i >= channels else 0
            b = prev[i]
            c = prev[i - channels] if i >= channels else 0
            prior = (0, a, b, (a + b) // 2, paeth(a, b, c))[kind]
            row[i] = (row[i] + prior) & 255
        rows.extend(tuple(row[i : i + 3]) for i in range(0, stride, channels))
        prev = row
    return width, height, rows


def image_metrics(path):
    w, h, pixels = png_rgb(path)
    n = len(pixels)
    luma = sorted((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 for r, g, b in pixels)
    return {
        "width": w,
        "height": h,
        "mean_display_luma": round(statistics.mean(luma), 5),
        "p05_display_luma": round(luma[int(0.05 * (n - 1))], 5),
        "p95_display_luma": round(luma[int(0.95 * (n - 1))], 5),
        "near_black_fraction": round(sum(v < 0.015 for v in luma) / n, 5),
        "near_white_fraction": round(sum(v > 0.985 for v in luma) / n, 5),
        "sha256": digest(path),
    }


def compare_png(first, second):
    a, b, pa = png_rgb(first)
    c, d, pb = png_rgb(second)
    if (a, b) != (c, d):
        raise LightingError("cannot compare different preview dimensions")
    delta = sum(abs(x - y) for p, q in zip(pa, pb) for x, y in zip(p, q))
    return round(delta / (len(pa) * 3 * 255), 6)


def demo_plan():
    """Original two-camera setup, fixed set/world light motivation across cuts."""
    lights = {
        "key": {
            "position": [-3, -4, 5],
            "power_w": 850,
            "size_m": 3.0,
            "palette_color": "key",
            "motivation": "warm high window",
        },
        "fill": {
            "position": [4, -3, 3],
            "power_w": 200,
            "size_m": 4.0,
            "palette_color": "fill",
            "motivation": "cool bounce from opposite plaster wall",
        },
        "rim": {
            "position": [1, 3, 5],
            "power_w": 650,
            "size_m": 2.0,
            "palette_color": "rim",
            "motivation": "rear practical fixtures",
        },
    }
    grade = {"lift": [1, 1, 1], "gamma": [1.03, 1, 0.98], "gain": [1.06, 1.0, 0.96]}
    base = {
        "target": [0, 0, 1.25],
        "continuity_group": "atelier",
        "lights": lights,
        "exposure": 0.0,
        "grade": grade,
        "glare": {"enabled": True, "threshold": 1.2, "mix": -0.78, "size": 7},
        "frame": 1,
    }
    return {
        "project": "studio-lighting-demo",
        "color_contract": {
            "working_space": "scene_linear",
            "view_transform": "AgX",
            "display_device": "sRGB",
            "look": "None",
            "gamma": 1,
        },
        "palette": {
            "background": "#253947",
            "key": "#FFE3C3",
            "fill": "#B4D8FF",
            "rim": "#FFB77B",
            "accent": "#F4A253",
            "surface": "#597680",
            "actor": "#C35B35",
        },
        "render": {
            "width": 256,
            "height": 320,
            "samples": 64,
            "threads": 2,
            "engine": "CYCLES_CPU",
            "multilayer_exr": True,
        },
        "shots": [
            dict(base, shot_id="wide", camera_position=[5, -7, 3.4], lens_mm=42),
            dict(base, shot_id="reaction", camera_position=[1.4, -5.7, 2.6], lens_mm=54),
        ],
    }
