"""The returns-vs-books reconciliation as one workbook: Summary, the annual ITC statement, each month-wise table, the detail sheets."""

from __future__ import annotations

import io
import re
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.audit.recon import annual_rows

HEAD = PatternFill("solid", fgColor="1F3A5F")
SUB = PatternFill("solid", fgColor="DCE6F1")
DIFF = PatternFill("solid", fgColor="FDE9D9")
WHITE = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)
MONEY = "#,##0.00;(#,##0.00);-"
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)


def _name(s: str, used: set) -> str:
    n = re.sub(r"[\[\]:*?/\\]", "-", s)[:31]
    base, i = n, 2
    while n in used:
        n = f"{base[:28]}~{i}"
        i += 1
    used.add(n)
    return n


def _month_sheet(wb, t: dict, used: set) -> None:
    ws = wb.create_sheet(_name(t["title"], used))
    sides, measures = t["sides"], t["measures"]
    ws.append([t["title"]])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([t["about"]])
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=1 + len(sides) * len(measures) + 1)
    ws.row_dimensions[2].height = 32
    r = 4
    ws.cell(r, 1, "Month")
    ws.cell(r + 1, 1, "")
    col = 2
    for m in measures:
        ws.cell(r, col, m["label"])
        if len(sides) > 1:
            ws.merge_cells(start_row=r, start_column=col, end_row=r, end_column=col + len(sides) - 1)
        for i, s in enumerate(sides):
            ws.cell(r + 1, col + i, s)
        col += len(sides)
    ws.cell(r, col, "Note")
    for rr in (r, r + 1):
        for c in range(1, col + 1):
            cell = ws.cell(rr, c)
            cell.fill, cell.font, cell.border = HEAD, WHITE, BOX
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    row = r + 2
    for mrow in t["rows"] + [{"month": "Total", "cells": t["total"], "note": ""}]:
        ws.cell(row, 1, mrow["month"]).border = BOX
        col = 2
        for cells in mrow["cells"]:
            for i, v in enumerate(cells):
                c = ws.cell(row, col + i, v)
                c.number_format, c.border = MONEY, BOX
                if sides[i] == "Difference":
                    c.fill = DIFF
                    if v not in (None, 0) and abs(v) > 1:
                        c.font = Font(bold=True, color="C00000")
            col += len(sides)
        ws.cell(row, col, mrow.get("note") or "")
        if mrow["month"] == "Total":
            for c in range(1, col):
                ws.cell(row, c).font = BOLD
                ws.cell(row, c).fill = SUB
        row += 1
    ws.column_dimensions["A"].width = 10
    for c in range(2, col):
        ws.column_dimensions[get_column_letter(c)].width = 15
    ws.column_dimensions[get_column_letter(col)].width = 40
    ws.freeze_panes = ws.cell(r + 2, 2)


def _detail_sheet(wb, d: dict, used: set) -> None:
    ws = wb.create_sheet(_name(d["title"], used))
    ws.append([d["title"]])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([d["about"]])
    ws.append([])
    ws.append([c["label"] for c in d["columns"]])
    for c in ws[4]:
        c.fill, c.font = HEAD, WHITE
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for row in d["rows"]:
        vals = []
        for c in d["columns"]:
            v = row.get(c["key"])
            if c["type"] == "date" and v:
                try:
                    v = date.fromisoformat(str(v)[:10])
                except ValueError:
                    pass
            vals.append(v)
        ws.append(vals)
    for i, c in enumerate(d["columns"], start=1):
        L = get_column_letter(i)
        ws.column_dimensions[L].width = {"money": 15, "date": 13}.get(c["type"], 18 if c["key"] != "party" and c["key"] != "name" else 32)
        if c["type"] in ("money", "date"):
            for cell in ws[L][4:]:
                cell.number_format = MONEY if c["type"] == "money" else "DD-MMM-YYYY"
    if d["rows"]:
        ws.auto_filter.ref = f"A4:{get_column_letter(len(d['columns']))}{len(d['rows']) + 4}"
    else:
        ws.append(["No differences."])
    ws.freeze_panes = "A5"


