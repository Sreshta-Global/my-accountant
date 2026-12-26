"""Books from uploaded files, for audits run without reading Zoho through the API.

Accepted, in Excel or CSV:
  - Zoho Books' module exports (Sales › Invoices › ⋯ › Export, and the same for Credit Notes, Payments Received, Bills,
    Expenses, Vendor Credits and Payments Made): one row per item, with HSN/SAC, account, tax and ITC eligibility.
  - Zoho Books' Invoice Details / Bill Details reports, or any register with one row per document.
  - Any other sheet with the same kind of columns: columns are found by their headings, so order and extra columns don't matter.

Each document comes back in the shape app.audit.fetch.normalise gives a Zoho document read through the API, so the GST
checks, returns vs books and the annual ITC statement run on uploaded books unchanged. Whatever a file doesn't carry is
listed on the document ("gaps") so that the checks say what they could not look at instead of guessing.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.audit.fetch import r2
from app.bills.gstr2b import clean_gstin
from app.bills.service import norm_no
from app.ingest.parser import ProfileError, _clean_str, _hkey, parse_amount, parse_date, read_table

# Raise when a fix changes how files are read: books files read by an older reader are read again at the start of a run.
READER = 3  # 2: CSV fields with doubled quotes (14"") kept whole, 18-Dec-2026; 3: ITC ledger files keep every tax ledger

DOC_KINDS = ("invoice", "creditnote", "bill", "expense", "vendorcredit")
PAY_KINDS = ("customerpayment", "vendorpayment")
LEDGER = "itcledger"  # the ITC ledgers' entries (Zoho's Account Transactions report, Tally's ledger vouchers)
VOUCHER = "voucher"  # every Tally voucher's ledger lines, for the TDS check (app.audit.tds_books); no GST check reads them
KINDS = DOC_KINDS + PAY_KINDS + (LEDGER,)
PURCHASE = ("bill", "expense", "vendorcredit")
LABEL = {"invoice": "Invoices", "creditnote": "Credit notes", "customerpayment": "Payments received", "bill": "Bills",
         "expense": "Expenses", "vendorcredit": "Vendor credits", "vendorpayment": "Payments made",
         LEDGER: "ITC ledgers (account transactions)", VOUCHER: "Vouchers (for the TDS check)"}
SKIP_STATUS = {"void", "draft", "rejected", "cancelled", "canceled", "pending_approval"}

# How each kind is recognised: a column only that kind's file has (checked in this order), or the heading of its first date.
KIND_COLS = [("vendorpayment", ("vendorpayment id", "vendor payment id")), ("customerpayment", ("customerpayment id", "customer payment id")),
             ("creditnote", ("creditnotes id", "creditnote id", "credit note id", "creditnote_id")),
             ("vendorcredit", ("vendor credit id", "vendor_credit_id")), ("bill", ("bill id", "bill_id")),
             ("invoice", ("invoice id", "invoice_id")), ("expense", ("expense date", "expense account", "expense_id"))]
TITLE_WORDS = [("creditnote", ("credit note",)), ("vendorcredit", ("vendor credit", "debit note")), ("expense", ("expense",)),
               ("vendorpayment", ("payments made", "vendor payment")), ("customerpayment", ("payments received", "customer payment")),
               ("bill", ("bill", "purchase")), ("invoice", ("invoice", "sales"))]

# field -> headings it may come under, best first (compared without case, spaces or punctuation)
F: dict[str, tuple[str, ...]] = {
    # the document
    "id": ("invoice id", "creditnotes id", "credit note id", "bill id", "vendor credit id", "expense reference id", "invoice_id",
           "creditnote_id", "bill_id", "vendor_credit_id", "expense_id"),
    "number": ("invoice number", "credit note number", "bill number", "vendor credit number", "invoice_number", "creditnote_number",
               "bill_number", "vendor_credit_number", "entry number", "voucher no", "voucher number", "invoice no", "bill no",
               "supplier invoice no", "debit note number", "document number", "reference#", "reference_number", "reference number"),
    "date": ("invoice date", "credit note date", "bill date", "vendor credit date", "expense date", "date", "voucher date",
             "document date"),
    "party": ("customer name", "vendor name", "vendor", "customer_name", "vendor_name", "party name", "party", "supplier name",
              "buyer name", "particulars"),
    "party_id": ("customer id", "vendor id", "customer_id", "vendor_id"),
    "gstin": ("gst identification number (gstin)", "gst_no", "gstin", "gstin/uin", "customer gstin", "vendor gstin", "supplier gstin",
              "party gstin", "gst number"),
    "treatment": ("gst treatment", "gst_treatment", "registration type"),
    "status": ("invoice status", "credit note status", "bill status", "vendor credit status", "status"),
    "currency": ("currency code", "currency_code", "currency"),
    "fx": ("exchange rate", "exchange_rate"),
    "inclusive": ("is inclusive tax",),
    "doc_taxable": ("amount_without_tax", "subtotal", "sub_total", "taxable value", "taxable amount", "assessable value"),
    "total": ("total", "bcy_total", "invoice value", "invoice amount", "bill amount", "gross total", "total amount", "amount"),
    "balance": ("balance", "bcy_balance", "balance due", "amount due", "outstanding"),
    "doc_rcm_tax": ("reverse_charge_tax_amount", "reverse charge tax amount", "rcm tax"),
    "doc_type": ("invoice type", "inv_type", "voucher type"),
    "pos": ("place of supply", "place_of_supply", "destination of supply", "destination_of_supply"),
    "created": ("created time", "created_time", "created on", "entered on"),
    "location": ("location name", "branch name", "location_name", "branch_name"),
    "location_id": ("location id", "branch id", "location_id", "branch_id"),
    "applied_to": ("applied invoice number", "associated invoice number", "associated bill number"),
    # the line
    "item": ("item name", "item_name", "item desc", "description", "expense description", "item", "product", "stock item"),
    "hsn": ("hsn/sac", "hsn_or_sac", "hsn", "sac", "hsn code", "hsn/sac code"),
    "account": ("account", "expense account", "account_name", "ledger", "purchase ledger", "sales ledger"),
    "line_total": ("item total", "item_total", "expense amount"),
    "line_tax": ("item tax amount", "tax amount"),
    "igst": ("igst", "igst amount", "integrated tax", "integrated tax amount"),
    "cgst": ("cgst", "cgst amount", "central tax", "central tax amount"),
    "sgst": ("sgst", "sgst amount", "state tax", "state/ut tax", "sgst/utgst", "utgst"),
    "cess": ("cess", "cess amount"),
    "tax_name": ("item tax", "tax name", "tax_name"),
    "tax_pct": ("item tax %", "tax percentage", "tax_percentage", "gst rate", "tax rate"),
    "rcm_name": ("reverse charge tax name",),
    "rcm_rate": ("reverse charge tax rate",),
    "itc": ("itc eligibility", "itc_eligibility"),
    "supply_type": ("supply type",),
    "exemption": ("item exemption code", "item tax exemption reason"),
    "item_type": ("item type", "expense type", "product_type"),
    # a payment
    "pay_date": ("invoice payment applied date", "bill payment applied date"),
    "pay_when": ("date", "payment date"),
    "pay_amount": ("amount applied to invoice", "bill amount"),
    "pay_bill_id": ("bill id",),
    "pay_doc_no": ("invoice number", "bill number"),
}
TEXT_COLS = ("notes", "terms & conditions", "vendor notes", "is export without lut/bond", "terms")  # read into the document's text
LINE_FIELDS = ("item", "hsn", "account", "line_total")
HEADS = ("igst", "cgst", "sgst", "cess")
PAY_FIELDS = {"date", "fx", "pay_date", "pay_when", "pay_amount", "pay_bill_id", "pay_doc_no", "party", "status"}


class RegisterError(ProfileError):
    pass


def _key(s: Any) -> str:
    """A heading compared without case, spaces or punctuation; "%" kept as "pct" so "Item Tax %" isn't "Item Tax"."""
    return _hkey(str(s or "").replace("%", " pct "))


