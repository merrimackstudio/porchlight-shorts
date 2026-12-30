"""Original deterministic procedural streets/shops and version-pinned casting."""

from __future__ import annotations

import argparse
import hashlib
import json
import random

# Every built-in variant is an original metric collection definition.
# Part descriptors are local boxes (center xyz, dimensions xyz, material).
ASSETS = {
    "lamp": {
        "v1": {
            "bounds": [-0.25, -0.25, 0, 0.25, 0.25, 3.3],
            "category": "street fixture",
            "parts": [
                ([0, 0, 0.08], [0.48, 0.48, 0.16], "charcoal"),
                ([0, 0, 1.55], [0.15, 0.15, 3], "charcoal"),
                ([0, 0, 3.05], [0.34, 0.34, 0.28], "gold"),
                ([0, 0, 3.23], [0.45, 0.45, 0.12], "charcoal"),
            ],
        },
        "v2": {
            "bounds": [-0.36, -0.25, 0, 0.36, 0.25, 3.35],
            "category": "street fixture",
            "parts": [
                ([0, 0, 0.08], [0.5, 0.48, 0.16], "charcoal"),
                ([0, 0, 1.5], [0.13, 0.13, 2.9], "charcoal"),
                ([0, 0, 2.94], [0.70, 0.16, 0.14], "charcoal"),
                ([-0.25, 0, 3.13], [0.22, 0.25, 0.25], "gold"),
                ([0.25, 0, 3.13], [0.22, 0.25, 0.25], "gold"),
            ],
        },
    },
    "planter": {
        "v1": {
            "bounds": [-0.5, -0.42, 0, 0.5, 0.42, 0.85],
            "category": "landscape",
            "parts": [
                ([0, 0, 0.22], [1, 0.84, 0.44], "terra"),
                ([0, 0, 0.51], [0.8, 0.65, 0.2], "leafdark"),
                ([0.11, 0.04, 0.70], [0.55, 0.52, 0.30], "leaf"),
            ],
        },
        "v2": {
            "bounds": [-0.46, -0.46, 0, 0.46, 0.46, 1.12],
            "category": "landscape",
            "parts": [
                ([0, 0, 0.31], [0.92, 0.92, 0.62], "stone"),
                ([0, 0, 0.7], [0.7, 0.7, 0.24], "leafdark"),
                ([-0.08, 0.06, 0.94], [0.45, 0.48, 0.36], "leaf"),
            ],
        },
    },
    "bench": {
        "v1": {
            "bounds": [-0.8, -0.25, 0, 0.8, 0.25, 0.92],
            "category": "seating",
            "parts": [
                ([0, 0, 0.48], [1.6, 0.5, 0.10], "wood"),
                ([0, 0.18, 0.75], [1.6, 0.10, 0.34], "wood"),
                ([-0.58, 0, 0.22], [0.1, 0.36, 0.44], "charcoal"),
                ([0.58, 0, 0.22], [0.1, 0.36, 0.44], "charcoal"),
            ],
        },
        "v2": {
            "bounds": [-0.9, -0.27, 0, 0.9, 0.27, 0.96],
            "category": "seating",
            "parts": [
                ([0, 0, 0.44], [1.8, 0.54, 0.14], "stone"),
                ([0, 0.19, 0.8], [1.8, 0.14, 0.32], "wood"),
                ([-0.65, 0, 0.18], [0.20, 0.45, 0.36], "stone"),
                ([0.65, 0, 0.18], [0.20, 0.45, 0.36], "stone"),
            ],
        },
    },
    "shelf": {
        "v1": {
            "bounds": [-0.75, -0.3, 0, 0.75, 0.3, 1.85],
            "category": "retail fixture",
            "parts": [
                ([0, 0.24, 0.9], [1.5, 0.12, 1.8], "wood"),
                ([-0.7, 0, 0.925], [0.10, 0.6, 1.85], "charcoal"),
                ([0.7, 0, 0.925], [0.10, 0.6, 1.85], "charcoal"),
                *[([0, 0, z], [1.4, 0.58, 0.06], "wood") for z in (0.17, 0.62, 1.07, 1.52)],
                *[
                    ([x, 0, z + 0.16], [0.22, 0.24, 0.26], m)
                    for z in (0.17, 0.62, 1.07, 1.52)
                    for x, m in ((-0.45, "terra"), (0, "teal"), (0.45, "gold"))
                ],
            ],
        },
        "v2": {
            "bounds": [-0.82, -0.3, 0, 0.82, 0.3, 1.95],
            "category": "retail fixture",
            "parts": [
                ([0, 0.24, 0.96], [1.64, 0.12, 1.92], "stone"),
                ([-0.77, 0, 0.97], [0.10, 0.6, 1.94], "charcoal"),
                ([0.77, 0, 0.97], [0.10, 0.6, 1.94], "charcoal"),
                *[([0, 0, z], [1.54, 0.58, 0.08], "wood") for z in (0.2, 0.65, 1.1, 1.55)],
                *[
                    ([x, 0, z + 0.15], [0.22, 0.22, 0.22], m)
                    for z in (0.2, 0.65, 1.1, 1.55)
                    for x, m in ((-0.5, "leaf"), (0, "gold"), (0.5, "terra"))
                ],
            ],
        },
    },
    "silhouette": {
        "v1": {
            "bounds": [-0.26, -0.18, 0, 0.26, 0.18, 1.8],
            "category": "background performer placeholder",
            "parts": [
                ([0, 0, 1.55], [0.32, 0.32, 0.32], "skin"),
                ([0, 0, 1.1], [0.38, 0.28, 0.54], "teal"),
                ([-0.19, 0, 0.99], [0.11, 0.18, 0.48], "teal"),
                ([0.19, 0, 0.99], [0.11, 0.18, 0.48], "teal"),
                ([-0.10, 0, 0.36], [0.15, 0.20, 0.72], "charcoal"),
                ([0.10, 0, 0.36], [0.15, 0.20, 0.72], "charcoal"),
            ],
        },
        "v2": {
            "bounds": [-0.27, -0.19, 0, 0.27, 0.19, 1.84],
            "category": "background performer placeholder",
            "parts": [
                ([0, 0, 1.58], [0.34, 0.34, 0.36], "skin"),
                ([0, 0, 1.12], [0.4, 0.30, 0.58], "terra"),
                ([-0.21, 0, 1.02], [0.11, 0.18, 0.50], "terra"),
                ([0.21, 0, 1.02], [0.11, 0.18, 0.5], "terra"),
                ([-0.10, 0, 0.36], [0.15, 0.20, 0.72], "navy"),
                ([0.10, 0, 0.36], [0.15, 0.20, 0.72], "navy"),
            ],
        },
    },
}
# Typology-specific collections: books, cafe furniture, office equipment.
ASSETS.update(
    {
        "bookcase": {
            "v1": {
                "bounds": [-0.68, -0.24, 0, 0.68, 0.24, 2.0],
                "category": "bookshop fixture",
                "parts": [
                    ([0, 0.20, 1], [1.36, 0.08, 2], "wood"),
                    ([-0.62, 0, 1], [0.12, 0.48, 2], "navy"),
                    ([0.62, 0, 1], [0.12, 0.48, 2], "navy"),
                    *[([0, 0, z], [1.24, 0.45, 0.08], "wood") for z in (0.22, 0.66, 1.1, 1.54)],
                    *[
                        ([x, -0.03, z + 0.16], [0.12, 0.22, 0.25], m)
                        for z in (0.22, 0.66, 1.1, 1.54)
                        for x, m in (
                            (-0.43, "purple"),
                            (-0.28, "terra"),
                            (-0.13, "teal"),
                            (0.09, "cream"),
                            (0.24, "navy"),
                            (0.40, "gold"),
                        )
                    ],
                ],
            },
            "v2": {
                "bounds": [-0.66, -0.26, 0, 0.66, 0.26, 1.75],
                "category": "bookshop fixture",
                "parts": [
                    ([0, 0.22, 0.875], [1.32, 0.08, 1.75], "stone"),
                    ([-0.61, 0, 0.875], [0.1, 0.52, 1.75], "wood"),
                    ([0.61, 0, 0.875], [0.1, 0.52, 1.75], "wood"),
                    *[([0, 0, z], [1.22, 0.50, 0.08], "wood") for z in (0.17, 0.61, 1.05)],
                    *[
                        ([x, -0.03, z + 0.17], [0.15, 0.22, 0.27], m)
                        for z in (0.17, 0.61, 1.05)
                        for x, m in (
                            (-0.4, "teal"),
                            (-0.2, "gold"),
                            (0, "purple"),
                            (0.19, "terra"),
                            (0.4, "navy"),
                        )
                    ],
                ],
            },
        },
        "cafe_table": {
            "v1": {
                "bounds": [-0.85, -0.44, 0, 0.85, 0.44, 0.80],
                "category": "cafe seating",
                "parts": [
                    ([0, 0, 0.75], [0.84, 0.82, 0.10], "wood"),
                    ([0, 0, 0.35], [0.13, 0.13, 0.70], "charcoal"),
                    ([0, 0, 0.04], [0.55, 0.45, 0.08], "charcoal"),
                    *[([x, 0, 0.46], [0.42, 0.44, 0.09], "terra") for x in (-0.64, 0.64)],
                    *[([x, 0, 0.21], [0.13, 0.15, 0.42], "charcoal") for x in (-0.64, 0.64)],
                ],
            },
            "v2": {
                "bounds": [-0.8, -0.45, 0, 0.8, 0.45, 0.85],
                "category": "cafe seating",
                "parts": [
                    ([0, 0, 0.78], [0.78, 0.90, 0.10], "cream"),
                    ([0, 0, 0.36], [0.14, 0.14, 0.72], "charcoal"),
                    ([0, 0, 0.04], [0.48, 0.48, 0.08], "charcoal"),
                    *[([x, 0, 0.44], [0.40, 0.42, 0.08], "teal") for x in (-0.6, 0.6)],
                    *[([x, 0, 0.2], [0.14, 0.14, 0.40], "wood") for x in (-0.6, 0.6)],
                ],
            },
        },
        "desk": {
            "v1": {
                "bounds": [-0.75, -0.48, 0, 0.75, 0.48, 1.29],
                "category": "office workstation",
                "parts": [
                    ([0, 0, 0.73], [1.5, 0.94, 0.08], "wood"),
                    ([-0.65, 0, 0.34], [0.16, 0.75, 0.68], "charcoal"),
                    ([0.65, 0, 0.34], [0.16, 0.75, 0.68], "charcoal"),
                    ([0, 0.18, 0.89], [0.35, 0.2, 0.24], "charcoal"),
                    ([0, 0.24, 1.12], [0.58, 0.08, 0.32], "navy"),
                    ([0, -0.19, 0.79], [0.44, 0.24, 0.035], "stone"),
                ],
            },
            "v2": {
                "bounds": [-0.8, -0.48, 0, 0.8, 0.48, 1.34],
                "category": "office workstation",
                "parts": [
                    ([0, 0, 0.74], [1.6, 0.94, 0.09], "cream"),
                    ([-0.67, 0, 0.34], [0.13, 0.73, 0.68], "wood"),
                    ([0.67, 0, 0.34], [0.13, 0.73, 0.68], "wood"),
                    ([0, 0.18, 0.89], [0.35, 0.2, 0.22], "charcoal"),
                    ([0, 0.22, 1.14], [0.62, 0.08, 0.34], "navy"),
                    ([0, -0.19, 0.81], [0.48, 0.24, 0.035], "stone"),
                ],
            },
        },
    }
)
PALETTE = {
    "charcoal": [0.09, 0.12, 0.15],
    "stone": [0.48, 0.51, 0.53],
    "road": [0.10, 0.13, 0.16],
    "stripe": [0.92, 0.77, 0.39],
    "sidewalk": [0.65, 0.65, 0.61],
    "wood": [0.32, 0.18, 0.095],
    "gold": [0.94, 0.62, 0.17],
    "terra": [0.68, 0.23, 0.13],
    "teal": [0.11, 0.40, 0.42],
    "leaf": [0.23, 0.49, 0.20],
    "leafdark": [0.12, 0.28, 0.13],
    "skin": [0.65, 0.41, 0.23],
    "navy": [0.12, 0.20, 0.32],
    "cream": [0.91, 0.84, 0.70],
    "glass": [0.38, 0.65, 0.80],
    "white": [0.88, 0.89, 0.85],
    "brick": [0.53, 0.25, 0.20],
    "purple": [0.34, 0.27, 0.43],
    "slate": [0.28, 0.38, 0.44],
}
FACADES = ("brick", "teal", "cream", "purple", "slate")
DEFAULTS = {k: "v1" for k in ASSETS}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _box(center, dims):
    return [round(center[i] - dims[i] / 2, 5) for i in range(3)] + [
        round(center[i] + dims[i] / 2, 5) for i in range(3)
    ]


