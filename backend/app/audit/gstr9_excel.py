"""GSTR-9 and GSTR-9C as a workbook, table by table in the form's order, with where each figure comes from."""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

MONEY = "#,##0.00;(#,##0.00);-"
HEAD = PatternFill("solid", fgColor="DDE6F0")
TOTAL = PatternFill("solid", fgColor="F2F2F2")
CHANGED = PatternFill("solid", fgColor="FFF2CC")


def _sheet(wb, title: str, heading: str, rows: list[dict], client_name: str, gstin: str, first: bool = False) -> None:
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append([heading])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([client_name + (f" · GSTIN {gstin}" if gstin else "")])
    ws.append([])
    ws.append(["Table", "Particulars", "Value (₹)", "Central tax (₹)", "State / UT tax (₹)", "Integrated tax (₹)", "Cess (₹)", "Source",
               "Changed by hand"])
    for c in ws[4]:
        c.font, c.fill = Font(bold=True), HEAD
    for r in rows:
        if r["kind"] == "head":
            ws.append(["", r["text"]])
            ws[ws.max_row][1].font = Font(bold=True)
            continue
        v = r["value"]
        tax = [] if r.get("amount") else [v["cgst"], v["sgst"], v["igst"], v["cess"]]
        ws.append([r["code"], r["text"], v["taxable"], *(tax or [None] * 4), r["source"],
                   f"{r['note']} ({r['by']})" if r["changed"] else ""])
        row = ws[ws.max_row]
        for c in row[2:7]:
            c.number_format = MONEY
        if r["kind"] == "total":
            for c in row[:7]:
                c.fill, c.font = TOTAL, Font(bold=True)
        if r["changed"]:
            for c in row[2:7]:
                c.fill = CHANGED
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
    for col, w in zip("ABCDEFGHI", (7, 70, 16, 16, 16, 16, 12, 50, 36)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "C5"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0


HSN_COLS = ["HSN/SAC", "Description", "UQC", "Total quantity", "Rate (%)", "Taxable value (₹)", "Central tax (₹)", "State / UT tax (₹)",
            "Integrated tax (₹)", "Cess (₹)"]


def _hsn_block(ws, title: str, t: dict, rows: list[dict]) -> None:
    ws.append([title])
    ws[ws.max_row][0].font = Font(bold=True, size=12)
    if t.get("source"):
        ws.append([t["source"]])
    ws.append(HSN_COLS)
    for c in ws[ws.max_row]:
        c.font, c.fill = Font(bold=True), HEAD
    tot = [0.0] * 5
    for r in rows:
        vals = [r["taxable"], r["cgst"], r["sgst"], r["igst"], r["cess"]]
        tot = [a + b for a, b in zip(tot, vals)]
        ws.append([r["hsn"] or "(no HSN/SAC)", r.get("desc") or "", r.get("uqc") or "", r.get("qty") or None, r.get("rate"), *vals])
        for c in ws[ws.max_row][5:10]:
            c.number_format = MONEY
    ws.append(["Total", "", "", None, None, *[round(x, 2) for x in tot]])
    for c in ws[ws.max_row]:
        c.fill, c.font = TOTAL, Font(bold=True)
    for c in ws[ws.max_row][5:10]:
        c.number_format = MONEY
    ws.append([])


def hsn_sheet(wb, out: dict, client_name: str, gstin: str, title: str = "GSTR-9 HSN 17-18") -> bool:
    h = out.get("hsn")
    if not h:
        return False
    ws = wb.create_sheet(title)
    ws.append([f"GSTR-9 Tables 17 and 18: HSN-wise summary, FY {out['fy']}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([client_name + (f" · GSTIN {gstin}" if gstin else "")])
    ws.append([])
    _hsn_block(ws, "Table 17: HSN-wise summary of outward supplies", h["17"], h["17"]["rows"])
    if h["17"].get("books"):
        _hsn_block(ws, "For comparison: outward supplies in the books by HSN/SAC", {}, h["17"]["books"])
    _hsn_block(ws, "Table 18: HSN-wise summary of inward supplies", h["18"], h["18"]["rows"])
    for col, w in zip("ABCDEFGHIJ", (14, 40, 8, 14, 9, 18, 16, 16, 16, 12)):
        ws.column_dimensions[col].width = w
    return True


def workbook(out: dict, client_name: str, gstin: str) -> bytes:
    wb = Workbook()
    fy = out["fy"]
    _sheet(wb, "GSTR-9", f"GSTR-9 Annual Return for FY {fy}", out["gstr9"], client_name, gstin, first=True)
    _sheet(wb, "GSTR-9C", f"GSTR-9C Reconciliation Statement for FY {fy}", out["gstr9c"], client_name, gstin)
    hsn_sheet(wb, out, client_name, gstin)
    if out.get("warnings"):
        ws = wb.create_sheet("Notes")
        ws.append(["Notes"])
        for w in out["warnings"]:
            ws.append([w])
        ws.column_dimensions["A"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
