"""Original PlotRoar props; metres, +Y up, +Z front, ground origin."""

from dataclasses import dataclass, field
from functools import lru_cache
from math import cos, pi, sin

import numpy as np


@dataclass(frozen=True)
class Part:
    name: str
    shape: str
    center: tuple
    size: tuple
    color: str
    rotation: tuple = (0, 0, 0)
    group: str = "body"
    detail: int = 0
    bevel: float = 0.025
    glow: float = 0


@dataclass
class Asset:
    id: str
    title: str
    category: str
    tags: tuple
    parts: list = field(default_factory=list)
    anchors: dict = field(default_factory=dict)
    joints: dict = field(default_factory=dict)
    variants: dict = field(default_factory=dict)

    def p(
        self, name, shape, xyz, size, color, rot=(0, 0, 0), group="body", detail=0, bevel=0.025, glow=0
    ):
        self.parts.append(
            Part(name, shape, tuple(xyz), tuple(size), color, tuple(rot), group, detail, bevel, glow)
        )
        return self

    def b(self, name, xyz, size, color, **kw):
        return self.p(name, "box", xyz, size, color, **kw)

    def c(self, name, xyz, size, color, **kw):
        return self.p(name, "cylinder", xyz, size, color, **kw)

    def s(self, name, xyz, size, color, **kw):
        return self.p(name, "sphere", xyz, size, color, **kw)

    def j(self, name, pivot, axis, angle=0, travel=0):
        self.joints[name] = {"pivot": pivot, "axis": axis, "angle_rad": angle, "travel_m": travel}
        return self


A = {}


def new(id, title, category, tags, anchors=None, variants=None):
    a = Asset(id, title, category, tuple(tags.split()), anchors=anchors or {}, variants=variants or {})
    A[id] = a
    return a


D = "283740"
M = "899ca4"
S = "c8d5d7"
W = "f3e6c9"
WOOD = "b88655"
R = "d95764"
T = "368b87"
N = "29374b"
B = "5284b7"
G = "e5b34c"
K = "20272c"
L = "8dccd7"
P = "c885b0"


def rod(a, n, p, q, w, c, group="body", detail=0):
    p = np.array(p, float)
    q = np.array(q, float)
    v = q - p
    length = np.linalg.norm(v)
    u = v / length
    # derive exact Y axis matrix using Rz then Rx convention
    rx = np.arctan2(u[2], u[1])
    rz = np.arcsin(np.clip(-u[0], -1, 1))
    # Rod shape axis Y; rotation via explicit vector-aligned shape transform below.
    a.p(
        n,
        "cylinder",
        tuple((p + q) / 2),
        (w, float(length), w),
        c,
        rot=(float(rx), 0, float(rz)),
        group=group,
        detail=detail,
    )


def bars(a, n, x, y, z, w, h, c, count=5):
    for i in range(count):
        a.b(
            n + str(i),
            (x, y + (i - (count - 1) / 2) * h / count, z),
            (w * (1 - 0.12 * (i % 3)), h / count * 0.30, 0.006),
            c,
            detail=(0 if i % 3 == 0 else 1),
            bevel=0.001,
        )


a = new(
    "self-checkout",
    "Self-checkout kiosk",
    "grocery",
    "checkout scanner supermarket receipt payment",
    {
        "scanner": (0, 1.06, 0.19),
        "screen": (0, 1.43, 0.10),
        "receipt": (-0.24, 1.06, 0.37),
        "bagging": (0.55, 0.85, 0),
    },
    {"blue": {T: B}},
)
a.b("base", (0, 0.07, 0), (0.65, 0.14, 0.56), D).b("body", (0, 0.49, 0), (0.56, 0.74, 0.49), T).b(
    "scan-deck", (0, 0.96, 0.06), (0.67, 0.16, 0.68), S
).b("scan-glass", (0, 1.052, 0.19), (0.32, 0.027, 0.24), K).b(
    "red-scan", (0, 1.068, 0.19), (0.25, 0.006, 0.012), R, glow=0.9
)
a.b("screen-neck", (0, 1.14, -0.20), (0.18, 0.28, 0.16), D).b(
    "display", (0, 1.42, -0.10), (0.62, 0.42, 0.16), D
).b("screen-glass", (0, 1.42, -0.015), (0.54, 0.34, 0.012), "bde6de")
bars(a, "screen-row", 0, 1.43, 0.002, 0.42, 0.21, T)
a.b("receipt-slot", (-0.24, 1.057, 0.37), (0.15, 0.018, 0.02), K).b(
    "terminal", (0.28, 1.10, 0.26), (0.115, 0.16, 0.08), D, rot=(-0.45, 0, 0)
).b("bagging-platform", (0.55, 0.78, 0), (0.48, 0.12, 0.58), M).b(
    "bagging-leg", (0.55, 0.38, 0), (0.12, 0.72, 0.12), M
).c("status-pole", (0.24, 1.50, -0.24), (0.04, 0.75, 0.04), S).c(
    "status-lamp", (0.24, 1.91, -0.24), (0.12, 0.12, 0.12), G, glow=0.8
)
a = new(
    "grocery-cart",
    "Wire shopping cart",
    "grocery",
    "cart trolley supermarket wheels push",
    {"left_grip": (-0.22, 1.04, 0.57), "right_grip": (0.22, 1.04, 0.57), "basket": (0, 0.76, 0.02)},
)
a.b("basket-base", (0, 0.57, 0), (0.52, 0.045, 0.73), M).b(
    "lower-rack", (0, 0.23, 0.03), (0.42, 0.05, 0.68), M
)
for x in (-0.27, 0.27):
    for z in (-0.40, 0.40):
        rod(a, f"post-{x}-{z}", (x, 0.58, z), (x, 0.97, z), 0.025, S)
    rod(a, f"top-{x}", (x, 0.97, -0.43), (x, 0.97, 0.43), 0.035, M)
    for j in range(8):
        rod(
            a,
            f"wire-{x}-{j}",
            (x, 0.59, -0.37 + j * 0.104),
            (x, 0.97, -0.37 + j * 0.104),
            0.013,
            S,
            detail=1,
        )
    for y in (0.66, 0.77, 0.88):
        rod(a, f"rail-{x}-{y}", (x, y, -0.42), (x, y, 0.42), 0.013, S, detail=1)
for z in (-0.42, 0.42):
    rod(a, f"top-end-{z}", (-0.27, 0.97, z), (0.27, 0.97, z), 0.033, M)
    for j, x in enumerate(np.linspace(-0.24, 0.24, 7)):
        rod(a, f"end-{z}-{j}", (x, 0.58, z), (x, 0.97, z), 0.013, S, detail=1)
for x in (-0.20, 0.20):
    rod(a, f"arm-{x}", (x, 0.94, 0.40), (x, 1.04, 0.57), 0.034, M)
    for z in (-0.30, 0.31):
        rod(a, f"wheel-arm-{x}-{z}", (x, 0.57, z), (x, 0.15, z), 0.034, M)
        g = f"wheel_{x}_{z}"
        a.c(g, (x, 0.09, z), (0.17, 0.055, 0.17), K, rot=(0, 0, pi / 2), group=g).c(
            g + "-hub", (x, 0.09, z), (0.08, 0.069, 0.08), S, rot=(0, 0, pi / 2), group=g
        ).j(g, (x, 0.09, z), "x", angle=2 * pi)
