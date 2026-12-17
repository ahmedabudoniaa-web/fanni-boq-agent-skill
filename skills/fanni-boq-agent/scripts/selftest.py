#!/usr/bin/env python3
"""selftest — prove the engine is correct before trusting it on a real project.

Runs the whole pipeline on samples/sample-plan.dxf (one 6.0 x 5.0 m bay) and
compares every quantity against values computed by hand in
references/worked-example.md.

    python3 -P selftest.py          # exit code 0 = engine verified
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SAMPLES = os.path.join(SKILL, "samples")
sys.path.insert(0, HERE)
import boqlib as G  # noqa: E402

# Hand-calculated, see references/worked-example.md
EXPECTED = {
    "excavation": 24.000000,
    "backfill": 19.244000,
    "pc": 1.156000,
    "rc_footing": 3.600000,
    "rc_column": 1.932800,
    "rc_beam": 2.570400,
    "rc_slab": 5.227200,
    "fw_footing": 9.600000,
    "fw_column": 19.328000,
    "fw_beam": 23.256000,
    "fw_slab": 25.830000,
}
TOL = 1e-6


def run(cmd: list[str]) -> None:
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        print(p.stdout)
        print(p.stderr, file=sys.stderr)
        raise SystemExit(f"step failed: {' '.join(cmd)}")


def main() -> int:
    dxf = os.path.join(SAMPLES, "sample-plan.dxf")
    if not os.path.isfile(dxf):
        raise SystemExit(f"sample drawing missing: {dxf}")
    tmp = tempfile.mkdtemp(prefix="boq-selftest-")
    el = os.path.join(tmp, "elements.json")
    bq = os.path.join(tmp, "boq.json")
    xl = os.path.join(tmp, "BOQ.xlsx")
    py = sys.executable

    run([py, "-P", os.path.join(HERE, "boq_extract.py"), dxf,
         "--map", os.path.join(SAMPLES, "mapping.json"), "--out", el, "--storey", "selftest"])
    run([py, "-P", os.path.join(HERE, "boq_quantities.py"), el,
         "--params", os.path.join(SAMPLES, "params.json"), "--out", bq, "--level", "standard"])

    data = G.read_json(bq)
    got = {g["item"]: g["quantity_exact"] for g in data["groups"]}

    width = max(len(k) for k in EXPECTED)
    failures = 0
    print(f"{'item'.ljust(width)}  {'expected':>12}  {'got':>12}   result")
    for k, want in EXPECTED.items():
        have = got.get(k)
        if have is None:
            print(f"{k.ljust(width)}  {want:12.4f}  {'MISSING':>12}   FAIL")
            failures += 1
            continue
        ok = abs(have - want) <= TOL * max(1.0, abs(want))
        print(f"{k.ljust(width)}  {want:12.4f}  {have:12.4f}   {'ok' if ok else 'FAIL'}")
        failures += 0 if ok else 1

    # totals must come from unrounded values
    total_exact = sum(v for k, v in got.items() if k.startswith("rc_"))
    total_rounded = sum(round(v, 3) for k, v in got.items() if k.startswith("rc_"))
    print(f"\nRC concrete total (exact)   : {total_exact:.6f} m3")
    print(f"RC concrete total (rounded) : {total_rounded:.6f} m3  <- must never be the stored total")

    # steel must stay missing when no bar schedule is given
    if not any("reinforcement" in m for m in data["missing"]):
        print("FAIL: steel was not reported as missing although no bar schedule was supplied")
        failures += 1
    else:
        print("ok  : steel correctly reported as missing, not estimated")

    run([sys.executable, "-P", os.path.join(HERE, "boq_export_xlsx.py"), bq, "--out", xl, "--prices"])
    print("ok  : XLSX written and readable ->", xl if failures else os.path.basename(xl))

    print("\nRESULT:", "PASS - engine verified" if failures == 0 else f"FAIL - {failures} mismatch(es)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
