"""The fixed asset register as an Excel workbook: asset by asset (Companies Act), the class summary, and the Income Tax
depreciation chart block by block. Totals and closing figures are formulas, so the sheet can be checked by hand."""

from __future__ import annotations

import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.fa import engine
from app.fa.rates import CLASS_LABELS, CLASSES, Rates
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
    ws["A2"] = (f"Fixed assets: movement for the year {s.period_from:%d-%b-%Y} to {s.period_to:%d-%b-%Y} "
                f"({METHOD_LABEL.get(yr['method'], '')})")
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
    hdr = ["Class", "Rate", "Cost at start", "Additions", "Deletions", "Cost at end", "Depreciation at start", "For the year",
           "On deletions", "Depreciation at end", "WDV at end", "WDV at start"]
    _hdr(ws, 4, hdr)
    for i in range(1, len(hdr) + 1):
        ws.cell(row=4, column=i).alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[4].height = 32
    r = 5
    for c in yr["classes"]:
        ws.cell(row=r, column=1, value=c["label"])
        if c.get("rate") is not None:
            _put(ws, r, 2, _rate_text(c["rate"]), fmt="0.00%")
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


METHOD_LABEL = {"slm": "Companies Act, straight line method", "wdv": "Companies Act, written down value method",
                "it": "Income Tax Act rates, written down value"}


def _rate_text(v):
    if v is not None:
        return float(Decimal(str(v)) / 100)
    return None


def _dep_formula(a: dict, y: dict, cost_ref: str, prev_ref: str | None, prev_wdv, rates: Rates, method: str):
    """The year's depreciation as a formula on the asset's own cells, with what it comes to; None when the year's figure
    can't be put as a plain formula (a figure brought in, the last year of the life, a change of life)."""
    s, e = y["from"], y["to"]
    use, gone = engine.in_use_from(a), engine.dt(a.get("disposal_date"))
    if not use or use > e or (gone and s <= gone <= e):
        return None
    cost = Decimal(str(a["cost"]))
    first = s <= use <= e
    if not first and prev_ref is None:
        return None
    base, basev = (cost_ref, cost) if first else (prev_ref, Decimal(str(prev_wdv)))
    p = engine.book_params(a, rates, s, method)
    if method == "it":
        if not p["rate"]:
            return None
        r = Decimal(p["rate"])
        half = first and engine._days(use, e) < 180
        f = f"={base}*{_pc(r)}" + ("*50%" if half else "")
        return f"=ROUND({f[1:]},2)", engine.r2(basev * r / 100 / (2 if half else 1))
    lo = max(s, use)
    days, yd = engine._days(lo, e), engine._days(s, e)
    part = f"*{days}/{yd}" if days != yd else ""
    frac = Decimal(days) / Decimal(yd)
    if method == "wdv":
        if p["rate"] is not None:
            r = Decimal(p["rate"]) / 100
        elif p["life"] and Decimal(p.get("residual") or 0) > 0:  # the rate that leaves the residual value at the end of the life
            r = Decimal(1) - Decimal(str(float(Decimal(p["residual"]) / 100) ** (1 / float(p["life"]))))
        elif p["life"]:
            r = Decimal(2) / Decimal(p["life"])
        else:
            return None
        return f"=ROUND({base}*{r:.10f}{part},2)", engine.r2(basev * r * frac)
    if p["rate"] is not None:
        r = Decimal(p["rate"])
        return f"=ROUND({cost_ref}*{_pc(r)}{part},2)", engine.r2(cost * r / 100 * frac)
    if p["life"]:
        keep = (100 - Decimal(p.get("residual") or 0)) / 100
        life = Decimal(p["life"])
        return (f"=ROUND({cost_ref}*{keep.normalize():f}/{life.normalize():f}{part},2)",
                engine.r2(cost * keep / life * frac))
    return None


def _pc(r: Decimal) -> str:
    return f"{r.normalize():f}%"


