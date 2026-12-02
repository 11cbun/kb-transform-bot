"""Soriya's daily DIS (HCAM/OMS) sales -> 'Sale Send Items Transactions' import file.

Inputs (recognised by content):
  report  - HCAM/OMS export: row 1 'Applied filters', header row 3 with Outlet Code / Invoice_Number
  clients - accounting Clients export (Export Type: Clients, header row 5); Outlet Code = PhoneNumber2
"""
from __future__ import annotations

import datetime as dt
from copy import copy
from pathlib import Path

import openpyxl

from transforms.base import Result, Transform, export_type
from transforms.dksh import COLS, CONSTANTS as DKSH_CONSTANTS, _read_export, _s, _num

HERE = Path(__file__).parent
CONSTANTS = dict(DKSH_CONSTANTS, **{"Cost Center": "02-DIS"})


def _txt(x: float) -> str:
    """Numbers as the accounting export writes them: 310, 29.61, 1.5"""
    x = round(x, 6)
    return str(int(x)) if float(x).is_integer() else f"{x:.6f}".rstrip("0").rstrip(".")


def read_report(path):
    ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
    rows = ws.iter_rows(min_row=3, values_only=True)
    header = [_s(h) for h in next(rows)]
    return [dict(zip(header, r)) for r in rows if r and any(c not in (None, "") for c in r)]


def is_report(path) -> bool:
    try:
        ws = openpyxl.load_workbook(path, read_only=True).worksheets[0]
        rows = list(ws.iter_rows(min_row=1, max_row=3, values_only=True))
        return (str(rows[0][0] or "").startswith("Applied filters")
                and "Outlet Code" in rows[2] and "Invoice_Number" in rows[2])
    except Exception:
        return False


class DIS(Transform):
    key = "dis"
    title = "DIS sales import (Soriya)"
    inputs = {
        "report": "HCAM/OMS sales report (\"Report KB\")",
        "clients": "Clients export from the accounting system",
    }
    sticky: set[str] = set()

    def classify(self, path):
        if is_report(path):
            return "report"
        if export_type(path) == "Clients":
            return "clients"
        return None

    def run(self, files: dict, out_dir: Path, memory: dict | None = None) -> Result:
        report = read_report(files["report"])
        by_outlet: dict[str, list[tuple[str, str]]] = {}
        for c in _read_export(files["clients"]):
            code = c.get("PhoneNumber2", "")
            if code:
                by_outlet.setdefault(code, []).append((c["ClientName"], c["ClientNumber"]))

        lines, dropped, missing, dupes = [], 0, {}, {}
        day = None
        for d in report:
            if _s(d.get("Order_Type")) != "SO":
                dropped += 1
                continue
            dd = d.get("Delivery Date")
            date = dd.strftime("%d-%m-%Y") if isinstance(dd, (dt.date, dt.datetime)) else _s(dd).replace("/", "-")
            day = day or dd
            outlet = _s(d.get("Outlet Code"))
            m = by_outlet.get(outlet, [])
            if not m:
                missing[outlet] = _s(d.get("Outlet_Name_EN"))
            elif len({x[1] for x in m}) > 1:
                dupes[outlet] = m
            client = m[0] if m else ("", "")  # Excel VLOOKUP takes the first match
            qty = _num(d.get("Quatity"))
            amount = _num(d.get("HCAM Amount after Discount"))
            desc = _s(d.get("SKU Description"))
            lines.append({
                "Reference": _s(d.get("Invoice_Number")), "Client": client[0], "ClientNumber": client[1],
                "Date": date, "DueDate": date, "ItemNo.": _s(d.get("SKU Code")),
                "DescriptionEN": desc, "DescriptionKH": desc, "QuantitySent": _txt(qty),
                "SalePrice": _txt(amount / qty) if qty else "0", "Amount": _txt(amount),
            })

        wb = openpyxl.load_workbook(HERE / "template.xlsx")
        ws = wb.active
        styled = ws.max_row
        col = {name: i + 1 for i, name in enumerate(COLS)}
        for i, ln in enumerate(lines):
            r = 6 + i
            if r > styled:
                for c in range(1, len(COLS) + 1):
                    ws.cell(row=r, column=c)._style = copy(ws.cell(row=6, column=c)._style)
            vals = dict(CONSTANTS)
            vals.update(ln)
            for k, v in vals.items():
                ws.cell(row=r, column=col[k], value=str(v))

        stamp = day if isinstance(day, (dt.date, dt.datetime)) else dt.date.today()
        hhmm = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).strftime("%I%M%p")
        out = out_dir / f"{stamp:%Y-%m-%d} DIS Sale Send Items Transactions KB {hhmm}.xlsx"
        wb.save(out)

        summary = (f"{len(lines)} lines, {len({l['Reference'] for l in lines})} invoices, "
                   f"{dropped} return lines (C4) dropped.")
        warnings = []
        if missing:
            warnings.append(f"{len(missing)} outlet code(s) not in Clients (PhoneNumber2). Their Client cells "
                            "are EMPTY, please fill them before importing:\n"
                            + "\n".join(f"  {k}  {v}" for k, v in sorted(missing.items())))
        if dupes:
            warnings.append(f"{len(dupes)} outlet code(s) match more than one client; the first one was used, "
                            "please check:\n" + "\n".join(
                                f"  {k}: " + ", ".join(f"{n} ({c})" for n, c in v) for k, v in sorted(dupes.items())))
        return Result(output=out, summary=summary, warnings=warnings, lines=lines)


TRANSFORM = DIS()
