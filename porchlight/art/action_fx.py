"""Event-driven stylized effects; metres, Y-up, seconds, deterministic seeking."""

from dataclasses import dataclass
from math import cos, isfinite, pi, sin
from random import Random

from .effects import light, line, ring, shade
from .engine import tr
from .locomotion import WalkCue

PALETTES = {
    "electric": ("22d9ff", "edffff"),
    "ember": ("ff692d", "ffe0a0"),
    "spectral": ("a589ff", "f3dfff"),
    "nature": ("63f4a6", "eaffbd"),
}
CONTACT_LIMIT = 256


def bounded(value, low, high, label):
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"{label} outside [{low}, {high}]")


def position(value):
    if len(value) != 3:
        raise ValueError("Expected a world-space point")
    for coordinate in value:
        bounded(coordinate, -10000, 10000, "world coordinate")
    return tuple(value)


@dataclass(frozen=True)
class Contact:
    """Frozen world-space ground contact, not a moving attachment."""

    time: float
    point: tuple[float, float, float]
    heading: float = 0
    kind: str = "sole"
    style: str = "electric"
    scale: float = 1
    life: float = 2.4
    strength: float = 1
    seed: int = 0

    def __post_init__(self):
        object.__setattr__(self, "point", position(self.point))
        bounded(self.time, 0, 3600, "event time")
        bounded(self.heading, -2 * pi, 2 * pi, "heading")
        bounded(self.scale, 0.1, 5, "scale")
        bounded(self.life, 0.1, 8, "lifetime")
        bounded(self.strength, 0, 2, "strength")
        if self.kind not in ("sole", "paw", "impact", "wheel") or self.style not in PALETTES:
            raise ValueError("Unknown contact type or style")
        if type(self.seed) is not int or not 0 <= self.seed <= 2**32 - 1:
            raise ValueError("Invalid seed")


def walk_contacts(walk: WalkCue, origin=(0, 0, 0), heading=0, **style):
    """Exact gait touchdown times; converts locomotion's Z-up axes to Y-up world.

    Origin is floor level. Local gait forward is +Z. Start anchors do not emit.
    """
    origin = position(origin)
    bounded(heading, -2 * pi, 2 * pi, "heading")
    if walk.steps > CONTACT_LIMIT:
        raise ValueError("Too many steps")
    result = []
    for i in range(walk.steps):
        time = walk.start + (i + 1) * walk.step_seconds
        x = walk.width / 2 * (-1 if i % 2 == 0 else 1)
        forward = min((i + 1) * walk.stride, walk.distance)
        px = origin[0] + x * cos(heading) + forward * sin(heading)
        pz = origin[2] - x * sin(heading) + forward * cos(heading)
        result.append(Contact(time, (px, origin[1], pz), heading, **style))
    return tuple(result)


@dataclass(frozen=True)
class Particle:
    point: tuple[float, float, float]
    velocity: tuple[float, float, float]
    opacity: float
    landed: bool


def ballistic(point, velocity, age, life, gravity=9.81):
    """Analytic single-flight particle: land exactly once, remain on ground."""
    p = position(point)
    v = position(velocity)
    bounded(age, -3600, 3600, "particle age")
    bounded(life, 0.01, 8, "particle life")
    bounded(gravity, 0.1, 50, "gravity")
    if age < 0 or age >= life:
        return None
    # Particle is emitted from the contact plane, so flight ends at 2*vy/g.
    land = 2 * max(0, v[1]) / gravity
    t = min(age, land)
    return Particle(
        (p[0] + v[0] * t, p[1] + max(0, v[1] * t - 0.5 * gravity * t * t), p[2] + v[2] * t),
        (0.0, 0.0, 0.0) if age >= land else (v[0], v[1] - gravity * t, v[2]),
        (1 - age / life) ** 2,
        age >= land,
    )