def _years_sheet(ws, client: str, s, reg: dict) -> dict:
    """The register as the firm keeps it: one row per asset, and for every year its cost, the depreciation and the WDV
    at the year end, the depreciation and WDV as formulas on the asset's own cells (rate x last year's WDV, half the rate
    in the first year if used for less than 180 days, and so on). A year where an asset was written down or sold also
    has a Deletion column. Returns {year end ISO: {"cost": col, "dep": col, "wdv": col}} and the data rows."""
    hist = reg["history"]
    years = hist["years"]
    rates = Rates(reg["settings"])
    method = reg["settings"].get("book_method", "slm")
    assets = sorted(reg["assets"], key=lambda a: (a["bill_date"], a["id"]))
    hs = {a["id"]: hist["assets"].get(a["id"]) or hist["assets"].get(str(a["id"])) or {} for a in assets}
    # what leaves each asset's WDV in a year other than the depreciation: a sale, or a write-down in the sheet
    dele: dict[tuple, Decimal] = {}
    for a in assets:
        prev = None
        for y in years:
            k = y["to"].isoformat()
            v = hs[a["id"]].get(k)
            if not v:
                prev = None
                continue
            pw = Decimal(str(prev["wdv"])) if prev else Decimal(0)
            pc = Decimal(str(prev["cost"])) if prev else Decimal(0)
            c = Decimal(str(v["cost"]))
            if prev is None and engine.dt(a.get("opening", {}) and a["opening"].get("as_at")):
                prev = v
                continue  # brought in with its depreciation: the figures stay as they are
            gap = pw + (c if c else pc) - pc - Decimal(str(v["dep"])) - Decimal(str(v["wdv"]))
            if abs(gap) >= Decimal("0.01"):
                dele[(a["id"], k)] = gap
            prev = v
    with_del = {k for (_, k) in dele}
    ws["A1"] = client
    ws["A1"].font = TITLE
    ws["A2"] = f"Fixed asset register up to {s.period_to:%d-%b-%Y} ({METHOD_LABEL.get(reg['settings'].get('book_method'), '')})"
    ws["A2"].font = BOLD
    fixed = ["Sl no", "Financial year", "Asset", "Description / bill no", "Vendor", "Category", "Put to use", "Unit cost",
             "Units", "Total cost", "Rate (first year)", "Rate (now)"]
    hdr = list(fixed)
    cols = {}
    for y in years:
        k = y["to"].isoformat()
        c0 = len(hdr) + 1
        cols[k] = {"cost": c0, "dep": c0 + 1}
        hdr += [f"Cost {y['label']}", f"Depreciation {y['label']}"]
        if k in with_del:
            cols[k]["del"] = c0 + 2
            hdr.append(f"Deletion {y['label']}")
        cols[k]["wdv"] = len(hdr) + 1
        hdr.append(f"WDV as on {y['to']:%d/%m/%Y}")
    hdr.append("Remarks")
    _hdr(ws, 4, hdr)
    for i in range(1, len(hdr) + 1):
        ws.cell(row=4, column=i).alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[4].height = 45
    ws.freeze_panes = "D5"
    r = 5
    first_row = r
    for a in assets:
        h = hs[a["id"]]
        if not h:
            continue
        acq = a["bill_date"]
        fy = next((y["label"] for y in years if y["from"] <= acq <= y["to"]), "")
        ws.cell(row=r, column=1, value=f"=ROW()-{first_row - 1}")
        ws.cell(row=r, column=2, value=fy)
        ws.cell(row=r, column=3, value=a["name"])
        ws.cell(row=r, column=4, value=" ".join(x for x in (a.get("bill_no") or "", a.get("note") or "") if x)[:120] or None)
        ws.cell(row=r, column=5, value=a.get("vendor"))
        ws.cell(row=r, column=6, value=CLASS_LABELS.get(a["cls"], a["cls"]))
        if a.get("put_to_use"):
            ws.cell(row=r, column=7, value=a["put_to_use"]).number_format = "dd-mm-yyyy"
        units = float(a["units"]) if a.get("units") else 1
        _put(ws, r, 9, units, fmt="0.##")
        unit = _n(a["cost"]) / units if units else _n(a["cost"])
        if abs(round(unit, 2) * units - _n(a["cost"])) < 0.005:
            _put(ws, r, 8, round(unit, 2))
            _put(ws, r, 10, f"=H{r}*I{r}")
        else:
            _put(ws, r, 10, _n(a["cost"]))
            _put(ws, r, 8, f"=J{r}/I{r}")
        rt = (hist["rates"].get(a["id"]) or hist["rates"].get(str(a["id"])) or {})
        for ci, k in ((11, "first"), (12, "now")):
            v = _rate_text(rt.get(k))
            if v is not None:
                _put(ws, r, ci, v, fmt="0.00%")
        prev = None
        prev_v = None
        for y in years:
            k = y["to"].isoformat()
            v = h.get(k)
            c = cols[k]
            if not v:
                prev = prev_v = None
                continue
            C, Dp, W = get_column_letter(c["cost"]), get_column_letter(c["dep"]), get_column_letter(c["wdv"])
            cost_now = Decimal(str(v["cost"]))
            _put(ws, r, c["cost"], f"=J{r}" if cost_now == Decimal(str(a["cost"])) else _n(cost_now))
            fv = _dep_formula(a, y, f"J{r}", f"{get_column_letter(prev['wdv'])}{r}" if prev else None,
                              prev_v["wdv"] if prev_v else None, rates, method)
            dep = Decimal(str(v["dep"]))
            if fv and abs(fv[1] - dep) < Decimal("0.01"):
                _put(ws, r, c["dep"], fv[0])
            else:
                _put(ws, r, c["dep"], _n(dep))
            gap = dele.get((a["id"], k))
            if "del" in c and gap is not None:
                _put(ws, r, c["del"], _n(gap))
            brought_in = prev is None and a.get("opening") and a["opening"].get("as_at")
            if brought_in:
                _put(ws, r, c["wdv"], _n(v["wdv"]))
            else:
                parts = f"{get_column_letter(prev['wdv'])}{r}+{C}{r}-{get_column_letter(prev['cost'])}{r}" if prev else f"{C}{r}"
                dl = f"-{get_column_letter(c['del'])}{r}" if "del" in c else ""
                _put(ws, r, c["wdv"], f"=IF({C}{r}=0,0,{parts}-{Dp}{r}{dl})")
            prev, prev_v = c, v
        notes = []
        if a.get("disposal_date"):
            notes.append(f"Sold {a['disposal_date']:%d-%b-%Y} for {_n(a.get('sale_value')):,.2f}")
        if a.get("opening"):
            notes.append(f"Depreciation to {a['opening']['as_at']} brought in")
        if any(ai == a["id"] for (ai, _) in dele) and not a.get("disposal_date"):
            notes.append("Written down as in the uploaded register")
        ws.cell(row=r, column=len(hdr), value="; ".join(notes) or None)
        r += 1
    last = r - 1
    ws.cell(row=r, column=3, value="Total").font = BOLD
    for ci in [10] + [c for y in cols.values() for c in y.values()]:
        L = get_column_letter(ci)
        _put(ws, r, ci, f"=SUM({L}{first_row}:{L}{last})" if last >= first_row else 0, bold=True, border=TOTAL)
    widths = [6, 9, 26, 22, 22, 18, 11, 12, 6, 13, 9, 9] + [13] * (len(hdr) - 13) + [28]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=5, max_row=r, min_col=3, max_col=5):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    _a4(ws)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = max(1, round(sum(widths) / 260))
    ws.print_title_cols = "A:D"
    return {"cols": cols, "first": first_row, "last": last}


