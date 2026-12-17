#!/usr/bin/env python3
"""boq_quantities — deterministic take-off from extracted elements.

Usage:
    python3 -P boq_quantities.py elements.json --params params.json --out boq.json
           [--level summary|standard|detailed]

Applies ONE declared set of measurement conventions (see
references/measurement-conventions.md) and records, for every single item, the
formula, its inputs and the source elements. Nothing here is estimated unless it
is explicitly marked `estimated`, and nothing missing is invented.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boqlib as G  # noqa: E402

CONVENTIONS = {
    "column": "net height = storey height - slab thickness; concrete inside the slab belongs to the slab",
    "beam": "net depth = total depth - slab thickness; clear length measured between column faces",
    "slab": "measured between beam axes, full thickness over beams and column heads",
    "slab_soffit_formwork": "slab area minus the beam strips under it, minus qualifying openings",
    "footing": "net concrete dimensions; plain concrete and excavation measured separately",
    "backfill": "excavation volume minus buried footing and plain concrete (buried column stubs excluded)",
    "openings": "deducted when the opening area exceeds the declared threshold",
}

REBAR_UNIT_MASS = {  # kg/m, = 0.006165 * d^2 (rho 7850 kg/m3)
    6: 0.222, 8: 0.395, 10: 0.617, 12: 0.888, 14: 1.208, 16: 1.578,
    18: 1.998, 20: 2.466, 22: 2.984, 25: 3.853, 28: 4.834, 32: 6.313,
}

ITEMS = {
    "excavation":  ("02.10.10", "حفر لمنسوب التأسيس", "Excavation to foundation level", "m3"),
    "backfill":    ("02.20.10", "ردم حول الأساسات", "Backfill around foundations", "m3"),
    "pc":          ("03.10.10", "خرسانة عادية (نظافة)", "Plain concrete blinding", "m3"),
    "rc_footing":  ("03.20.10", "خرسانة مسلحة — قواعد", "Reinforced concrete — footings", "m3"),
    "rc_column":   ("03.20.20", "خرسانة مسلحة — أعمدة", "Reinforced concrete — columns", "m3"),
    "rc_beam":     ("03.20.30", "خرسانة مسلحة — كمرات", "Reinforced concrete — beams", "m3"),
    "rc_slab":     ("03.20.40", "خرسانة مسلحة — بلاطات", "Reinforced concrete — slabs", "m3"),
    "fw_footing":  ("03.30.10", "قوالب — قواعد", "Formwork — footings", "m2"),
    "fw_column":   ("03.30.20", "قوالب — أعمدة", "Formwork — columns", "m2"),
    "fw_beam":     ("03.30.30", "قوالب — كمرات", "Formwork — beams", "m2"),
    "fw_slab":     ("03.30.40", "قوالب — بلاطات (أسفل)", "Formwork — slab soffit", "m2"),
    "rebar":       ("03.40.00", "حديد تسليح", "Reinforcement steel", "kg"),
}

DEFAULT_PARAMS = {
    "storey": {"name": "Level 1", "height_m": None},
    "slab": {"thickness_m": None},
    "beam": {"width_m": None, "depth_m": None},
    "footing": {"thickness_m": None},
    "plain_concrete": {"thickness_m": None, "extension_m": 0.10},
    "excavation": {"depth_m": None, "working_space_m": 0.25},
    "openings": {"deduct_threshold_m2": 0.50},
    "formwork": {"beam_column_contact_deduct_threshold_m2": 1.00},
    "rebar": None,
}


# --------------------------------------------------------------------------

class Takeoff:
    def __init__(self, elements: dict, params: dict, level: str):
        self.el = elements
        self.p = _merge(DEFAULT_PARAMS, params)
        self.level = level
        self.rows: list[dict] = []          # per-element detail
        self.assumptions: list[str] = []
        self.missing: list[str] = []
        self.warnings: list[str] = list(elements.get("warnings", []))
        self.cols = [e for e in elements["elements"] if e["type"] == "column"]
        self.beams = [e for e in elements["elements"] if e["type"] == "beam"]
        self.slabs = [e for e in elements["elements"] if e["type"] == "slab"]
        self.ftgs = [e for e in elements["elements"] if e["type"] == "footing"]
        self.opens = [e for e in elements["elements"] if e["type"] == "opening"]

    # -- helpers ---------------------------------------------------------
    def need(self, path: str):
        cur = self.p
        for k in path.split("."):
            cur = (cur or {}).get(k)
        return cur

    def row(self, item: str, qty: float, formula: str, inputs: dict,
            sources: list[str], status: str = "measured", desc_extra: str = ""):
        code, ar, en, unit = ITEMS[item]
        self.rows.append({
            "item": item, "code": code, "unit": unit, "status": status,
            "description_ar": ar + (f" — {desc_extra}" if desc_extra else ""),
            "description_en": en + (f" — {desc_extra}" if desc_extra else ""),
            "quantity_exact": qty, "formula": formula, "inputs": inputs,
            "sources": sources,
        })

    # -- components ------------------------------------------------------
    def columns(self):
        H, t = self.need("storey.height_m"), self.need("slab.thickness_m")
        if not self.cols:
            return
        if H is None or t is None:
            self.missing.append("storey height and/or slab thickness not supplied - column concrete not measured")
            return
        hn = H - t
        if hn <= 0:
            raise SystemExit("slab thickness must be smaller than storey height")
        bw, bd = self.need("beam.width_m"), self.need("beam.depth_m")
        thr = self.need("formwork.beam_column_contact_deduct_threshold_m2")
        contact = (bw * (bd - t)) if (bw and bd) else 0.0
        for c in self.cols:
            b, d = c["section_m"]
            vol = b * d * hn
            self.row("rc_column", vol, "b × d × (H − t_slab)",
                     {"b": b, "d": d, "H": H, "t_slab": t, "h_net": hn},
                     [c["id"]], c["status"], c["id"])
            n_contacts = self._contacts_of(c)
            ded = n_contacts * contact if contact >= thr else 0.0
            fw = 2 * (b + d) * hn - ded
            self.row("fw_column", fw, "2 × (b + d) × h_net − contact deductions",
                     {"b": b, "d": d, "h_net": hn, "contacts": n_contacts,
                      "contact_area_each": contact, "deduct_threshold": thr,
                      "deducted": ded}, [c["id"]], c["status"], c["id"])
        if contact and contact < thr:
            self.assumptions.append(
                f"beam/column contact area {contact:.3f} m² is below the {thr:.2f} m² threshold - "
                f"not deducted from column formwork"
            )

    def _contacts_of(self, col) -> int:
        n = 0
        for b in self.beams:
            for pt in b["centreline_m"]:
                if G.point_in_polygon(tuple(pt), [tuple(p) for p in col["polygon"]]):
                    n += 1
        return n

    def beams_(self):
        if not self.beams:
            return
        bw, bd = self.need("beam.width_m"), self.need("beam.depth_m")
        t = self.need("slab.thickness_m")
        if bw is None or bd is None or t is None:
            self.missing.append("beam section and/or slab thickness not supplied - beam concrete not measured")
            return
        dn = bd - t
        if dn <= 0:
            raise SystemExit("beam total depth must be greater than slab thickness")
        for b in self.beams:
            p1, p2 = [tuple(p) for p in b["centreline_m"]]
            ded, hits = self._end_deductions(p1, p2)
            lc = b["length_axis_m"] - ded
            status = b["status"]
            if hits < 2:
                status = "estimated"
                self.warnings.append(
                    f"{b['id']}: {2 - hits} end(s) not framing into a mapped column - "
                    f"axis length used for that end"
                )
            if lc <= 0:
                self.warnings.append(f"{b['id']}: clear length <= 0 after deductions - skipped")
                continue
            self.row("rc_beam", bw * dn * lc, "b × (d_total − t_slab) × L_clear",
                     {"b": bw, "d_total": bd, "t_slab": t, "d_net": dn,
                      "L_axis": b["length_axis_m"], "L_clear": lc, "end_deductions": ded},
                     [b["id"]], status, b["id"])
            self.row("fw_beam", (2 * dn + bw) * lc, "(2 × d_net + b) × L_clear",
                     {"b": bw, "d_net": dn, "L_clear": lc}, [b["id"]], status, b["id"])

    def _end_deductions(self, p1, p2) -> tuple[float, int]:
        import math
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        ln = math.hypot(dx, dy)
        ux, uy = dx / ln, dy / ln
        total, hits = 0.0, 0
        for pt in (p1, p2):
            for c in self.cols:
                poly = [tuple(p) for p in c["polygon"]]
                if G.point_in_polygon(pt, poly):
                    projs = [p[0] * ux + p[1] * uy for p in poly]
                    total += (max(projs) - min(projs)) / 2.0
                    hits += 1
                    break
        return total, hits

    def slabs_(self):
        if not self.slabs:
            return
        t = self.need("slab.thickness_m")
        if t is None:
            self.missing.append("slab thickness not supplied - slab concrete not measured")
            return
        thr = self.need("openings.deduct_threshold_m2")
        bw = self.need("beam.width_m")
        for s in self.slabs:
            poly = [tuple(p) for p in s["polygon"]]
            ded_area, ded_ids, small = 0.0, [], 0
            for o in self.opens:
                if not G.point_in_polygon(tuple(o["centroid_m"]), poly):
                    continue
                if o["area_m2"] > thr:
                    ded_area += o["area_m2"]
                    ded_ids.append(o["id"])
                else:
                    small += 1
            net = s["area_m2"] - ded_area
            self.row("rc_slab", net * t, "(A_axis − Σ A_openings) × t_slab",
                     {"A_axis": s["area_m2"], "A_openings": ded_area, "t_slab": t,
                      "A_net": net, "openings_deducted": ded_ids,
                      "openings_below_threshold": small},
                     [s["id"]] + ded_ids, s["status"], s["id"])
            if small:
                self.assumptions.append(
                    f"{small} opening(s) below the {thr:.2f} m² threshold were not deducted from {s['id']}"
                )
            # soffit formwork
            if bw and self.beams:
                strips = [G.strip_polygon(tuple(b["centreline_m"][0]),
                                          tuple(b["centreline_m"][1]), bw) for b in self.beams]
                strips = [s_ for s_ in strips if s_]
                strip_area, triples = G.union_area_in_host(strips, poly)
                if triples:
                    self.warnings.append(
                        f"{s['id']}: {triples} location(s) where three beam strips overlap - "
                        f"soffit area may be slightly overstated; verify manually"
                    )
                soffit = s["area_m2"] - strip_area - ded_area
                self.row("fw_slab", max(soffit, 0.0),
                         "A_axis − A_beam_strips − Σ A_openings",
                         {"A_axis": s["area_m2"], "A_beam_strips": strip_area,
                          "A_openings": ded_area}, [s["id"]], s["status"], s["id"])
            else:
                self.missing.append(f"{s['id']}: beam width unknown - slab soffit formwork not measured")

    def footings_(self):
        if not self.ftgs:
            return
        t = self.need("footing.thickness_m")
        if t is None:
            self.missing.append("footing thickness not supplied - footing concrete not measured")
            return
        tpc = self.need("plain_concrete.thickness_m")
        e = self.need("plain_concrete.extension_m")
        D = self.need("excavation.depth_m")
        ws = self.need("excavation.working_space_m")
        for f in self.ftgs:
            L, W = f["bbox_m"]
            vol = L * W * t
            self.row("rc_footing", vol, "L × W × t", {"L": L, "W": W, "t": t},
                     [f["id"]], f["status"], f["id"])
            self.row("fw_footing", 2 * (L + W) * t, "2 × (L + W) × t",
                     {"L": L, "W": W, "t": t}, [f["id"]], f["status"], f["id"])
            vpc = 0.0
            if tpc:
                vpc = (L + 2 * e) * (W + 2 * e) * tpc
                self.row("pc", vpc, "(L + 2e) × (W + 2e) × t_pc",
                         {"L": L, "W": W, "e": e, "t_pc": tpc}, [f["id"]], f["status"], f["id"])
            else:
                self.missing.append("plain concrete thickness not supplied")
            if D:
                vex = (L + 2 * ws) * (W + 2 * ws) * D
                self.row("excavation", vex, "(L + 2w) × (W + 2w) × D",
                         {"L": L, "W": W, "w": ws, "D": D}, [f["id"]], f["status"], f["id"])
                self.row("backfill", max(vex - vol - vpc, 0.0),
                         "V_exc − V_footing − V_pc",
                         {"V_exc": vex, "V_footing": vol, "V_pc": vpc},
                         [f["id"]], f["status"], f["id"])
            else:
                self.missing.append("excavation depth not supplied - earthworks not measured")
        if D:
            self.assumptions.append(
                "backfill excludes buried column stubs (not derivable from a plan view)")

    def rebar_(self):
        bars = self.need("rebar")
        if not bars:
            self.missing.append(
                "no reinforcement data supplied - steel is NOT estimated. Provide a bar schedule "
                "in params.rebar to measure it")
            return
        for b in bars:
            d = int(b["diameter_mm"])
            if d not in REBAR_UNIT_MASS:
                raise SystemExit(f"unknown bar diameter {d} mm")
            um = REBAR_UNIT_MASS[d]
            n = float(b.get("count", 1))
            ln = float(b["length_m"])
            mass = n * ln * um
            self.row("rebar", mass, "count × length × unit_mass(d)",
                     {"diameter_mm": d, "count": n, "length_m": ln, "unit_mass_kg_m": um,
                      "note": G.sanitize_text(b.get("note", ""))},
                     b.get("sources", []), b.get("status", "measured"),
                     f"Ø{d} — {G.sanitize_text(b.get('note', ''))}".strip(" —"))
        self.assumptions.append(
            "reinforcement is the NET theoretical weight from the supplied schedule: laps, hooks "
            "and wastage are included only if they are already in the given bar lengths")

    # -- assembly --------------------------------------------------------
    def run(self) -> dict:
        self.columns()
        self.beams_()
        self.slabs_()
        self.footings_()
        self.rebar_()

        groups: dict[str, dict] = {}
        for r in self.rows:
            g = groups.setdefault(r["item"], {
                "code": r["code"], "unit": r["unit"],
                "description_ar": ITEMS[r["item"]][1], "description_en": ITEMS[r["item"]][2],
                "quantity_exact": 0.0, "status": "measured", "sources": [], "n": 0,
            })
            g["quantity_exact"] += r["quantity_exact"]
            g["sources"].extend(r["sources"])
            g["n"] += 1
            if r["status"] != "measured":
                g["status"] = "estimated"

        order = list(ITEMS)
        grouped = [dict(item=k, **v) for k, v in
                   sorted(groups.items(), key=lambda kv: order.index(kv[0]))]

        if self.level == "detailed":
            items = self.rows
        elif self.level == "summary":
            items = _summarise(grouped)
        else:
            items = grouped

        concrete = sum(g["quantity_exact"] for g in grouped
                       if g["item"] in ("rc_footing", "rc_column", "rc_beam", "rc_slab"))
        steel = sum(g["quantity_exact"] for g in grouped if g["item"] == "rebar")
        checks = {"rc_concrete_m3": concrete, "steel_kg": steel,
                  "steel_density_kg_per_m3": (steel / concrete) if (concrete and steel) else None}
        if checks["steel_density_kg_per_m3"] is not None and not (40 <= checks["steel_density_kg_per_m3"] <= 220):
            self.warnings.append(
                f"steel density {checks['steel_density_kg_per_m3']:.0f} kg/m³ is outside the usual "
                f"40-220 range - review, do not auto-correct")

        return {
            "meta": {
                "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
                "source_file": self.el.get("source_file"),
                "units": self.el.get("units"),
                "storey": self.el.get("storey"),
                "level": self.level,
                "conventions": CONVENTIONS,
                "params": self.p,
                "counts": self.el.get("counts"),
            },
            "items": items,
            "groups": grouped,
            "element_rows": self.rows,
            "sanity_checks": checks,
            "assumptions": sorted(set(self.assumptions)),
            "missing": sorted(set(self.missing)),
            "warnings": sorted(set(self.warnings)),
        }


def _summarise(grouped: list[dict]) -> list[dict]:
    buckets = {
        "رقم 1 — أعمال الحفر والردم": ["excavation", "backfill"],
        "رقم 2 — الأعمال الخرسانية": ["pc", "rc_footing", "rc_column", "rc_beam", "rc_slab"],
        "رقم 3 — القوالب": ["fw_footing", "fw_column", "fw_beam", "fw_slab"],
        "رقم 4 — حديد التسليح": ["rebar"],
    }
    out = []
    for title, keys in buckets.items():
        members = [g for g in grouped if g["item"] in keys]
        if not members:
            continue
        units = {m["unit"] for m in members}
        if len(units) == 1:
            out.append({
                "item": title, "code": members[0]["code"].split(".")[0],
                "unit": members[0]["unit"],
                "description_ar": title, "description_en": title,
                "quantity_exact": sum(m["quantity_exact"] for m in members),
                "status": "estimated" if any(m["status"] != "measured" for m in members) else "measured",
                "sources": [], "n": sum(m["n"] for m in members),
            })
        else:
            out.extend(members)
    return out


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("elements")
    ap.add_argument("--params", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--level", default="standard",
                    choices=["summary", "standard", "detailed"])
    a = ap.parse_args()

    data = Takeoff(G.read_json(a.elements), G.read_json(a.params), a.level).run()
    G.write_json(a.out, data)
    print(f"written: {a.out}  (level: {a.level})")
    for it in data["items"]:
        print(f"  {it.get('code','') :<9} {it['description_ar'][:46] :<48} "
              f"{G.r(it['quantity_exact'], 3) :>12} {it['unit']:<4} {it['status']}")
    for m in data["missing"]:
        print("MISSING:", m)
    for w in data["warnings"]:
        print("WARNING:", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