# the party: a bill or expense can also name the customer it is billable to, so each side looks for its own party first
SIDE_PARTY = {"sales": ("customer name", "customer_name"), "purchase": ("vendor name", "vendor", "vendor_name")}


def _rank() -> dict[str, list[tuple[str, int]]]:
    out: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for f, names in F.items():
        for i, n in enumerate(names):
            out[_key(n)].append((f, i))
    return out


RANK = _rank()


def _header_row(rows: list[list[Any]]) -> int:
    """The row the columns are named in: among the top rows, the one naming the most known fields, with a date among them."""
    best, score = -1, 0
    for i, r in enumerate(rows[:30]):
        found = {f for c in r if c not in (None, "") for f, _ in RANK.get(_key(c), [])}
        if "date" in found and len(found) > score:
            best, score = i, len(found)
    if best < 0:
        raise RegisterError("Couldn't find the column headings (with a date column) in the first 30 rows")
    return best


def _columns(header: list[Any], kind: str) -> tuple[dict[str, int], dict[str, str]]:
    """field -> column index (the best-ranked heading wins; the first such column if it repeats), field -> heading."""
    best: dict[str, tuple[int, int]] = {}
    own = {_key(n) for n in SIDE_PARTY["purchase" if kind in PURCHASE + ("vendorpayment",) else "sales"]}
    other = {_key(n) for side in SIDE_PARTY.values() for n in side} - own
    for i, c in enumerate(header):
        for f, rank in RANK.get(_key(c), []):
            if f == "party":
                if _key(c) in other:
                    continue
                rank = -1 if _key(c) in own else rank
            if (kind in PAY_KINDS) != (f in PAY_FIELDS) and f not in ("date", "fx", "party", "status"):
                continue
            if f not in best or rank < best[f][0]:
                best[f] = (rank, i)
    idx = {f: i for f, (_, i) in best.items()}
    return idx, {f: str(header[i]).strip() for f, i in idx.items()}


