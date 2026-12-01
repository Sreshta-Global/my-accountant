"""Where assets come from: Zoho (the fixed asset ledgers' entries, opened down to the bill / expense / journal line) or
an Excel sheet filled in from the app's template. Tally will give the same rows once its connector is built.

Each source gives rows of the same shape, which wait in an FaImport until the user has looked at them:
{"key", "kind": "asset"|"credit", "name", "cls", "vendor", "bill_no", "bill_date", "put_to_use", "cost", "ledger_name",
 "source_ref", "opening_as_at", "opening_acc_dep", "life", "residual", "rate", "disposal_date", "sale_value", "it_block",
 "note", "keep", "problems": [..]}"""

from __future__ import annotations

import io
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from app.fa.rates import CLASS_LABELS, CLASSES, IT_BLOCKS
from app.fs import tb as tbmod

D = Decimal
Z = Decimal(0)


# ---- Zoho ------------------------------------------------------------------------------------------
def _num(v) -> Decimal:
    try:
        return D(str(v or 0).replace(",", ""))
    except InvalidOperation:
        return Z


def _txns(z, account_id: str, f: date, t: date) -> list[dict]:
    out = []
    for page in range(1, 26):
        d = z.get("/chartofaccounts/transactions", account_id=account_id, **{"date.start": f.isoformat(), "date.end": t.isoformat()},
                  page=page, per_page=200)
        out.extend(d.get("transactions") or [])
        if not (d.get("page_context") or {}).get("has_more_page"):
            break
    return out


def _doc(z, kind: str, tid: str) -> dict | None:
    from app.zoho.client import ZohoError

    path = {"bill": ("/bills/", "bill"), "expense": ("/expenses/", "expense"), "journal": ("/journals/", "journal"),
            "vendor_credits": ("/vendorcredits/", "vendor_credit"), "vendor_credit": ("/vendorcredits/", "vendor_credit")}.get(kind)
    if not path or not tid:
        return None
    try:
        return z.get(path[0] + str(tid)).get(path[1])
    except ZohoError:
        return None


def _lines(doc: dict, kind: str, account_id: str) -> list[dict]:
    """The document's lines on this ledger: [{"line", "description", "amount"}]."""
    out = []
    for i, ln in enumerate(doc.get("line_items") or []):
        if str(ln.get("account_id") or "") != str(account_id):
            continue
        if kind == "journal" and (ln.get("debit_or_credit") or "debit") != "debit":
            continue
        amt = _num(ln.get("item_total") if ln.get("item_total") not in (None, "") else ln.get("amount"))
        desc = " ".join(x for x in (ln.get("name") or ln.get("item_name") or "", ln.get("description") or "") if x).strip()
        out.append({"line": str(ln.get("line_item_id") or i), "description": desc, "amount": amt})
    return out


