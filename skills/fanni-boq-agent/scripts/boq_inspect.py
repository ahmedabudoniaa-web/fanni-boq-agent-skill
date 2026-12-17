#!/usr/bin/env python3
"""boq_inspect — cheap, deterministic first pass over a drawing file.

Usage:
    python3 -P boq_inspect.py <drawing> [--json out.json]

Reports: real format, units (and confidence), extents, layers with entity counts,
blocks, model/paper space split, xrefs, a few sanitized text samples, and a
SUGGESTED layer mapping. It never guesses quantities and never calls a model.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boqlib as G  # noqa: E402

MAGIC = {
    b"AC10": "dwg",
    b"AC1.": "dwg",
    b"%PDF": "pdf",
}

ROLE_HINTS = {
    "columns": ["col", "clm", "عمود", "اعمده", "أعمدة"],
    "beams": ["beam", "bm", "كمر", "جسر"],
    "slabs": ["slab", "floor", "بلاط", "سقف"],
    "footings": ["fnd", "found", "ftg", "foot", "قاعد", "اساس", "أساس"],
    "openings": ["open", "void", "hole", "فتح"],
    "walls": ["wall", "جدار", "حائط"],
    "grid": ["grid", "axis", "محور", "محاور"],
    "annotation": ["dim", "text", "note", "hatch", "title", "كتاب", "ابعاد", "أبعاد"],
}


def detect_format(path: str) -> str:
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    try:
        with open(path, "rb") as fh:
            head = fh.read(8)
    except OSError as exc:
        raise SystemExit(f"cannot read file: {exc}")
    if head[:4] == b"%PDF":
        return "pdf"
    if head[:2] == b"AC" and head[2:4].isdigit():
        return "dwg"
    if head[:4] == b"ISO-" or b"IFC" in head[:8]:
        return "ifc"
    if ext in {"dxf", "ifc", "pdf", "dwg", "ifczip"}:
        return ext
    return ext or "unknown"


def suggest_role(layer_name: str) -> str | None:
    low = layer_name.lower()
    for role, keys in ROLE_HINTS.items():
        for k in keys:
            if k in low:
                return role
    return None


def inspect_dxf(path: str) -> dict:
    try:
        import ezdxf
        from ezdxf.lldxf.const import DXFStructureError
    except ImportError:
        raise SystemExit(
            "ezdxf is required for DXF. Install it:  pip3 install ezdxf typing_extensions"
        )
    try:
        doc = ezdxf.readfile(path)
    except (IOError, DXFStructureError) as exc:
        raise SystemExit(f"DXF could not be parsed: {exc}")

    msp = doc.modelspace()
    layers: dict[str, dict] = {}
    pts: list[tuple[float, float]] = []
    texts: list[str] = []
    closed_polys = 0

    for e in msp:
        lname = e.dxf.layer
        rec = layers.setdefault(lname, {"entities": 0, "by_type": {}})
        rec["entities"] += 1
        t = e.dxftype()
        rec["by_type"][t] = rec["by_type"].get(t, 0) + 1
        try:
            if t == "LWPOLYLINE":
                vs = [(p[0], p[1]) for p in e.get_points("xy")]
                pts.extend(vs)
                if e.closed:
                    closed_polys += 1
            elif t == "POLYLINE":
                vs = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
                pts.extend(vs)
                if e.is_closed:
                    closed_polys += 1
            elif t == "LINE":
                pts.extend([(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)])
            elif t in ("CIRCLE", "ARC"):
                pts.append((e.dxf.center.x, e.dxf.center.y))
            elif t == "INSERT":
                pts.append((e.dxf.insert.x, e.dxf.insert.y))
            elif t in ("TEXT", "MTEXT"):
                raw = e.dxf.text if t == "TEXT" else e.text
                if raw and len(texts) < 25:
                    texts.append(G.sanitize_text(raw))
        except Exception:  # a malformed entity must not kill the whole pass
            rec.setdefault("unreadable", 0)
            rec["unreadable"] += 1

    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    uname, ufactor = G.INSUNITS.get(insunits, ("unknown", 0.0))
    span = 0.0
    extents = None
    if pts:
        x0, y0, x1, y1 = G.bbox(pts)
        extents = {"min": [x0, y0], "max": [x1, y1], "size": [x1 - x0, y1 - y0]}
        span = max(x1 - x0, y1 - y0)

    if ufactor > 0:
        unit = {"source": "$INSUNITS", "unit": uname, "factor_to_m": ufactor,
                "confidence": "high"}
        if span:
            real = span * ufactor
            if real > 500 or real < 1:
                unit["confidence"] = "low"
                unit["note"] = (
                    f"declared units give a drawing span of {real:.1f} m - confirm with the engineer"
                )
    else:
        gu, gf, conf = G.guess_unit_from_extents(span)
        unit = {"source": "guess_from_extents", "unit": gu, "factor_to_m": gf,
                "confidence": conf,
                "note": "no $INSUNITS in file - the engineer MUST confirm the unit"}

    xrefs = [b.name for b in doc.blocks if b.block.dxf.flags & 4] if hasattr(doc, "blocks") else []
    inserts: dict[str, int] = {}
    for e in msp.query("INSERT"):
        inserts[e.dxf.name] = inserts.get(e.dxf.name, 0) + 1

    layer_out = []
    for name, rec in sorted(layers.items(), key=lambda kv: -kv[1]["entities"]):
        layer_out.append({
            "name": name,
            "entities": rec["entities"],
            "by_type": rec["by_type"],
            "unreadable": rec.get("unreadable", 0),
            "suggested_role": suggest_role(name),
        })

    paper = sum(len(list(lay)) for lay in doc.layouts if lay.name.lower() != "model")

    return {
        "format": "dxf",
        "dxf_version": doc.dxfversion,
        "units": unit,
        "extents_drawing_units": extents,
        "model_space_entities": sum(r["entities"] for r in layers.values()),
        "paper_space_entities": paper,
        "closed_polylines": closed_polys,
        "layers": layer_out,
        "blocks_inserted": inserts,
        "xrefs": xrefs,
        "text_samples": texts,
        "warnings": _dxf_warnings(unit, xrefs, paper, layer_out),
    }


def _dxf_warnings(unit, xrefs, paper, layers) -> list[str]:
    w = []
    if unit.get("confidence") != "high":
        w.append("units are not reliable - do not produce dimensional quantities before confirmation")
    if xrefs:
        w.append(f"{len(xrefs)} external reference(s) found - unresolved xrefs mean missing geometry")
    if paper:
        w.append(f"{paper} entities live in paper space - take-off uses model space only")
    if not any(l["suggested_role"] in ("columns", "beams", "slabs", "footings") for l in layers):
        w.append("no structural layer could be recognised by name - the engineer must map layers")
    return w


def inspect_ifc(path: str) -> dict:
    try:
        import ifcopenshell
    except ImportError:
        return {
            "format": "ifc",
            "supported": False,
            "reason": "ifcopenshell is not installed",
            "install": "pip3 install ifcopenshell",
        }
    f = ifcopenshell.open(path)
    counts: dict[str, int] = {}
    for cls in ("IfcColumn", "IfcBeam", "IfcSlab", "IfcFooting", "IfcWall", "IfcBuildingStorey"):
        counts[cls] = len(f.by_type(cls))
    storeys = [G.sanitize_text(s.Name or s.GlobalId) for s in f.by_type("IfcBuildingStorey")]
    return {
        "format": "ifc",
        "supported": True,
        "schema": f.schema,
        "counts": counts,
        "storeys": storeys,
        "warnings": ["use Qto_* quantities from the file when present; recompute only to verify"],
    }


def inspect_other(path: str, fmt: str) -> dict:
    notes = {
        "dwg": ("DWG cannot be read directly. Convert to DXF first (ODA File Converter or "
                "'Save As DXF' in the CAD program), then re-run."),
        "pdf": ("PDF take-off is not performed by this skill. A vector PDF can be converted to "
                "DXF; a scanned PDF carries no reliable geometry and must not be measured."),
    }
    return {
        "format": fmt,
        "supported": False,
        "reason": notes.get(fmt, f"unsupported format: {fmt}"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("drawing")
    ap.add_argument("--json", dest="out")
    a = ap.parse_args()

    path = os.path.abspath(a.drawing)
    if not os.path.isfile(path):
        raise SystemExit(f"file not found: {path}")
    size = os.path.getsize(path)
    fmt = detect_format(path)

    if fmt == "dxf":
        rep = inspect_dxf(path)
    elif fmt in ("ifc", "ifczip"):
        rep = inspect_ifc(path)
    else:
        rep = inspect_other(path, fmt)

    rep["file"] = {"path": path, "name": os.path.basename(path), "bytes": size}
    out = json.dumps(rep, ensure_ascii=False, indent=2)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(out)
        print(f"written: {a.out}")
    print(out if not a.out else json.dumps(
        {k: rep[k] for k in rep if k in ("format", "units", "warnings", "file")},
        ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