def _kind(header: list[Any], title: str, name: str) -> str | None:
    keys = {_key(c) for c in header if c not in (None, "")}
    for k, cols in KIND_COLS:
        if any(_key(c) in keys for c in cols):
            return k
    text = re.sub(r"[_\-]+", " ", f"{title} {name}".lower())  # "Customer_Payment Part 1.csv" names its module too
    for k, words in TITLE_WORDS:
        if any(w in text for w in words):
            return k
    return None


def _period(title: str) -> tuple[str | None, str | None]:
    m = re.search(r"from\s+(\S+)\s+to\s+(\S+)", title, re.I)
    if not m:
        return None, None
    a, b = parse_date(m.group(1)), parse_date(m.group(2))
    return (a.isoformat() if a else None), (b.isoformat() if b else None)


def _n(v: Any) -> float:
    d = parse_amount(v)
    return float(d) if d is not None else 0.0


def _s(v: Any) -> str:
    s = _clean_str(v) or ""
    return "" if s.lower() == "null" else s


TREATMENTS = {"registered": "business_gst", "regular": "business_gst", "unregistered": "business_none", "consumer": "consumer",
              "composition": "business_registered_composition", "sez": "business_sez", "overseas": "overseas", "export": "overseas",
              "import": "overseas", "deemed export": "deemed_export"}


def _treatment(v: Any) -> str:
    s = _s(v).lower()
    if not s or "_" in s:
        return s
    return next((code for word, code in TREATMENTS.items() if word in s), s)


def _status(v: Any) -> str:
    return _s(v).lower().replace(" ", "_")


def items_of(r: dict) -> list:
    return r.get("docs") if r["kind"] in DOC_KINDS else r.get("entries") if r["kind"] == LEDGER else r.get("payments")


# ---- the ITC ledgers' entries ----------------------------------------------------------------------
L: dict[str, tuple[str, ...]] = {
    "date": ("date", "transaction date", "voucher date", "vch date"),
    "account": ("account", "account name", "ledger", "ledger name"),
    "type": ("transaction type", "type", "vch type", "voucher type"),
    "number": ("transaction#", "transaction number", "transaction no", "entry number", "vch no", "voucher no", "voucher number",
               "journal number"),
    "ref": ("reference#", "reference number", "reference no", "reference"),
    "details": ("transaction details", "particulars", "description", "narration", "details"),
    "against": ("contra account", "offset account", "against"),
    "debit": ("debit", "debit amount", "debit (inr)", "dr"),
    "credit": ("credit", "credit amount", "credit (inr)", "cr"),
}
L_TITLE = ("account transactions", "general ledger", "ledger vouchers", "ledger report", "account statement")
L_TITLE_RE = re.compile("|".join(L_TITLE), re.I)


def itc_head(name: str) -> str | None:
    """The tax head an input tax ledger is for (Input CGST / SGST / UTGST / IGST / Cess), or None for any other ledger."""
    low = (name or "").lower()
    if "input" not in low or "not due" in low or "output" in low:
        return None
    return ("igst" if "igst" in low else "cgst" if "cgst" in low else "sgst" if ("sgst" in low or "utgst" in low)
            else "cess" if "cess" in low else None)


def _ledger_cols(header: list[Any]) -> dict[str, int]:
    keys = [_key(c) for c in header]
    out = {}
    for f, names in L.items():
        for n in names:
            if _key(n) in keys:
                out[f] = keys.index(_key(n))
                break
    return out


def looks_like_ledger(rows: list[list[Any]], name: str) -> bool:
    title = " ".join(str(c) for r in rows[:8] for c in r if c not in (None, "")).lower()
    for r in rows[:30]:
        col = _ledger_cols(r)
        if {"date", "debit", "credit"} <= col.keys() and ({"type", "details", "account"} & col.keys()):
            return True
    return any(w in title or w in name.lower() for w in L_TITLE) and any({"debit", "credit"} <= _ledger_cols(r).keys() for r in rows[:30])