def render_contact(stage, event, now):
    """Geometry, grounded ballistic particles, fading local illumination."""
    bounded(now, -3600, 7200, "frame time")
    age = now - event.time
    if age < 0 or age >= event.life or event.strength == 0:
        return
    q = age / event.life
    glow = min(1, event.strength * (1 - q) ** 1.8)
    color, bright = PALETTES[event.style]
    tint = shade(color, 0.25 + 0.75 * glow)
    size = event.scale
    x, y, z = event.point
    m = tr(x, y + 0.012 * size, z, ry=event.heading)
    if event.kind == "sole":
        for offset, width, length in (
            (-0.16, 0.23, 0.17),
            (-0.03, 0.18, 0.12),
            (0.09, 0.26, 0.16),
            (0.2, 0.22, 0.08),
        ):
            stage.box(
                m,
                0,
                0,
                offset * size,
                width * size,
                0.012 * size,
                length * size,
                tint,
                glow=glow,
                r=0.004 * size,
            )
        for offset in (-0.2, -0.12, 0.03, 0.1, 0.18):
            stage.box(
                m,
                0,
                0.009 * size,
                offset * size,
                0.16 * size,
                0.009 * size,
                0.015 * size,
                bright,
                glow=glow,
            )
    elif event.kind == "paw":
        stage.box(
            m,
            0,
            0,
            -0.07 * size,
            0.22 * size,
            0.012 * size,
            0.18 * size,
            tint,
            glow=glow,
            r=0.006 * size,
        )
        for dx, dz in ((-0.12, 0.08), (-0.04, 0.15), (0.04, 0.15), (0.12, 0.08)):
            stage.box(
                m, dx * size, 0, dz * size, 0.061 * size, 0.012 * size, 0.075 * size, bright, glow=glow
            )
    elif event.kind == "wheel":
        for dx in (-0.08, 0, 0.08):
            stage.box(m, dx * size, 0, 0, 0.04 * size, 0.012 * size, 0.31 * size, tint, glow=glow)
    # Layered shock rings with distinct expansion and particle timing.
    wave_life = min(event.life, 0.65)
    if age < wave_life:
        fraction = age / wave_life
        for j in range(2 if event.kind == "impact" else 1):
            progress = fraction * (1 - 0.3 * j)
            ring(
                stage,
                (x, y + 0.017 * size, z),
                size * (0.15 + (1.1 if event.kind == "impact" else 0.5) * progress),
                size * (0.008 + 0.024 * (1 - fraction)),
                tint,
                glow * (1 - fraction),
                segments=24,
            )
        rng = Random(event.seed)
        for _ in range(16 if event.kind == "impact" else 6):
            a = rng.uniform(0, 2 * pi)
            speed = rng.uniform(0.6, 1.6) * size
            v = (cos(a) * speed, rng.uniform(0.8, 2.6) * size, sin(a) * speed)
            p = ballistic((x, y + 0.035 * size, z), v, age, wave_life)
            # A streak's endpoints are never below its emitting plane.
            tail = tuple(p.point[i] - p.velocity[i] * 0.026 for i in range(3))
            tail = (tail[0], max(y + 0.035 * size, tail[1]), tail[2])
            width = size * (0.012 + 0.018 * p.opacity)
            if p.landed:
                stage.box(tr(*p.point), 0, 0, 0, width, width, width, tint, glow=p.opacity * glow)
            else:
                line(stage, tail, p.point, width, bright, p.opacity * glow)
    light(stage, (x, y + 0.08 * size, z), color, event.strength * 1.6 * (1 - q) ** 2, 1.4 * size)


@dataclass(frozen=True)
class ContactTimeline:
    events: tuple[Contact, ...]

    def __post_init__(self):
        if len(self.events) > CONTACT_LIMIT or not all(isinstance(e, Contact) for e in self.events):
            raise ValueError("Invalid or oversized timeline")
        object.__setattr__(self, "events", tuple(sorted(self.events, key=lambda e: e.time)))

    def active(self, now):
        bounded(now, -3600, 7200, "frame time")
        # Bounded active geometry even with dense crowd cues; newest events first.
        return tuple(e for e in reversed(self.events) if e.time <= now < e.time + e.life)[:24]

    def render(self, stage, now):
        for event in self.active(now):
            render_contact(stage, event, now)


@dataclass(frozen=True)
class EnergyCue:
    """Charge, release and arrival cue with frozen origins and target."""

    start: float
    release: float
    arrive: float
    origin: tuple[float, float, float]
    target: tuple[float, float, float]
    style: str = "electric"
    scale: float = 1

    def __post_init__(self):
        for time in (self.start, self.release, self.arrive):
            bounded(time, 0, 3600, "energy time")
        if not self.start < self.release < self.arrive:
            raise ValueError("Expected start < release < arrival")
        object.__setattr__(self, "origin", position(self.origin))
        object.__setattr__(self, "target", position(self.target))
        bounded(self.scale, 0.1, 5, "energy scale")
        if self.style not in PALETTES:
            raise ValueError("Unknown energy style")

    def render(self, stage, now):
        bounded(now, -3600, 7200, "frame time")
        if not self.start <= now < self.arrive:
            return
        from .effects import energy_orb

        if now < self.release:
            amount = (now - self.start) / (self.release - self.start)
            if amount > 0:
                energy_orb(stage, self.origin, now - self.start, amount, PALETTES[self.style][0])
            return
        f = (now - self.release) / (self.arrive - self.release)
        center = tuple(a + (b - a) * f for a, b in zip(self.origin, self.target))
        tail = tuple(a + (b - a) * max(0, f - 0.18) for a, b in zip(self.origin, self.target))
        color, bright = PALETTES[self.style]
        size = self.scale
        line(stage, tail, center, 0.10 * size, color, 1)
        stage.box(
            tr(*center), 0, 0, 0, 0.20 * size, 0.20 * size, 0.20 * size, bright, glow=1, r=0.07 * size
        )
        light(stage, center, color, 2, 2 * size)

    def ground_arrival(self, floor_y, **options):
        """Optional explicit surface impact; do not put a floor shock in midair."""
        bounded(floor_y, -10000, 10000, "floor height")
        if abs(self.target[1] - floor_y) > 0.05:
            raise ValueError("Target is not on selected ground plane")
        return Contact(
            self.arrive,
            (self.target[0], floor_y, self.target[2]),
            kind="impact",
            style=self.style,
            scale=self.scale,
            **options,
        )
