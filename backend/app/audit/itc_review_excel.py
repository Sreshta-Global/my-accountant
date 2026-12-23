"""The ITC review as a workbook: a summary by status and one sheet of lines, grouped as on screen."""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

MONEY = "#,##0.00;(#,##0.00);-"
HEAD = PatternFill("solid", fgColor="DDE6F0")


def workbook(rev: dict, client_name: str, gstin: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    st, groups = rev["statuses"], rev["groups"]
    ws.append([f"ITC review for FY {rev['fy']}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([client_name + (f" · GSTIN {gstin}" if gstin else "")])
    a = rev.get("approval")
    ws.append([f"Approved by {a['by']} on {a['at'][:10]}" if a else "Not approved yet"])
    ws.append([])
    ws.append(["Status", "Lines", "Taxable value", "IGST", "CGST", "SGST", "Cess"])
    for c in ws[ws.max_row]:
        c.font, c.fill = Font(bold=True), HEAD
    for k, label in list(st.items()) + [("open", "No status yet")]:
        t = rev["totals"].get(k)
        if t:
            ws.append([label, t["count"], t["taxable"], t["igst"], t["cgst"], t["sgst"], t["cess"]])
            for c in ws[ws.max_row][2:]:
                c.number_format = MONEY
    ws.column_dimensions["A"].width = 30
    for col in "BCDEFG":
        ws.column_dimensions[col].width = 16

    lines_sheet(wb.create_sheet("Lines"), rev)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def lines_sheet(ws, rev: dict) -> None:
    st, groups = rev["statuses"], rev["groups"]
    cols = ["Group", "Type", "Supplier GSTIN", "Supplier", "Number", "Date", "Return", "Return period", "2A/2B taxable", "2A/2B ITC",
            "Books taxable", "Books ITC", "Difference ITC", "Suggested", "Why", "Status", "Note", "Set by", "From FY"]
    ws.append(cols)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), HEAD
    for ln in rev["lines"]:
        t, b = ln.get("two") or {}, ln.get("books") or {}
        diff = (ln["two_tax"] or 0) - (ln["books_tax"] or 0) if ln["two_tax"] is not None and ln["books_tax"] is not None else None
        ws.append([groups.get(ln["group"], ln["group"]) + ("" if ln["seen"] else " (no longer found)"), ln["doc_type"], ln["gstin"], ln["party"],
                   ln["no"], ln["date"], (t.get("kind") or "").replace("GSTR", "GSTR-"), t.get("period"), t.get("taxable"), ln["two_tax"],
                   b.get("taxable"), ln["books_tax"], diff, st.get(ln["suggested"] or "", ""), ln["why"], st.get(ln["effective"] or "", ""),
                   ln["note"], ln["set_by"], ln["origin_fy"]])
        for c in ws[ws.max_row][8:13]:
            c.number_format = MONEY
    for col, w in zip("ABCDEFGHIJKLMNOPQRS", (24, 11, 17, 30, 18, 11, 9, 10, 14, 13, 14, 13, 13, 22, 40, 22, 30, 14, 9)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
