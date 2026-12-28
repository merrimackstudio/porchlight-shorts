"""Original deterministic, world-space effects for the Porchlight Stage renderer.

Effects are data-driven, elapsed-time based, and safe to evaluate from any frame.
No downloaded meshes, textures, plugins or audio. Coordinates: metres, Y up.
"""

from dataclasses import dataclass
from math import cos, pi, sin

import numpy as np

from porchlight.art import engine
from porchlight.art.engine import tr


@dataclass(frozen=True)
class Light:
    position: tuple[float, float, float]
    color: str
    energy: float
    radius: float


def ease(x):
    x = max(0, min(1, float(x)))
    return x * x * (3 - 2 * x)


def rgb(hex_color):
    return np.array([int(hex_color[i : i + 2], 16) for i in (0, 2, 4)]) / 255


def shade(hex_color, amount):
    return "".join(f"{int(x):02x}" for x in np.clip(rgb(hex_color) * 255 * amount, 0, 255))


def light(s, p, c, energy=1, radius=2.0):
    if energy <= 0 or radius <= 0:
        return
    if not hasattr(s, "vfx_lights"):
        s.vfx_lights = []
    s.vfx_lights.append(Light(tuple(p), c, float(energy), float(radius)))


def line(s, a, b, width, c, glow=1):
    a = np.asarray(a)
    b = np.asarray(b)
    delta = b - a
    length = float(np.linalg.norm(delta))
    if length < 1e-5:
        return
    axis = delta / length
    ref = np.eye(3)[np.argmin(np.abs(axis))]
    x = np.cross(ref, axis)
    x /= np.linalg.norm(x)
    z = np.cross(x, axis)
    p = np.eye(4)
    p[:3, :3] = np.column_stack([x, axis, z])
    p[:3, 3] = (a + b) * 0.5
    s.box(p, 0, 0, 0, width, length + width * 0.15, width, c, glow=glow, r=width * 0.42)


def ring(s, center, radius, width, c, glow=1, vertical=False, segments=40, phase=0, arc=2 * pi):
    if radius <= 0 or width <= 0:
        return
    points = []
    for i in range(segments + 1):
        a = phase + arc * i / segments
        x = radius * cos(a)
        y = radius * sin(a)
        points.append(np.array(center) + (x, y, 0) if vertical else np.array(center) + (x, 0, y))
    for a, b in zip(points, points[1:]):
        line(s, a, b, width, c, glow)


def sparks(s, center, t, seed=1, c="6cdeff", count=18, force=1.5, life=0.85):
    if not 0 <= t < life:
        return
    q = t / life
    rng = np.random.default_rng(seed)
    fade = (1 - q) ** 1.6
    for i in range(count):
        a = rng.uniform(0, 2 * pi)
        speed = rng.uniform(0.35, 1.5) * force
        dy = rng.uniform(0.4, 1.5) * force
        v = np.array([cos(a) * speed, dy, sin(a) * speed])
        p = np.asarray(center) + v * t + np.array([0, -2.4 * t * t, 0])
        p[1] = max(0.045, p[1])
        tail = p - v * 0.055
        line(s, tail, p, max(0.007, 0.043 * fade), shade(c, 0.55 + 0.45 * fade), fade)


def footprint(s, location, age, heading=0, color="20d9ff", life=2.7, seed=0):
    """Ground-bound sole pattern, ignites at contact then remains fixed and dies naturally."""
    if not 0 <= age < life:
        return
    fade = (1 - age / life) ** 1.6
    bright = ease(age / 0.035) * fade
    p = tr(location[0], location[1] + 0.012, location[2], ry=heading)
    c = shade(color, 0.24 + 0.76 * fade)
    # Sole edge is tapered, separate heel/toe and tread bars, not floating rectangles.
    for z, w, length in [
        (-0.18, 0.34, 0.23),
        (-0.02, 0.27, 0.12),
        (0.14, 0.36, 0.20),
        (0.27, 0.30, 0.10),
    ]:
        s.box(p, 0, 0, z, w, 0.009, length, c, r=0.004, glow=bright)
    for z in [-0.21, -0.13, 0.11, 0.19, 0.25]:
        s.box(p, 0, 0.007, z, 0.25, 0.009, 0.022, "e1faff", r=0.003, glow=bright)
    # Circular expansion anchored to the contact; analytic lighting illuminates nearby geometry.
    if age < 0.45:
        q = age / 0.45
        ring(
            s,
            (location[0], location[1] + 0.02, location[2]),
            0.19 + 0.62 * ease(q),
            0.022 * (1 - q) + 0.005,
            c,
            fade * (1 - q),
            segments=24,
        )
        sparks(
            s,
            (location[0], location[1] + 0.04, location[2]),
            age,
            seed,
            c,
            count=8,
            force=0.8,
            life=0.45,
        )
    light(s, (location[0], location[1] + 0.13, location[2]), color, 1.4 * fade, 1.4)


