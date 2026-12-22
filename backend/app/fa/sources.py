"""Where assets come from: Zoho (the fixed asset ledgers' entries, opened down to the bill / expense / journal line) or
an Excel sheet filled in from the app's template. Tally will give the same rows once its connector is built.

Each source gives rows of the same shape, which wait in an FaImport until the user has looked at them:
{"key", "kind": "asset"|"credit", "name", "cls", "vendor", "bill_no", "bill_date", "put_to_use", "cost", "ledger_name",
 "source_ref", "opening_as_at", "opening_acc_dep", "life", "residual", "rate", "disposal_date", "sale_value", "it_block",
 "note", "keep", "problems": [..]}"""

from __future__ import annotations

import io
import re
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
    """The ledger's entries: /chartofaccounts/transactions, or where Zoho answers that with an empty body, the Account
    Transactions report filtered to the ledger (app.zoho.ledger)."""
    from app.zoho import ledger
    from app.zoho.client import ZohoError

    out = []
    try:
        for page in range(1, 26):
            d = z.get("/chartofaccounts/transactions", account_id=account_id, **{"date.start": f.isoformat(), "date.end": t.isoformat()},
                      page=page, per_page=200)
            out.extend(d.get("transactions") or [])
            if not (d.get("page_context") or {}).get("has_more_page"):
                break
    except ZohoError as e:
        if "without JSON" not in str(e):
            raise
        return [ledger.as_txn(r) for r in ledger.report_rows(z.get, f, t, {str(account_id)})]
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


def _when(x: dict) -> str:
    return (x.get("transaction_date") or x.get("date") or "")[:10]


def _net(txns: list[dict]) -> Decimal:
    return sum((_num(x.get("debit_amount") or x.get("debit")) - _num(x.get("credit_amount") or x.get("credit")) for x in txns), Z)


def _older(z, account_id: str, start: date, got: list[dict]) -> list[dict]:
    """The ledger's entries before `start`: Zoho usually sends the whole history whatever dates are asked for; when it
    doesn't, ask once more for the years before."""
    from app.zoho.client import ZohoError

    old = [x for x in got if _when(x) and _when(x) < start.isoformat()]
    if old:
        return old
    try:
        more = _txns(z, account_id, date(start.year - 10, start.month, 1), start - timedelta(days=1))
    except ZohoError:
        return []
    return [x for x in more if _when(x) and _when(x) < start.isoformat()]