def pull_zoho(z, ledgers: list[dict], start: date, end: date) -> tuple[list[dict], list[str]]:
    """ledgers: [{"name", "zoho_id", "sub"}] mapped to an asset class. Debits become assets (one per document line);
    credits are listed so the user can say which asset was sold or written off."""
    rows, notes = [], []
    for lg in ledgers:
        if not lg.get("zoho_id"):
            notes.append(f"{lg['name']}: the app doesn't know this ledger's Zoho id; sync the Chart of Accounts first.")
            continue
        for x in _txns(z, lg["zoho_id"], start, end):
            dr, cr = _num(x.get("debit_amount") or x.get("debit")), _num(x.get("credit_amount") or x.get("credit"))
            kind = (x.get("transaction_type") or x.get("type") or "").lower()
            tid = x.get("transaction_id") or x.get("entity_id")
            when = (x.get("transaction_date") or x.get("date") or "")[:10]
            base = {"cls": lg["sub"], "ledger_name": lg["name"], "bill_date": when, "put_to_use": when,
                    "vendor": x.get("payee") or x.get("contact_name") or x.get("vendor_name"),
                    "bill_no": x.get("reference_number") or x.get("entry_number") or x.get("transaction_number"),
                    "source_ref": {"type": kind, "id": tid, "account_id": lg["zoho_id"]}}
            if cr > 0 and not dr:
                rows.append({**base, "kind": "credit", "name": x.get("description") or f"{kind or 'entry'} {base['bill_no'] or ''}".strip(),
                             "cost": str(cr), "keep": False,
                             "note": "A credit to the asset ledger: a sale, write-off or correction. Pick the asset it relates to."})
                continue
            if dr <= 0:
                continue
            if kind in ("opening_balance", "opening balance"):
                rows.append({**base, "kind": "asset", "name": f"{lg['name']}: opening balance in Zoho", "cost": str(dr), "keep": True,
                             "note": "Zoho's opening balance for the ledger; split it into the actual assets if you can, "
                                     "and give its accumulated depreciation."})
                continue
            doc = _doc(z, kind, tid)
            if doc:
                base["vendor"] = doc.get("vendor_name") or doc.get("customer_name") or base["vendor"]
                base["bill_no"] = doc.get("bill_number") or doc.get("reference_number") or doc.get("entry_number") or base["bill_no"]
                base["bill_date"] = (doc.get("date") or doc.get("journal_date") or when)[:10]
                base["put_to_use"] = base["bill_date"]
            lines = _lines(doc, kind, lg["zoho_id"]) if doc else []
            if kind == "expense" and doc and not lines and str(doc.get("account_id") or "") == str(lg["zoho_id"]):
                lines = [{"line": "0", "description": doc.get("description") or "", "amount": dr}]
            if not lines:
                rows.append({**base, "kind": "asset", "name": x.get("description") or (doc or {}).get("notes") or lg["name"],
                             "cost": str(dr), "keep": True})
                continue
            total = sum((ln["amount"] for ln in lines), Z)
            for n, ln in enumerate(lines):
                cost = dr if len(lines) == 1 else (ln["amount"] if total == dr else (dr * ln["amount"] / total).quantize(D("0.01")))
                note = None
                if len(lines) == 1 and ln["amount"] and ln["amount"] != dr:
                    note = f"The line is {ln['amount']:,.2f}; the ledger was debited {dr:,.2f} (tax or charges added), which is taken as the cost."
                rows.append({**base, "kind": "asset", "name": ln["description"] or (doc or {}).get("notes") or lg["name"],
                             "cost": str(cost), "keep": True, "note": note,
                             "source_ref": {**base["source_ref"], "line": ln["line"]}})
    return number(rows), notes


def number(rows: list[dict]) -> list[dict]:
    for i, r in enumerate(rows):
        r["key"] = i
        r.setdefault("problems", [])
    return rows


# ---- Excel -----------------------------------------------------------------------------------------
COLUMNS = [("asset_no", "Asset no"), ("name", "Description"), ("cls", "Asset class"), ("it_block", "Income Tax block"),
           ("vendor", "Vendor"), ("bill_no", "Bill no"), ("bill_date", "Bill date"), ("put_to_use", "Put to use on"),
           ("unit_cost", "Unit cost"), ("units", "Units"), ("cost", "Cost"), ("ledger_name", "Ledger"), ("opening_as_at", "Depreciation to date as at"),
           ("opening_acc_dep", "Accumulated depreciation to that date"), ("life", "Useful life (years)"), ("residual", "Residual value %"),
           ("rate", "Rate %"), ("disposal_date", "Sold / discarded on"), ("sale_value", "Sale value"), ("note", "Notes")]
REQUIRED = ("name", "cls", "bill_date", "cost")


def template() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "Assets"
    for i, (_, h) in enumerate(COLUMNS, 1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="E8EEF7")
        ws.column_dimensions[c.column_letter].width = max(14, len(h) + 2)
    ws.column_dimensions["B"].width = 36
    lists = wb.create_sheet("Lists")
    lists["A1"], lists["B1"] = "Asset classes", "Income Tax blocks"
    for i, c in enumerate(CLASSES, 2):
        lists.cell(row=i, column=1, value=CLASS_LABELS[c])
    for i, b in enumerate(IT_BLOCKS.values(), 2):
        lists.cell(row=i, column=2, value=b)
    dv = DataValidation(type="list", formula1=f"=Lists!$A$2:$A${len(CLASSES) + 1}", allow_blank=False)
    dv2 = DataValidation(type="list", formula1=f"=Lists!$B$2:$B${len(IT_BLOCKS) + 1}", allow_blank=True)
    ws.add_data_validation(dv)
    ws.add_data_validation(dv2)
    dv.add("C2:C2000")
    dv2.add("D2:D2000")
    notes = wb.create_sheet("How to fill")
    for i, t in enumerate([
        "One row per asset. Description, asset class, bill date and cost are needed; the rest is optional.",
        "Put to use on: leave blank if the same as the bill date. Depreciation runs from this date.",
        "For assets bought in earlier years, give the accumulated depreciation and the date it is worked out to "
        "(usually the last day of last year); otherwise the app works it out from the dates and the rates.",
        "Cost is the total; or give the unit cost and the number of units and leave Cost blank.",
        "Useful life, residual value and rate: only where this asset differs from its class.",
        "Income Tax block: leave blank to use the class's usual block.",
        "Dates as DD-MM-YYYY or Excel dates.",
    ], 1):
        notes.cell(row=i, column=1, value=t)
    notes.column_dimensions["A"].width = 120
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _date(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)):
        return date(1899, 12, 30) + timedelta(days=int(v))
    t = str(v).strip()
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d/%m/%y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    raise ValueError(t)


