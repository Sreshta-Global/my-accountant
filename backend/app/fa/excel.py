"""The fixed asset register as an Excel workbook: asset by asset (Companies Act), the class summary, and the Income Tax
depreciation chart block by block. Totals and closing figures are formulas, so the sheet can be checked by hand."""

from __future__ import annotations

import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.fa.rates import CLASS_LABELS, CLASSES
from app.fs.excel import BOLD, NUM, TITLE, TOP, TOTAL, _a4, _hdr

SMALL = Font(italic=True, size=9)


def _n(v) -> float:
    return float(Decimal(str(v or 0)))


def _put(ws, r, c, v, fmt=NUM, bold=False, border=None):
    cell = ws.cell(row=r, column=c, value=v)
    if fmt and (isinstance(v, (int, float)) or (isinstance(v, str) and v.startswith("="))):
        cell.number_format = fmt
    if bold:
        cell.font = BOLD
    if border:
        cell.border = border
    return cell


def _far_sheet(ws, client: str, s, yr: dict) -> None:
    ws["A1"] = client
    ws["A1"].font = TITLE
    meth = "straight line method" if yr["method"] == "slm" else "written down value method"
    ws["A2"] = f"Fixed asset register for the year {s.period_from:%d-%b-%Y} to {s.period_to:%d-%b-%Y} (Companies Act, {meth})"
    ws["A2"].font = BOLD
    hdr = ["Asset no", "Description", "Vendor", "Bill no", "Bill date", "Put to use", "Life (yrs) / rate %",
           f"Cost at {s.period_from:%d-%b-%Y}", "Additions", "Deletions", f"Cost at {s.period_to:%d-%b-%Y}",
           f"Depreciation to {s.period_from:%d-%b-%Y}", "For the year", "On deletions", f"Depreciation to {s.period_to:%d-%b-%Y}",
           f"WDV at {s.period_to:%d-%b-%Y}", f"WDV at {s.period_from:%d-%b-%Y}", "Remarks"]
    _hdr(ws, 4, hdr)
    for i in range(1, len(hdr) + 1):
        ws.cell(row=4, column=i).alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[4].height = 45
    ws.freeze_panes = "C5"
    r = 5
    sub_rows = []
    for c in CLASSES:
        rows = [x for x in yr["rows"] if x["asset"]["cls"] == c]
        if not rows:
            continue
        ws.cell(row=r, column=1, value=CLASS_LABELS[c]).font = BOLD
        r += 1
        first = r
        for x in rows:
            a = x["asset"]
            ws.cell(row=r, column=1, value=a["asset_no"])
            ws.cell(row=r, column=2, value=a["name"])
            ws.cell(row=r, column=3, value=a["vendor"])
            ws.cell(row=r, column=4, value=a["bill_no"])
            for ci, k in ((5, "bill_date"), (6, "put_to_use")):
                if a.get(k):
                    ws.cell(row=r, column=ci, value=a[k]).number_format = "dd-mm-yyyy"
            if x["rate"] is not None:
                ws.cell(row=r, column=7, value=f"{x['rate'].normalize():f}%")
            elif x["life"] is not None:
                ws.cell(row=r, column=7, value=float(x["life"]))
            else:
                ws.cell(row=r, column=7, value="Not depreciated")
            _put(ws, r, 8, _n(x["open_cost"]))
            _put(ws, r, 9, _n(x["add"]))
            _put(ws, r, 10, _n(x["ded"]))
            _put(ws, r, 11, f"=H{r}+I{r}-J{r}")
            _put(ws, r, 12, _n(x["open_dep"]))
            _put(ws, r, 13, _n(x["dep"]))
            _put(ws, r, 14, _n(x["dep_out"]))
            _put(ws, r, 15, f"=L{r}+M{r}-N{r}")
            _put(ws, r, 16, f"=K{r}-O{r}")
            _put(ws, r, 17, f"=H{r}-L{r}")
            notes = []
            if x["note"]:
                notes.append(x["note"].capitalize())
            if x["ded"]:
                notes.append(f"Sold {a['disposal_date']:%d-%b-%Y} for {_n(x['sale']):,.2f}; "
                             f"{'profit' if x['gain'] >= 0 else 'loss'} {abs(_n(x['gain'])):,.2f}")
            if a.get("source") == "manual" and "difference" in (a.get("name") or ""):
                notes.append("Balancing item")
            ws.cell(row=r, column=18, value="; ".join(notes) or None)
            r += 1
        ws.cell(row=r, column=2, value=f"Total: {CLASS_LABELS[c]}").font = BOLD
        for ci in range(8, 18):
            L = get_column_letter(ci)
            _put(ws, r, ci, f"=SUM({L}{first}:{L}{r - 1})", bold=True, border=TOP)
        sub_rows.append(r)
        r += 2
    ws.cell(row=r, column=2, value="Total").font = BOLD
    for ci in range(8, 18):
        L = get_column_letter(ci)
        _put(ws, r, ci, "=" + "+".join(f"{L}{x}" for x in sub_rows) if sub_rows else 0, bold=True, border=TOTAL)
    r += 2
    ws.cell(row=r, column=1, value="Depreciation is worked out from the date each asset was put to use, pro rata by days, "
            "with the useful life (Schedule II) or rate in force for each year.").font = SMALL
    for i, w in enumerate([10, 34, 22, 12, 11, 11, 10, 14, 13, 13, 14, 14, 13, 13, 14, 14, 14, 30], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=5, max_row=r, min_col=2, max_col=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    _a4(ws)


def _summary_sheet(ws, client: str, s, yr: dict) -> None:
    ws["A1"] = client
    ws["A1"].font = TITLE
    ws["A2"] = f"Fixed assets by class, year ended {s.period_to:%d-%b-%Y}"
    ws["A2"].font = BOLD
    hdr = ["Class", "Assets", "Cost at start", "Additions", "Deletions", "Cost at end", "Depreciation at start", "For the year",
           "On deletions", "Depreciation at end", "WDV at end", "WDV at start"]
    _hdr(ws, 4, hdr)
    for i in range(1, len(hdr) + 1):
        ws.cell(row=4, column=i).alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[4].height = 32
    r = 5
    for c in yr["classes"]:
        ws.cell(row=r, column=1, value=c["label"])
        ws.cell(row=r, column=2, value=c["count"])
        for ci, k in zip(range(3, 11), ("open_cost", "add", "ded", "close_cost", "open_dep", "dep", "dep_out", "close_dep")):
            _put(ws, r, ci, _n(c[k]))
        _put(ws, r, 11, f"=F{r}-J{r}")
        _put(ws, r, 12, f"=C{r}-G{r}")
        r += 1
    ws.cell(row=r, column=1, value="Total").font = BOLD
    for ci in range(3, 13):
        L = get_column_letter(ci)
        _put(ws, r, ci, f"=SUM({L}5:{L}{r - 1})" if r > 5 else 0, bold=True, border=TOTAL)
    if yr["gain"]:
        r += 2
        ws.cell(row=r, column=1, value=f"{'Profit' if yr['gain'] >= 0 else 'Loss'} on sale of assets: {abs(_n(yr['gain'])):,.2f}")
    for i, w in enumerate([26, 8, 14, 13, 13, 14, 14, 13, 13, 14, 14, 14], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    _a4(ws)


def _it_sheet(ws, client: str, s, yr: dict) -> None:
    it = yr["it"]
    ws["A1"] = client
    ws["A1"].font = TITLE
    ay = f"{s.period_to.year}-{str(s.period_to.year + 1)[2:]}"
    ws["A2"] = f"Depreciation as per the Income Tax Act, 1961: previous year ended {s.period_to:%d-%b-%Y} (AY {ay})"
    ws["A2"].font = BOLD
    hdr = ["Block of assets", "Rate %", "WDV at start", "Additions (180 days or more)", "Additions (less than 180 days)",
           "Sales / deductions", "WDV before depreciation", "Depreciation (full rate)", "Depreciation (half rate)",
           "Total depreciation", "WDV at end", "Short-term capital gain / (loss)"]
    _hdr(ws, 4, hdr)
    for i in range(1, len(hdr) + 1):
        ws.cell(row=4, column=i).alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[4].height = 45
    r = 5
    for b in it["blocks"]:
        if not any(b[k] for k in ("open", "add_full", "add_half", "ded", "close", "stcg")):
            continue
        ws.cell(row=r, column=1, value=b["label"])
        _put(ws, r, 2, float(b["rate"]), fmt="0.00")
        _put(ws, r, 3, _n(b["open"]))
        _put(ws, r, 4, _n(b["add_full"]))
        _put(ws, r, 5, _n(b["add_half"]))
        _put(ws, r, 6, _n(b["ded"]))
        if b["ceased"]:
            _put(ws, r, 7, 0)
            _put(ws, r, 8, 0)
            _put(ws, r, 9, 0)
        else:
            _put(ws, r, 7, f"=MAX(C{r}+D{r}+E{r}-F{r},0)")
            _put(ws, r, 8, _n(b["dep_full"]))
            _put(ws, r, 9, _n(b["dep_half"]))
        _put(ws, r, 10, f"=H{r}+I{r}")
        _put(ws, r, 11, f"=G{r}-J{r}")
        _put(ws, r, 12, _n(b["stcg"]))
        r += 1
    ws.cell(row=r, column=1, value="Total").font = BOLD
    for ci in range(3, 13):
        L = get_column_letter(ci)
        _put(ws, r, ci, f"=SUM({L}5:{L}{r - 1})" if r > 5 else 0, bold=True, border=TOTAL)
    r += 2
    notes = ["Assets are added to the block in the year they are put to use; half the rate applies to those used for less "
             "than 180 days in that year.", "Rates are those in force for the year (they can be changed from a date in the app)."]
    if it["rebuilt"]:
        notes.append(f"No opening WDV was entered, so the blocks are rebuilt from the register from {it['from']:%d-%b-%Y}. "
                     "Enter last year's closing WDV per block (from the tax computation) in the app if it differs.")
    for t in notes:
        ws.cell(row=r, column=1, value=t).font = SMALL
        r += 1
    adds = [(b, x) for b in it["blocks"] for x in b["additions"]]
    if adds:
        r += 1
        ws.cell(row=r, column=1, value="Additions during the year").font = BOLD
        r += 1
        _hdr(ws, r, ["Block", "Asset", "Put to use", "Cost", "Rate applied"])
        r += 1
        for b, x in adds:
            ws.cell(row=r, column=1, value=b["label"])
            ws.cell(row=r, column=2, value=x["name"])
            ws.cell(row=r, column=3, value=x["date"]).number_format = "dd-mm-yyyy"
            _put(ws, r, 4, _n(x["cost"]))
            ws.cell(row=r, column=5, value="Half (less than 180 days)" if x["half"] else "Full")
            r += 1
    for i, w in enumerate([34, 8, 14, 14, 14, 14, 14, 14, 14, 14, 14, 15], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=5, max_row=r, min_col=1, max_col=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    _a4(ws)


def workbook(client: str, s, reg: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "FAR"
    yr = reg["cur"]
    _far_sheet(ws, client, s, yr)
    _summary_sheet(wb.create_sheet("By class"), client, s, yr)
    _it_sheet(wb.create_sheet("Income Tax"), client, s, yr)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
