"""Sreyoun's daily DKSH sales -> 'Sale Send Items Transactions' import file.

Inputs (recognised by content, not filename):
  report  - DKSH "RAW data sales report" (sheet "OS Monthly", header row 3, data from column B)
  items   - accounting Items export (Export Type: Items, header row 5)
  clients - accounting Clients export (Export Type: Clients, header row 5)
"""
from __future__ import annotations

import datetime as dt
from copy import copy
from pathlib import Path

import openpyxl

from transforms.base import Result, Transform, export_type
from transforms.dksh.working import build as build_working

HERE = Path(__file__).parent

# Output column letters in the template (row 5 headers)
COLS = [
    "Reference", "SONumber", "SaleType", "EFillingType", "Client", "ClientNumber", "Client PO",
    "BillToEN", "BillToKH", "DeliverToEN", "DeliverToKH", "Requestor", "Currency",
    "ExchageRateSource", "DiscountAccount", "MemoEN", "MemoKH", "RemarkEN", "RemarkKH", "Date",
    "DueDate", "Note1", "Note2", "Item Type", "ItemNo.", "Cost Center", "User Office", "Warehouse",
    "User Name", "Truck", "Helper", "Segment7", "Contract - Fixed Asset", "Segment9", "Segment10",
    "DescriptionEN", "DescriptionKH", "BatchNo", "ExpiryDate", "QuantityOrdered", "QuantitySent",
    "SalePrice", "AccountsRreceivableAccount", "GL Account", "Amount", "DiscountAmount",
    "Special Tax", "Special TaxAmount", "Tax", "TaxAmount", "Project", "CalculateTaxBeforeDis",
    "Generate DO", "DO Date", "InvoiceNumber", "FormType",
]

CONSTANTS = {
    "SaleType": "Commercial", "EFillingType": "Non VAT", "Currency": "Dollar",
    "ExchageRateSource": "Exchange Rate 2024", "Item Type": "Inventory", "Cost Center": "03-DKSH",
    "User Office": "01-Office", "Warehouse": "Main Warehouse", "User Name": "01-Office",
    "Truck": "01-Office", "Helper": "01-Office", "Segment7": "default",
    "Contract - Fixed Asset": "default", "Segment9": "default", "Segment10": "default",
    "QuantityOrdered": "0", "AccountsRreceivableAccount": "1210 : Customer Account Receivable",
    "DiscountAmount": "$0.00", "Special Tax": "", "Special TaxAmount": "$0.00", "Tax": "Non VAT",
    "TaxAmount": "$0.00", "Project": "01-Depo Kith Bun", "CalculateTaxBeforeDis": "False",
    "Generate DO": "False",
}


def load_template():
    """The accounting import sheet exactly as Sreyoun's finished files look (fonts, yellow columns,
    widths, frozen header). Data rows are empty but pre-formatted."""
    wb = openpyxl.load_workbook(HERE / "template.xlsx")
    ws = wb.active
    return wb, ws, ws.max_row


def new_import_workbook():
    """Blank 'Sale Send Items Transactions' import sheet (same header as the accounting template)."""
    from openpyxl.styles import Font
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sale Send Items Transactions"
    bold = Font(bold=True)
    ws["A1"], ws["B1"] = "Company Name:", "KITH BUN TRADING"
    ws["A2"], ws["B2"] = "Export Type:", "Sale Send Items Transactions"
    ws["A3"], ws["B3"] = "Export Date:", dt.datetime(2024, 11, 3, 15, 36, 10)
    ws["B3"].number_format = "dddd, mmmm dd, yyyy"
    for c in ("A1", "B1", "A2", "A3"):
        ws[c].font = bold
    for i, name in enumerate(COLS, 1):
        ws.cell(row=5, column=i, value=name).font = bold
    return wb


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _num(v) -> float:
    if v in (None, "", " "):
        return 0.0
    return float(str(v).replace(",", ""))


def _read_export(path, header_row=5):
    ws = openpyxl.load_workbook(path, read_only=True, data_only=True).active
    rows = ws.iter_rows(min_row=header_row, values_only=True)
    header = [_s(h) for h in next(rows)]
    for r in rows:
        if r and any(c not in (None, "") for c in r):
            yield dict(zip(header, (_s(c) for c in r)))