def read_ledger(rows: list[list[Any]], name: str) -> dict:
    """The entries on the input tax ledgers in an account transactions / general ledger report. The ledger of a row is its Account
    column, else the last heading row above it that names a ledger (a general ledger lists ledger by ledger), else the report's
    title or the file's name (a report of one ledger). Entries on ledgers that can't hold tax are left out; the head of each kept
    ledger is guessed from its name and can be changed by the company's ITC ledger mapping (app.audit.itc_ledgers)."""
    from app.audit.itc_ledgers import taxish

    h = next((i for i, r in enumerate(rows[:30]) if {"date", "debit", "credit"} <= _ledger_cols(r).keys()), -1)
    if h < 0:
        raise RegisterError("Couldn't find the Date, Debit and Credit columns in the first 30 rows")
    col = _ledger_cols(rows[h])
    get = lambda r, f: r[col[f]] if f in col and col[f] < len(r) else None  # noqa: E731
    title = " ".join(str(c) for r in rows[:h] for c in r if c not in (None, ""))
    current = next((x for x in (title, name) if itc_head(x)), "")
    current = re.sub(r"(?i).*?(input[^,;|]*?(cgst|sgst|utgst|igst|cess)\w*).*", r"\1", current).strip() if current else ""
    if not current:  # a one-ledger report named otherwise ("CGST Receivable"): the title line that names a tax ledger
        current = next((_s(c) for r in rows[:h] for c in r if taxish(_s(c)) and not L_TITLE_RE.search(_s(c))), "")
    entries, skipped, others = [], Counter(), set()
    for r in rows[h + 1:]:
        if not any(c not in (None, "") for c in r):
            continue
        d = parse_date(get(r, "date"))
        acct = _s(get(r, "account"))
        if not d:
            text = " ".join(_s(c) for c in r if c not in (None, ""))
            if taxish(text) and not re.search(r"(?i)\b(total|closing|opening)\b", text):
                current = text.strip()
            else:
                skipped["rows without a date (totals, opening and closing balances)"] += 1
            continue
        ledger = acct or current
        head = itc_head(ledger)
        if not taxish(ledger):
            others.add(ledger or "(no ledger named)")
            continue
        amt = round(_n(get(r, "debit")) - _n(get(r, "credit")), 2)
        if not amt:
            continue
        num = _s(get(r, "number")) or _s(get(r, "ref"))
        entries.append({"date": d.isoformat(), "ledger": ledger, "head": head, "type": _s(get(r, "type")),
                        "txn": f"{_s(get(r, 'type')).lower()}|{num}|{d.isoformat()}" if num else "",
                        "number": _s(get(r, "number")) or _s(get(r, "ref")), "against": _s(get(r, "against")),
                        "description": _s(get(r, "details"))[:200], "amount": amt})
    if not entries:
        raise RegisterError("No entries on a GST ledger (Input CGST / SGST / IGST / Cess or the like) were found. Export Zoho's Account Transactions "
                            "report for those ledgers (or Tally's ledger vouchers), with each ledger named in an Account column or "
                            "in the report's title")
    pf, pt = _period(title)
    dates = sorted(e["date"] for e in entries)
    warnings = []
    if others:
        warnings.append(f"Entries on {len(others)} other ledger(s) left out: {', '.join(sorted(others)[:5])}{' …' if len(others) > 5 else ''}")
    return _span({"kind": LEDGER, "label": LABEL[LEDGER], "filename": name, "period_from": pf, "period_to": pt,
                  "columns": {f: str(rows[h][i]).strip() for f, i in col.items()}, "entries": entries,
                  "ledgers": sorted({e["ledger"] for e in entries}), "skipped": dict(skipped), "warnings": warnings,
                  "date_from": dates[0], "date_to": dates[-1]})


def ledger_entries(files: list[dict]) -> list[dict] | None:
    """The ITC ledgers' entries from the stored files (a later file replaces what an earlier one had in its period); None if none."""
    fs = [f for f in files if f["kind"] == LEDGER]
    if not fs:
        return None
    out: list[dict] = []
    for f in fs:
        lo, hi = f.get("date_from") or "", f.get("date_to") or "9999"
        out = [e for e in out if not (lo <= e["date"] <= hi)] + list(f.get("entries") or [])
    return sorted(out, key=lambda e: (e["date"], e["ledger"]))


