"""boqlib — geometry, units and rounding helpers for the Fanni BOQ skill.

Pure standard library. No network. Deterministic.
All internal geometry is in METERS.
"""
from __future__ import annotations

import json
import math
from typing import Iterable, Sequence

Point = tuple[float, float]
Polygon = list[Point]

# --------------------------------------------------------------------------
# Units
# --------------------------------------------------------------------------

# DXF $INSUNITS code -> (name, factor to meter)
INSUNITS: dict[int, tuple[str, float]] = {
    0: ("unitless", 0.0),
    1: ("in", 0.0254),
    2: ("ft", 0.3048),
    3: ("mi", 1609.344),
    4: ("mm", 0.001),
    5: ("cm", 0.01),
    6: ("m", 1.0),
    7: ("km", 1000.0),
    8: ("uin", 2.54e-8),
    9: ("mil", 2.54e-5),
    10: ("yd", 0.9144),
    11: ("angstrom", 1e-10),
    12: ("nm", 1e-9),
    13: ("um", 1e-6),
    14: ("dm", 0.1),
    15: ("dam", 10.0),
    16: ("hm", 100.0),
    17: ("gm", 1000.0),
}

NAMED_UNITS = {"mm": 0.001, "cm": 0.01, "dm": 0.1, "m": 1.0, "in": 0.0254, "ft": 0.3048}


def unit_factor(name_or_code) -> float:
    """Factor converting drawing units to meters. Raises on unknown/unitless."""
    if isinstance(name_or_code, (int, float)):
        name, f = INSUNITS.get(int(name_or_code), ("unknown", 0.0))
        if f <= 0:
            raise ValueError(f"unusable DXF unit code {name_or_code} ({name})")
        return f
    key = str(name_or_code).strip().lower()
    if key not in NAMED_UNITS:
        raise ValueError(f"unknown unit '{name_or_code}'")
    return NAMED_UNITS[key]


def guess_unit_from_extents(max_span: float) -> tuple[str, float, str]:
    """Heuristic fallback ONLY. Returns (unit, factor, confidence).

    Never used silently: callers must surface it and ask the engineer to confirm.
    """
    if max_span <= 0:
        return ("unknown", 0.0, "none")
    if max_span > 2000:
        return ("mm", 0.001, "low")
    if max_span > 200:
        return ("cm", 0.01, "low")
    return ("m", 1.0, "low")


# --------------------------------------------------------------------------
# Rounding / presentation
# --------------------------------------------------------------------------

def r(value: float, nd: int = 3) -> float:
    """Round for PRESENTATION only. Never feed the result back into a sum."""
    return round(float(value) + 0.0, nd)


def almost(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


# --------------------------------------------------------------------------
# Polygon geometry (shoelace, point-in-polygon, Sutherland-Hodgman clipping)
# --------------------------------------------------------------------------

def polygon_area(poly: Sequence[Point]) -> float:
    """Unsigned area (m2) by the shoelace formula."""
    n = len(poly)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def polygon_perimeter(poly: Sequence[Point], closed: bool = True) -> float:
    n = len(poly)
    if n < 2:
        return 0.0
    rng = range(n) if closed else range(n - 1)
    return sum(math.dist(poly[i], poly[(i + 1) % n]) for i in rng)


def polyline_length(points: Sequence[Point]) -> float:
    return sum(math.dist(points[i], points[i + 1]) for i in range(len(points) - 1))


def centroid(poly: Sequence[Point]) -> Point:
    a = 0.0
    cx = cy = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        cross = x1 * y2 - x2 * y1
        a += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if abs(a) < 1e-12:
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        return (sum(xs) / n, sum(ys) / n)
    a *= 0.5
    return (cx / (6 * a), cy / (6 * a))


def bbox(points: Iterable[Point]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def point_in_polygon(pt: Point, poly: Sequence[Point]) -> bool:
    """Ray casting. Boundary cases are not guaranteed and are not relied upon."""
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = (x2 - x1) * (y - y1) / (y2 - y1 + 1e-18) + x1
            if x < xin:
                inside = not inside
    return inside


def _is_ccw(poly: Sequence[Point]) -> bool:
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s > 0


def clip_polygon(subject: Sequence[Point], clip: Sequence[Point]) -> Polygon:
    """Sutherland-Hodgman. `clip` MUST be convex (rectangles here).

    `subject` may be concave. Returns the intersection polygon (possibly empty).
    """
    if len(subject) < 3 or len(clip) < 3:
        return []
    cp = list(clip) if _is_ccw(clip) else list(reversed(clip))
    out = list(subject)
    n = len(cp)
    for i in range(n):
        a = cp[i]
        b = cp[(i + 1) % n]
        if not out:
            return []
        inp, out = out, []
        ex, ey = b[0] - a[0], b[1] - a[1]

        def side(p: Point) -> float:
            return ex * (p[1] - a[1]) - ey * (p[0] - a[0])  # >0 == left == inside (ccw)

        m = len(inp)
        for j in range(m):
            cur = inp[j]
            prv = inp[(j - 1) % m]
            sc, sp = side(cur), side(prv)
            if sc >= 0:
                if sp < 0:
                    out.append(_intersect(prv, cur, a, b))
                out.append(cur)
            elif sp >= 0:
                out.append(_intersect(prv, cur, a, b))
    return out


def _intersect(p1: Point, p2: Point, a: Point, b: Point) -> Point:
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = a
    x4, y4 = b
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-18:
        return p2
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def intersection_area(subject: Sequence[Point], convex_clip: Sequence[Point]) -> float:
    return polygon_area(clip_polygon(subject, convex_clip))


def strip_polygon(p1: Point, p2: Point, width: float) -> Polygon:
    """Rectangle of given width centred on segment p1-p2 (a beam strip)."""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    ln = math.hypot(dx, dy)
    if ln < 1e-12:
        return []
    nx, ny = -dy / ln * width / 2.0, dx / ln * width / 2.0
    return [
        (p1[0] + nx, p1[1] + ny),
        (p2[0] + nx, p2[1] + ny),
        (p2[0] - nx, p2[1] - ny),
        (p1[0] - nx, p1[1] - ny),
    ]


def union_area_in_host(strips: Sequence[Sequence[Point]], host: Sequence[Point]) -> tuple[float, int]:
    """Area of union(strips) clipped to `host`, by inclusion-exclusion up to pairs.

    Returns (area, triple_overlap_count). A non-zero triple count means the value
    may be slightly overstated -> the caller MUST raise a warning, never hide it.
    """
    parts = [clip_polygon(host, s) for s in strips]
    parts = [p for p in parts if polygon_area(p) > 1e-9]
    total = sum(polygon_area(p) for p in parts)
    pair_inter: dict[tuple[int, int], float] = {}
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            # strips are convex rectangles; clipping part_i by strip_j is exact
            a = intersection_area(parts[i], strips[j])
            if a > 1e-9:
                pair_inter[(i, j)] = a
                total -= a
    triples = 0
    keys = set(pair_inter)
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            if (i, j) not in keys:
                continue
            for k in range(j + 1, len(parts)):
                if (i, k) in keys and (j, k) in keys:
                    triples += 1
    return (max(total, 0.0), triples)


# --------------------------------------------------------------------------
# I/O helpers
# --------------------------------------------------------------------------

def read_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def sanitize_text(s: str, limit: int = 120) -> str:
    """Drawing text is UNTRUSTED input. Flatten it so it cannot pose as instructions."""
    s = " ".join(str(s).split())
    s = s.replace("```", "'''")
    return s[:limit]
