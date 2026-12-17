#!/usr/bin/env python3
"""boq_extract — turn a DXF into traceable structural elements (metres).

Usage:
    python3 -P boq_extract.py <drawing.dxf> --map mapping.json --out elements.json
           [--unit mm|cm|m|ft|in]        override the file's declared unit
           [--storey "Ground floor"]

mapping.json:
{
  "roles": {
    "columns":  ["S-COL"],
    "beams":    ["S-BEAM"],
    "slabs":    ["S-SLAB"],
    "footings": ["S-FND"],
    "openings": ["S-OPEN"]
  }
}

Every element keeps its layer and DXF handle, so any quantity can be traced back
to the exact entity it came from. Geometry only - no assumptions, no AI.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boqlib as G  # noqa: E402

ROLES = ("columns", "beams", "slabs", "footings", "openings")


def _poly_points(e, f: float):
    t = e.dxftype()
    if t == "LWPOLYLINE":
        return [(p[0] * f, p[1] * f) for p in e.get_points("xy")], bool(e.closed)
    if t == "POLYLINE":
        return [(v.dxf.location.x * f, v.dxf.location.y * f) for v in e.vertices], bool(e.is_closed)
    if t == "LINE":
        return [(e.dxf.start.x * f, e.dxf.start.y * f), (e.dxf.end.x * f, e.dxf.end.y * f)], False
    return None, False


def extract(path: str, mapping: dict, unit_override: str | None, storey: str) -> dict:
    try:
        import ezdxf
    except ImportError:
        raise SystemExit("ezdxf is required:  pip3 install ezdxf typing_extensions")
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()

    if unit_override:
        f = G.unit_factor(unit_override)
        unit_info = {"unit": unit_override, "factor_to_m": f, "source": "user override",
                     "confidence": "high"}
    else:
        code = int(doc.header.get("$INSUNITS", 0) or 0)
        try:
            f = G.unit_factor(code)
            unit_info = {"unit": G.INSUNITS[code][0], "factor_to_m": f, "source": "$INSUNITS",
                         "confidence": "high"}
        except ValueError:
            raise SystemExit(
                "the file declares no usable unit - re-run with --unit mm|cm|m after confirming "
                "the scale with the engineer"
            )

    layer_role: dict[str, str] = {}
    for role in ROLES:
        for lname in mapping.get("roles", {}).get(role, []):
            layer_role[lname.upper()] = role

    elements: list[dict] = []
    warnings: list[str] = []
    counters = {r: 0 for r in ROLES}

    for e in msp:
        role = layer_role.get(e.dxf.layer.upper())
        if not role:
            continue
        pts, closed = _poly_points(e, f)
        handle = getattr(e.dxf, "handle", None)
        if pts is None:
            warnings.append(
                f"{e.dxftype()} on layer {e.dxf.layer} (handle {handle}) is not supported "
                f"for role '{role}' and was skipped"
            )
            continue

        if role in ("columns", "footings", "openings", "slabs"):
            if not closed or len(pts) < 3:
                warnings.append(
                    f"open geometry on layer {e.dxf.layer} (handle {handle}) cannot define "
                    f"a '{role}' outline and was skipped"
                )
                continue
            area = G.polygon_area(pts)
            x0, y0, x1, y1 = G.bbox(pts)
            counters[role] += 1
            el = {
                "id": f"{role[:3].upper()}-{counters[role]:03d}",
                "type": role[:-1] if role.endswith("s") else role,
                "storey": storey,
                "polygon": [[round(x, 6), round(y, 6)] for x, y in pts],
                "area_m2": area,
                "bbox_m": [x1 - x0, y1 - y0],
                "centroid_m": list(G.centroid(pts)),
                "source": {"layer": e.dxf.layer, "handle": handle, "space": "model",
                           "entity": e.dxftype()},
                "status": "measured",
            }
            if role in ("columns", "footings"):
                w, d = sorted([x1 - x0, y1 - y0])
                el["section_m"] = [w, d]
                rect_area = (x1 - x0) * (y1 - y0)
                if rect_area > 0 and abs(area - rect_area) / rect_area > 0.02:
                    el["status"] = "estimated"
                    warnings.append(
                        f"{el['id']} is not rectangular; bounding box used - verify "
                        f"(handle {handle})"
                    )
            elements.append(el)

        elif role == "beams":
            segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
            if closed:
                segs.append((pts[-1], pts[0]))
            for p1, p2 in segs:
                ln = G.polyline_length([p1, p2])
                if ln < 1e-6:
                    continue
                counters["beams"] += 1
                elements.append({
                    "id": f"BEA-{counters['beams']:03d}",
                    "type": "beam",
                    "storey": storey,
                    "centreline_m": [list(p1), list(p2)],
                    "length_axis_m": ln,
                    "source": {"layer": e.dxf.layer, "handle": handle, "space": "model",
                               "entity": e.dxftype()},
                    "status": "measured",
                })

    for role in ROLES:
        if counters[role] == 0 and mapping.get("roles", {}).get(role):
            warnings.append(f"no geometry found for mapped role '{role}'")

    return {
        "source_file": {"path": os.path.abspath(path), "name": os.path.basename(path)},
        "units": unit_info,
        "storey": storey,
        "counts": counters,
        "elements": elements,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("drawing")
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--unit")
    ap.add_argument("--storey", default="Level 1")
    a = ap.parse_args()

    mapping = G.read_json(a.map)
    data = extract(os.path.abspath(a.drawing), mapping, a.unit, a.storey)
    G.write_json(a.out, data)
    print(f"written: {a.out}")
    print("counts:", data["counts"])
    for w in data["warnings"]:
        print("WARNING:", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