def read_register(path: Path, name: str | None = None) -> dict:
    """One uploaded file: {kind, label, filename, period_from, period_to, date_from, date_to, columns, docs | payments | entries,
    skipped, warnings}."""
    name = name or path.name
    rows = read_table(path)
    if not rows:
        raise RegisterError("The file is empty")
    if looks_like_ledger(rows, name):
        return read_ledger(rows, name)
    h = _header_row(rows)
    header = rows[h]
    title = " ".join(str(c) for r in rows[:h] for c in r if c not in (None, ""))
    kind = _kind(header, title, name)
    if not kind:
        raise RegisterError("Couldn't tell what this file holds. Upload Zoho's export of the module as it comes, or name the file "
                            "after it (for example 'Invoices' or 'Bills')")
    col, heading = _columns(header, kind)
    text_cols = [i for i, c in enumerate(header) if _key(c) in {_key(t) for t in TEXT_COLS} or str(c or "").startswith("CF.")]
    get = lambda r, f: r[col[f]] if f in col and col[f] < len(r) else None  # noqa: E731
    pf, pt = _period(title)
    out = {"kind": kind, "label": LABEL[kind], "filename": name, "period_from": pf, "period_to": pt, "columns": heading,
           "skipped": {}, "warnings": []}
    # a row with more cells than the headings has had a field split (a quote or comma in a name): its columns are shifted
    width = max((i for i, c in enumerate(header) if c not in (None, "")), default=-1) + 1
    odd = [h + 2 + i for i, r in enumerate(rows[h + 1:]) if any(c not in (None, "") for c in r[width:])]
    if odd:
        out["warnings"].append(f"{len(odd)} row(s) have more cells than the headings (rows {', '.join(map(str, odd[:10]))}"
                               f"{' …' if len(odd) > 10 else ''}): their figures may be in the wrong columns. Export the file as "
                               "XLSX instead, or check those rows")
    if kind in PAY_KINDS:
        return _span({**out, **_payments(kind, rows[h + 1:], get, col)})

    need = [f for f in ("date",) if f not in col]
    if "id" not in col and "number" not in col:
        need.append("number")
    if not ({"doc_taxable", "total", "line_total"} & col.keys()):
        need.append("amount")
    if need:
        raise RegisterError(f"No column for {', '.join(need)} in the headings on row {h + 1}")
    line_cols = any(f in col for f in LINE_FIELDS)
    groups: dict[str, list[list[Any]]] = defaultdict(list)
    skipped: Counter = Counter()
    for r in rows[h + 1:]:
        if not any(c not in (None, "") for c in r):
            continue
        d = parse_date(get(r, "date"))
        if not d:
            skipped["rows without a date (totals or notes)"] += 1
            continue
        st = _status(get(r, "status"))
        if st in SKIP_STATUS:
            skipped[st.replace("_", " ")] += 1
            continue
        key = _s(get(r, "id")) or f"{_s(get(r, 'number'))}|{d.isoformat()}|{_s(get(r, 'party'))}"
        groups[key].append(r)
    by_lines = line_cols or any(len(g) > 1 for g in groups.values())
    docs = [_doc(kind, key, rs, get, col, by_lines, text_cols) for key, rs in groups.items()]
    dates = sorted(d["date"] for d in docs)
    return _span({**out, "docs": docs, "lines": by_lines, "skipped": {k: v for k, v in skipped.items()},
            "date_from": dates[0] if dates else None, "date_to": dates[-1] if dates else None,
            "gaps": gaps_of(kind, col, bool(text_cols))})


def _span(f: dict) -> dict:
    """The period the file stands for: the one in its title, else whole months from its first date to its last."""
    if f.get("period_from") and f.get("period_to"):
        f["date_from"], f["date_to"] = f["period_from"], f["period_to"]
    elif f.get("date_from") and f.get("date_to"):
        a, b = date.fromisoformat(f["date_from"]), date.fromisoformat(f["date_to"])
        nxt = date(b.year + (b.month == 12), b.month % 12 + 1, 1)
        f["date_from"], f["date_to"] = a.replace(day=1).isoformat(), (nxt - timedelta(days=1)).isoformat()
    return f


def _payments(kind: str, rows: list[list[Any]], get, col: dict) -> dict:
    if "pay_amount" not in col or not ({"pay_bill_id", "pay_doc_no"} & col.keys()):
        raise RegisterError("This payments file has no column saying which invoice or bill each payment was applied to")
    out, skipped = [], Counter()
    for r in rows:
        if not any(c not in (None, "") for c in r):
            continue
        paid_on = parse_date(get(r, "pay_when")) or parse_date(get(r, "pay_date"))
        d = parse_date(get(r, "pay_date")) or paid_on
        amt = _n(get(r, "pay_amount")) * (_n(get(r, "fx")) or 1.0)
        target_id, target_no = _s(get(r, "pay_bill_id")), _s(get(r, "pay_doc_no"))
        if not d or not amt or not (target_id or target_no):
            skipped["advances and rows not applied to an invoice or bill"] += 1
            continue
        out.append({"date": d.isoformat(), "paid_on": paid_on.isoformat(), "amount": r2(amt), "doc_id": target_id, "doc_no": target_no})
    dates = sorted(p["paid_on"] for p in out)
    return {"payments": out, "skipped": dict(skipped), "date_from": dates[0] if dates else None, "date_to": dates[-1] if dates else None}