rod(a, "grip", (-0.24, 1.04, 0.57), (0.24, 1.04, 0.57), 0.055, R)
a = new(
    "banana",
    "Curved banana",
    "grocery",
    "fruit banana snack peel comedy",
    {"grip": (0, 0.08, 0), "stem": (0.17, 0.15, 0)},
)
a.p("peel", "banana", (0, 0.075, 0), (0.36, 0.16, 0.114), "f2ca49").c(
    "stem", (0.173, 0.116, 0), (0.031, 0.052, 0.031), "78813d", rot=(0, 0, -0.65)
).s("blossom", (-0.173, 0.098, 0), (0.034, 0.029, 0.033), "705139")
a = new(
    "cereal-box",
    "Cereal carton",
    "grocery",
    "cereal carton breakfast food",
    {"left_grip": (-0.12, 0.17, 0), "right_grip": (0.12, 0.17, 0)},
    {"berry": {G: R}, "blue": {G: B}},
)
a.b("carton", (0, 0.17, 0), (0.24, 0.34, 0.082), G, bevel=0.008).b(
    "front-label", (0, 0.195, 0.044), (0.214, 0.16, 0.008), T
).b("top-band", (0, 0.306, 0.044), (0.22, 0.045, 0.008), W).b(
    "bottom-band", (0, 0.04, 0.044), (0.22, 0.035, 0.008), R
)
for j in range(7):
    a.p(
        "loop" + str(j),
        "torus",
        (-0.067 + (j % 3) * 0.064, 0.15 + (j // 3) * 0.036, 0.053),
        (0.052, 0.014, 0.052),
        W,
        rot=(pi / 2, 0, 0),
        detail=1,
    )
bars(a, "ingredients", 0, 0.092, -0.045, 0.18, 0.12, D, 6)
a = new(
    "snack-bag",
    "Crimped snack bag",
    "grocery",
    "chips snack bag foil rip opening",
    {"grip_left": (-0.11, 0.25, 0.035), "grip_right": (0.11, 0.25, 0.035)},
    {"blue": {R: B}, "green": {R: T}},
)
a.p("puffed-foil", "pouch", (0, 0.13, 0), (0.24, 0.25, 0.105), R).b(
    "bottom-seal", (0, 0.017, 0), (0.245, 0.024, 0.096), G
).b("front-panel", (0, 0.137, 0.052), (0.18, 0.113, 0.012), N, bevel=0.016).s(
    "chip-symbol", (0, 0.139, 0.063), (0.096, 0.075, 0.009), G, rot=(0, 0, 0.4)
)
for i in range(5):
    a.b(
        "ridge" + str(i),
        (-0.035 + i * 0.017, 0.136, 0.071),
        (0.008, 0.053, 0.006),
        W,
        rot=(0, 0, 0.4),
        detail=1,
        bevel=0.001,
    )
for sign in (-1, 1):
    g = "lip_left" if sign < 0 else "lip_right"
    a.b(g, (sign * 0.06, 0.257, 0), (0.125, 0.029, 0.105), G, group=g).j(
        g, (sign * 0.12, 0.244, 0), "z", angle=-sign * 0.85
    )
a = new(
    "receipt", "Store receipt", "grocery", "receipt evidence paper price drama", {"grip": (0, 0.13, 0)}
)
a.b("paper", (0, 0.10, 0), (0.076, 0.20, 0.004), W, bevel=0.001)
bars(a, "line", 0, 0.115, 0.004, 0.057, 0.13, D, 12)
for i in range(13):
    a.b(
        "bar" + str(i),
        (-0.027 + i * 0.0045, 0.018, 0.007),
        (0.0025, 0.018, 0.002),
        K,
        detail=1,
        bevel=0.001,
    )
a = new(
    "phone",
    "Smartphone evidence prop",
    "drama",
    "phone text notification drama",
    {"grip": (0, 0.078, -0.012), "touch": (0, 0.085, 0.019)},
    {"pink": {N: P}},
)
a.b("case", (0, 0.081, 0), (0.081, 0.162, 0.017), N, bevel=0.012).b(
    "glass", (0, 0.081, 0.011), (0.071, 0.148, 0.008), K, bevel=0.008
).b("display", (0, 0.082, 0.016), (0.064, 0.136, 0.003), L, bevel=0.006)
for i in range(4):
    a.b(
        "message" + str(i),
        (-0.008 if i % 2 else 0.008, 0.124 - i * 0.025, 0.019),
        (0.047, 0.017, 0.003),
        W if i % 2 else T,
        bevel=0.006,
    )
a.c("camera", (-0.025, 0.145, -0.012), (0.021, 0.005, 0.021), D, rot=(pi / 2, 0, 0)).c(
    "lens", (-0.025, 0.145, -0.017), (0.010, 0.005, 0.010), L, rot=(pi / 2, 0, 0)
)
a = new(
    "emergency-button",
    "Fictional wall call button",
    "drama",
    "emergency button elevator alarm press",
    {"press": (0, 0.09, 0.057)},
)
a.b("mount", (0, 0.092, 0), (0.18, 0.184, 0.025), W).c(
    "guard", (0, 0.092, 0.022), (0.132, 0.035, 0.132), D, rot=(pi / 2, 0, 0)
).c(
    "button", (0, 0.092, 0.048), (0.102, 0.035, 0.102), R, rot=(pi / 2, 0, 0), group="press", glow=0.18
).j("press", (0, 0.092, 0.048), "z", travel=-0.016)
for x in (-0.067, 0.067):
    for y in (0.024, 0.160):
        a.c(f"screw{x}{y}", (x, y, 0.015), (0.012, 0.006, 0.012), M, rot=(pi / 2, 0, 0), detail=1)
a = new(
    "sofa",
    "Tufted lounge sofa",
    "home",
    "sofa couch seat living-room drama",
    {
        "seat_left": (-0.58, 0.49, 0.12),
        "seat_middle": (0, 0.49, 0.12),
        "seat_right": (0.58, 0.49, 0.12),
    },
    {"cream": {T: "d5c2a8"}, "rose": {T: P}},
)
a.b("base", (0, 0.23, 0), (2.14, 0.28, 0.89), T, bevel=0.09).b(
    "back", (0, 0.73, -0.34), (2.11, 0.72, 0.22), T, bevel=0.1
)
for x in (-0.65, 0, 0.65):
    a.b(f"seat{x}", (x, 0.43, 0.03), (0.63, 0.22, 0.64), "5aaba0", bevel=0.10).b(
        f"back{x}", (x, 0.82, -0.21), (0.62, 0.56, 0.18), "4ca097", rot=(0.12, 0, 0), bevel=0.09
    )
    for dx in (-0.16, 0.16):
        a.s(f"tuft{x}{dx}", (x + dx, 0.91, -0.104), (0.034, 0.034, 0.021), T, detail=1)
for x in (-0.98, 0.98):
    a.b(f"arm{x}", (x, 0.53, 0.04), (0.23, 0.56, 0.82), T, bevel=0.09)
for x in (-0.83, 0.83):
    for z in (-0.32, 0.32):
        a.c(f"foot{x}{z}", (x, 0.08, z), (0.095, 0.16, 0.095), WOOD)
a = new(
    "chair",
    "Upholstered chair",
    "home",
    "chair dining seat school furniture",
    {"seat": (0, 0.53, 0), "back_grip": (0, 0.89, -0.20)},
    {"navy": {T: N}},
)
a.b("seat", (0, 0.48, 0), (0.48, 0.10, 0.48), T, bevel=0.05).b(
    "back", (0, 0.79, -0.2), (0.46, 0.45, 0.10), T, bevel=0.05
)
for x in (-0.18, 0.18):
    for z in (-0.18, 0.18):
        a.b(f"leg{x}{z}", (x, 0.22, z), (0.056, 0.44, 0.056), WOOD)
    a.b(f"back_support{x}", (x, 0.67, -0.2), (0.035, 0.48, 0.035), WOOD)
a = new(
    "coffee-table",
    "Storage coffee table",
    "home",
    "table drawer living-room furniture",
    {"surface": (0, 0.57, 0), "drawer_grip": (0, 0.33, 0.29)},
)
a.b("top", (0, 0.52, 0), (1.10, 0.10, 0.61), WOOD, bevel=0.035).b(
    "shell", (0, 0.35, 0), (1, 0.23, 0.55), D
)
for x in (-0.46, 0.46):
    for z in (-0.24, 0.24):
        a.b(f"leg{x}{z}", (x, 0.16, z), (0.085, 0.31, 0.085), WOOD)
a.b("drawer", (0, 0.35, 0.03), (0.88, 0.19, 0.44), WOOD, group="drawer").b(
    "pull", (0, 0.35, 0.292), (0.28, 0.035, 0.045), S, group="drawer"
).j("drawer", (0, 0.35, 0.03), "z", travel=0.33)
a = new(
    "refrigerator",
    "Retro refrigerator",
    "home",
    "fridge kitchen refrigerator door food",
    {"handle": (0.275, 1.12, 0.424), "shelf": (0, 1.37, 0.12)},
    {"cream": {T: W}},
)
a.b("back", (0, 0.89, -0.29), (0.71, 1.78, 0.10), T)
for x in (-0.34, 0.34):
    a.b(f"side{x}", (x, 0.90, 0.01), (0.085, 1.78, 0.61), T)
for y in (0.05, 1.76):
    a.b(f"cap{y}", (0, y, 0.01), (0.71, 0.10, 0.61), T)
for y in (0.42, 0.89, 1.37):
    a.b(f"shelf{y}", (0, y, 0.02), (0.58, 0.035, 0.53), L)
a.b("main-door", (0, 1.1, 0.34), (0.71, 1.34, 0.105), T, group="door", bevel=0.04).b(
    "handle", (0.275, 1.12, 0.424), (0.055, 0.38, 0.045), S, group="door"
).j("door", (-0.36, 1.1, 0.29), "y", angle=-1.4)
a.b("freezer-door", (0, 0.26, 0.34), (0.71, 0.46, 0.105), T, group="freezer").b(
    "freezer-handle", (0.16, 0.32, 0.424), (0.27, 0.038, 0.045), S, group="freezer"
).j("freezer", (-0.36, 0.26, 0.29), "y", angle=-1.35)
a = new(
    "kitchen-island",
    "Kitchen island and sink",
    "home",
    "island counter kitchen sink faucet",
    {"surface": (0, 0.945, 0), "tap": (0.45, 1.22, 0.02)},
)
a.b("cabinet", (0, 0.41, 0), (1.58, 0.82, 0.78), WOOD).b(
    "counter", (0, 0.88, 0), (1.68, 0.13, 0.86), W, bevel=0.05
)
for x in (-0.52, 0, 0.52):
    a.b(f"door{x}", (x, 0.4, 0.4), (0.47, 0.65, 0.035), "98734f").b(
        f"handle{x}", (x, 0.65, 0.43), (0.22, 0.034, 0.03), S
    )
a.b("sink-rim", (0.45, 0.958, 0.05), (0.53, 0.025, 0.47), S).b(
    "sink-basin", (0.45, 0.972, 0.05), (0.42, 0.012, 0.36), D, bevel=0.04
)
rod(a, "faucet-stem", (0.45, 0.98, -0.18), (0.45, 1.22, -0.18), 0.048, S)
rod(a, "faucet-spout", (0.45, 1.22, -0.18), (0.45, 1.22, 0.02), 0.048, S)
a = new(
    "bed",
    "Low platform bed",
    "home",
    "bed bedroom pillow blanket family",
    {"seat": (0, 0.74, 0.62)},
    {"blue": {R: B}, "sage": {R: T}},
)
a.b("platform", (0, 0.23, 0), (1.5, 0.32, 2.05), WOOD, bevel=0.06).b(
    "mattress", (0, 0.48, 0), (1.44, 0.24, 1.99), W, bevel=0.075
).b("headboard", (0, 0.78, -1), (1.55, 1.12, 0.12), WOOD)
for x in (-0.36, 0.36):
    a.b(f"pillow{x}", (x, 0.67, -0.66), (0.61, 0.17, 0.38), "efe5d9", bevel=0.079)
a.b("blanket", (0, 0.625, 0.25), (1.46, 0.095, 1.41), R)
for j in range(5):
    a.b("fold" + str(j), (-0.57 + j * 0.285, 0.68, 0.25), (0.025, 0.018, 1.34), "e48b92", detail=1)
a = new(
    "front-door",
    "Panel front door and frame",
    "home",
    "door house entry hinge drama",
    {"handle": (0.35, 1.04, 0.1), "threshold": (0, 0, 0)},
)
for x in (-0.51, 0.51):
    a.b(f"jamb{x}", (x, 1.1, 0), (0.1, 2.2, 0.18), WOOD)
a.b("header", (0, 2.17, 0), (1.13, 0.12, 0.18), WOOD).b(
    "threshold", (0, 0.025, 0), (1.04, 0.05, 0.22), D
).b("panel", (0, 1.1, 0), (0.92, 2.1, 0.095), T, group="door")
for x in (-0.23, 0.23):
    for y in (0.55, 1.33):
        a.b(f"inset{x}{y}", (x, y, 0.055), (0.36, 0.60, 0.018), "59a49a", group="door")
a.c("knob", (0.35, 1.05, 0.095), (0.085, 0.075, 0.085), G, rot=(pi / 2, 0, 0), group="door").j(
    "door", (-0.46, 1.1, 0), "y", angle=-1.4
)
a = new(
    "school-desk",
    "Student desk and book cubby",
    "school",
    "school desk classroom exam furniture",
    {"writing": (0, 0.76, 0.10)},
)
a.b("desktop", (0, 0.72, 0), (0.71, 0.08, 0.53), WOOD).b(
    "cubby", (0, 0.54, -0.12), (0.64, 0.12, 0.33), T
)
for x in (-0.29, 0.29):
    for z in (-0.19, 0.19):
        a.c(f"leg{x}{z}", (x, 0.34, z), (0.056, 0.68, 0.056), M)
a.b("notebook", (0, 0.775, 0.06), (0.25, 0.025, 0.18), W)
a = new(
    "lockers",
    "Three school lockers",
    "school",
    "locker school corridor door drama",
    {"first_handle": (-0.25, 1.04, 0.11)},
    {"blue": {T: B}},
)
a.b("case", (0, 0.91, -0.13), (1.09, 1.82, 0.32), M)
for i, x in enumerate((-0.36, 0, 0.36)):
    g = "door_" + str(i)
    a.b(g, (x, 0.91, 0.065), (0.33, 1.77, 0.055), T, group=g).b(
        g + "-handle", (x + 0.105, 1.04, 0.11), (0.04, 0.17, 0.035), S, group=g
    ).j(g, (x - 0.165, 0.91, 0.065), "y", angle=-1.3)
    for j in range(4):
        a.b(
            g + "-vent" + str(j),
            (x, 1.57 - j * 0.044, 0.102),
            (0.22, 0.018, 0.012),
            D,
            group=g,
            detail=1,
        )
a = new(
    "salon-chair",
    "Adjustable salon chair",
    "salon",
    "barber chair haircut beauty",
    {"seat": (0, 0.72, 0), "arm_left": (-0.35, 0.84, 0.1), "arm_right": (0.35, 0.84, 0.1)},
)
a.c("base", (0, 0.075, 0), (0.64, 0.15, 0.64), S).c("lift", (0, 0.32, 0), (0.14, 0.42, 0.14), M).b(
    "seat", (0, 0.61, 0), (0.56, 0.20, 0.55), N, group="lifted", bevel=0.08
).b("back", (0, 0.99, -0.23), (0.53, 0.64, 0.16), N, group="lifted", bevel=0.075)
for x in (-0.34, 0.34):
    a.b(f"arm{x}", (x, 0.83, 0.035), (0.11, 0.12, 0.47), N, group="lifted").b(
        f"arm-post{x}", (x, 0.7, 0.06), (0.07, 0.28, 0.07), M, group="lifted"
    )
a.b("footrest", (0, 0.35, 0.36), (0.40, 0.09, 0.20), S, group="lifted").j(
    "lifted", (0, 0.61, 0), "y", travel=0.22
)
a = new(
    "diner-booth",
    "Diner booth and table",
    "restaurant",
    "restaurant booth dining food seat",
    {"seat_left": (-0.65, 0.62, 0), "seat_right": (0.65, 0.62, 0), "table": (0, 0.85, 0)},
    {"blue": {R: B}},
)
for x in (-0.72, 0.72):
    a.b(f"bench{x}", (x, 0.33, 0), (0.48, 0.43, 1.20), WOOD).b(
        f"cushion{x}", (x, 0.54, 0), (0.48, 0.16, 1.2), R, bevel=0.08
    ).b(f"back{x}", (x + (0.19 if x > 0 else -0.19), 0.91, 0), (0.13, 0.84, 1.2), R)
a.b("table", (0, 0.81, 0), (0.65, 0.08, 1.10), W).c("leg", (0, 0.39, 0), (0.13, 0.78, 0.13), M).c(
    "foot", (0, 0.07, 0), (0.47, 0.13, 0.47), D
)
a = new(
    "food-tray",
    "Food tray and cup",
    "restaurant",
    "food tray drink fries restaurant",
    {"left_grip": (-0.19, 0.04, 0), "right_grip": (0.19, 0.04, 0)},
)
a.b("tray", (0, 0.035, 0), (0.42, 0.07, 0.31), T)
for x, z, w, d in [
    (-0.19, 0, 0.035, 0.31),
    (0.19, 0, 0.035, 0.31),
    (0, -0.14, 0.39, 0.035),
    (0, 0.14, 0.39, 0.035),
]:
    a.b(f"rim{x}{z}", (x, 0.08, z), (w, 0.04, d), T)
a.p("cup", "cone", (0.11, 0.16, -0.05), (0.085, 0.18, 0.085), W).c(
    "lid", (0.11, 0.26, -0.05), (0.092, 0.025, 0.092), R
).c("straw", (0.11, 0.31, -0.05), (0.016, 0.13, 0.016), W).b(
    "carton", (-0.10, 0.12, 0.02), (0.18, 0.14, 0.17), R
)
for j in range(9):
    a.b(
        "fries" + str(j),
        (-0.16 + (j % 4) * 0.04, 0.22 + (j % 2) * 0.017, -0.035 + (j // 4) * 0.055),
        (0.024, 0.15, 0.024),
        G,
        rot=(0.1, 0, (j % 3 - 1) * 0.16),
        detail=1,
    )
a = new(
    "town-car",
    "Compact town car",
    "street",
    "vehicle car trunk doors wheels town",
    {"driver_seat": (-0.35, 1.03, 0.05), "trunk_grip": (0, 0.85, -1.45)},
    {"red": {B: R}, "mint": {B: T}},
)
a.b("chassis", (0, 0.48, 0), (1.56, 0.31, 2.92), D, bevel=0.08).b(
    "hood", (0, 0.73, 0.95), (1.58, 0.39, 0.94), B, bevel=0.1
).b("rear", (0, 0.67, -1.05), (1.58, 0.30, 0.80), B)
a.b("roof", (0, 1.29, -0.02), (1.40, 0.12, 1.38), B).b(
    "front-glass", (0, 1.06, 0.57), (1.40, 0.45, 0.09), L, rot=(-0.36, 0, 0)
).b("rear-glass", (0, 1.06, -0.69), (1.40, 0.42, 0.09), L, rot=(0.33, 0, 0))
for x in (-0.77, 0.77):
    g = "left_door" if x < 0 else "right_door"
    a.b(g, (x, 0.79, 0.04), (0.08, 0.49, 1.12), B, group=g).b(
        g + "-glass", (x, 1.105, 0.04), (0.05, 0.26, 1.04), L, group=g
    ).b(g + "-handle", (x * 1.058, 0.89, 0.19), (0.045, 0.055, 0.17), S, group=g).j(
        g, (x, 0.8, 0.54), "y", angle=(-1 if x < 0 else 1) * 1.15
    )
    for z in (-0.96, 0.96):
        g = f"wheel{x}_{z}"
        a.c(g, (x, 0.32, z), (0.56, 0.19, 0.56), K, rot=(0, 0, pi / 2), group=g).c(
            g + "-hub", (x * 1.07, 0.32, z), (0.31, 0.22, 0.31), S, rot=(0, 0, pi / 2), group=g
        ).j(g, (x, 0.32, z), "x", angle=2 * pi)
        for j in range(5):
            a.b(
                g + "-spoke" + str(j),
                (x * 1.22, 0.32, z),
                (0.036, 0.245, 0.045),
                M,
                rot=(j * pi / 5, 0, 0),
                group=g,
                detail=1,
            )
a.b("trunk-lid", (0, 0.86, -1.03), (1.53, 0.11, 0.84), B, group="trunk").j(
    "trunk", (0, 0.86, -0.61), "x", angle=1.2
)
for x in (-0.48, 0.48):
    a.b(f"headlight{x}", (x, 0.72, 1.44), (0.37, 0.17, 0.045), W, glow=0.5).b(
        f"tail{x}", (x, 0.67, -1.46), (0.37, 0.17, 0.045), R, glow=0.4
    )
a.b("grille", (0, 0.55, 1.46), (0.57, 0.16, 0.05), D)
a = new(
    "town-bench", "Sidewalk park bench", "street", "bench sidewalk park town", {"seat": (0, 0.49, 0)}
)
for j in range(4):
    a.b("seat" + str(j), (0, 0.46, -0.16 + j * 0.11), (1.50, 0.07, 0.095), WOOD)
for j in range(3):
    a.b("back" + str(j), (0, 0.70 + j * 0.11, -0.24), (1.50, 0.08, 0.075), WOOD)
for x in (-0.61, 0.61):
    for z in (-0.15, 0.15):
        a.b(f"leg{x}{z}", (x, 0.22, z), (0.083, 0.44, 0.083), D)
    a.b(f"back-post{x}", (x, 0.71, -0.22), (0.068, 0.60, 0.068), D)
a = new(
    "storefront",
    "Modular town storefront",
    "street",
    "storefront shop town sidewalk windows door",
    {"entry": (0, 0, 0.21), "handle": (0.33, 1.0, 0.34)},
)
for x in (-1.38, 1.38):
    a.b(f"pilaster{x}", (x, 1.5, 0.02), (0.97, 3.0, 0.32), WOOD)
a.b("lintel", (0, 2.86, 0.02), (3.78, 0.55, 0.32), WOOD).b(
    "sign", (0, 2.85, 0.22), (2.70, 0.35, 0.1), T
)
for x in (-1.31, 1.31):
    a.b(f"frame{x}", (x, 1.69, 0.21), (0.88, 1.58, 0.09), W).b(
        f"window{x}", (x, 1.69, 0.263), (0.72, 1.42, 0.026), L
    ).b(f"crossbar{x}", (x, 1.69, 0.282), (0.72, 0.045, 0.045), W)
a.b("doorframe", (0, 1.10, 0.04), (1.04, 2.2, 0.17), D).b(
    "door", (0, 1.10, 0.24), (0.90, 2.04, 0.075), T, group="door"
).b("glass", (0, 1.43, 0.29), (0.74, 1.22, 0.028), L, group="door").b(
    "pull", (0.33, 1, 0.34), (0.04, 0.28, 0.04), S, group="door"
).j("door", (-0.45, 1.10, 0.24), "y", angle=-1.3)
for j in range(8):
    a.b(
        "awning" + str(j),
        (-1.65 + j * 0.47, 2.53, 0.50),
        (0.47, 0.10, 0.83),
        T if j % 2 else W,
        rot=(0.18, 0, 0),
        detail=1,
    )
a = new(
    "pet-carrier",
    "Pet carrier with latch door",
    "animals",
    "pet carrier animal cat dog hamster",
    {"carry_handle": (0, 0.50, 0), "door_grip": (0.21, 0.20, 0.23)},
    {"pink": {T: P}},
)
a.b("bottom", (0, 0.045, 0), (0.57, 0.09, 0.40), T).b("roof", (0, 0.38, 0), (0.56, 0.10, 0.40), T)
for x in (-0.27, 0.27):
    a.b(f"side{x}", (x, 0.22, 0), (0.065, 0.31, 0.39), T)
a.b("back", (0, 0.22, -0.19), (0.55, 0.31, 0.07), T)
for j in range(7):
    a.b("bar" + str(j), (-0.21 + j * 0.07, 0.22, 0.214), (0.022, 0.31, 0.023), S, group="door")
for y in (0.08, 0.20, 0.35):
    a.b(f"cross{y}", (0, y, 0.214), (0.48, 0.022, 0.023), S, group="door")
a.b("latch", (0.21, 0.21, 0.232), (0.04, 0.09, 0.025), D, group="door").j(
    "door", (-0.24, 0.22, 0.214), "y", angle=-1.4
)
for x in (-0.12, 0.12):
    a.b(f"handle-leg{x}", (x, 0.455, 0), (0.035, 0.10, 0.04), D)
a.b("handle", (0, 0.50, 0), (0.28, 0.035, 0.045), D)
a = new("pet-bowl", "Pet food bowl", "animals", "pet bowl food cat dog", {"center": (0, 0.11, 0)})
a.c("bowl", (0, 0.04, 0), (0.27, 0.08, 0.27), T).p(
    "rim", "torus", (0, 0.095, 0), (0.28, 0.055, 0.28), S
)
for j in range(10):
    t = j * 2.399
    a.s(
        "kibble" + str(j),
        (0.078 * cos(t), 0.097, 0.078 * sin(t)),
        (0.038, 0.028, 0.038),
        WOOD,
        detail=1,
    )
a = new(
    "stroller",
    "Baby stroller",
    "family",
    "baby stroller wheels parenting event",
    {"handle_left": (-0.23, 1.04, 0.32), "handle_right": (0.23, 1.04, 0.32), "seat": (0, 0.61, 0)},
    {"pink": {B: P}},
)
a.b("seat", (0, 0.53, 0), (0.44, 0.15, 0.4), T).b(
    "back", (0, 0.75, 0.14), (0.44, 0.45, 0.13), T, rot=(-0.35, 0, 0)
).b("canopy", (0, 1, -0.1), (0.52, 0.13, 0.4), B, rot=(-0.2, 0, 0), group="canopy").j(
    "canopy", (0, 0.93, 0.13), "x", angle=-1
)
for x in (-0.23, 0.23):
    rod(a, f"frame{x}", (x, 0.16, -0.27), (x, 1.04, 0.32), 0.035, M)
    rod(a, f"leg{x}", (x, 0.16, 0.27), (x, 0.65, -0.12), 0.035, M)
    for z in (-0.28, 0.28):
        g = f"wheel{x}_{z}"
        a.c(g, (x, 0.12, z), (0.24, 0.07, 0.24), K, rot=(0, 0, pi / 2), group=g).c(
            g + "-hub", (x, 0.12, z), (0.12, 0.08, 0.12), S, rot=(0, 0, pi / 2), group=g
        ).j(g, (x, 0.12, z), "x", angle=2 * pi)
rod(a, "handle", (-0.23, 1.04, 0.32), (0.23, 1.04, 0.32), 0.05, D)
a = new(
    "trash-bin",
    "Pedal trash bin",
    "drama",
    "trash bin lid evidence cleanup",
    {"lid_grip": (0, 0.64, 0.11), "pedal": (0, 0.046, 0.19)},
)
a.c("body", (0, 0.28, 0), (0.36, 0.56, 0.36), T).c("rim", (0, 0.575, 0), (0.38, 0.045, 0.38), D).c(
    "lid", (0, 0.605, 0), (0.39, 0.055, 0.39), S, group="lid"
).b("pull", (0, 0.64, 0.11), (0.13, 0.04, 0.05), D, group="lid").j(
    "lid", (0, 0.60, -0.18), "x", angle=-1.2
).b("pedal", (0, 0.046, 0.19), (0.14, 0.06, 0.12), D, group="pedal").j(
    "pedal", (0, 0.04, 0.17), "x", angle=0.25
)
a = new(
    "parcel",
    "Opening parcel box",
    "drama",
    "parcel gift shipping delivery evidence open",
    {"carry_left": (-0.2, 0.16, 0), "carry_right": (0.2, 0.16, 0)},
)
a.b("bottom", (0, 0.022, 0), (0.4, 0.044, 0.3), WOOD)
for x in (-0.19, 0.19):
    a.b(f"side{x}", (x, 0.17, 0), (0.025, 0.3, 0.3), WOOD)
for z in (-0.14, 0.14):
    a.b(f"side{z}", (0, 0.17, z), (0.4, 0.3, 0.025), WOOD)
for sign in (-1, 1):
    g = "flap_left" if sign < 0 else "flap_right"
    a.b(g, (sign * 0.1, 0.33, 0), (0.2, 0.025, 0.3), WOOD, group=g).j(
        g, (sign * 0.2, 0.33, 0), "z", angle=-sign * 1.35
    )
a.b("label", (0, 0.17, 0.154), (0.16, 0.1, 0.005), W)
bars(a, "shipping", 0, 0.17, 0.159, 0.13, 0.077, D, 5)
# Event-specific props, each usable alone and in the assembled baby shower.
a = new(
    "tier-cake",
    "Two-tier party cake",
    "event",
    "baby shower cake dessert wedding party",
    {"plate": (0, 0.025, 0), "cut": (0.11, 0.32, 0.03)},
    {"blue": {P: B}, "mint": {P: T}},
)
a.c("plate", (0, 0.025, 0), (0.54, 0.05, 0.54), W).c(
    "lower-tier", (0, 0.16, 0), (0.44, 0.22, 0.44), P
).c("upper-tier", (0, 0.34, 0), (0.29, 0.17, 0.29), W)
for j in range(14):
    t = 2 * pi * j / 14
    a.s("frosting" + str(j), (0.193 * cos(t), 0.27, 0.193 * sin(t)), (0.055, 0.05, 0.055), W, detail=1)
for j in range(6):
    t = 2 * pi * j / 6
    a.s("berry" + str(j), (0.103 * cos(t), 0.44, 0.103 * sin(t)), (0.038, 0.039, 0.038), R)
a.c("topper", (0, 0.50, 0), (0.027, 0.12, 0.027), G).s(
    "topper-star", (0, 0.58, 0), (0.11, 0.087, 0.035), G
)
a = new(
    "gift-box",
    "Wrapped ribbon gift",
    "event",
    "baby shower wedding gift present party",
    {"carry_left": (-0.17, 0.13, 0), "carry_right": (0.17, 0.13, 0)},
    {"blue": {P: B}, "mint": {P: T}, "gold": {P: G}},
)
a.b("box", (0, 0.14, 0), (0.34, 0.28, 0.30), P).b(
    "lid", (0, 0.299, 0), (0.36, 0.045, 0.32), P, group="lid"
).b("ribbon-x", (0, 0.14, 0.157), (0.060, 0.28, 0.014), W).b(
    "ribbon-z", (0.177, 0.14, 0), (0.014, 0.28, 0.06), W
)
a.b("top-ribbon-x", (0, 0.327, 0), (0.36, 0.012, 0.06), W, group="lid").b(
    "top-ribbon-z", (0, 0.327, 0), (0.06, 0.012, 0.32), W, group="lid"
)
for sign in (-1, 1):
    a.p(
        "bow" + str(sign),
        "torus",
        (sign * 0.07, 0.37, 0),
        (0.13, 0.045, 0.10),
        W,
        rot=(0, 0, 0),
        group="lid",
    )
a.j("lid", (0, 0.32, 0), "y", travel=0.16)
a = new(
    "diaper-pack",
    "Diaper gift pack",
    "event",
    "baby shower diaper pack gift parenting",
    {"grip": (0, 0.20, 0)},
    {"blue": {P: B}, "mint": {P: T}},
)
a.b("pack", (0, 0.18, 0), (0.31, 0.36, 0.18), W, bevel=0.04).b(
    "front-label", (0, 0.19, 0.094), (0.285, 0.19, 0.012), P, bevel=0.02
).s("baby-symbol", (0, 0.212, 0.104), (0.095, 0.095, 0.015), G)
bars(a, "front-text", 0, 0.13, 0.104, 0.17, 0.05, D, 3)
a = new(
    "balloon-garland",
    "Five-balloon party garland",
    "event",
    "baby shower balloons wedding event decoration",
    {"mount_left": (-0.65, 1.0, 0), "mount_right": (0.65, 1.0, 0)},
    {"blue": {P: B}, "mint": {P: T}},
)
for j, (x, y, s, c) in enumerate(
    [
        (-0.55, 0.74, 0.33, P),
        (-0.29, 1.05, 0.48, W),
        (0, 1.25, 0.52, G),
        (0.31, 1.07, 0.45, P),
        (0.58, 0.77, 0.34, W),
    ]
):
    a.s("balloon" + str(j), (x, y, 0), (s, s * 1.18, s), c, group="balloons")
    rod(
        a,
        "string" + str(j),
        (x, y - s * 0.55, 0),
        (0, 0.13, 0.02),
        0.008,
        S,
        group="balloons",
        detail=1,
    )
a.j("balloons", (0, 0.13, 0), "z", angle=0.09)
a = new(
    "dessert-stand",
    "Dessert and drink station",
    "event",
    "baby shower dessert cupcake drink table wedding",
    {"surface": (0, 0.93, 0), "cup_grip": (0.50, 1.04, 0.12)},
)
a.b("table", (0, 0.87, 0), (1.45, 0.12, 0.68), WOOD, bevel=0.05)
for x in (-0.62, 0.62):
    for z in (-0.25, 0.25):
        a.b(f"leg{x}{z}", (x, 0.40, z), (0.09, 0.80, 0.09), WOOD)
a.b("runner", (0, 0.94, 0), (1.38, 0.02, 0.44), P)
for j, x in enumerate((-0.49, -0.25, 0, 0.25)):
    a.c("cupcake" + str(j), (x, 1.01, 0.04), (0.13, 0.12, 0.13), G).s(
        "frosting" + str(j), (x, 1.10, 0.04), (0.15, 0.11, 0.15), W
    ).s("berry" + str(j), (x, 1.16, 0.04), (0.035, 0.035, 0.035), R)
for j in range(3):
    a.p("cup" + str(j), "cone", (0.48 + j * 0.105, 1.00, 0.12), (0.085, 0.12, 0.085), L)
a = new(
    "party-tableware",
    "Party plate and favors",
    "event",
    "baby shower plate cup favor wedding party",
    {"plate": (0, 0.035, 0), "cup_grip": (0.14, 0.08, 0.12)},
)
a.c("plate", (0, 0.025, 0), (0.29, 0.05, 0.29), W).p(
    "rim", "torus", (0, 0.045, 0), (0.29, 0.02, 0.29), G
)
a.p("cup", "cone", (0.14, 0.08, 0.12), (0.085, 0.16, 0.085), P)
a.b("favor", (-0.14, 0.075, -0.07), (0.105, 0.15, 0.09), P).b(
    "favor-bow", (-0.14, 0.16, -0.07), (0.12, 0.025, 0.035), W
)
SETS = {
    "grocery-lane": {
        "title": "Grocery self-checkout lane",
        "assets": [
            ("self-checkout", (-0.6, 0, 0), 0),
            ("grocery-cart", (1.05, 0, 0.3), 0),
            ("cereal-box", (0.93, 0.60, 0.25), 0),
            ("banana", (1.20, 0.62, 0.1), 0.2),
            ("snack-bag", (1.10, 0.60, 0.48), 0),
        ],
        "floor": (4.5, 4.5),
        "paint": "c7d1c7",
        "backdrop": "8eaea2",
    },
    "family-room": {
        "title": "Family living room",
        "assets": [
            ("sofa", (0, 0, -1.0), 0),
            ("coffee-table", (0, 0, 0.20), 0),
            ("front-door", (-1.75, 0, -1.65), 0),
            ("parcel", (0.70, 0, 0.75), 0.12),
            ("phone", (0.22, 0.58, 0.25), 0),
        ],
        "floor": (5, 4.8),
        "paint": "bca78d",
        "backdrop": "e7d1b7",
    },
    "school-corridor": {
        "title": "School corridor and classroom",
        "assets": [
            ("lockers", (0, 0, -1.2), 0),
            ("school-desk", (-0.90, 0, 0.10), -0.17),
            ("chair", (-0.90, 0, 0.77), 0),
            ("town-bench", (1.25, 0, -0.40), -0.10),
        ],
        "floor": (5, 4.5),
        "paint": "c6bfb6",
        "backdrop": "b5c6cc",
    },
    "baby-shower": {
        "title": "Baby-shower dessert and gifts",
        "assets": [
            ("dessert-stand", (0, 0, -0.65), 0),
            ("tier-cake", (-1.40, 0.69, -0.72), 0),
            ("gift-box", (-0.8, 0, 0.2), 0),
            ("gift-box", (-1.15, 0, 0.53), 0.2),
            ("diaper-pack", (-0.55, 0, 0.55), -0.15),
            ("stroller", (1.15, 0, 0.2), -0.2),
            ("balloon-garland", (0, 0.93, -1.55), 0),
            ("party-tableware", (0.12, 0.95, -0.35), 0),
        ],
        "floor": (4.8, 4.5),
        "paint": "ddc9b8",
        "backdrop": "eac5d9",
    },
}


def rotation(rx=0, ry=0, rz=0):
    a, b, c, d, e, f = cos(rx), sin(rx), cos(ry), sin(ry), cos(rz), sin(rz)
    return np.array(
        [
            [c * e + d * b * f, -c * f + d * b * e, d * a],
            [a * f, a * e, -b],
            [-d * e + c * b * f, d * f + c * b * e, c * a],
        ]
    )


def transform(xyz=(0, 0, 0), r=(0, 0, 0)):
    m = np.eye(4)
    m[:3, :3] = rotation(*r)
    m[:3, 3] = xyz
    return m


def joint_matrix(j, v):
    v = float(v)
    if not np.isfinite(v):
        raise ValueError("nonfinite joint value")
    v = float(np.clip(v, 0, 1))
    p = j["pivot"]
    axis = "xyz".index(j["axis"])
    r = [0.0, 0.0, 0.0]
    r[axis] = j["angle_rad"] * v
    move = [0.0, 0.0, 0.0]
    move[axis] = j["travel_m"] * v
    return transform(p) @ transform(move, r) @ transform(tuple(-x for x in p))


def parts(id, state=None, variant="default", lod="high"):
    a = A[id]
    state = state or {}
    colors = a.variants.get(variant, {})
    if variant != "default" and variant not in a.variants:
        raise ValueError("unknown variant")
    if lod not in ("high", "low") or set(state) - set(a.joints):
        raise ValueError("unknown state/LOD")
    for p in a.parts:
        if lod == "low" and p.detail:
            continue
        m = transform(p.center, p.rotation)
        j = a.joints.get(p.group)
        if j:
            m = joint_matrix(j, state.get(p.group, 0)) @ m
        yield p, m, colors.get(p.color, p.color)


def anchors(id, pose=None):
    m = np.eye(4) if pose is None else np.asarray(pose)
    return {k: tuple((m @ np.array([*v, 1]))[:3]) for k, v in A[id].anchors.items()}


def group_point(id, group, point, value, pose=None):
    m = np.eye(4) if pose is None else np.asarray(pose)
    return tuple((m @ joint_matrix(A[id].joints[group], value) @ np.array([*point, 1]))[:3])


@lru_cache(maxsize=512)
def triangles(shape, size, lod="high"):
    w, h, d = np.array(size, dtype=float) / 2
    out = []

    def tri(v):
        p = np.asarray(v, float)
        n = np.cross(p[1] - p[0], p[2] - p[0])
        norm = np.linalg.norm(n)
        if norm > 1e-10:
            out.extend((*x, *(n / norm)) for x in p)

    def quad(a, b, c, e):
        tri((a, b, c))
        tri((a, c, e))

    if shape == "box":
        for k in range(3):
            for sign in (-1, 1):
                u = (k + 1) % 3
                v = (k + 2) % 3
                pts = []
                for a, b in [(-1, -1), (1, -1), (1, 1), (-1, 1)]:
                    x = np.zeros(3)
                    x[k] = sign
                    x[u] = a
                    x[v] = b
                    pts.append(x * np.array([w, h, d]))
                if sign < 0:
                    pts.reverse()
                quad(*pts)
    else:
        n = 18 if lod == "high" else 10
        rows = 12 if lod == "high" else 6
        if shape in ("cylinder", "cone"):
            r0 = 0.73 if shape == "cone" else 1

            def ring(t, j):
                a = 2 * pi * j / n
                r = r0 + (1 - r0) * t
                return np.array([w * r * cos(a), -h + 2 * h * t, d * r * sin(a)])

            for j in range(n):
                a, b, c, e = ring(0, j), ring(0, j + 1), ring(1, j + 1), ring(1, j)
                quad(a, e, c, b)
                tri(([0, -h, 0], a, b))
                tri(([0, h, 0], c, e))
        else:

            def point(i, j):
                t = i / rows
                a = 2 * pi * j / n
                if shape == "sphere":
                    b = pi * (t - 0.5)
                    return np.array([w * cos(b) * cos(a), h * sin(b), d * cos(b) * sin(a)])
                if shape == "torus":
                    b = 2 * pi * t
                    return np.array(
                        [
                            w * (0.76 + 0.24 * cos(b)) * cos(a),
                            h * sin(b),
                            d * (0.76 + 0.24 * cos(b)) * sin(a),
                        ]
                    )
                if shape == "banana":
                    u = 2 * t - 1
                    rad = (0.08 + 0.92 * sin(pi * t) ** 0.58) * (1 + 0.05 * cos(5 * a))
                    return np.array(
                        [
                            w * u + 0.012 * cos(a),
                            h * (0.55 * u * u - 0.27) + 0.55 * h * rad * cos(a),
                            d * rad * sin(a),
                        ]
                    )
                if shape == "pouch":
                    q = 2 * t - 1
                    rad = 0.80 + 0.20 * cos(pi * q / 2)
                    return np.array(
                        [w * rad * cos(a), h * q, d * rad * (0.35 + 0.65 * cos(pi * q / 2)) * sin(a)]
                    )
                raise ValueError(shape)

            for i in range(rows):
                for j in range(n):
                    pts = (point(i, j), point(i + 1, j), point(i + 1, j + 1), point(i, j + 1))
                    quad(*(pts[::-1] if shape == "banana" else pts))
            if shape in ("banana", "pouch"):
                for i, sgn in ((0, -1), (rows, 1)):
                    center = np.mean([point(i, j) for j in range(n)], axis=0)
                    for j in range(n):
                        p, q = point(i, j), point(i, j + 1)
                        tri((center, q, p) if sgn < 0 else (center, p, q))
    return np.array(out, dtype=np.float32)


def engine_vertices(shape, size, lod="high"):
    a = triangles(shape, tuple(size), lod)
    return np.hstack((a[:, :3], np.zeros((len(a), 3), np.float32), a[:, 3:])).astype("f")


def emit(stage, id, pose=None, state=None, variant="default", lod="high"):
    pose = np.eye(4, dtype="f") if pose is None else np.asarray(pose, dtype="f")
    if pose.shape != (4, 4) or not np.isfinite(pose).all():
        raise ValueError("invalid prop transform")
    for p, m, c in parts(id, state, variant, lod):
        world = pose @ m
        if p.shape == "box":
            stage.box(world, 0, 0, 0, *p.size, c, r=min(p.bevel, min(p.size) * 0.35), glow=p.glow)
        else:
            stage.mesh(
                "pr-" + p.shape + "-" + ("-".join(str(x) for x in p.size)) + "-" + lod,
                engine_vertices(p.shape, p.size, lod),
                world,
                c,
                glow=p.glow,
            )
    return anchors(id, pose)


def set_parts(id):
    cfg = SETS[id]
    w, d = cfg["floor"]
    decor = []

    def add(n, shape, xyz, size, paint, rot=(0, 0, 0), detail=0):
        decor.append(Part(n, shape, tuple(xyz), tuple(size), paint, tuple(rot), detail=detail))

    def box(n, xyz, size, paint, rot=(0, 0, 0), detail=0):
        add(n, "box", xyz, size, paint, rot, detail)

    box("floor", (0, -0.075, 0), (w, 0.15, d), cfg["paint"])
    box("backdrop", (0, 1.45, -d / 2), (w, 2.9, 0.18), cfg["backdrop"])
    box("baseboard", (0, 0.10, -d / 2 + 0.11), (w, 0.20, 0.07), W)
    for j in range(int(w / 0.46)):
        box(
            "floor-joint-" + str(j),
            (-w / 2 + j * 0.46, 0.006, 0),
            (0.008, 0.012, d),
            "9d9d95",
            detail=1,
        )
    if id == "grocery-lane":
        # Shelving and packaged goods behind the checkout; unobstructed cart lane.
        for x in (-1.35, 1.35):
            box("shelfback-" + str(x), (x, 1.10, -1.96), (1.45, 2.1, 0.09), D)
            for y in (0.25, 0.79, 1.33, 1.87):
                box("shelf-" + str(x) + "-" + str(y), (x, y, -1.76), (1.46, 0.09, 0.38), S)
                for j in range(5):
                    box(
                        "pack-" + str(x) + "-" + str(y) + "-" + str(j),
                        (x - 0.57 + j * 0.285, y + 0.19, -1.73),
                        (0.22, 0.28, 0.21),
                        (G, B, R, T, P)[j],
                        detail=1,
                    )
        box("lane-mat", (0.20, 0.015, 0.40), (1.70, 0.025, 2.10), "7f9992")
        for x in (-1.92, 1.92):
            box("aisle-post" + str(x), (x, 0.72, 0.55), (0.08, 1.4, 0.08), M)
        box("overhead-sign", (0, 2.56, -2.12), (1.60, 0.34, 0.13), T)
    elif id == "family-room":
        # Large window, accent art, rug and side lamp; sofa and coffee table have clear access.
        box("window-frame", (1.18, 1.66, -2.20), (1.35, 1.15, 0.13), W)
        box("window-view", (1.18, 1.66, -2.11), (1.19, 0.99, 0.04), L)
        box("window-cross-v", (1.18, 1.66, -2.07), (0.055, 0.99, 0.025), W)
        box("window-cross-h", (1.18, 1.66, -2.07), (1.19, 0.055, 0.025), W)
        for x in (0.43, 1.93):
            box("curtain" + str(x), (x, 1.66, -2.02), (0.21, 1.33, 0.15), P)
        box("area-rug", (0, 0.019, 0.05), (2.55, 0.034, 2.05), "9fbbb0")
        for x in (-1.19, 1.19):
            box("rug-border" + str(x), (x, 0.040, 0.05), (0.025, 0.014, 1.93), W)
        add("lamp-base", "cylinder", (1.70, 0.05, -0.70), (0.40, 0.10, 0.40), WOOD)
        add("lamp-post", "cylinder", (1.70, 0.65, -0.70), (0.05, 1.20, 0.05), D)
        add("lamp-shade", "cone", (1.70, 1.34, -0.70), (0.40, 0.36, 0.40), W)
        box("art-frame", (-0.45, 1.83, -2.15), (0.78, 0.62, 0.08), WOOD)
        box("art-insert", (-0.45, 1.83, -2.10), (0.65, 0.49, 0.02), W)
        add("art-circle", "sphere", (-0.45, 1.83, -2.08), (0.32, 0.32, 0.022), T)
    elif id == "school-corridor":
        box("wall-stripe", (0, 0.97, -2.10), (w, 0.15, 0.04), B)
        box("notice-board", (-1.45, 1.78, -2.08), (1.26, 0.78, 0.12), WOOD)
        box("cork", (-1.45, 1.78, -2.00), (1.10, 0.63, 0.04), "c4ab81")
        for j in range(4):
            box(
                "note" + str(j),
                (-1.80 + j * 0.22, 1.80 + (j % 2) * 0.09, -1.97),
                (0.16, 0.22, 0.015),
                (W, G, P, L)[j],
                rot=(0, 0, (j - 1.5) * 0.1),
            )
        add("clock", "cylinder", (1.31, 2.14, -2.10), (0.42, 0.06, 0.42), W, (pi / 2, 0, 0))
        box("clock-hand", (1.31, 2.19, -2.05), (0.025, 0.15, 0.013), D)
        box("clock-minute", (1.34, 2.14, -2.05), (0.12, 0.021, 0.013), D)
        box("classroom-mat", (-0.90, 0.015, 0.18), (1.55, 0.025, 1.65), "8da6b9")
    elif id == "baby-shower":
        # Draped accent panel, cake pedestal, runner and favor table; centered reveal area.
        box("accent-panel", (0, 1.51, -2.10), (2.55, 2.60, 0.09), "f1d6e5")
        for j in range(14):
            box(
                "panel-rib" + str(j),
                (-1.2 + j * 0.185, 1.51, -2.04),
                (0.036, 2.50, 0.045),
                "d9aabd",
                detail=1,
            )
        add("cake-pedestal", "cylinder", (-1.40, 0.34, -0.72), (0.52, 0.68, 0.52), W)
        add("pedestal-top", "cylinder", (-1.40, 0.68, -0.72), (0.64, 0.04, 0.64), G)
        box("reveal-rug", (0, 0.014, 0.55), (2.8, 0.026, 1.75), "e2b9c8")
        for sign in (-1, 1):
            box("rug-edge" + str(sign), (sign * 1.31, 0.031, 0.55), (0.025, 0.012, 1.62), W)
        for x in (-1.72, 1.72):
            add("planter-" + str(x), "cone", (x, 0.16, -1.80), (0.34, 0.32, 0.34), W)
            for j in range(3):
                add(
                    "foliage" + str(x) + "-" + str(j),
                    "sphere",
                    (x + (j - 1) * 0.10, 0.44 + j * 0.08, -1.80),
                    (0.23, 0.42, 0.21),
                    T,
                    rot=(0, 0, (j - 1) * 0.25),
                )
    return decor


def emit_set(stage, id, pose=None, lod="high"):
    m = np.eye(4) if pose is None else np.asarray(pose)
    for p in set_parts(id):
        if lod == "low" and p.detail:
            continue
        world = m @ transform(p.center, p.rotation)
        if p.shape == "box":
            stage.box(world, 0, 0, 0, *p.size, p.color, r=min(p.bevel, min(p.size) * 0.35))
        else:
            stage.mesh(
                "pr-set-" + p.shape + "-" + str(p.size),
                engine_vertices(p.shape, p.size, lod),
                world,
                p.color,
            )
    for name, pos, ry in SETS[id]["assets"]:
        emit(stage, name, m @ transform(pos, (0, ry, 0)), lod=lod)
