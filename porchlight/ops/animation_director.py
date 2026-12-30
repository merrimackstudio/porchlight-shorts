"""Audit shot plans against explicitly supplied, per-frame animation evidence.

This checks measurements, not rendered images or artistic merit. It never renders,
changes an animation, calls a remote service, or authorizes publication.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
STATES = {PASS: 0, WARN: 1, FAIL: 2}
CHECKS = (
    "coverage",
    "collision",
    "contact",
    "foot_plant",
    "limb_integrity",
    "framing",
    "prop_ownership",
    "cut_intent",
    "continuity",
)
MAX_EXAMPLES = 20
VALID_CUTS = {
    "open",
    "continuous",
    "establish",
    "reverse",
    "insert",
    "axis_reestablish",
    "time_jump",
    "scene_change",
}


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _num(x: Any, lo: float | None = None, hi: float | None = None) -> float:
    if (
        type(x) not in (int, float)
        or not math.isfinite(x)
        or (lo is not None and x < lo)
        or (hi is not None and x > hi)
    ):
        raise ValueError(f"Expected finite numeric value in range [{lo},{hi}]")
    return float(x)


def _int(x: Any, minimum: int = 0) -> int:
    if type(x) is not int or x < minimum:
        raise ValueError(f"Expected integer >= {minimum}")
    return x


def _str(x: Any) -> str:
    if not isinstance(x, str) or not x.strip():
        raise ValueError("Expected a nonempty string")
    return x


def _obj(x: Any) -> dict[str, Any]:
    if not isinstance(x, dict):
        raise ValueError("Expected object")
    return x


def _list(x: Any) -> list[Any]:
    if not isinstance(x, list):
        raise ValueError("Expected array")
    return x


def _vec(x: Any, n: int) -> tuple[float, ...]:
    values = _list(x)
    if len(values) != n:
        raise ValueError(f"Expected {n}-component vector")
    return tuple(_num(v) for v in values)


def _pair(a: Any, b: Any) -> tuple[str, str]:
    x, y = _str(a), _str(b)
    if x == y:
        raise ValueError("Collision/contact pair must identify two distinct endpoints")
    return tuple(sorted((x, y)))  # type: ignore[return-value]


def _window(item: dict[str, Any], first: int, last: int) -> tuple[int, int]:
    start = _int(item.get("start", first))
    end = _int(item.get("end", last))
    if not (first <= start <= end <= last):
        raise ValueError("Window outside shot bounds")
    return start, end


def _active(window: tuple[int, int], frame: int) -> bool:
    return window[0] <= frame <= window[1]


def _distance(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return math.dist(a, b)


def _bbox(raw: Any) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = _vec(raw, 4)
    if x2 <= x1 or y2 <= y1:
        raise ValueError("Invalid bounding rectangle")
    return x1, y1, x2, y2


def _area(box: tuple[float, float, float, float]) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _intersection(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


class Results:
    def __init__(self, shots: list[dict[str, Any]]):
        self.shots = {
            s["id"]: {
                k: {
                    "status": PASS,
                    "checks": 0,
                    "missing": 0,
                    "warnings": 0,
                    "failures": 0,
                    "examples": [],
                }
                for k in CHECKS
            }
            for s in shots
        }
        self.plans = {s["id"]: s for s in shots}

    def measure(
        self,
        shot: str,
        name: str,
        *,
        state: str = PASS,
        frame: int | None = None,
        text: str = "",
        missing: bool = False,
        **detail: Any,
    ) -> None:
        row = self.shots[shot][name]
        row["checks"] += 1
        if missing:
            row["missing"] += 1
        if state == WARN:
            row["warnings"] += 1
        elif state == FAIL:
            row["failures"] += 1
        if STATES[state] > STATES[row["status"]]:
            row["status"] = state
        if state != PASS and len(row["examples"]) < MAX_EXAMPLES:
            row["examples"].append({"frame": frame, "severity": state, "message": text, **detail})

    def gap(self, shot: str, name: str, text: str) -> None:
        self.measure(shot, name, state=WARN, text=text, missing=True)

    def finalize(self) -> list[dict[str, Any]]:
        result = []
        for shot, checks in self.shots.items():
            for name, row in checks.items():
                if row["checks"] == 0:
                    self.gap(shot, name, "No explicit evidence/requirement evaluated for this check")
            state = max((r["status"] for r in checks.values()), key=STATES.get)
            total = sum(r["checks"] for r in checks.values())
            missing = sum(r["missing"] for r in checks.values())
            plan = self.plans[shot]
            result.append(
                {
                    "shot_id": shot,
                    "start_frame": plan["start"],
                    "end_frame": plan["end"],
                    "intent": plan.get("intent") if isinstance(plan.get("intent"), str) else None,
                    "cut_intent": plan.get("cut_intent")
                    if isinstance(plan.get("cut_intent"), str)
                    else None,
                    "status": state,
                    "checks": checks,
                    "measurement_count": total,
                    "missing_measurements": missing,
                    "measurement_coverage_fraction": (total - missing) / total if total else 0,
                }
            )
        return result


def _root(frame: dict[str, Any], rig: str) -> tuple[float, ...]:
    return _vec(_obj(_obj(frame.get("rigs"))[rig]).get("root_m"), 3)


def _validate_shots(doc: dict[str, Any]) -> tuple[list[dict[str, Any]], int, int, float]:
    if doc.get("schema") != "plotroar-animation-evidence-v1":
        raise ValueError("Unsupported animation evidence schema")
    fps = _num(doc.get("fps"), 1, 240)
    first = _int(doc.get("first_frame", 1))
    last = _int(doc.get("last_frame"), first)
    if last - first + 1 > 100_000:
        raise ValueError("Frame range exceeds 100,000-frame audit bound")
    shots = [_obj(s) for s in _list(doc.get("shots"))]
    if not shots:
        raise ValueError("At least one shot plan is required")
    ids = set()
    cursor = first
    for shot in shots:
        sid = _str(shot.get("id"))
        if sid in ids:
            raise ValueError("Duplicate shot ID")
        ids.add(sid)
        lo = _int(shot.get("start"))
        hi = _int(shot.get("end"), lo)
        if lo != cursor or hi > last:
            raise ValueError("Shot ranges must be ordered, contiguous, non-overlapping, and exhaustive")
        cursor = hi + 1
    if cursor != last + 1:
        raise ValueError("Shot plan does not cover complete declared range")
    return shots, first, last, fps


def _parse_shot(shot: dict[str, Any]) -> dict[str, Any]:
    """Validate and compile plan arrays into frame-window constraints."""
    lo, hi = shot["start"], shot["end"]
    rigs = {}
    for rig_id, raw in _obj(shot.get("rigs", {})).items():
        rig = _obj(raw)
        bones = []
        feet = []
        plant_windows = []
        for bone in _list(rig.get("bones", [])):
            b = _obj(bone)
            parent, child = _str(b.get("parent")), _str(b.get("child"))
            if parent == child:
                raise ValueError("Bone endpoints must be different")
            bones.append(
                (parent, child, _num(b.get("length_m"), 1e-6), _num(b.get("tolerance_m", 0.015), 0))
            )
        for foot in _list(rig.get("feet", [])):
            feet.append(_str(foot))
        for raw_window in _list(rig.get("plant_windows", [])):
            w = _obj(raw_window)
            foot = _str(w.get("foot"))
            if foot not in feet:
                raise ValueError("Plant window must refer to a declared foot")
            plant_windows.append((_window(w, lo, hi), foot, _str(w.get("support"))))
        rigs[_str(rig_id)] = {
            "bones": bones,
            "feet": feet,
            "plant_windows": plant_windows,
            "foot_slip_m": _num(rig.get("foot_slip_m", 0.025), 0),
            "foot_support_gap_m": _num(rig.get("foot_support_gap_m", 0.015), 0),
            "root_speed_mps": _num(rig.get("root_speed_mps", 8.0), 0),
            "joint_speed_mps": _num(rig.get("joint_speed_mps", 8.0), 0),
        }
    allowances = []
    for raw in _list(shot.get("collision_allowances", [])):
        item = _obj(raw)
        allowances.append(
            (
                _window(item, lo, hi),
                _pair(item.get("a"), item.get("b")),
                _num(item.get("max_depth_m"), 0),
                _str(item.get("reason")),
            )
        )
    required_contacts = []
    for raw in _list(shot.get("required_contacts", [])):
        item = _obj(raw)
        required_contacts.append(
            (_window(item, lo, hi), _pair(item.get("a"), item.get("b")), _num(item.get("max_gap_m"), 0))
        )
    subjects = []
    for raw in _list(shot.get("subjects", [])):
        item = _obj(raw)
        region = _bbox(item.get("safe_zone", [0.02, 0.02, 0.98, 0.98]))
        if any(v < 0 or v > 1 for v in region):
            raise ValueError("Subject safe zone must lie within normalized canvas")
        min_area = _num(item.get("min_screen_area", 0.01), 0, 1)
        max_area = _num(item.get("max_screen_area", 1), min_area, 1)
        subjects.append(
            (
                _window(item, lo, hi),
                _str(item.get("id")),
                region,
                _num(item.get("min_visible_fraction", 0.80), 0, 1),
                _num(item.get("min_in_zone_fraction", 0.85), 0, 1),
                min_area,
                max_area,
            )
        )
    ownership = []
    for raw in _list(shot.get("ownership_plan", [])):
        item = _obj(raw)
        holder = item.get("holder")
        if holder is not None:
            _str(holder)
        contact = item.get("contact_endpoint")
        if contact is not None:
            _str(contact)
        prop = _str(item.get("prop"))
        window = _window(item, lo, hi)
        if any(p == prop and max(w[0], window[0]) <= min(w[1], window[1]) for w, p, *_ in ownership):
            raise ValueError(f"Overlapping ownership requirements for {prop}")
        if holder is not None and contact is None:
            raise ValueError(f"Held prop {prop} requires a contact endpoint")
        if holder is not None and holder != contact:
            raise ValueError(f"Held prop {prop} contact endpoint must match holder endpoint")
        ownership.append((window, prop, holder, contact, _num(item.get("max_gap_m", 0.03), 0)))
    transfers = []
    for raw in _list(shot.get("transfers", [])):
        item = _obj(raw)
        if "from" not in item or "to" not in item:
            raise ValueError("Ownership transfer requires explicit from and to")
        a, b = item["from"], item["to"]
        for owner in (a, b):
            if owner is not None:
                _str(owner)
        if a == b:
            raise ValueError("Transfer must change owner")
        transfers.append(
            (_window(item, lo, hi), _str(item.get("prop")), a, b, _str(item.get("reason")))
        )
    return {
        "rigs": rigs,
        "allowances": allowances,
        "required_contacts": required_contacts,
        "subjects": subjects,
        "ownership": ownership,
        "transfers": transfers,
        "collision_scope": shot.get("collision_scope"),
        "continuity_max_root_m": _num(shot.get("continuity_max_root_m", 0.25), 0),
    }


def _check_collision(
    results: Results, sid: str, frame: int, row: dict[str, Any], plan: dict[str, Any]
) -> None:
    if (
        row.get("collision_evaluated") is not True
        or not isinstance(plan.get("collision_scope"), str)
        or not plan["collision_scope"].strip()
    ):
        results.measure(
            sid,
            "collision",
            state=FAIL,
            frame=frame,
            missing=True,
            text="Missing explicit collision measurement or declared scope",
        )
        return
    entries = _list(row.get("collisions"))
    results.measure(sid, "collision", frame=frame)
    for item in entries:
        item = _obj(item)
        pair = _pair(item.get("a"), item.get("b"))
        depth = _num(item.get("depth_m"), 0)
        permitted = [a for a in plan["allowances"] if _active(a[0], frame) and a[1] == pair]
        # All overlapping allowances must accept measured depth, not just one.
        if not permitted or depth > min(a[2] for a in permitted):
            results.measure(
                sid,
                "collision",
                state=FAIL,
                frame=frame,
                text="Unapproved or excessive measured penetration",
                pair=list(pair),
                depth_m=depth,
            )


def _contacts(
    results: Results, sid: str, frame: int, row: dict[str, Any], plan: dict[str, Any]
) -> dict[tuple[str, str], float]:
    contacts = {}
    required = [c for c in plan["required_contacts"] if _active(c[0], frame)]
    if row.get("contacts_evaluated") is not True:
        results.measure(
            sid,
            "contact",
            state=FAIL if required else WARN,
            frame=frame,
            missing=True,
            text="No explicit contact measurement for frame",
        )
        return contacts
    for raw in _list(row.get("contacts")):
        item = _obj(raw)
        pair = _pair(item.get("a"), item.get("b"))
        gap = _num(item.get("gap_m"), 0)
        if pair in contacts:
            raise ValueError("Duplicate contact pair in frame")
        contacts[pair] = gap
    results.measure(sid, "contact", frame=frame)
    for _, pair, tolerance in required:
        gap = contacts.get(pair)
        if gap is None:
            results.measure(
                sid,
                "contact",
                state=FAIL,
                frame=frame,
                missing=True,
                text="Required contact absent",
                pair=list(pair),
            )
        elif gap > tolerance:
            results.measure(
                sid,
                "contact",
                state=FAIL,
                frame=frame,
                text="Required contact gap too large",
                pair=list(pair),
                gap_m=gap,
                limit_m=tolerance,
            )
        else:
            results.measure(sid, "contact", frame=frame)
    return contacts


def _rigs(
    results: Results,
    sid: str,
    frame: int,
    row: dict[str, Any],
    previous: dict[str, Any] | None,
    plan: dict[str, Any],
    plants: dict[tuple[str, str], tuple[str, tuple[float, ...]]],
    fps: float,
) -> None:
    raw = _obj(row.get("rigs", {}))
    prev_rigs = _obj(previous.get("rigs", {})) if previous else {}
    for rig_id, contract in plan["rigs"].items():
        rig = raw.get(rig_id)
        if not isinstance(rig, dict):
            for check in ("limb_integrity", "foot_plant"):
                results.measure(
                    sid,
                    check,
                    state=FAIL,
                    frame=frame,
                    missing=True,
                    text="Expected rig evidence absent",
                    rig=rig_id,
                )
            for key in list(plants):
                if key[0] == rig_id:
                    plants.pop(key)
            continue
        joints = _obj(rig.get("joints_m", {}))
        old = prev_rigs.get(rig_id, {})
        old_joints = _obj(old.get("joints_m", {})) if isinstance(old, dict) else {}
        try:
            root = _vec(rig.get("root_m"), 3)
            results.measure(sid, "limb_integrity", frame=frame)
            if isinstance(old, dict) and "root_m" in old:
                speed = _distance(root, _vec(old["root_m"], 3)) * fps
                results.measure(
                    sid,
                    "limb_integrity",
                    state=FAIL if speed > contract["root_speed_mps"] else PASS,
                    frame=frame,
                    text="Rig root motion exceeds declared speed limit",
                    rig=rig_id,
                    speed_mps=speed,
                )
        except ValueError:
            results.measure(
                sid,
                "limb_integrity",
                state=FAIL,
                frame=frame,
                missing=True,
                text="Rig root position unavailable",
                rig=rig_id,
            )
        for parent, child, length, tol in contract["bones"]:
            if parent not in joints or child not in joints:
                results.measure(
                    sid,
                    "limb_integrity",
                    state=FAIL,
                    frame=frame,
                    missing=True,
                    text="Expected limb joint absent",
                    rig=rig_id,
                    bone=[parent, child],
                )
                continue
            p, c = _vec(joints[parent], 3), _vec(joints[child], 3)
            actual = _distance(p, c)
            results.measure(
                sid,
                "limb_integrity",
                state=FAIL if abs(actual - length) > tol else PASS,
                frame=frame,
                text="Measured bone length outside tolerance",
                rig=rig_id,
                bone=[parent, child],
                length_m=actual,
                expected_m=length,
                tolerance_m=tol,
            )
            # Relative joint displacement avoids treating root translation as a limb stretch.
            if parent in old_joints and child in old_joints:
                op, oc = _vec(old_joints[parent], 3), _vec(old_joints[child], 3)
                rel = tuple(c[i] - p[i] for i in range(3))
                old_rel = tuple(oc[i] - op[i] for i in range(3))
                speed = _distance(rel, old_rel) * fps
                results.measure(
                    sid,
                    "limb_integrity",
                    state=WARN if speed > contract["joint_speed_mps"] else PASS,
                    frame=frame,
                    text="Abrupt relative limb displacement; inspect fast action",
                    rig=rig_id,
                    bone=[parent, child],
                    speed_mps=speed,
                )
        feet = _obj(rig.get("feet", {}))
        for foot in contract["feet"]:
            key = (rig_id, foot)
            value = feet.get(foot)
            if not isinstance(value, dict) or type(value.get("planted")) is not bool:
                results.measure(
                    sid,
                    "foot_plant",
                    state=FAIL,
                    frame=frame,
                    missing=True,
                    text="Expected foot evidence absent",
                    rig=rig_id,
                    foot=foot,
                )
                plants.pop(key, None)
                continue
            expected_supports = {
                support
                for window, f, support in contract["plant_windows"]
                if f == foot and _active(window, frame)
            }
            if expected_supports and (
                not value["planted"] or expected_supports != {value.get("support")}
            ):
                results.measure(
                    sid,
                    "foot_plant",
                    state=FAIL,
                    frame=frame,
                    text="Planted-foot state/support disagrees with authored plant window",
                    rig=rig_id,
                    foot=foot,
                    expected_supports=sorted(expected_supports),
                )
            if value["planted"]:
                support = _str(value.get("support"))
                local = _vec(value.get("support_local_m"), 3)
                gap = value.get("support_gap_m")
                if gap is None:
                    results.measure(
                        sid,
                        "foot_plant",
                        state=FAIL,
                        frame=frame,
                        missing=True,
                        text="Planted foot surface gap unavailable",
                        rig=rig_id,
                        foot=foot,
                    )
                else:
                    gap = _num(gap, 0)
                    results.measure(
                        sid,
                        "foot_plant",
                        state=FAIL if gap > contract["foot_support_gap_m"] else PASS,
                        frame=frame,
                        text="Planted foot floats above support",
                        rig=rig_id,
                        foot=foot,
                        gap_m=gap,
                    )
                previous_plant = plants.get(key)
                if previous_plant is None:
                    plants[key] = (support, local)
                    results.measure(sid, "foot_plant", frame=frame)
                elif support != previous_plant[0]:
                    results.measure(
                        sid,
                        "foot_plant",
                        state=FAIL,
                        frame=frame,
                        text="Planted support changed without a lift",
                        rig=rig_id,
                        foot=foot,
                    )
                    plants[key] = (support, local)
                else:
                    drift = _distance(local, previous_plant[1])
                    results.measure(
                        sid,
                        "foot_plant",
                        state=FAIL if drift > contract["foot_slip_m"] else PASS,
                        frame=frame,
                        text="Cumulative planted-foot slip",
                        rig=rig_id,
                        foot=foot,
                        drift_m=drift,
                        limit_m=contract["foot_slip_m"],
                    )
            else:
                results.measure(sid, "foot_plant", frame=frame)
                plants.pop(key, None)


def _framing(results: Results, sid: str, frame: int, row: dict[str, Any], plan: dict[str, Any]) -> None:
    evidence = _obj(row.get("subject_boxes", {}))
    for window, subject, region, minvis, minzone, minarea, maxarea in plan["subjects"]:
        if not _active(window, frame):
            continue
        if subject not in evidence:
            results.measure(
                sid,
                "framing",
                state=FAIL,
                frame=frame,
                missing=True,
                text="Expected subject framing absent",
                subject=subject,
            )
            continue
        item = _obj(evidence[subject])
        box = _bbox(item.get("bbox"))
        visible = _num(item.get("visible_fraction"), 0, 1)
        zone_fraction = _intersection(box, region) / _area(box)
        screen_area = _intersection(box, (0, 0, 1, 1))
        ok = visible >= minvis and zone_fraction >= minzone and minarea <= screen_area <= maxarea
        results.measure(
            sid,
            "framing",
            state=PASS if ok else FAIL,
            frame=frame,
            text="Subject visibility, safe-zone coverage or screen area outside shot plan",
            subject=subject,
            visible_fraction=visible,
            in_zone_fraction=zone_fraction,
            screen_area=screen_area,
        )


def _camera(results: Results, sid: str, frame: int, row: dict[str, Any], shot: dict[str, Any]) -> None:
    expected = shot.get("camera_id")
    camera = row.get("camera")
    if not isinstance(expected, str) or not expected.strip():
        results.measure(
            sid, "framing", state=WARN, frame=frame, missing=True, text="Shot camera ID not declared"
        )
        return
    if not isinstance(camera, dict):
        results.measure(
            sid,
            "framing",
            state=FAIL,
            frame=frame,
            missing=True,
            text="Expected evaluated camera evidence absent",
        )
        return
    if (
        not isinstance(camera.get("id"), str)
        or not isinstance(camera.get("axis_id"), str)
        or type(camera.get("side")) is not int
    ):
        results.measure(
            sid,
            "framing",
            state=FAIL,
            frame=frame,
            missing=True,
            text="Evaluated camera identity/axis/side incomplete",
        )
        return
    equal = (
        camera["id"] == expected
        and camera["axis_id"] == shot.get("axis_id")
        and camera["side"] == shot.get("camera_side")
    )
    results.measure(
        sid,
        "framing",
        state=PASS if equal else FAIL,
        frame=frame,
        text="Evaluated camera or action-axis side disagrees with shot plan",
        expected_camera=expected,
        actual_camera=camera["id"],
        actual_side=camera["side"],
    )


def _ownership(
    results: Results,
    sid: str,
    frame: int,
    row: dict[str, Any],
    previous: dict[str, Any] | None,
    plan: dict[str, Any],
    contacts: dict[tuple[str, str], float],
    seen_transfers: set[int],
) -> None:
    props = _obj(row.get("prop_owners", {}))
    prev = _obj(previous.get("prop_owners", {})) if previous else {}
    planned = {prop for _, prop, *_ in plan["ownership"]}
    for window, prop, owner, endpoint, tol in plan["ownership"]:
        if not _active(window, frame):
            continue
        if prop not in props:
            results.measure(
                sid,
                "prop_ownership",
                state=FAIL,
                frame=frame,
                missing=True,
                text="Expected prop ownership absent",
                prop=prop,
            )
            continue
        actual = props[prop]
        if actual is not None:
            _str(actual)
        results.measure(
            sid,
            "prop_ownership",
            state=PASS if actual == owner else FAIL,
            frame=frame,
            text="Prop holder disagrees with shot plan",
            prop=prop,
            expected=owner,
            actual=actual,
        )
        if endpoint is not None:
            pair = _pair(prop, endpoint)
            gap = contacts.get(pair)
            results.measure(
                sid,
                "prop_ownership",
                state=PASS if gap is not None and gap <= tol else FAIL,
                frame=frame,
                missing=gap is None,
                text="Expected physical prop contact absent or excessive gap",
                prop=prop,
                endpoint=endpoint,
                gap_m=gap,
                limit_m=tol,
            )
    for prop in planned.intersection(props, prev):
        if props[prop] == prev[prop]:
            continue
        matches = [
            i
            for i, (w, p, old, new, _) in enumerate(plan["transfers"])
            if _active(w, frame) and p == prop and old == prev[prop] and new == props[prop]
        ]
        matching_ownership = [
            (endpoint, tol)
            for window, p, owner, endpoint, tol in plan["ownership"]
            if _active(window, frame) and p == prop and owner == props[prop]
        ]
        if not matching_ownership:
            matches = []
        if not matches:
            results.measure(
                sid,
                "prop_ownership",
                state=FAIL,
                frame=frame,
                text="Undeclared owner change",
                prop=prop,
                previous=prev[prop],
                current=props[prop],
            )
        else:
            seen_transfers.update(matches)
            results.measure(sid, "prop_ownership", frame=frame)


def _cut(
    results: Results,
    sid: str,
    shot: dict[str, Any],
    prior: dict[str, Any] | None,
    frames: dict[int, dict[str, Any]],
    plan: dict[str, Any],
) -> None:
    frame = shot["start"]
    intent = shot.get("intent")
    cut = shot.get("cut_intent")
    reason = shot.get("cut_reason")
    if (
        not isinstance(intent, str)
        or not intent.strip()
        or cut not in VALID_CUTS
        or not isinstance(reason, str)
        or not reason.strip()
    ):
        results.measure(
            sid,
            "cut_intent",
            state=FAIL,
            frame=frame,
            missing=True,
            text="Shot intent, enumerated cut intent and rationale are required",
        )
    elif (prior is None) != (cut == "open"):
        results.measure(
            sid,
            "cut_intent",
            state=FAIL,
            frame=frame,
            text="Only the first shot can use open cut intent",
        )
    else:
        results.measure(sid, "cut_intent", frame=frame)
    scene = shot.get("scene")
    axis = shot.get("axis_id")
    side = shot.get("camera_side")
    if (
        not isinstance(scene, str)
        or not scene.strip()
        or not isinstance(axis, str)
        or not axis.strip()
        or type(side) is not int
        or side not in (-1, 0, 1)
    ):
        results.measure(
            sid,
            "continuity",
            state=WARN,
            frame=frame,
            missing=True,
            text="Scene, axis ID or explicit camera side unavailable",
        )
    if prior is None:
        if (
            isinstance(scene, str)
            and scene.strip()
            and isinstance(axis, str)
            and axis.strip()
            and type(side) is int
            and side in (-1, 0, 1)
        ):
            results.measure(sid, "continuity", frame=frame)
        return
    if shot.get("scene") != prior.get("scene") and cut not in ("scene_change", "time_jump"):
        results.measure(
            sid,
            "continuity",
            state=FAIL,
            frame=frame,
            text="Scene changed without a matching cut intent",
        )
    if shot.get("scene") == prior.get("scene") and cut == "scene_change":
        results.measure(
            sid,
            "continuity",
            state=FAIL,
            frame=frame,
            text="Scene-change cut declared but scene ID unchanged",
        )
    if (
        scene == prior.get("scene")
        and isinstance(axis, str)
        and isinstance(prior.get("axis_id"), str)
        and axis != prior["axis_id"]
        and cut not in ("axis_reestablish", "establish", "time_jump")
    ):
        results.measure(
            sid,
            "continuity",
            state=FAIL,
            frame=frame,
            text="Action axis changed without establishing or temporal cut",
        )
    # Reverse dialogue angle should remain on the same side of the action axis.
    if (
        scene == prior.get("scene")
        and axis == prior.get("axis_id")
        and side in (-1, 1)
        and prior.get("camera_side") in (-1, 1)
    ):
        if side != prior["camera_side"] and cut not in (
            "axis_reestablish",
            "time_jump",
            "scene_change",
        ):
            results.measure(
                sid,
                "continuity",
                state=FAIL,
                frame=frame,
                text="Camera crossed action axis without declared re-establishing cut",
            )
        else:
            results.measure(sid, "continuity", frame=frame)
    if cut in ("scene_change", "time_jump"):
        results.measure(sid, "continuity", frame=frame)
        return
    before = frames.get(prior["end"])
    after = frames.get(frame)
    if before is None or after is None:
        results.measure(
            sid,
            "continuity",
            state=FAIL,
            frame=frame,
            missing=True,
            text="Missing neighboring cut frames",
        )
        return
    shared = set(plan["rigs"]).intersection(_obj(prior.get("rigs", {})))
    for rig in shared:
        try:
            gap = _distance(_root(before, rig), _root(after, rig))
        except (KeyError, ValueError, TypeError):
            results.measure(
                sid,
                "continuity",
                state=FAIL,
                frame=frame,
                missing=True,
                text="Shared rig root position absent at cut",
                rig=rig,
            )
            continue
        results.measure(
            sid,
            "continuity",
            state=PASS if gap <= plan["continuity_max_root_m"] else FAIL,
            frame=frame,
            text="Unexplained root-position jump across continuous cut",
            rig=rig,
            displacement_m=gap,
        )
    # A prop retained in both adjacent plans may not teleport between holders.
    old_props = _obj(before.get("prop_owners", {}))
    new_props = _obj(after.get("prop_owners", {}))
    for prop in set(old_props).intersection(new_props):
        if old_props[prop] != new_props[prop] and not any(
            _active(w, frame) and p == prop and a == old_props[prop] and b == new_props[prop]
            for w, p, a, b, _ in plan["transfers"]
        ):
            results.measure(
                sid,
                "continuity",
                state=FAIL,
                frame=frame,
                text="Undeclared prop owner change across continuous cut",
                prop=prop,
            )


def audit(evidence: dict[str, Any]) -> dict[str, Any]:
    """Audit explicit local measurements and plan; return FAIL on malformed evidence."""
    result = {
        "schema": "plotroar-animation-director-v1",
        "status": FAIL,
        "release_authorized": False,
        "artistic_approval": False,
        "shot_reports": [],
        "errors": [],
        "warnings": [],
        "provenance": {},
        "limitations": [
            "Measurements supplied by producer; no independent Blender or visual analysis performed.",
            "Collision scope is declared and may exclude untested geometry or containment.",
            "Projected framing rectangles and visibility estimates do not establish artistic quality.",
            "Rig joint continuity does not verify mesh seams, skinning, or lip-sync.",
        ],
    }
    try:
        doc = _obj(evidence)
        shots, first, last, fps = _validate_shots(doc)
        results = Results(shots)
        frames = {}
        for raw in _list(doc.get("frames")):
            frame = _obj(raw)
            n = _int(frame.get("frame"))
            if not first <= n <= last or n in frames:
                raise ValueError("Duplicate or out-of-range frame evidence")
            frames[n] = frame
        result["provenance"] = {
            "exporter": doc.get("exporter") if isinstance(doc.get("exporter"), str) else None,
            "source_sha256": doc.get("source_sha256")
            if isinstance(doc.get("source_sha256"), str)
            else None,
            "fps": fps,
            "declared_first_frame": first,
            "declared_last_frame": last,
            "supplied_frame_count": len(frames),
            "declared_frame_count": last - first + 1,
        }
        if not isinstance(doc.get("exporter"), str) or not doc["exporter"].strip():
            result["warnings"].append("Exporter identity/version absent")
        source = doc.get("source_sha256")
        if (
            not isinstance(source, str)
            or len(source) != 64
            or any(c not in "0123456789abcdef" for c in source)
        ):
            result["warnings"].append(
                "Source SHA-256 absent/invalid; not bound to known source artifact"
            )
        previous_shot = None
        plants = {}
        valid_frames = 0
        for shot in shots:
            sid = shot["id"]
            plan = _parse_shot(shot)
            previous = None
            seen_transfers = set()
            if (
                previous_shot
                and shot.get("cut_intent") not in ("scene_change", "time_jump")
                and shot.get("scene") == previous_shot.get("scene")
            ):
                previous = frames.get(previous_shot["end"])
                for key in list(plants):
                    if key[0] not in plan["rigs"] or key[1] not in plan["rigs"][key[0]]["feet"]:
                        plants.pop(key)
            else:
                plants.clear()
            _cut(results, sid, shot, previous_shot, frames, plan)
            if not plan["subjects"]:
                results.gap(sid, "framing", "No subject framing plan")
            if not any(r["bones"] for r in plan["rigs"].values()):
                results.gap(sid, "limb_integrity", "No declared rig bones to verify")
            if not any(r["feet"] for r in plan["rigs"].values()):
                results.gap(sid, "foot_plant", "No declared foot plants to verify")
            elif not any(r["plant_windows"] for r in plan["rigs"].values()):
                results.gap(
                    sid,
                    "foot_plant",
                    "No authored plant windows; exporter-supplied planted flags alone cannot verify intended foot contacts",
                )
            if not plan["ownership"]:
                results.gap(sid, "prop_ownership", "No prop ownership or contact plan")
            if not plan["required_contacts"] and not plan["ownership"]:
                results.gap(sid, "contact", "No declared required physical contacts")
            for n in range(shot["start"], shot["end"] + 1):
                row = frames.get(n)
                if row is None:
                    results.measure(
                        sid, "coverage", state=FAIL, frame=n, missing=True, text="Frame evidence absent"
                    )
                    previous = None
                    plants.clear()
                    continue
                if row.get("shot_id") != sid:
                    results.measure(
                        sid, "coverage", state=FAIL, frame=n, text="Frame shot ID does not match plan"
                    )
                    previous = None
                    plants.clear()
                    continue
                results.measure(sid, "coverage", frame=n)
                valid_frames += 1
                _check_collision(results, sid, n, row, plan)
                contacts = _contacts(results, sid, n, row, plan)
                _rigs(results, sid, n, row, previous, plan, plants, fps)
                _camera(results, sid, n, row, shot)
                _framing(results, sid, n, row, plan)
                # Cross-shot transfer evidence can be checked against previous adjacent cut frame.
                prev_owner = previous
                if (
                    n == shot["start"]
                    and previous_shot
                    and shot.get("cut_intent") not in ("scene_change", "time_jump")
                ):
                    prev_owner = frames.get(previous_shot["end"])
                _ownership(results, sid, n, row, prev_owner, plan, contacts, seen_transfers)
                previous = row
            for i, (window, prop, _, _, _) in enumerate(plan["transfers"]):
                if i not in seen_transfers:
                    results.measure(
                        sid,
                        "prop_ownership",
                        state=FAIL,
                        frame=window[0],
                        missing=True,
                        text="Declared transfer not observed",
                        prop=prop,
                    )
            previous_shot = shot
        result["shot_reports"] = results.finalize()
        result["frame_coverage_fraction"] = valid_frames / (last - first + 1)
        overall = max((s["status"] for s in result["shot_reports"]), key=STATES.get)
        result["status"] = max((overall, WARN if result["warnings"] else PASS), key=STATES.get)
    except (ValueError, TypeError, KeyError, IndexError, OverflowError) as e:
        result["errors"].append(str(e))
        result["status"] = FAIL
    return result


def audit_file(input_path: str | Path, *, source_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(input_path)
    try:
        # Cap size before loading; a 100k-frame document can be split by episode.
        if not path.is_file() or not 0 < path.stat().st_size <= 250_000_000:
            raise ValueError("Evidence absent, empty, or exceeds 250 MB bound")
        evidence = json.loads(path.read_text(encoding="utf-8-sig"))
        result = audit(evidence)
        result["provenance"]["evidence_sha256"] = file_hash(path)
        if source_path is not None:
            source = Path(source_path)
            if not source.is_file() or file_hash(source) != _obj(evidence).get("source_sha256"):
                result["errors"].append("Supplied source absent or SHA-256 mismatch")
                result["status"] = FAIL
                result["provenance"]["source_verified"] = False
            else:
                result["provenance"]["source_verified"] = True
        else:
            result["provenance"]["source_verified"] = False
            result["warnings"].append(
                "Source file not supplied; declared hash not independently verified"
            )
            if result["status"] == PASS:
                result["status"] = WARN
        return result
    except (OSError, ValueError, TypeError) as error:
        result = audit({})
        result["errors"] = [str(error)]
        return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence", help="Local per-frame shot evidence JSON")
    p.add_argument(
        "--source", help="Exact original animation source to verify against declared SHA-256"
    )
    p.add_argument("--output", type=Path, help="Also save report JSON to a local file")
    p.add_argument("--fail-on-warn", action="store_true")
    args = p.parse_args(argv)
    report = audit_file(args.evidence, source_path=args.source)
    output = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    print(output, end="")
    return 1 if report["status"] == FAIL or (args.fail_on_warn and report["status"] == WARN) else 0


if __name__ == "__main__":
    raise SystemExit(main())