def _line(r, get, col: dict, fx: float, inclusive: bool, doc_type: str) -> dict:
    hd = {h: _n(get(r, h)) for h in HEADS}
    tax = sum(hd.values()) if any(hd.values()) else _n(get(r, "line_tax")) * fx
    amount = _n(get(r, "line_total") if "line_total" in col else get(r, "doc_taxable")) * fx
    if "line_total" not in col and "doc_taxable" not in col:
        amount = _n(get(r, "total")) * fx - tax
    pct = _n(get(r, "tax_pct")) or (round(tax / amount * 100, 2) if amount and tax else 0.0)
    if inclusive and "line_total" in col and tax and abs(amount - _n(get(r, "total")) * fx) < 0.5:
        amount -= tax  # a one-line document whose line amount includes its tax
    rcm_rate = _n(get(r, "rcm_rate"))
    rcm = bool(_s(get(r, "rcm_name"))) or rcm_rate > 0
    rcm_tax = amount * rcm_rate / 100 if rcm_rate else (_n(get(r, "doc_rcm_tax")) if rcm else 0.0)
    if not rcm and _n(get(r, "doc_rcm_tax")) > 0:
        rcm, rcm_tax = True, _n(get(r, "doc_rcm_tax"))
    supply = _s(get(r, "supply_type"))
    exemption = " ".join(x for x in (supply if supply.lower() not in ("", "taxable") else "", _s(get(r, "exemption"))) if x)
    if not exemption and not tax and "bill of supply" in doc_type.replace("_", " "):
        exemption = "Exempt (bill of supply)"
    itc = _s(get(r, "itc")).lower().replace(" ", "_") or None
    return {"name": _s(get(r, "item"))[:200], "hsn": re.sub(r"\s", "", _s(get(r, "hsn"))), "account_id": "",
            "account": _s(get(r, "account")), "taxable": r2(amount), "tax": r2(tax), "tax_pct": pct, "tax_name": _s(get(r, "tax_name")),
            "tax_id": "", "itc": itc if itc in ("eligible", "ineligible_section17", "ineligible_others") else None,
            "exemption": exemption, "type": _s(get(r, "item_type")).lower(), "rcm": rcm, "rcm_tax": r2(rcm_tax), "heads": hd}


def _doc(kind: str, key: str, rows: list[list[Any]], get, col: dict, by_lines: bool, text_cols: list[int]) -> dict:
    first = rows[0]
    fx = _n(get(first, "fx")) or 1.0
    inclusive = _s(get(first, "inclusive")).lower() in ("true", "yes")
    doc_type = _s(get(first, "doc_type")).lower()
    lines = [_line(r, get, col, fx, inclusive, doc_type) for r in (rows if by_lines else rows[:1])]
    heads = {h: r2(sum(ln["heads"][h] for ln in lines)) for h in HEADS}
    for ln in lines:
        ln.pop("heads")
    if "total" in col:
        total = _n(get(first, "total")) * fx
        if not by_lines or len(rows) == 1 or len({_n(get(r, "total")) for r in rows}) == 1:
            pass  # the document's total, repeated on each of its lines
        else:
            total = sum(_n(get(r, "total")) for r in rows) * fx
    else:
        total = sum(ln["taxable"] + ln["tax"] for ln in lines)
    tax_total = sum(heads.values()) or sum(ln["tax"] for ln in lines)
    party = _s(get(first, "party"))
    created = parse_date(get(first, "created"))
    text = " ".join(_s(first[i]) for i in text_cols if i < len(first))
    return {
        "kind": kind, "id": key, "number": _s(get(first, "number")), "date": parse_date(get(first, "date")).isoformat(),
        "due_date": None, "status": _status(get(first, "status")), "party": party,
        "party_id": _s(get(first, "party_id")) or party.lower(), "gstin": clean_gstin(get(first, "gstin")) or "",
        "treatment": _treatment(get(first, "treatment")), "pos": _s(get(first, "pos")),
        "currency": (_s(get(first, "currency")) or "INR").upper(), "fx": fx, "total": r2(total),
        "balance": r2(_n(get(first, "balance")) * fx), "tax_total": r2(tax_total), "rcm": bool(lines) and all(ln["rcm"] for ln in lines),
        "lines": lines, "payments": [], "credits": [], "text": text, "created": created.isoformat() if created else None, "modified": "",
        "heads": heads if any(heads.values()) else None, "applied_to": _s(get(first, "applied_to")), "source": "upload",
        "location_id": _s(get(first, "location_id")), "location_name": _s(get(first, "location")),
    }