def _overlap(a, b):
    return all(min(a[i + 3], b[i + 3]) - max(a[i], b[i]) > 1e-5 for i in range(3))


def make_plan(seed=1, shops=4, versions=None, max_parts=3500, max_casts=180):
    if type(seed) is not int or not -(2**31) <= seed < 2**31:
        raise ValueError("seed must be signed 32-bit integer")
    if type(shops) is not int or not 2 <= shops <= 8:
        raise ValueError("shops must be 2–8")
    if type(max_parts) is not int or not 50 <= max_parts <= 10000:
        raise ValueError("invalid part budget")
    if type(max_casts) is not int or not 1 <= max_casts <= 500:
        raise ValueError("invalid cast budget")
    versions = versions or {}
    if not isinstance(versions, dict) or any(
        k not in ASSETS or v not in ASSETS[k] for k, v in versions.items()
    ):
        raise ValueError("unknown asset ID/version: pin only a built-in immutable revision")
    pins = DEFAULTS | versions
    rng = random.Random(seed)
    blocks = []
    casts = []
    clearances = []
    doors = []
    stairs = []
    buildings = []

    def block(id, c, d, m, obstacle=True):
        blocks.append(
            {
                "id": id,
                "center": c,
                "dimensions": d,
                "material": m,
                "box": _box(c, d),
                "obstacle": obstacle,
            }
        )

    def cast(id, asset, point):
        revision = pins[asset]
        spec = ASSETS[asset][revision]
        b = spec["bounds"]
        world = [round(b[i] + point[i % 3], 5) for i in range(6)]
        casts.append(
            {
                "id": id,
                "asset_id": asset,
                "version": revision,
                "spec_sha256": digest(spec),
                "position": point,
                "world_box": world,
                "obstacle": True,
            }
        )

    def zone(id, b):
        clearances.append({"id": id, "box": b})

    widths = [rng.choice((8.8, 9.6, 10.4, 11.2)) for _ in range(shops)]
    total = round(sum(widths) + 0.30 * (shops - 1), 3)
    # Street, curb ramps and public sidewalk. Fixed clear pedestrian promenade
    # lies between y=3.74 and 4.64, separated from the furnishing strip.
    block("road", [total / 2, 0, -0.11], [total + 3, 5.8, 0.20], "road", False)
    block("sidewalk-north", [total / 2, 3.85, -0.07], [total + 3, 1.9, 0.12], "sidewalk", False)
    block("sidewalk-south", [total / 2, -3.85, -0.07], [total + 3, 1.9, 0.12], "sidewalk", False)
    for i in range(int(total / 3)):
        block(f"road-line-{i}", [1 + i * 3, 0, 0], [1.5, 0.10, 0.01], "stripe", False)
    zone("promenade", [0, 3.74, 0.015, total, 4.64, 2.0])
    x0 = 0.0
    fy = 4.8
    depth = 12.0
    # Alternate shop uses, make exact typologies with deterministic variation.
    uses = ("market", "bookshop", "office", "cafe", "market", "bookshop", "office", "cafe")
    # Guarantee a real mezzanine/stair with two shops as well.
    office_index = min(2, shops - 1)
    for i, width in enumerate(widths):
        base = f"shop-{i + 1}"
        style = "office" if i == office_index else uses[i]
        wall = rng.choice(FACADES)
        high = 5.7 if style == "office" else 3.5
        mid = x0 + width / 2
        rear = fy + depth
        partition = fy + 8.0
        building = {
            "id": base,
            "use": style,
            "world_bounds": [x0, fy, 0, x0 + width, rear, high],
            "main_room": [x0 + 0.15, fy + 0.15, 0, x0 + width - 0.15, partition - 0.12, high],
            "back_room": [x0 + 0.15, partition + 0.12, 0, x0 + width - 0.15, rear - 0.15, 3.4],
        }
        buildings.append(building)
        block(base + "-floor", [mid, fy + depth / 2, -0.055], [width, depth, 0.11], "cream", False)
        # Front wall, a physical 1.4m clear doorway, paired glazing strips.
        # Actual aperture is omitted from geometry, not drawn on a solid wall.
        dl, dr = mid - 0.7, mid + 0.7
        for suffix, lo, hi in (("left", x0, dl), ("right", dr, x0 + width)):
            span = hi - lo
            cx = (lo + hi) / 2
            block(base + "-front-sill-" + suffix, [cx, fy, 0.46], [span, 0.22, 0.92], wall)
            block(base + "-window-" + suffix, [cx, fy, 1.67], [span - 0.42, 0.10, 1.50], "glass")
            for j, edge in enumerate((lo + 0.1, hi - 0.1)):
                block(f"{base}-front-jamb-{suffix}-{j}", [edge, fy, 1.67], [0.18, 0.24, 1.5], wall)
            block(
                base + "-front-upper-" + suffix,
                [cx, fy, (high + 2.42) / 2],
                [span, 0.22, high - 2.42],
                wall,
            )
        block(base + "-door-header", [mid, fy, (high + 2.15) / 2], [1.4, 0.24, high - 2.15], wall)
        block(base + "-door-jamb-left", [dl - 0.035, fy, 1.07], [0.07, 0.28, 2.14], "charcoal")
        block(base + "-door-jamb-right", [dr + 0.035, fy, 1.07], [0.07, 0.28, 2.14], "charcoal")
        block(
            base + "-shop-sign",
            [mid, fy - 0.15, 2.83],
            [min(width * 0.55, 5.1), 0.16, 0.42],
            "charcoal",
        )
        block(
            base + "-shop-sign-trim",
            [mid, fy - 0.25, 2.83],
            [min(width * 0.48, 4.6), 0.04, 0.12],
            "gold",
        )
        trim = "cream" if wall != "cream" else "charcoal"
        block(base + "-cornice", [mid, fy - 0.10, high - 0.09], [width, 0.26, 0.18], trim)
        if style == "cafe":
            block(base + "-awning", [mid, fy - 0.45, 2.55], [width - 0.5, 0.9, 0.14], "terra")
            for j in range(0, int(width / 0.65) - 1, 2):
                block(
                    f"{base}-awning-stripe-{j}",
                    [x0 + 0.43 + j * 0.65, fy - 0.45, 2.626],
                    [0.58, 0.86, 0.018],
                    "cream",
                    False,
                )
        elif style == "market":
            block(base + "-storefront-trim", [mid, fy - 0.16, 2.52], [width - 0.45, 0.20, 0.14], "gold")
        elif style == "bookshop":
            for suffix, lo, hi in (("left", x0, dl), ("right", dr, x0 + width)):
                block(
                    base + "-bookshop-plinth-" + suffix,
                    [(lo + hi) / 2, fy - 0.10, 0.12],
                    [hi - lo, 0.11, 0.15],
                    "wood",
                )
        else:
            for j, x in enumerate((x0 + width * 0.25, x0 + width * 0.75)):
                block(
                    f"{base}-upper-window-{j}",
                    [x, fy - 0.13, 4.27],
                    [width * 0.30, 0.06, 1.23],
                    "glass",
                )
        for side, x in (("west", x0 + 0.08), ("east", x0 + width - 0.08)):
            block(base + "-wall-" + side, [x, fy + depth / 2, high / 2], [0.16, depth, high], wall)
        block(base + "-wall-back", [mid, rear - 0.08, 1.7], [width, 0.16, 3.4], wall)
        # Back-room shared partition with matching second doorway.
        for suffix, lo, hi in (("left", x0 + 0.16, dl), ("right", dr, x0 + width - 0.16)):
            block(
                base + "-partition-" + suffix,
                [(lo + hi) / 2, partition, 1.45],
                [hi - lo, 0.2, 2.9],
                "white",
            )
        block(base + "-partition-header", [mid, partition, 2.525], [1.4, 0.2, 0.75], "white")
        for door, y in (("front", fy), ("rear", partition)):
            doors.append({"id": base + "-" + door, "x_span": [dl, dr], "y": y, "height_m": 2.15})
            zone(base + "-" + door + "-approach", [dl + 0.02, y - 0.55, 0.02, dr - 0.02, y + 0.55, 2.1])
        zone(base + "-main-aisle", [mid - 0.62, fy + 0.25, 0.02, mid + 0.62, rear - 0.25, 2.05])
        # Distinct typologies and editable fixture collections: each use has
        # different silhouettes and merchandising, never crosses the central aisle.
        fixture = {"market": "shelf", "bookshop": "bookcase", "office": "desk", "cafe": "cafe_table"}[
            style
        ]
        for j, y in enumerate((fy + 2.0, fy + 4.1, fy + 6.4)):
            cast(f"{base}-fixture-{j}", fixture, [x0 + 1.2, y, 0])
        if style == "cafe":
            cast(base + "-cafe-extra-table", "cafe_table", [x0 + width - 1.25, fy + 1.5, 0])
            cast(base + "-cafe-rear-table", "cafe_table", [x0 + width - 1.25, fy + 6.4, 0])
        if style != "office":
            block(
                base + "-service-counter", [x0 + width - 1.3, fy + 4.0, 0.52], [1.7, 2.2, 1.04], "wood"
            )
            block(
                base + "-counter-register",
                [x0 + width - 1.4, fy + 4.3, 1.17],
                [0.38, 0.32, 0.26],
                "charcoal",
            )
        for j, x in enumerate((x0 + 1.2, x0 + width - 1.2)):
            cast(
                f"{base}-back-storage-{j}",
                "bookcase" if style == "bookshop" else "shelf",
                [x, fy + 10.2, 0],
            )
        # Variant storefront dressing cast only in the designated public
        # furniture strip, not on the reserved promenade.
        cast(base + "-lamp", "lamp", [x0 + 0.55, 3.35, 0])
        cast(base + "-planter", "planter", [x0 + width - 1.05, 3.28, 0])
        if rng.random() > 0.35:
            cast(base + "-bench", "bench", [x0 + 2.0, 3.29, 0])
        if rng.random() > 0.2:
            cast(base + "-background-performer", "silhouette", [x0 + width - 2.0, 3.30, 0])
        if style == "office":
            # A 16-step solid flight with .275m tread, 2.75m rise and
            # real connected mezzanine landing at the exact upper tread.
            run = 4.4
            rise = 2.75
            n = 16
            tread = run / n
            riser = rise / n
            sx = x0 + width - 1.12
            start = fy + 1.35
            end = start + run
            lx = x0 + width - 2.65
            for j in range(n):
                top = (j + 1) * riser
                block(
                    f"{base}-stair-{j + 1:02d}",
                    [sx, start + (j + 0.5) * tread, top / 2],
                    [1.14, tread, top],
                    "stone",
                )
            # Top of actual slab equals stair top. Slab does not cap stairs.
            landing_depth = 1.75
            block(
                base + "-mezzanine-landing",
                [(lx + x0 + width - 0.16) / 2, end + landing_depth / 2, rise - 0.09],
                [x0 + width - 0.16 - lx, landing_depth, 0.18],
                "wood",
            )
            block(
                base + "-mezzanine-rail",
                [lx + 0.045, end + landing_depth / 2, rise + 0.48],
                [0.09, landing_depth, 0.96],
                "charcoal",
            )
            block(
                base + "-mezzanine-rear-rail",
                [(lx + x0 + width - 0.16) / 2, end + landing_depth - 0.045, rise + 0.48],
                [x0 + width - 0.16 - lx, 0.09, 0.96],
                "charcoal",
            )
            stairs.append(
                {
                    "id": base + "-stairs",
                    "bottom": [sx, start, 0],
                    "top": [sx, end, rise],
                    "width_m": 1.14,
                    "steps": n,
                    "tread_m": tread,
                    "riser_m": riser,
                    "landing_box": [lx, end, rise - 0.18, x0 + width - 0.16, end + landing_depth, rise],
                    "clear_run_box": [sx - 0.47, start - 0.45, 0.015, sx + 0.47, end, rise + 2.0],
                    "landing_walk_box": [sx - 0.47, end, rise + 0.015, sx + 0.47, end + 1.55, rise + 2],
                    "allowed_structure_prefix": base + "-stair-",
                    "headroom_to_open_ceiling_m": round(high - rise, 3),
                }
            )
            zone(base + "-stair-lower-approach", [sx - 0.5, start - 0.55, 0.02, sx + 0.5, start, 1.95])
        x0 += width + 0.30
    # Collision checks: every nonwalkable prop/asset must avoid clear
    # reserved corridors. Ignore the intended step solids in their own run.
    obstacles = [(b["id"], b["box"]) for b in blocks if b["obstacle"]] + [
        (c["id"], c["world_box"]) for c in casts
    ]
    conflicts = []
    for z in clearances:
        for key, b in obstacles:
            if _overlap(z["box"], b):
                conflicts.append({"zone": z["id"], "obstacle": key})
    for s in stairs:
        for key, b in obstacles:
            if key.startswith(s["allowed_structure_prefix"]) or key.endswith("-mezzanine-landing"):
                continue
            if _overlap(s["clear_run_box"], b) or _overlap(s["landing_walk_box"], b):
                conflicts.append({"zone": s["id"], "obstacle": key})
    cast_conflicts = []
    for i, c in enumerate(casts):
        for q in casts[i + 1 :]:
            if _overlap(c["world_box"], q["world_box"]):
                cast_conflicts.append([c["id"], q["id"]])
    cast_structure_conflicts = [
        [c["id"], b["id"]]
        for c in casts
        for b in blocks
        if b["obstacle"] and _overlap(c["world_box"], b["box"])
    ]
    if conflicts or cast_conflicts or cast_structure_conflicts:
        raise ValueError(
            f"generated layout has clearance conflicts: {conflicts[:8]} cast clashes: {cast_conflicts[:8]} structural clashes: {cast_structure_conflicts[:8]}"
        )
    estimated_parts = len(blocks) + sum(
        len(ASSETS[c["asset_id"]][c["version"]]["parts"]) for c in casts
    )
    if estimated_parts > max_parts or len(casts) > max_casts:
        raise ValueError(
            f"geometry budget exceeded: {estimated_parts} expanded parts, {len(casts)} casts"
        )
    registry = {
        asset: {
            "version": version,
            "spec_sha256": digest(ASSETS[asset][version]),
            "source": "original procedural built-in collection",
        }
        for asset, version in pins.items()
    }
    plan = {
        "schema_version": 1,
        "units": "m",
        "seed": seed,
        "shops": shops,
        "pins": pins,
        "max_parts": max_parts,
        "max_casts": max_casts,
        "street_length_m": total,
        "registry": registry,
        "blocks": blocks,
        "casts": casts,
        "clearance_zones": clearances,
        "doors": doors,
        "stairs": stairs,
        "buildings": buildings,
        "audit": {
            "reserved_zone_conflicts": conflicts,
            "cast_pair_conflicts": cast_conflicts,
            "cast_structure_conflicts": cast_structure_conflicts,
            "estimated_expanded_parts": estimated_parts,
            "estimated_expanded_vertices": estimated_parts * 8,
            "estimated_expanded_faces": estimated_parts * 6,
            "asset_cast_count": len(casts),
            "scope": "Axis-aligned static envelopes; no rig, dynamic collision or rendered occlusion claims.",
        },
    }
    plan["plan_sha256"] = digest(plan)
    return plan


def verify_plan(plan):
    if not isinstance(plan, dict) or plan.get("schema_version") != 1:
        raise ValueError("unsupported plan")
    expected = make_plan(
        plan["seed"], plan["shops"], plan["pins"], plan["max_parts"], plan["max_casts"]
    )
    if expected != plan:
        raise ValueError("plan changed or asset version/hash mismatch")
    return expected


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--shops", type=int, default=4)
    p.add_argument(
        "--pins-json", default="{}", help='artist-selected version pins, e.g. \'{"lamp":"v2"}\''
    )
    p.add_argument("--max-parts", type=int, default=3500)
    p.add_argument("--max-casts", type=int, default=180)
    args = p.parse_args(argv)
    try:
        print(
            json.dumps(
                make_plan(
                    args.seed, args.shops, json.loads(args.pins_json), args.max_parts, args.max_casts
                ),
                indent=2,
                allow_nan=False,
            )
        )
    except (ValueError, KeyError, TypeError) as exc:
        p.exit(2, f"invalid environment plan: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
