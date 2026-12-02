"""Sreyoun's '<date> Sale DKSH.xlsx' working file.

Sheet2  summary by Item No (looks like her pivot: Row Labels / Sum of Sales Qty / Sum of Net Sales - Incl VAT)
Sheet3  # / Item No / Qty Received / Unit Cost (=E/C) / amount
Sheet1  the report's kept lines (returns removed) with Item No, Client No, Client Name inserted,
        cell styles copied from the DKSH report itself.
"""
from __future__ import annotations

from copy import copy

import openpyxl
from openpyxl.styles import Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADER_ROW = 3        # header row in the DKSH report ('OS Monthly')
INSERT_AFTER = {"Product Code": ["Item No"], "Customer Code": ["Client No", "Client Name"]}
S1_WIDTHS = {"F": 15.109375, "G": 11.109375, "N": 12.5546875, "O": 29.21875, "P": 20.88671875}


def _excel_sort_key(label: str):
    return str(label).casefold()


def build(report_path, kept, out_path):
    """kept: list of dicts {row, item, client_no, client_name} for report rows to keep, in order."""
    src = openpyxl.load_workbook(report_path)["OS Monthly"]
    hdr_cells = [c for c in src[HEADER_ROW] if c.value not in (None, "")]
    first_col = hdr_cells[0].column

    # output column plan: (header, source column or None, style source column, insert key)
    plan = []
    for c in hdr_cells:
        plan.append((c.value, c.column, c.column, None))
        for name in INSERT_AFTER.get(str(c.value).strip(), []):
            plan.append((name, None, c.column, name))

    wb = openpyxl.Workbook()
    s2 = wb.active
    s2.title = "Sheet2"
    s3 = wb.create_sheet("Sheet3")
    s1 = wb.create_sheet("Sheet1")

    def put(ws, r, c, value, style_from, general=False):
        cell = ws.cell(row=r, column=c, value=value)
        if style_from.has_style:  # styles live per workbook, so copy each part
            cell.font = copy(style_from.font)
            cell.fill = copy(style_from.fill)
            cell.border = copy(style_from.border)
            cell.alignment = copy(style_from.alignment)
            cell.number_format = style_from.number_format
        if general:
            cell.number_format = "General"
        return cell

    for j, (name, scol, stcol, ins) in enumerate(plan, 1):
        put(s1, 1, j, name, src.cell(HEADER_ROW, stcol), general=ins is not None)

    foc_col = next((c.column for c in hdr_cells if str(c.value).strip() == "FOC Qty"), None)
    qty_i = amt_i = None
    for j, (name, *_ ) in enumerate(plan):
        if name == "Sales Qty":
            qty_i = j
        if name == "Net Sales - Incl VAT":
            amt_i = j

    sums: dict[str, list[float]] = {}
    for i, k in enumerate(kept):
        r = 2 + i
        extra = {"Item No": k["item"] or None, "Client No": k["client_no"] or None,
                 "Client Name": k["client_name"] or None}
        vals = []
        for j, (name, scol, stcol, ins) in enumerate(plan, 1):
            sc = src.cell(k["row"], stcol)
            v = extra[ins] if ins else src.cell(k["row"], scol).value
            if name == "Sales Qty" and not _n(v) and foc_col:  # free-goods line: she copies FOC Qty
                v = src.cell(k["row"], foc_col).value or v
            put(s1, r, j, v, sc, general=ins is not None)
            vals.append(v)
        label = k["item"] or "(blank)"
        acc = sums.setdefault(label, [0, 0])
        acc[0] += _n(vals[qty_i])
        acc[1] += _n(vals[amt_i])

    last_col = get_column_letter(len(plan))
    s1.auto_filter.ref = f"A1:{last_col}{len(kept) + 1}"
    for col, w in S1_WIDTHS.items():
        s1.column_dimensions[col].width = w

    items = sorted((l for l in sums if l != "(blank)"), key=_excel_sort_key)

    # ---- Sheet2: pivot-looking summary ----
    font = Font(name="Calibri", size=11)
    bold = Font(name="Calibri", size=11, bold=True)
    band = PatternFill("solid", fgColor="FFDCE6F1")
    line = Side(style="thin", color="FF95B3D7")
    for j, h in enumerate(["Row Labels", "Sum of Sales Qty", "Sum of Net Sales - Incl VAT"], 1):
        c = s2.cell(3, j, h)
        c.font, c.fill, c.border = bold, band, Border(bottom=line)
    r = 4
    for label in items:
        q, a = sums[label]
        s2.cell(r, 1, label).font = font
        s2.cell(r, 2, _clean(q)).font = font
        s2.cell(r, 3, round(a, 2)).font = font
        r += 1
    blank = sums.get("(blank)")
    s2.cell(r, 1, "(blank)").font = font
    if blank:
        s2.cell(r, 2, _clean(blank[0])).font = font
        s2.cell(r, 3, round(blank[1], 2)).font = font
    r += 1
    tq = sum(v[0] for v in sums.values())
    ta = sum(v[1] for v in sums.values())
    for j, v in enumerate(["Grand Total", _clean(tq), round(ta, 2)], 1):
        c = s2.cell(r, j, v)
        c.font, c.fill, c.border = bold, band, Border(top=line)
    for col, w in {"A": 47.88671875, "B": 15.21875, "C": 23.88671875}.items():
        s2.column_dimensions[col].width = w

    # ---- Sheet3: Qty Received / Unit Cost ----
    for j, h in ((2, "Item No"), (3, "Qty Received"), (4, "Unit Cost")):
        s3.cell(1, j, h).font = font
    for i, label in enumerate(items, 1):
        q, a = sums[label]
        rr = i + 1
        for j, v in enumerate([i, label, _clean(q), f"=E{rr}/C{rr}", round(a, 2)], 1):
            s3.cell(rr, j, v).font = font
    for col, w in {"A": 8.88671875, "B": 47.88671875, "C": 17.21875, "E": 11.33203125}.items():
        s3.column_dimensions[col].width = w

    for ws in (s2, s3):
        for row in ws.iter_rows():
            for c in row:
                if c.font != bold:
                    c.font = font
    wb.active = 0
    wb.save(out_path)
    return out_path


def _n(v) -> float:
    if v in (None, "", " "):
        return 0.0
    return float(str(v).replace(",", ""))


def _clean(x):
    return int(x) if float(x).is_integer() else round(x, 4)
