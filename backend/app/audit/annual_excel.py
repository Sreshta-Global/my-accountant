"""The year's whole annual working as one workbook: a cover, the annual ITC statement, GSTR-9, GSTR-9C and every working behind them.
Marked DRAFT until the year is locked, FINAL (with who locked it and when) after."""

from __future__ import annotations

import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from app.audit import gstr9_excel as gx
from app.audit import itc_review_excel as rx
from app.audit import recon_excel as re_x

BOX, HEAD, WHITE, BOLD, SUB, MONEY = re_x.BOX, re_x.HEAD, re_x.WHITE, re_x.BOLD, re_x.SUB, re_x.MONEY


def _when(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return f"{datetime.fromisoformat(iso):%d-%b-%Y %H:%M} UTC"
    except ValueError:
        return iso


def _annual(wb, w: dict, client_name: str, used: set) -> None:
    ws = wb.create_sheet(re_x._name("Annual ITC statement", used))
    ws.append([f"GST – ITC Reconciliation for FY {w['fy']}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"{client_name} · GSTIN {w['gstin']}"])
    ws.append([])
    ws.append(["Sl. No.", "Particulars", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Source", "Changed by hand"])
    for c in ws[4]:
        c.fill, c.font, c.border = HEAD, WHITE, BOX
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in (w.get("annual") or {}).get("rows") or []:
        v = r["value"]
        changed = ""
        if r.get("changed"):
            comp = r["computed"]
            changed = (f"{r['note']}{' (' + r['by'] + ')' if r.get('by') else ''} (worked out: CGST {comp['cgst']:,.2f}, SGST "
                       f"{comp['sgst']:,.2f}, IGST {comp['igst']:,.2f})")
        ws.append([int(r["no"]) if r["no"].isdigit() else "", r["text"], v["cgst"], v["sgst"], v["igst"], r.get("source", ""), changed])
        for c in range(1, 8):
            cell = ws.cell(ws.max_row, c)
            cell.border = BOX
            if c in (3, 4, 5):
                cell.number_format = MONEY
            if c in (6, 7):
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            if r["total"]:
                cell.font, cell.fill = BOLD, SUB
    for col, wd in zip("ABCDEFG", (8, 50, 16, 16, 16, 60, 40)):
        ws.column_dimensions[col].width = wd
    ws.freeze_panes = "C5"


def _changes(w: dict) -> list[list]:
    out = []
    for r in (w.get("annual") or {}).get("rows") or []:
        if r.get("changed"):
            v = r["value"]
            out.append(["Annual ITC statement", f"Line {r['no']}", r["text"], r.get("note", ""), r.get("by", ""),
                        f"CGST {v['cgst']:,.2f} · SGST {v['sgst']:,.2f} · IGST {v['igst']:,.2f}"])
    for form, name in (("gstr9", "GSTR-9"), ("gstr9c", "GSTR-9C")):
        for r in ((w.get("forms") or {}).get(form)) or []:
            if r.get("changed"):
                v = r["value"]
                out.append([name, r["code"], r["text"], r.get("note", ""), r.get("by", ""),
                            " · ".join(f"{k} {v[k]:,.2f}" for k in ("taxable", "cgst", "sgst", "igst", "cess") if v.get(k))])
    return out


def workbook(w: dict, lock: dict | None, client_name: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Cover"
    used = {"Cover"}
    final = lock is not None
    ws.append([f"Annual GST working · FY {w['fy']}"])
    ws["A1"].font = Font(bold=True, size=15)
    ws.append(["FINAL" if final else "DRAFT"])
    ws["A2"].font = Font(bold=True, size=14, color="2E7D32" if final else "C00000")
    reco, chk = w.get("reco") or {}, w.get("check_run") or {}
    appr = w.get("approvals") or {}
    rows = [("Client", client_name), ("GSTIN", w["gstin"]), ("Financial year", w["fy"]),
            ("Status", f"Locked by {lock['by']} on {_when(lock['at'])}" if final else "Not locked: figures can still change"),
            ("Returns vs books run", f"#{reco['id']}, {_when(reco.get('created_at'))}, books from "
                                     f"{'uploaded files' if reco.get('source') == 'upload' else 'Zoho'}" if reco else "None"),
            ("GST checks run", f"#{chk['id']}, {chk['from']} to {chk['to']}, {_when(chk.get('at'))}" if chk else "None for the year"),
            ("GSTR-1 vs books", f"Approved by {appr['gstr1']['by']} on {_when(appr['gstr1']['at'])}" if appr.get("gstr1") else "Not approved"),
            ("ITC review", f"Approved by {appr['itc']['by']} on {_when(appr['itc']['at'])}" if appr.get("itc") else "Not approved"),
            ("Prepared", _when(w.get("built_at")))]
    for k, v in rows:
        ws.append([k, v])
        ws.cell(ws.max_row, 1).font = BOLD
    for m in w.get("missing") or []:
        ws.append(["Still to do", m])
    sheets: list[str] = []

    def note(name):
        sheets.append(name)

    ch = _changes(w)
    ws.append([])
    ws.append(["Figures changed or typed by hand"])
    ws.cell(ws.max_row, 1).font = Font(bold=True, size=12)
    ws.append(["Where", "Line", "Particulars", "Reason", "By", "Figures"])
    for c in ws[ws.max_row]:
        c.fill, c.font = HEAD, WHITE
    for r in ch or [["None", "", "", "", "", ""]]:
        ws.append(r)
        ws.cell(ws.max_row, 4).alignment = Alignment(wrap_text=True, vertical="top")
    notes = list(w.get("warnings") or []) + list((w.get("forms") or {}).get("warnings") or [])
    if notes:
        ws.append([])
        ws.append(["Notes"])
        ws.cell(ws.max_row, 1).font = Font(bold=True, size=12)
        for n in notes:
            ws.append(["", n])
    contents_at = ws.max_row + 2

    if w.get("annual"):
        _annual(wb, w, client_name, used)
        note("Annual ITC statement")
    forms = w.get("forms")
    if forms:
        gx._sheet(wb, "GSTR-9", f"GSTR-9 Annual Return for FY {w['fy']}", forms["gstr9"], client_name, w["gstin"])
        gx._sheet(wb, "GSTR-9C", f"GSTR-9C Reconciliation Statement for FY {w['fy']}", forms["gstr9c"], client_name, w["gstin"])
        used |= {"GSTR-9", "GSTR-9C"}
        note("GSTR-9")
        note("GSTR-9C")
        if gx.hsn_sheet(wb, {**forms, "fy": w["fy"]}, client_name, w["gstin"]):
            used.add("GSTR-9 HSN 17-18")
            note("GSTR-9 HSN 17-18")
    rev = w.get("review")
    if rev and rev.get("lines"):
        name = re_x._name("ITC review lines", used)
        rx.lines_sheet(wb.create_sheet(name), rev)
        note(name)
    for d in w.get("checks") or []:
        re_x._detail_sheet(wb, d, used)
        note(wb.worksheets[-1].title)
    for t in [t for t in w.get("tables") or [] if {"title", "about", "sides", "rows", "total"} <= set(t)]:
        re_x._month_sheet(wb, t, used)
        note(wb.worksheets[-1].title)
    for d in w.get("details") or []:
        re_x._detail_sheet(wb, d, used)
        note(wb.worksheets[-1].title)

    ws.cell(contents_at, 1, "Sheets in this workbook").font = Font(bold=True, size=12)
    for i, n in enumerate(sheets, start=1):
        c = ws.cell(contents_at + i, 1, n)
        c.hyperlink = f"#'{n}'!A1"
        c.font = Font(color="0563C1", underline="single")
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 60
    for col, wd in zip("CDEF", (40, 50, 18, 50)):
        ws.column_dimensions[col].width = wd
    mark = f"FINAL · locked by {lock['by']}" if final else "DRAFT · not locked"
    for sh in wb.worksheets:
        sh.oddHeader.center.text = mark
        sh.oddFooter.center.text = f"{client_name} · GSTIN {w['gstin']} · FY {w['fy']} · page &P of &N"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