def is_report(path) -> bool:
    try:
        wb = openpyxl.load_workbook(path, read_only=True)
        if "OS Monthly" not in wb.sheetnames:
            return False
        hdr = next(wb["OS Monthly"].iter_rows(min_row=3, max_row=3, values_only=True))
        return "Billing No." in hdr and "Customer Code" in hdr
    except Exception:
        return False


HEADER_ROW_REPORT = 3


def read_report(path):
    ws = openpyxl.load_workbook(path, read_only=True, data_only=True)["OS Monthly"]
    rows = ws.iter_rows(min_row=3, values_only=True)
    header = [_s(h) for h in next(rows)]
    out = []
    for n, r in enumerate(rows, HEADER_ROW_REPORT + 1):
        d = dict(zip(header, r))
        d["_row"] = n
        if not _s(d.get("Billing No.")):
            continue
        out.append(d)
    return out


class DKSH(Transform):
    key = "dksh"
    title = "DKSH sales import (Sreyoun)"
    inputs = {
        "report": "DKSH RAW data sales report (sheet 'OS Monthly')",
        "items": "Items export from the accounting system",
        "clients": "Clients export from the accounting system",
    }
    # every batch is used once (consumed on #done), so all three files come with each batch
    sticky: set[str] = set()

    def classify(self, path):
        if is_report(path):
            return "report"
        et = export_type(path)
        if et == "Items":
            return "items"
        if et == "Clients":
            return "clients"
        return None

    def run(self, files: dict, out_dir: Path, memory: dict | None = None) -> Result:
        memory = memory if memory is not None else {}
        cmap = memory.setdefault("client_map", {})  # customer code -> client number
        report = read_report(files["report"])

        item_by_mfr = {}
        for it in _read_export(files["items"]):
            m = it.get("ManufactureNumber", "")
            if m and m not in item_by_mfr:
                item_by_mfr[m] = it["ItemNumber"]

        clients_by_code: dict[str, list[tuple[str, str]]] = {}
        name_of = {}
        for c in _read_export(files["clients"]):
            name_of[c["ClientNumber"]] = c["ClientName"]
            code = c.get("PhoneNumber3", "")
            if code:
                clients_by_code.setdefault(code, []).append((c["ClientName"], c["ClientNumber"]))

        lines, dropped_returns, kept = [], 0, []
        missing_items, missing_clients = {}, {}
        day = None
        for d in report:
            amount = _num(d.get("Net Sales - Incl VAT"))
            reason = _s(d.get("Return Reason"))
            if amount < 0 or reason.upper().startswith("RUD"):
                dropped_returns += 1
                continue
            kept_row = {"row": d["_row"]}
            kept.append(kept_row)
            qty = _num(d.get("Sales Qty"))
            if qty == 0:
                qty = _num(d.get("FOC Qty"))
                amount = 0.0
            if qty == 0:
                kept_row.update(item=item_by_mfr.get(_s(d.get("Product Code")), ""),
                                client_no="", client_name="")
                continue
            bdate = _s(d.get("Billing Date"))
            if isinstance(d.get("Billing Date"), (dt.date, dt.datetime)):
                bdate = d["Billing Date"].strftime("%d/%m/%Y")
            day = day or bdate

            pcode = _s(d.get("Product Code"))
            item = item_by_mfr.get(pcode)
            if not item:
                missing_items[pcode] = _s(d.get("Product Name"))

            ccode = _s(d.get("Customer Code"))
            matches = clients_by_code.get(ccode, [])
            num = memory.get("once", {}).get(ccode) or cmap.get(ccode)
            client = (name_of[num], num) if num in name_of else None
            if client:
                pass
            elif len(matches) == 1:
                client = matches[0]
            elif len(matches) > 1:
                pref = [m for m in matches if m[0].startswith("Sale DKSH")]
                client = (pref or matches)[0]
            if not client:
                missing_clients[ccode] = _s(d.get("Customer Name"))
            kept_row.update(item=item or "", client_no=client[1] if client else "",
                            client_name=client[0] if client else "")

            lines.append({
                "billing": _s(d.get("Billing No.")), "date": bdate.replace("/", "-"),
                "item": item or "", "client": client, "qty": int(qty) if float(qty).is_integer() else qty,
                "amount": round(amount, 2), "ccode": ccode, "cname": _s(d.get("Customer Name")),
                "pcode": pcode,
            })

        lines.sort(key=lambda x: x["billing"])  # stable: keeps report order within a bill

        wb, ws, styled_rows = load_template()
        col = {name: i + 1 for i, name in enumerate(COLS)}
        for i, ln in enumerate(lines):
            r = 6 + i
            if r > styled_rows:  # more lines than the template pre-formats: copy row 6's look
                for c in range(1, len(COLS) + 1):
                    ws.cell(row=r, column=c)._style = copy(ws.cell(row=6, column=c)._style)
            vals = dict(CONSTANTS)
            vals.update({
                "Reference": ln["billing"], "Date": ln["date"], "DueDate": ln["date"],
                "ItemNo.": ln["item"], "DescriptionEN": ln["item"], "DescriptionKH": ln["item"],
                "Client": ln["client"][0] if ln["client"] else "",
                "ClientNumber": ln["client"][1] if ln["client"] else "",
                "QuantitySent": ln["qty"], "Amount": ln["amount"], "SalePrice": f"=AS{r}/AO{r}",
            })
            for k, v in vals.items():
                ws.cell(row=r, column=col[k], value=v)

        stamp = (day or dt.date.today().strftime("%d/%m/%Y"))
        d_, m_, y_ = stamp.split("/")
        out = out_dir / f"{y_}-{m_}-{d_} DKSH Sale Send Items Transactions.xlsx"
        wb.save(out)
        work = build_working(files["report"], kept, out_dir / f"{y_}-{m_}-{d_} Sale DKSH.xlsx")

        notes = [f"{len(lines)} lines, {len({l['billing'] for l in lines})} invoices, "
                 f"{dropped_returns} return lines dropped."]
        warnings = []
        if missing_clients:
            warnings.append(
                f"{len(missing_clients)} customer code(s) not found in Clients (PhoneNumber3). "
                "Their Client cells are EMPTY, please fill them before importing:\n"
                + "\n".join(f"  {k}  {v}" for k, v in sorted(missing_clients.items())))
        if missing_items:
            warnings.append(
                f"{len(missing_items)} product code(s) not found in Items (ManufactureNumber):\n"
                + "\n".join(f"  {k}  {v}" for k, v in sorted(missing_items.items())))
        return Result(output=out, summary="\n".join(notes), warnings=warnings, lines=lines,
                      missing={k: v for k, v in sorted(missing_clients.items())}, extra=[work])

    # ---- teaching the bot which client a DKSH customer code belongs to ----
    SHORTCUTS = {"new": "CLT0003849", "ret": "CLT0004310"}

    def help_missing(self, missing: dict) -> str:
        lines = [f"{len(missing)} DKSH customer(s) have no client yet. Reply to this message with one line each:",
                 "`<customer code> <client number>`, or use `new` (Sale DKSH.New Customer.3 Day) "
                 "or `ret` (DKSH Stock Retune To KB).", ""]
        lines += [f"`{k}`  {v}" for k, v in missing.items()]
        lines += ["", "Example: `281062374 CLT0002130`", "Or send /skip to get the file with these clients left empty."]
        return "\n".join(lines)

    def apply_answers(self, text: str, files: dict, memory: dict) -> tuple[dict, list[str]]:
        """Parse 'code client' lines. Returns (one-off picks for this run, errors).
        Real clients are remembered; the two catch-alls are only used for this run."""
        names = {c["ClientNumber"]: c["ClientName"] for c in _read_export(files["clients"])}
        cmap = memory.setdefault("client_map", {})
        once, errors = {}, []
        for raw in text.splitlines():
            parts = raw.replace(",", " ").replace("=", " ").split()
            if len(parts) < 2:
                continue
            code, num = parts[0], parts[1]
            num = self.SHORTCUTS.get(num.lower(), num.upper())
            if num not in names:
                errors.append(f"{num} is not in the Clients file")
                continue
            if num in self.SHORTCUTS.values():
                once[code] = num
            else:
                cmap[code] = num
        return once, errors


TRANSFORM = DKSH()
