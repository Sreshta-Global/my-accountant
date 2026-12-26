"""The TDS check as one Excel working paper: summary by section, one sheet per kind of deviation found, and the ledger mapping used."""

from __future__ import annotations

import io
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.audit import tds_rules as tr
from app.audit import tds_setup as ts
from app.audit.excel import BOLD, DATE, HEAD, MONEY, WHITE, _val
from app.audit.tds import CHECKS

WRAP = Alignment(wrap_text=True, vertical="top")


def _safe(v):
    """Text from the books is never taken as a formula."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@" else v


def sheet_name(title: str) -> str:
    """Excel takes at most 31 characters, and none of []:*?/\\ in a sheet's name."""
    return re.sub(r"\s+", " ", re.sub(r"[\[\]:*?/\\]", " ", title))[:31].strip()


def _head(sh, cells) -> None:
    sh.append(cells)
    for c in sh[sh.max_row]:
        c.fill, c.font, c.alignment = HEAD, WHITE, Alignment(wrap_text=True, vertical="center")


def workbook(db, run, client_name: str, org, findings: list, users: dict[int, str], lock: dict | None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    stats = run.stats or {}
    p = stats.get("payer") or {}
    conf = stats.get("mapping_confirmed")
    ws.append([f"TDS check, FY {stats.get('fy', '')}" + ("" if lock else " (DRAFT)")])
    ws["A1"].font = Font(bold=True, size=14)
    act = "Income-tax Act, 2025 (sums from 1 April 2026)" if run.period_from.isoformat() >= tr.NEW_ACT else "Income-tax Act, 1961"
    for label, v in [("Client", client_name), ("Books", org.name), ("Period", f"{run.period_from:%d-%b-%Y} to {run.as_of:%d-%b-%Y}"), ("Law applied", act),
                     ("Deductor", ts.KINDS.get(p.get("kind") or "", "")), ("Run on", f"{run.created_at:%d-%b-%Y %H:%M} UTC"),
                     ("Source", "Vouchers read from Tally" if stats.get("source") == "tally" else "Read from Zoho Books (read only)"),
                     ("Ledger mapping", f"Confirmed by {conf['by']} on {conf['at'][:10]}" if conf else "Not confirmed by a firm admin"),
                     ("Status", f"Finalised by {lock['by']} on {lock['at'][:10]}" if lock else "Draft")]:
        ws.append([label, _safe(v)])
    if run.status == "partial":
        ws.append(["Note", f"Not everything could be read ({stats.get('stopped') or ''}). Run again to read the rest."])
    for n in stats.get("notes") or []:
        ws.append(["Note", _safe(n)])
    ws.append([])
    _head(ws, ["Section", "Covers", "Parties", "Amount before GST", "Liable to TDS", "TDS due", "TDS on the entries", "Shortfall", "Expense at risk (30%)", "Flags"])
    first = ws.max_row + 1
    for s in stats.get("tds_summary") or []:
        ws.append([s["cite"], s["label"], s["parties"], s["amount"], s["liable"], s["due"], s["deducted"], s["shortfall"], s["disallow"], s["flags"]])
    last = ws.max_row
    if last >= first:
        ws.append(["Total", "", ""] + [f"=SUM({c}{first}:{c}{last})" for c in "DEFGHIJ"])
        for c in ws[ws.max_row]:
            c.font = BOLD
        for row in ws.iter_rows(min_row=first, max_row=last + 1, min_col=4, max_col=9):
            for c in row:
                c.number_format = MONEY
    ws.append([])
    by: dict[str, list] = {}
    for f in findings:
        by.setdefault(f.check, []).append(f)
    _head(ws, ["Deviation", "What it means", "Count", "Amount", "TDS involved", "Reviewed"])
    for code, title, about, _ in CHECKS:
        rows = by.get(code, [])
        ws.append([title, about, len(rows), float(sum(f.amount or 0 for f in rows)), float(sum(f.tax or 0 for f in rows)), sum(1 for f in rows if f.reviewed)])
        ws.cell(ws.max_row, 2).alignment = WRAP
        ws.cell(ws.max_row, 4).number_format = ws.cell(ws.max_row, 5).number_format = MONEY
    for col, w in zip("ABCDEFGHIJ", (30, 62, 10, 18, 18, 16, 18, 16, 20, 10)):
        ws.column_dimensions[col].width = w

    for code, title, _about, cols in CHECKS:
        rows = by.get(code, [])
        if not rows:
            continue
        sh = wb.create_sheet(sheet_name(title))
        _head(sh, [lb for _, lb, _ in cols] + ["Reviewed", "Remark", "Reviewed by"])
        for f in rows:
            sh.append([_safe(_val(f.data.get(k), t)) for k, _, t in cols] +
                      ["Yes" if f.reviewed else "", _safe(f.remark or ""), users.get(f.reviewed_by, "") if f.reviewed_by else ""])
        end = len(rows) + 1
        sh.cell(end + 1, 1, "Total").font = BOLD
        for i, (k, lb, t) in enumerate(cols, start=1):
            L = get_column_letter(i)
            for cell in sh[L][1:]:
                if t in ("money", "date"):
                    cell.number_format = MONEY if t == "money" else DATE
            if t == "money" and k not in ("limit", "year_total"):
                sh.cell(end + 1, i, f"=SUBTOTAL(9,{L}2:{L}{end})").font = BOLD
            sh.column_dimensions[L].width = {"money": 16, "date": 13}.get(t, 44 if k in ("problem", "text") else min(34, max(14, len(lb) + 2)))
        sh.column_dimensions[get_column_letter(len(cols) + 2)].width = 40
        sh.auto_filter.ref = f"A1:{get_column_letter(len(cols) + 3)}{end}"
        sh.freeze_panes = "A2"

    used = stats.get("mapping") or {}
    sh = wb.create_sheet("Ledger mapping")
    _head(sh, ["Ledger", "Section", "Covers"])
    for name in sorted(used, key=lambda n: (used[n], n.lower())):
        sh.append([_safe(name), tr.label(used[name], run.period_from.isoformat()), tr.SECTIONS[used[name]][0]])
    for col, w in zip("ABC", (46, 34, 52)):
        sh.column_dimensions[col].width = w
    sh.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