def pull_zoho(z, ledgers: list[dict], start: date, end: date, acc_dep: list[dict] | None = None,
              opening: bool = False) -> tuple[list[dict], list[str]]:
    """ledgers: [{"name", "zoho_id", "sub"}] mapped to an asset class. Debits become assets (one per document line);
    credits are listed so the user can say which asset was sold or written off.

    opening: what the ledgers hold before `start` comes in as one line per ledger (its balance the day before), with
    accumulated depreciation from the acc_dep ledgers' balance that day, shared by cost."""
    rows, notes = [], []
    skipped = 0
    before = start - timedelta(days=1)
    openings = []
    for lg in ledgers:
        if not lg.get("zoho_id"):
            notes.append(f"{lg['name']}: the app doesn't know this ledger's Zoho id; sync the Chart of Accounts first.")
            continue
        got = _txns(z, lg["zoho_id"], start, end)
        if opening:
            old = _older(z, lg["zoho_id"], start, got)
            bal = _net(old)
            if bal > 0:
                first = min(_when(x) for x in old)
                openings.append({"cls": lg["sub"], "ledger_name": lg["name"], "bill_date": first, "put_to_use": first,
                                 "kind": "asset", "name": f"{lg['name']}: balance at {before:%d-%b-%Y}", "cost": str(bal),
                                 "keep": True, "opening_as_at": before.isoformat(), "vendor": None, "bill_no": None,
                                 "source_ref": {"type": "balance", "id": f"{lg['zoho_id']}:{before.isoformat()}",
                                                "account_id": lg["zoho_id"], "line": "0"}})
        for x in got:
            when = _when(x)
            if not when or not (start.isoformat() <= when <= end.isoformat()):
                skipped += 1  # Zoho doesn't always apply the dates asked for; only the period's entries come in
                continue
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
    if openings:
        dep = Z
        for lg in acc_dep or []:
            if lg.get("zoho_id"):
                got = _txns(z, lg["zoho_id"], start, end)
                dep -= _net(_older(z, lg["zoho_id"], start, got))  # a credit balance
        total = sum((D(o["cost"]) for o in openings), Z)
        left = dep
        for i, o in enumerate(openings):
            share = left if i == len(openings) - 1 else (dep * D(o["cost"]) / total).quantize(D("0.01"))
            left -= share
            o["opening_acc_dep"] = str(max(share, Z))
            o["note"] = (f"What the ledger held on {before:%d-%b-%Y}, with accumulated depreciation of {max(share, Z):,.2f} "
                         "from the depreciation ledger" + (" (shared over the classes by cost)" if len(openings) > 1 else "")
                         + ". Split it into the actual assets if you can.")
        if not acc_dep:
            notes.append("No ledger is marked as accumulated depreciation under Asset ledgers, so the opening lines carry no "
                         "depreciation to date.")
        rows = openings + rows
    if skipped:
        notes.append(f"{skipped} entr{'ies' if skipped != 1 else 'y'} dated outside {start:%d-%b-%Y} to {end:%d-%b-%Y} "
                     "left out" + (" of the additions (those before are in the opening lines)." if openings else "."))
    return number(rows), notes


def number(rows: list[dict]) -> list[dict]:
    for i, r in enumerate(rows):
        r["key"] = i
        r.setdefault("problems", [])
    return rows


# ---- Excel -----------------------------------------------------------------------------------------
# the template, in the order of the firm's own register; then what the app also understands
COLUMNS = [("sl_no", "Sl no"), ("fy", "Financial year"), ("name", "Asset"), ("detail", "Description / bill no"),
           ("vendor", "Vendor"), ("cls", "Category"), ("put_to_use", "Put to use"), ("unit_cost", "Unit cost"),
           ("units", "Units"), ("cost", "Total cost"),
           ("bill_date", "Bill date"), ("it_block", "Income Tax block"), ("opening_as_at", "Depreciation to date as at"),
           ("opening_acc_dep", "Accumulated depreciation to that date"), ("life", "Useful life (years)"),
           ("residual", "Residual value %"), ("rate", "Rate %"), ("disposal_date", "Sold / discarded on"),
           ("sale_value", "Sale value"), ("ledger_name", "Ledger"), ("asset_no", "Asset no"), ("note", "Notes")]
LABEL = dict(COLUMNS)
# other headings meaning the same (the firm's register, the app's earlier template)
ALIASES = {"asset ledger": "name", "descrpition": "detail", "description": "detail", "bill no": "detail",
           "asset class": "cls", "category": "cls", "put to use on": "put_to_use", "cost": "cost", "total cost": "cost",
           "finacial year": "fy", "revised rates": "rate_now", "revised rate": "rate_now", "deletion": "deletion",
           "addition": "addition"}
