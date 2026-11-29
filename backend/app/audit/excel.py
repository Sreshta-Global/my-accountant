"""The audit run as one Excel workbook: a Summary sheet, then one sheet per check."""

from __future__ import annotations

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.audit.gst import CHECKS

HEAD = PatternFill("solid", fgColor="1F3A5F")
WHITE = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)
MONEY = "#,##0.00"
DATE = "DD-MMM-YYYY"


def _val(v, t):
    if v in (None, ""):
        return None
    if t == "date":
        try:
            return date.fromisoformat(str(v)[:10])
        except ValueError:
            return v
    if t in ("money", "int"):
        try:
            return float(v) if t == "money" else int(v)
        except (TypeError, ValueError):
            return v
    return v


def workbook(run, client_name: str, org_name: str, findings: list, users: dict[int, str]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    stats = run.stats or {}
    ws.append(["GST audit"])
    ws["A1"].font = Font(bold=True, size=14)
    for label, v in [("Client", client_name), ("Books", org_name), ("Period", f"{run.period_from:%d-%b-%Y} to {run.period_to:%d-%b-%Y}"),
                     ("Checked as on", f"{run.as_of:%d-%b-%Y}"), ("Run on", f"{run.created_at:%d-%b-%Y %H:%M} UTC"),
                     ("Source", "Read from Zoho Books (read only)")]:
        ws.append([label, v])
    if run.status == "partial":
        ws.append(["Note", f"Not every document could be read ({stats.get('pending', 0)} still to read: {stats.get('stopped') or ''}). "
                           "Run again to read the rest."])
    ws.append([])
    ws.append(["Check", "Exceptions", "Amount", "Tax involved", "Reviewed", "What it means"])
    for c in ws[ws.max_row]:
        c.fill, c.font = HEAD, WHITE
    by = {}
    for f in findings:
        by.setdefault(f.check, []).append(f)
    for code, title, about, _ in CHECKS:
        rows = by.get(code, [])
        ws.append([title, len(rows), float(sum(f.amount or 0 for f in rows)), float(sum(f.tax or 0 for f in rows)),
                   sum(1 for f in rows if f.reviewed), about])
        ws.cell(ws.max_row, 3).number_format = ws.cell(ws.max_row, 4).number_format = MONEY
        ws.cell(ws.max_row, 6).alignment = Alignment(wrap_text=True, vertical="top")
    r42 = stats.get("rule42") or {}
    if r42.get("exempt_turnover"):
        ws.append([])
        ws.append(["Rules 42/43", f"Nil-rated, exempt and non-GST sales are {r42.get('exempt_share')}% of sales in the period "
                                  f"({r42.get('exempt_turnover'):,.2f} of {r42.get('turnover'):,.2f}). Common credit needs reversing in that share."])
    for col, w in zip("ABCDEF", (28, 12, 16, 16, 10, 90)):
        ws.column_dimensions[col].width = w

    for code, title, _about, cols in CHECKS:
        sh = wb.create_sheet(title[:31])
        heads = [label for _, label, _ in cols] + ["Reviewed", "Remark", "Reviewed by"]
        sh.append(heads)
        for c in sh[1]:
            c.fill, c.font = HEAD, WHITE
            c.alignment = Alignment(wrap_text=True, vertical="center")
        rows = by.get(code, [])
        for f in rows:
            sh.append([_val(f.data.get(k), t) for k, _, t in cols] +
                      ["Yes" if f.reviewed else "", f.remark or "", users.get(f.reviewed_by, "") if f.reviewed_by else ""])
        for i, (_, label, t) in enumerate(cols, start=1):
            letter = get_column_letter(i)
            fmt = MONEY if t == "money" else DATE if t == "date" else None
            if fmt:
                for cell in sh[letter][1:]:
                    cell.number_format = fmt
            width = {"money": 15, "date": 13, "int": 10}.get(t, min(40, max(12, len(label) + 2)))
            sh.column_dimensions[letter].width = width
        n = len(cols)
        sh.column_dimensions[get_column_letter(n + 2)].width = 40
        if rows:
            total_row = len(rows) + 2
            sh.cell(total_row, 1, "Total").font = BOLD
            for i, (_, _, t) in enumerate(cols, start=1):
                if t == "money" and i > 1:
                    L = get_column_letter(i)
                    c = sh.cell(total_row, i, f"=SUBTOTAL(9,{L}2:{L}{total_row - 1})")
                    c.font, c.number_format = BOLD, MONEY
            sh.auto_filter.ref = f"A1:{get_column_letter(len(heads))}{total_row - 1}"
        else:
            sh.append(["No exceptions found."])
        sh.freeze_panes = "A2"
        sh.row_dimensions[1].height = 32
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