def _summary(ws, client: str, s, reg: dict, far: dict) -> None:
    """By category, as the firm's pivot: total cost, this year's and last year's WDV and depreciation (formulas on the
    FAR sheet)."""
    ws["A1"] = client
    ws["A1"].font = TITLE
    ws["A2"] = f"Fixed assets by category, year ended {s.period_to:%d-%b-%Y}"
    ws["A2"].font = BOLD
    cur = s.period_to.isoformat()
    years = reg["history"]["years"]
    keys = [y["to"].isoformat() for y in years]
    pri = keys[keys.index(cur) - 1] if cur in keys and keys.index(cur) > 0 else None
    lab = {y["to"].isoformat(): y for y in years}
    hdr = ["Category", f"Cost {lab[cur]['label']}" if cur in lab else "Cost", f"WDV as on {s.period_to:%d/%m/%Y}",
           f"Depreciation {lab[cur]['label']}" if cur in lab else "Depreciation"]
    if pri:
        hdr += [f"WDV as on {lab[pri]['to']:%d/%m/%Y}", f"Depreciation {lab[pri]['label']}"]
    _hdr(ws, 4, hdr)
    for i in range(1, len(hdr) + 1):
        ws.cell(row=4, column=i).alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[4].height = 32
    cats = [c for c in CLASSES if c in reg["history"]["classes"]]
    r = 5
    rng = lambda col: f"FAR!${get_column_letter(col)}${far['first']}:${get_column_letter(col)}${far['last']}"
    for c in cats:
        ws.cell(row=r, column=1, value=CLASS_LABELS[c])
        if cur in far["cols"]:
            cc = far["cols"][cur]
            for ci, k in ((2, "cost"), (3, "wdv"), (4, "dep")):
                _put(ws, r, ci, f"=SUMIF(FAR!$F${far['first']}:$F${far['last']},$A{r},{rng(cc[k])})")
        if pri:
            pc = far["cols"][pri]
            for ci, k in ((5, "wdv"), (6, "dep")):
                _put(ws, r, ci, f"=SUMIF(FAR!$F${far['first']}:$F${far['last']},$A{r},{rng(pc[k])})")
        r += 1
    ws.cell(row=r, column=1, value="Grand total").font = BOLD
    for ci in range(2, len(hdr) + 1):
        L = get_column_letter(ci)
        _put(ws, r, ci, f"=SUM({L}5:{L}{r - 1})" if r > 5 else 0, bold=True, border=TOTAL)
    for i, w in enumerate([28, 15, 16, 15, 16, 15], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    _a4(ws)


def workbook(client: str, s, reg: dict) -> bytes:
    wb = Workbook()
    summ = wb.active
    summ.title = "Summary"
    far = _years_sheet(wb.create_sheet("FAR"), client, s, reg)
    _summary(summ, client, s, reg, far)
    yr = reg["cur"]
    _far_sheet(wb.create_sheet(f"Movement {s.period_to:%Y}"), client, s, yr)
    _summary_sheet(wb.create_sheet("By class"), client, s, yr)
    _it_sheet(wb.create_sheet("Income Tax blocks"), client, s, yr)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