REQUIRED = ("name", "cls", "cost")
YEAR_DEP = re.compile(r"^depreciation\s*[-–]?\s*(\d{4})\s*[-–/]\s*(\d{2,4})$")
YEAR_WDV = re.compile(r"^wdv as on (\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$")
CLASS_WORDS = [(r"comput|laptop|desktop|server|printer.*comput", "ppe_computers"), (r"furnit|fixture|interior", "ppe_furniture"),
               (r"office equip|equipment|electric|appliance", "ppe_office"), (r"vehic|vechic|car\b|motor|bike", "ppe_vehicles"),
               (r"plant|machin", "ppe_plant"), (r"build|premises", "ppe_building"), (r"\bland\b", "ppe_land"),
               (r"software", "int_software"), (r"goodwill", "int_goodwill"), (r"trademark|brand", "int_brands")]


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
    ws.column_dimensions["C"].width = 30
    ws.column_dimensions["D"].width = 30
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
    dv.add("F2:F2000")
    dv2.add("L2:L2000")
    notes = wb.create_sheet("How to fill")
    for i, t in enumerate([
        "One row per asset, in the same layout as your own register. Asset, category, put to use and total cost are "
        "needed; the rest is optional.",
        "Total cost: or give the unit cost and the units and leave it blank.",
        "Bill date: leave blank if the same as put to use. Depreciation runs from the put-to-use date.",
        "You can also upload your existing register as it is: columns such as 'Depreciation-2024-25' and 'WDV as on "
        "31/03/2025' are read, and each past year's depreciation is kept as in your sheet.",
        "For assets bought in earlier years, give the accumulated depreciation and the date it is worked out to "
        "(usually the last day of last year); otherwise the app works it out from the dates and the rates.",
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


def _class_of(v) -> str | None:
    if v in (None, ""):
        return None
    c = _match(str(v), CLASS_LABELS)
    if c:
        return c
    t = str(v).lower()
    return next((code for pat, code in CLASS_WORDS if re.search(pat, t)), None)


def _num_or_none(v):
    if v in (None, ""):
        return None
    try:
        return D(str(v).replace(",", "").strip())
    except InvalidOperation:
        return "bad"


def read_excel(data: bytes, before: date | None = None) -> list[dict]:
    """Rows of the template, or of the firm's own register in the same layout. Each past year's depreciation in the
    sheet (years ending before `before`, the start of the year being prepared) is kept with the asset as in the sheet."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    names = [n for n in wb.sheetnames if n.lower() in ("assets", "far", "fixed asset register")]
    ws = wb[names[0]] if names else wb.worksheets[0]
    values = list(ws.iter_rows(values_only=True))
    want = {tbmod.name_key(h): k for k, h in COLUMNS} | ALIASES
    hdr_at, cols, years = None, {}, {}
    for i, row in enumerate(values[:15]):
        got, yrs, seen_cost = {}, {}, False
        for j, v in enumerate(row):
            if v is None:
                continue
            k = tbmod.name_key(str(v))
            m = YEAR_DEP.match(k)
            if m:
                y2 = int(m.group(2)) if len(m.group(2)) == 4 else int(m.group(1)[:2] + m.group(2))
                yrs.setdefault(date(y2, 3, 31), {})["dep"] = j
                continue
            m = YEAR_WDV.match(k)
            if m:
                try:
                    yrs.setdefault(date(int(m.group(3)), int(m.group(2)), int(m.group(1))), {})["wdv"] = j
                except ValueError:
                    pass
                continue
            if k == "rate":  # the firm's register: the rate before Total cost is per unit, the one after is the rate
                key = "rate_first" if seen_cost else "unit_cost"
            else:
                key = want.get(k)
            if key == "cost":
                seen_cost = True
            if key == "detail" and "detail" in got:
                continue
            if key and key not in got:
                got[key] = j
        if "name" not in got and "detail" in got:  # the app's first template: Description was the asset
            got["name"] = got.pop("detail")
        if "name" in got and ("cost" in got or "unit_cost" in got):
            hdr_at, cols, years = i, got, yrs
            break
    if hdr_at is None:
        raise ValueError("The sheet doesn't have the template's headings (Asset, Category, Put to use, Total cost). "
                         "Download the template, or use your register with those headings.")
    rows = []
    for n, row in enumerate(values[hdr_at + 1:], hdr_at + 2):
        get = {k: (row[j] if j < len(row) else None) for k, j in cols.items()}
        if all(get.get(k) in (None, "") for k in ("name", "cls", "detail", "vendor")):
            continue  # blank, or a totals row
        r = {"kind": "asset", "keep": True, "line_no": n, "problems": []}
        for k in ("asset_no", "name", "vendor", "ledger_name", "note"):
            r[k] = " ".join(str(get.get(k)).split()) if get.get(k) not in (None, "") else None
        detail = " ".join(str(get["detail"]).split()) if get.get("detail") not in (None, "") else None
        r["bill_no"] = detail[:80] if detail else None
        if detail and len(detail) > 80:
            r["note"] = "; ".join(x for x in (r.get("note"), detail) if x)
        cls = _class_of(get.get("cls"))
        r["cls"] = cls
        if get.get("cls") and not cls:
            r["problems"].append(f"Category '{get['cls']}' is not one the app knows; pick the class")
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
                r["problems"].append(f"{LABEL[k]} '{get.get(k)}' is not a date")
        for k in ("unit_cost", "units", "cost", "opening_acc_dep", "life", "residual", "rate", "rate_now", "sale_value", "deletion"):
            v = _num_or_none(get.get(k))
            if v == "bad":
                r[k] = None
                r["problems"].append(f"{LABEL.get(k, k)} '{get.get(k)}' is not a number")
            else:
                r[k] = str(v) if v is not None else None
        if r.get("rate_now") and not r.get("rate"):  # the firm's register gives rates as fractions (0.4 = 40%)
            v = D(r["rate_now"])
            r["rate_sheet"] = str(v * 100 if v <= 1 else v)
        r.pop("rate_now", None)
        if r.get("rate") and D(r["rate"]) <= 1:
            r["rate"] = str(D(r["rate"]) * 100)
        r["bill_date"] = r["bill_date"] or r["put_to_use"]
        r["put_to_use"] = r["put_to_use"] or r["bill_date"]
        if not r.get("cost") and r.get("unit_cost"):  # cost = unit cost x units, as in a register kept by quantity
            r["cost"] = str((D(r["unit_cost"]) * D(r.get("units") or 1)).quantize(D("0.01")))
        if r.get("deletion") and D(r["deletion"]) != 0 and not r.get("disposal_date"):
            r["note"] = "; ".join(x for x in (r.get("note"), f"The sheet shows a deletion of {abs(D(r['deletion'])):,.2f}; "
                                              "give the date it was sold or discarded") if x)
        r.pop("deletion", None)
        # each past year's depreciation, as in the sheet
        hist = {}
        for ye, c in sorted(years.items()):
            if before and ye >= before:
                continue
            dv = _num_or_none(row[c["dep"]]) if "dep" in c and c["dep"] < len(row) else None
            wv = _num_or_none(row[c["wdv"]]) if "wdv" in c and c["wdv"] < len(row) else None
            if dv not in (None, "bad") or wv not in (None, "bad"):
                hist[ye.isoformat()] = {"dep": str(dv) if dv not in (None, "bad") else None,
                                        "wdv": str(wv) if wv not in (None, "bad") else None}
        if hist:
            r["years"] = hist
        for k in ("name", "cls", "cost"):
            if not r.get(k) and not any(LABEL[k] in p or "Category" in p for p in r["problems"]):
                r["problems"].append(f"{LABEL[k]} is missing")
        if not r.get("bill_date"):
            r["problems"].append("Put to use (or the bill date) is missing")
        if r.get("cost") and D(r["cost"]) <= 0:
            r["problems"].append("Total cost must be more than zero")
        if r.get("opening_acc_dep") and not r.get("opening_as_at"):
            r["problems"].append("Give the date the accumulated depreciation is worked out to")
        if r.get("opening_acc_dep") and r.get("cost") and D(r["opening_acc_dep"]) > D(r["cost"]):
            r["problems"].append("Accumulated depreciation is more than the cost")
        if r["problems"]:
            r["keep"] = False
        rows.append(r)
    return number(rows)
