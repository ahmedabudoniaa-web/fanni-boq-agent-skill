#!/usr/bin/env python3
"""Generate samples/sample-plan.dxf: one 6.0 x 5.0 m structural bay, drawn in mm.

Deliberately simple and fully hand-checkable - it is the skill's self-test fixture.
"""
import os
import sys

import ezdxf

M = 1000.0  # drawing is in millimetres

GRID = [(0, 0), (6, 0), (6, 5), (0, 5)]      # column centres, metres
COL = 0.40                                     # square column side
FTG = 1.50                                     # square footing side
OPENING = (3.0, 2.5, 1.20, 0.80)               # cx, cy, w, h


def rect(cx, cy, w, h):
    return [((cx - w / 2) * M, (cy - h / 2) * M),
            ((cx + w / 2) * M, (cy - h / 2) * M),
            ((cx + w / 2) * M, (cy + h / 2) * M),
            ((cx - w / 2) * M, (cy + h / 2) * M)]


def main(out):
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4  # millimetres
    msp = doc.modelspace()
    for name, color in (("S-COL", 1), ("S-BEAM", 3), ("S-SLAB", 5),
                        ("S-FND", 6), ("S-OPEN", 2), ("GRID", 8), ("S-TEXT", 7)):
        doc.layers.add(name, color=color)

    for cx, cy in GRID:
        msp.add_lwpolyline(rect(cx, cy, COL, COL), close=True, dxfattribs={"layer": "S-COL"})
        msp.add_lwpolyline(rect(cx, cy, FTG, FTG), close=True, dxfattribs={"layer": "S-FND"})

    for i in range(4):
        a, b = GRID[i], GRID[(i + 1) % 4]
        msp.add_line((a[0] * M, a[1] * M), (b[0] * M, b[1] * M), dxfattribs={"layer": "S-BEAM"})

    msp.add_lwpolyline([(x * M, y * M) for x, y in GRID], close=True,
                       dxfattribs={"layer": "S-SLAB"})
    msp.add_lwpolyline(rect(*OPENING), close=True, dxfattribs={"layer": "S-OPEN"})

    for i, (cx, cy) in enumerate(GRID, 1):
        msp.add_text(f"C{i} 400x400", height=150,
                     dxfattribs={"layer": "S-TEXT"}).set_placement((cx * M + 300, cy * M + 300))
    msp.add_text("SLAB TH. 180 / BEAMS 300x600 / SCALE 1:100", height=200,
                 dxfattribs={"layer": "S-TEXT"}).set_placement((0, -900))

    os.makedirs(os.path.dirname(out), exist_ok=True)
    doc.saveas(out)
    print("written:", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "samples/sample-plan.dxf")