GAP_NOTES = {
    "payments": "No payment dates: bills and export invoices count as unpaid by their balance on the day the file was taken.",
    "balance": "No balance column: unpaid bills and export invoices can't be seen.",
    "hsn": "No HSN/SAC or account per line: blocked credit is found only for composition vendors, and an import can't be told "
           "apart as goods or services.",
    "notes": "No notes column: the LUT number on export invoices can't be read.",
    "created": "No created-on date: bills entered after the Section 16(4) time limit can't be found.",
    "treatment": "No GST treatment column: overseas, SEZ and composition parties are told only by GSTIN and currency.",
}


def gaps_of(kind: str, col: dict, has_text: bool) -> list[str]:
    g = ["payments"]  # until a payments file is joined in (see assemble)
    if "balance" not in col:
        g.append("balance")
    if kind in PURCHASE and not ({"hsn", "account"} & col.keys()):
        g.append("hsn")
    if kind == "invoice" and not has_text:
        g.append("notes")
    if kind in ("bill", "expense") and "created" not in col:
        g.append("created")
    if "treatment" not in col:
        g.append("treatment")
    return g


def assemble(files: list[dict]) -> dict:
    """Join an org's stored files, oldest first, into books. A file stands for everything of its kind in the period it covers
    (date_from to date_to): what an older file had in that period is replaced, so a re-export after corrections in Zoho, or
    after a void, wins. Payments and credit notes are put on the invoices and bills they were applied to."""
    docs: dict[str, dict[str, dict]] = {k: {} for k in DOC_KINDS}
    pays: dict[str, list[dict]] = {k: [] for k in PAY_KINDS}
    for f in files:
        lo, hi = f.get("date_from") or "", f.get("date_to") or "9999"
        inside = lambda x: lo <= x <= hi  # noqa: E731
        if f["kind"] == LEDGER:
            continue
        if f["kind"] in PAY_KINDS:
            pays[f["kind"]] = [p for p in pays[f["kind"]] if not inside(p["paid_on"])] + list(f.get("payments") or [])
            continue
        kept = docs[f["kind"]]
        for k in [k for k, d in kept.items() if inside(d["date"])]:
            del kept[k]
        for d in f.get("docs") or []:
            kept[d["id"]] = {**d, "gaps": list(f.get("gaps") or []), "payments": [], "credits": []}
    for side, kind, credit_kind in (("customerpayment", "invoice", "creditnote"), ("vendorpayment", "bill", "vendorcredit")):
        by_id = docs[kind]
        by_no = {norm_no(d["number"]): d for d in by_id.values() if d["number"]}
        for p in pays[side]:
            d = by_id.get(p["doc_id"]) or by_no.get(norm_no(p["doc_no"]))
            if d:
                d["payments"].append({"date": p["date"], "amount": p["amount"]})
        for c in docs[credit_kind].values():
            d = (by_no.get(norm_no(c["applied_to"])) or by_id.get(c["applied_to"])) if c.get("applied_to") else None
            if d:
                d["credits"].append({"date": c["date"], "amount": c["total"]})
        for d in by_id.values():
            d["payments"].sort(key=lambda x: x["date"])
            d["credits"].sort(key=lambda x: x["date"])
            # payment dates are known when the payments and credits found account for what was paid (total less balance);
            # when some are missing (a payments file not uploaded for that period), the balance is used as for a register
            found = sum(p["amount"] for p in d["payments"]) + sum(c["amount"] for c in d["credits"])
            if d.get("source") == "tally":  # read from Tally: every settlement in the months read is known, so is the balance
                d["balance"] = r2(max(0.0, d["total"] - found))
                d["status"] = "paid" if d["balance"] < 1 else ("partially_paid" if found else "open")
                continue
            if pays[side] and found >= d["total"] - d["balance"] - 1:
                d["gaps"] = [g for g in d["gaps"] if g != "payments"]
    out = {k: sorted(v.values(), key=lambda d: (d["date"], d["number"])) for k, v in docs.items()}
    return {**out, "vendors": contacts_of(out["bill"] + out["expense"] + out["vendorcredit"]),
            "customers": contacts_of(out["invoice"] + out["creditnote"]),
            "payments": {k: len(v) for k, v in pays.items()},
            "gaps": sorted({g for k in ("invoice", "bill") for d in out[k] for g in d["gaps"]})}


