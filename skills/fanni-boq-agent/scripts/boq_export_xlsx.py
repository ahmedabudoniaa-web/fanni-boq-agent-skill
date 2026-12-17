#!/usr/bin/env python3
"""boq_export_xlsx — write the BOQ to a real, editable XLSX. No AI involved.

Usage:
    python3 -P boq_export_xlsx.py boq.json --out BOQ.xlsx [--prices] [--ltr]

Sheets: BOQ (live SUM formulas), Detail (per element, detailed level),
Assumptions, Missing, Info. Estimated rows are colour coded and labelled.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boqlib as G  # noqa: E402

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
except ImportError:  # pragma: no cover
    raise SystemExit("openpyxl is required:  pip3 install openpyxl")

HEAD = PatternFill("solid", fgColor="16304A")
EST = PatternFill("solid", fgColor="FFF3D6")
MISS = PatternFill("solid", fgColor="FCE4E4")
TOT = PatternFill("solid", fgColor="E8F0FA")
THIN = Side(style="thin", color="B8C7D9")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

STATUS_AR = {"measured": "محسوب", "derived": "مشتق", "estimated": "تقديري", "missing": "ناقص"}


def _hdr(ws, row, titles, widths):
    for i, (t, w) in enumerate(zip(titles, widths), start=1):
        c = ws.cell(row=row, column=i, value=t)
        c.font = Font(bold=True, color="FFFFFF", size=11)
        c.fill = HEAD
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = BOX
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[row].height = 26


def build(data: dict, out: str, prices: bool, rtl: bool) -> None:
    wb = Workbook()
    meta = data["meta"]

    # ---------------- BOQ ----------------
    ws = wb.active
    ws.title = "BOQ"
    ws.sheet_view.rightToLeft = rtl
    ws["A1"] = "جدول الكميات — Bill of Quantities"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = (f"الملف: {(meta.get('source_file') or {}).get('name','-')}  |  "
                f"الدور: {meta.get('storey','-')}  |  المستوى: {meta.get('level')}  |  "
                f"التاريخ: {meta.get('generated_at','')[:10]}")
    ws["A2"].font = Font(size=9, color="55708C")

    cols = ["الكود", "البند", "Description", "الوحدة", "الكمية", "الحالة", "المصدر"]
    widths = [11, 34, 30, 8, 13, 11, 26]
    if prices:
        cols += ["سعر الوحدة", "الإجمالي"]
        widths += [13, 15]
    start = 4
    _hdr(ws, start, cols, widths)

    r = start + 1
    first_data = r
    for it in data["items"]:
        src = it.get("sources") or []
        ws.cell(row=r, column=1, value=it.get("code", ""))
        ws.cell(row=r, column=2, value=it["description_ar"])
        ws.cell(row=r, column=3, value=it["description_en"])
        ws.cell(row=r, column=4, value=it["unit"])
        q = ws.cell(row=r, column=5, value=round(float(it["quantity_exact"]), 3))
        q.number_format = "#,##0.000"
        ws.cell(row=r, column=6, value=STATUS_AR.get(it["status"], it["status"]))
        ws.cell(row=r, column=7, value=(", ".join(src[:6]) + (" …" if len(src) > 6 else "")) or "—")
        if prices:
            ws.cell(row=r, column=8, value=None).number_format = "#,##0.00"
            t = ws.cell(row=r, column=9, value=f"=E{r}*H{r}")
            t.number_format = "#,##0.00"
        for c in range(1, len(cols) + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BOX
            cell.alignment = Alignment(vertical="center", wrap_text=(c in (2, 3, 7)))
            if it["status"] != "measured":
                cell.fill = EST
        r += 1

    last = r - 1
    if prices and last >= first_data:
        ws.cell(row=r, column=2, value="الإجمالي").font = Font(bold=True)
        tc = ws.cell(row=r, column=9, value=f"=SUM(I{first_data}:I{last})")
        tc.number_format = "#,##0.00"
        tc.font = Font(bold=True)
        for c in range(1, len(cols) + 1):
            ws.cell(row=r, column=c).fill = TOT
            ws.cell(row=r, column=c).border = BOX
        r += 1

    r += 1
    ws.cell(row=r, column=2, value="الكميات معروضة بثلاث منازل؛ الإجماليات تُحسب من القيم غير المقرّبة.")
    ws.cell(row=r, column=2).font = Font(size=9, color="55708C")
    ws.cell(row=r + 1, column=2, value="الصفوف الملوّنة = كميات تقديرية أو غير مؤكدة، راجع ورقة الافتراضات.")
    ws.cell(row=r + 1, column=2).font = Font(size=9, color="A9761A")
    ws.freeze_panes = ws.cell(row=start + 1, column=1)

    # ---------------- Detail ----------------
    rows = data.get("element_rows") or []
    if rows:
        wd = wb.create_sheet("Detail")
        wd.sheet_view.rightToLeft = rtl
        _hdr(wd, 1, ["العنصر", "الكود", "البند", "الوحدة", "الكمية", "المعادلة", "المدخلات", "الحالة"],
             [12, 11, 30, 8, 13, 32, 52, 10])
        i = 2
        for d in rows:
            wd.cell(row=i, column=1, value=", ".join(d.get("sources", [])) or "—")
            wd.cell(row=i, column=2, value=d["code"])
            wd.cell(row=i, column=3, value=d["description_ar"])
            wd.cell(row=i, column=4, value=d["unit"])
            qq = wd.cell(row=i, column=5, value=round(float(d["quantity_exact"]), 4))
            qq.number_format = "#,##0.0000"
            wd.cell(row=i, column=6, value=d["formula"])
            wd.cell(row=i, column=7, value=G.sanitize_text(
                "; ".join(f"{k}={v}" for k, v in d["inputs"].items()), 300))
            wd.cell(row=i, column=8, value=STATUS_AR.get(d["status"], d["status"]))
            for c in range(1, 9):
                wd.cell(row=i, column=c).border = BOX
                if d["status"] != "measured":
                    wd.cell(row=i, column=c).fill = EST
            i += 1
        wd.freeze_panes = "A2"

    # ---------------- Assumptions / Missing ----------------
    wa = wb.create_sheet("Assumptions")
    wa.sheet_view.rightToLeft = rtl
    _hdr(wa, 1, ["اصطلاحات القياس المعتمدة", "Convention"], [34, 86])
    i = 2
    for k, v in (meta.get("conventions") or {}).items():
        wa.cell(row=i, column=1, value=k).border = BOX
        wa.cell(row=i, column=2, value=v).border = BOX
        i += 1
    i += 1
    wa.cell(row=i, column=1, value="الافتراضات").font = Font(bold=True)
    i += 1
    for a in data.get("assumptions", []):
        wa.cell(row=i, column=1, value=a)
        i += 1
    i += 1
    wa.cell(row=i, column=1, value="تنبيهات").font = Font(bold=True)
    i += 1
    for w in data.get("warnings", []):
        wa.cell(row=i, column=1, value=w).fill = EST
        i += 1

    wm = wb.create_sheet("Missing")
    wm.sheet_view.rightToLeft = rtl
    _hdr(wm, 1, ["بيانات ناقصة — لم تُقدَّر ولم تُختلق", "Missing data"], [60, 60])
    for i, m in enumerate(data.get("missing", []), start=2):
        wm.cell(row=i, column=1, value=m).fill = MISS
        wm.cell(row=i, column=1).border = BOX
    if not data.get("missing"):
        wm.cell(row=2, column=1, value="لا توجد نواقص مسجلة")

    wi = wb.create_sheet("Info")
    wi.sheet_view.rightToLeft = rtl
    _hdr(wi, 1, ["المفتاح", "القيمة"], [30, 90])
    info = [
        ("الملف المصدر", (meta.get("source_file") or {}).get("path", "-")),
        ("الوحدات", str(meta.get("units"))),
        ("الدور", meta.get("storey", "-")),
        ("مستوى التفاصيل", meta.get("level", "-")),
        ("عدد العناصر", str(meta.get("counts"))),
        ("المعاملات", str(meta.get("params"))),
        ("فحوصات المعقولية", str(data.get("sanity_checks"))),
        ("وقت الإنشاء", meta.get("generated_at", "")),
        ("ملاحظة", "هذا الجدول مخرج حسابي قابل للمراجعة، وليس اعتمادًا هندسيًا."),
    ]
    for i, (k, v) in enumerate(info, start=2):
        wi.cell(row=i, column=1, value=k).border = BOX
        wi.cell(row=i, column=2, value=G.sanitize_text(v, 900)).border = BOX

    wb.save(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("boq")
    ap.add_argument("--out", required=True)
    ap.add_argument("--prices", action="store_true", help="add empty unit-price columns")
    ap.add_argument("--ltr", action="store_true", help="left-to-right sheets")
    a = ap.parse_args()
    build(G.read_json(a.boq), a.out, a.prices, not a.ltr)
    print(f"written: {os.path.abspath(a.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