def _match(label: str, options: dict[str, str]) -> str | None:
    k = tbmod.name_key(label or "")
    for code, lb in options.items():
        if k in (tbmod.name_key(lb), code):
            return code
    for code, lb in options.items():
        if k and (k in tbmod.name_key(lb) or tbmod.name_key(lb).startswith(k)):
            return code
    return None


def read_excel(data: bytes) -> list[dict]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    ws = wb["Assets"] if "Assets" in wb.sheetnames else wb.worksheets[0]
    values = list(ws.iter_rows(values_only=True))
    want = {tbmod.name_key(h): k for k, h in COLUMNS}
    hdr_at, cols = None, {}
    for i, row in enumerate(values[:15]):
        got = {want[tbmod.name_key(str(v))]: j for j, v in enumerate(row) if v is not None and tbmod.name_key(str(v)) in want}
        if "name" in got and "cost" in got:
            hdr_at, cols = i, got
            break
    if hdr_at is None:
        raise ValueError("The sheet doesn't have the template's headings (Description, Asset class, Bill date, Cost). "
                         "Download the template and fill it in.")
    rows = []
    for n, row in enumerate(values[hdr_at + 1:], hdr_at + 2):
        get = {k: (row[j] if j < len(row) else None) for k, j in cols.items()}
        if all(v in (None, "") for v in get.values()):
            continue
        r = {"kind": "asset", "keep": True, "line_no": n, "problems": []}
        for k in ("asset_no", "name", "vendor", "bill_no", "ledger_name", "note"):
            r[k] = str(get.get(k)).strip() if get.get(k) not in (None, "") else None
        cls = _match(str(get.get("cls") or ""), CLASS_LABELS)
        r["cls"] = cls
        if get.get("cls") and not cls:
            r["problems"].append(f"Asset class '{get['cls']}' is not one of the template's classes")
        blk = get.get("it_block")
        r["it_block"] = _match(str(blk), IT_BLOCKS) if blk else None
        if blk and not r["it_block"]:
            r["problems"].append(f"Income Tax block '{blk}' is not in the list")
        for k in ("bill_date", "put_to_use", "opening_as_at", "disposal_date"):
            try:
                v = _date(get.get(k))
                r[k] = v.isoformat() if v else None
            except ValueError:
                r[k] = None
                r["problems"].append(f"{dict(COLUMNS)[k]} '{get.get(k)}' is not a date")
        for k in ("unit_cost", "units", "cost", "opening_acc_dep", "life", "residual", "rate", "sale_value"):
            v = get.get(k)
            if v in (None, ""):
                r[k] = None
                continue
            try:
                r[k] = str(D(str(v).replace(",", "")))
            except InvalidOperation:
                r[k] = None
                r["problems"].append(f"{dict(COLUMNS)[k]} '{v}' is not a number")
        r["put_to_use"] = r["put_to_use"] or r["bill_date"]
        if not r.get("cost") and r.get("unit_cost"):  # cost = unit cost x units, as in a register kept by quantity
            r["cost"] = str((D(r["unit_cost"]) * D(r.get("units") or 1)).quantize(D("0.01")))
        for k in REQUIRED:
            if not r.get(k) and not any(dict(COLUMNS)[k] in p for p in r["problems"]):
                r["problems"].append(f"{dict(COLUMNS)[k]} is missing")
        if r.get("cost") and D(r["cost"]) <= 0:
            r["problems"].append("Cost must be more than zero")
        if r.get("opening_acc_dep") and not r.get("opening_as_at"):
            r["problems"].append("Give the date the accumulated depreciation is worked out to")
        if r.get("opening_acc_dep") and r.get("cost") and D(r["opening_acc_dep"]) > D(r["cost"]):
            r["problems"].append("Accumulated depreciation is more than the cost")
        if r["problems"]:
            r["keep"] = False
        rows.append(r)
    return number(rows)