def covered(files: list[dict], kind: str) -> list[tuple[str, str]]:
    """The periods the files of a kind cover, merged: [(from, to)]."""
    spans = sorted((f["date_from"], f["date_to"]) for f in files if f["kind"] == kind and f.get("date_from") and f.get("date_to"))
    out: list[list[str]] = []
    for a, b in spans:
        if out and a <= (date.fromisoformat(out[-1][1]) + timedelta(days=1)).isoformat():
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def contacts_of(docs: list[dict]) -> dict[str, dict]:
    """party id -> treatment, currency, GSTIN and name, built from the documents themselves."""
    out: dict[str, dict] = {}
    for d in docs:
        c = out.setdefault(d["party_id"], {"treatment": "", "currency": "", "gstin": "", "name": d["party"]})
        c["treatment"] = c["treatment"] or d["treatment"]
        c["currency"] = c["currency"] or (d["currency"] if d["currency"] != "INR" else "")
        c["gstin"] = c["gstin"] or d["gstin"]
    return out


def coverage_notes(files: list[dict], need: dict[str, tuple[date, date]]) -> list[str]:
    """What the uploaded files leave out of the periods a run needs: need = kind -> (from, to)."""
    out = []
    for kind, (lo, hi) in need.items():
        spans = covered(files, kind)
        if not spans:
            out.append(f"No {LABEL[kind].lower()} file uploaded.")
            continue
        gaps, at = [], lo
        for a, b in spans:
            a_, b_ = date.fromisoformat(a), date.fromisoformat(b)
            if a_ > at and at <= hi:
                gaps.append((at, min(hi, a_ - timedelta(days=1))))
            at = max(at, b_ + timedelta(days=1))
        if at <= hi:
            gaps.append((at, hi))
        if gaps:
            out.append(f"{LABEL[kind]}: nothing uploaded for " + ", ".join(f"{a:%d-%b-%Y} to {b:%d-%b-%Y}" for a, b in gaps) + ".")
    return out


def kept_data(r: dict) -> dict:
    """What a books file keeps of read_register's answer."""
    data = {k: r.get(k) for k in ("docs", "payments", "entries", "ledgers", "columns", "gaps", "skipped", "lines", "period_from", "period_to")
            if r.get(k) is not None}
    data["reader"] = READER
    return data


def reread(db, f) -> str | None:
    """Read a kept books file again from its stored upload, in place. Returns why it couldn't be, or None."""
    from datetime import date as _d

    from app.core.storage import storage
    from app.ingest.parser import ProfileError
    from app.models import Upload

    if (f.data or {}).get("source") == "tally":
        return None  # read from Tally, not from a file: read it from Tally again instead
    u = db.get(Upload, f.upload_id) if f.upload_id else None
    if not u:
        return "The uploaded file isn't kept: upload it again"
    try:
        r = read_register(storage.path(u.storage_key), u.filename)
    except (RegisterError, ProfileError, ValueError, OSError) as e:
        return str(e) or "couldn't be read"
    items = items_of(r)
    f.kind, f.data = r["kind"], kept_data(r)
    f.date_from = _d.fromisoformat(r["date_from"]) if r.get("date_from") else None
    f.date_to = _d.fromisoformat(r["date_to"]) if r.get("date_to") else None
    f.count, f.warnings = len(items or []), r.get("warnings") or []
    return None


def stored(db, org_id: int) -> list[dict]:
    """The org's books files as assemble() takes them, oldest first. Files read by an older reader are read again first."""
    from sqlalchemy import select

    from app.models import BooksFile

    for f in db.scalars(select(BooksFile).where(BooksFile.org_id == org_id)):
        if int((f.data or {}).get("reader") or 1) < READER:
            reread(db, f)
    db.flush()
    return [{**(f.data or {}), "kind": f.kind, "filename": f.filename, "date_from": f.date_from.isoformat() if f.date_from else None,
             "date_to": f.date_to.isoformat() if f.date_to else None}
            for f in db.scalars(select(BooksFile).where(BooksFile.org_id == org_id, BooksFile.kind != VOUCHER).order_by(BooksFile.id))]


class Offline:
    """Stands in for the Zoho reader in a run's figures when the books came from uploaded files."""

    read = cached = pending = 0
    stopped = None

    class z:  # noqa: N801
        calls = 0


def in_range(d: dict, lo: date, hi: date) -> bool:
    return bool(d["date"]) and lo.isoformat() <= d["date"] <= hi.isoformat()