def energy_orb(s, center, t, amount, color="7b66ff"):
    q = max(0, min(1, amount))
    radius = 0.13 + 0.34 * q
    s.box(
        tr(*center),
        0,
        0,
        0,
        radius * 1.05,
        radius * 1.05,
        radius * 1.05,
        "efffff",
        r=radius * 0.50,
        glow=q,
    )
    for k in range(3):
        ring(
            s,
            center,
            radius * (1.1 + 0.12 * k),
            0.027,
            color,
            glow=q,
            vertical=k % 2 == 0,
            phase=t * (2 + k),
            arc=pi * (1.4 + 0.1 * k),
            segments=22,
        )
    for k in range(8):
        a = t * 2.6 + k * 2 * pi / 8
        p = np.asarray(center) + np.array(
            [cos(a) * radius * 1.6, 0.08 * sin(2 * a), sin(a) * radius * 1.6]
        )
        s.box(tr(*p), 0, 0, 0, 0.035, 0.035, 0.035, color, glow=q, r=0.012)
    light(s, center, color, 3.5 * q, 3.8)


def portal(s, center, t, progress, color="9069ff"):
    q = ease(progress)
    radius = 0.12 + 1.32 * q
    w = 0.025 + 0.045 * q
    if q <= 0.001:
        return
    for i in range(3):
        ring(
            s,
            center,
            radius * (1 + 0.075 * i),
            w / (i + 1),
            color if i else "edddff",
            1,
            vertical=True,
            phase=t * (0.7 + 0.2 * i),
            arc=(2 * pi if i == 0 else 1.6 * pi),
            segments=44,
        )
    for i in range(18):
        a = i * 2 * pi / 18 + t * 0.7
        r = radius * (1.05 + 0.06 * sin(i + t * 4))
        p = np.array(center) + np.array([r * cos(a), r * sin(a), 0])
        d = np.array([0.08 * cos(a), 0.08 * sin(a), 0.025])
        line(s, p, p + d, 0.025, color, 0.8)
    light(s, center, color, 3.2 * q, 4.5)


def shockwave(s, center, age, life=0.9, color="24caff"):
    if not 0 <= age < life:
        return
    q = age / life
    ring(
        s,
        center,
        0.25 + 3.75 * ease(q),
        max(0.009, 0.09 * (1 - q)),
        shade(color, 0.45 + 0.55 * (1 - q)),
        (1 - q) ** 1.5,
        segments=48,
    )
    sparks(s, center, age, 99, color, count=24, force=2.1, life=life)
    light(s, (center[0], center[1] + 0.22, center[2]), color, 4 * (1 - q) ** 2, 4.5)


def shader_sources():
    """Create VFX-only shader strings without modifying shared renderer state."""
    frag = engine.FRAG.replace(
        "uniform vec3 mist,key;",
        "uniform vec3 mist,key;\nuniform vec4 fxPosition[8];\nuniform vec4 fxColor[8];",
    )
    frag = frag.replace(
        "float rim=pow",
        """for(int i=0;i<8;i++){
      vec3 delta=fxPosition[i].xyz-world; float dis=length(delta); float range=fxPosition[i].w;
      float fall=pow(max(0.,1.-dis/max(range,.001)),2.0); float lambert=.16+.84*max(0.,dot(N,delta/max(dis,.001)));
      rgb+=fxColor[i].rgb*fxColor[i].a*fall*lambert*(.24+.76*albedo);
    }
    float rim=pow""",
    )
    frag = frag.replace(
        "rgb=mix(rgb,albedo*1.13,clamp(tint.a,0.,1.));", "rgb=mix(rgb,albedo*1.32,clamp(tint.a,0.,1.));"
    )
    grade = engine.GRADE.replace("rgb+=.047*bloom;", "rgb+=.085*bloom;")
    if "fxPosition" not in frag or "fxColor" not in frag:
        raise RuntimeError("VFX shader base is incompatible")
    return frag, grade


class VFXRenderer(engine.Renderer):
    def __init__(self, *args, **kw):
        frag, grade = shader_sources()
        super().__init__(*args, fragment_shader=frag, grade_shader=grade, **kw)

    def render(self, stage):
        positions = np.zeros((8, 4), dtype="f")
        colors = np.zeros((8, 4), dtype="f")
        eye = np.asarray(stage.camera[0])
        lights = sorted(
            getattr(stage, "vfx_lights", []),
            key=lambda item: item.energy / (0.4 + np.linalg.norm(np.asarray(item.position) - eye)),
            reverse=True,
        )[:8]
        for i, item in enumerate(lights):
            positions[i] = (*item.position, item.radius)
            colors[i] = (*rgb(item.color), item.energy)
        self.main["fxPosition"].write(positions.tobytes())
        self.main["fxColor"].write(colors.tobytes())
        return super().render(stage)