def _annual_sheet(wb, rec, client_name: str, gstin: str, used: set, annual: dict | None = None) -> None:
    ws = wb.create_sheet(_name("Annual ITC reconciliation", used), 1)
    res = rec.result or {}
    rows = annual_rows(annual if annual is not None else res.get("annual") or {}, rec.overrides)
    ws.append([f"GST – ITC Reconciliation for FY {rec.fy}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.merge_cells("A1:G1")
    ws.append([f"{client_name}" + (f" · GSTIN {gstin}" if gstin else "")])
    ws.append([])
    ws.append(["Sl. No.", "Particulars", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Source", "Changed by hand"])
    for c in ws[4]:
        c.fill, c.font, c.border = HEAD, WHITE, BOX
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in rows:
        v = r["value"]
        changed = ""
        if r.get("changed"):
            comp = r["computed"]
            changed = f"{r['note']} (worked out: CGST {comp['cgst']:,.2f}, SGST {comp['sgst']:,.2f}, IGST {comp['igst']:,.2f})"
        ws.append([int(r["no"]) if r["no"].isdigit() else "", r["text"], v["cgst"], v["sgst"], v["igst"], r.get("source", ""), changed])
        row = ws.max_row
        for c in range(1, 8):
            cell = ws.cell(row, c)
            cell.border = BOX
            if c in (3, 4, 5):
                cell.number_format = MONEY
            if c in (6, 7):
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            if r["total"]:
                cell.font, cell.fill = BOLD, SUB
    for col, w in zip("ABCDEFG", (8, 50, 16, 16, 16, 60, 40)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "C5"


def workbook(rec, client_name: str, org_name: str, gstin: str, annual: dict | None = None) -> bytes:
    res = rec.result or {}
    wb = Workbook()
    used = {"Summary"}
    ws = wb.active
    ws.title = "Summary"
    ws.append([f"GST returns vs books · FY {rec.fy}"])
    ws["A1"].font = Font(bold=True, size=14)
    for lab, v in [("Client", client_name), ("GSTIN", gstin or ""), ("Books", f"{org_name} (Zoho Books, read only)"),
                   ("Run on", f"{rec.created_at:%d-%b-%Y %H:%M} UTC")]:
        ws.append([lab, v])
    ws.append([])
    ws.append(["Month", "GSTR-1", "GSTR-1A", "GSTR-3B", "GSTR-2A", "GSTR-2B"])
    for c in ws[ws.max_row]:
        c.fill, c.font = HEAD, WHITE
    cov = res.get("coverage") or {}
    for m in res.get("months") or []:
        k = cov.get(m["period"]) or {}
        ws.append([m["label"]] + [k[x].upper() if k.get(x) else ("" if x == "GSTR1A" else "not uploaded")
                                  for x in ("GSTR1", "GSTR1A", "GSTR3B", "GSTR2A", "GSTR2B")])
    ws.append([])
    ws.append(["Totals for the year", "", "", "Difference"])
    for c in ws[ws.max_row]:
        c.font = BOLD
    for t in res.get("tables") or []:
        if len(t["sides"]) == 3:
            for mi, m in enumerate(t["measures"]):
                a, b, d = t["total"][mi]
                ws.append([f"{t['title']}: {m['label']}", a, b, d])
                for c in ws[ws.max_row][1:4]:
                    c.number_format = MONEY
    for w in (res.get("warnings") or []):
        ws.append(["Warning", w])
    for col, w in zip("ABCDEF", (52, 18, 18, 18, 16, 16)):
        ws.column_dimensions[col].width = w
    _annual_sheet(wb, rec, client_name, gstin, used, annual)
    for t in res.get("tables") or []:
        _month_sheet(wb, t, used)
    for d in res.get("details") or []:
        _detail_sheet(wb, d, used)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
