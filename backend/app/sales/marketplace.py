"""Marketplace (e-commerce operator) sales reports -> sales invoices and credit notes.

A layout says, per tab of the operator's report, which columns hold what (several names are tried, so a renamed
column still reads) and what each event word means: a sale, a return (credit note) or nothing to book (cancel,
free replacement). Built-in layouts cover Amazon (MTR B2C / B2B), Flipkart (Sales Report + Cash Back Report) and
Myntra; a client's own layout (Map columns) is saved as a SourceProfile of kind "eco_sales" and outranks them.

When no layout fits a file, or a fitting tab has an event word nobody has said the meaning of, the file is not
guessed at: the rows are left out and the batch says so, so wrong numbers never reach the books.

Grouping: rows become documents by (sale or credit note, document number); each document's lines are taxable
value per GST rate. The rate comes from tax / taxable (snapped to a GST slab), so a rate column written as a
fraction (Amazon's 0.18) or a percentage both work. Credit notes carry the original invoice number, either from
the report itself (Amazon refunds) or found through the order item / order id of a sale (Flipkart cash back).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.bills.extract import GST_RATES, money
from app.export.zoho_bills import STATES
from app.ingest.parser import _hkey, parse_amount, parse_date, read_sheets

ZERO = Decimal(0)
CENT = Decimal("0.01")

# What a layout can point at. Fields marked sum add every listed column found (e.g. CGST + SGST + IGST).
FIELDS = {
    "doc_no": ("Invoice number", False), "doc_date": ("Invoice date", False), "event": ("Event / transaction type", False),
    "order_id": ("Order ID", False), "item_id": ("Order item ID", False),
    "cn_no": ("Credit note number", False), "cn_date": ("Credit note date", False),
    "state": ("Ship-to state", False), "hsn": ("HSN/SAC", False),
    "taxable": ("Taxable value", False), "tax": ("GST amount", True), "igst": ("IGST amount", True), "cess": ("Cess amount", True),
    "rate": ("GST rate", True), "total": ("Invoice amount", False),
    "tcs": ("TCS collected", True), "tds": ("TDS (194-O)", True),
    "buyer_gstin": ("Buyer GSTIN", False), "buyer_name": ("Buyer name", False),
}
EVENTS = ("sale", "return", "ignore")

AMAZON_TAX = ["Total Tax Amount"]
BUILTIN: list[dict] = [
    {"key": "eco_amazon_mtr", "eco": "Amazon", "name": "Amazon MTR (B2C / B2B)", "tabs": [{
        "name": "MTR", "required": ["doc_no", "event", "taxable", "order_id"],
        "columns": {
            "doc_no": ["Invoice Number"], "doc_date": ["Invoice Date"], "event": ["Transaction Type"],
            "order_id": ["Order Id"], "item_id": ["Shipment Item Id"], "cn_no": ["Credit Note No"], "cn_date": ["Credit Note Date"],
            "state": ["Ship To State"], "hsn": ["Hsn/sac"],
            "taxable": ["Tax Exclusive Gross"], "tax": AMAZON_TAX,
            "igst": ["Igst Tax", "Shipping Igst Tax", "Gift Wrap Igst Tax"], "cess": ["Compensatory Cess Tax", "Shipping Cess Tax Amount",
                                                                                     "Gift Wrap Compensatory Cess Tax"],
            "rate": ["Cgst Rate", "Sgst Rate", "Utgst Rate", "Igst Rate"], "total": ["Invoice Amount"],
            "tcs": ["Tcs Cgst Amount", "Tcs Sgst Amount", "Tcs Utgst Amount", "Tcs Igst Amount"],
            "buyer_gstin": ["Customer Bill To Gstid", "Customer Ship To Gstid", "Buyer Gstin"], "buyer_name": ["Buyer Name"]},
        "events": {"sale": ["Shipment"], "return": ["Refund"], "ignore": ["Cancel", "FreeReplacement"]},
        "return_no": "cn_no", "original": "doc_no"}]},
    {"key": "eco_flipkart", "eco": "Flipkart", "name": "Flipkart sales report", "tabs": [
        {"name": "Sales Report", "required": ["doc_no", "event", "taxable", "item_id"],
         "columns": {
             "doc_no": ["Buyer Invoice ID"], "doc_date": ["Buyer Invoice Date"], "event": ["Event Type"],
             "order_id": ["Order ID"], "item_id": ["Order Item ID"],
             "state": ["Customer's Delivery State", "Customer's Billing State"], "hsn": ["HSN Code"],
             "taxable": ["Taxable Value (Final Invoice Amount -Taxes)", "Taxable Value"],
             "tax": ["IGST Amount", "CGST Amount", "SGST Amount (Or UTGST as applicable)"], "igst": ["IGST Amount"],
             "cess": ["Luxury Cess Amount"], "rate": ["IGST Rate", "CGST Rate", "SGST Rate (or UTGST as applicable)"],
             "total": ["Buyer Invoice Amount", "Final Invoice Amount (Price after discount+Shipping Charges)"],
             "tcs": ["Total TCS Deducted"], "tds": ["TDS Amount"],
             "buyer_gstin": ["Business GST Number"], "buyer_name": ["Business Name", "Beneficiary Name"]},
         "events": {"sale": ["Sale"], "return": ["Return"], "ignore": ["Cancellation"]},
         "return_no": "doc_no", "original": "item_id"},
        {"name": "Cash Back Report", "required": ["cn_no", "event", "taxable", "item_id"],
         "columns": {
             "cn_no": ["Credit Note ID/ Debit Note ID"], "cn_date": ["Invoice Date"], "event": ["Document Type"],
             "order_id": ["Order ID"], "item_id": ["Order Item ID"], "state": ["Customer's Delivery State"],
             "taxable": ["Taxable Value"], "tax": ["IGST Amount", "CGST Amount", "SGST Amount (Or UTGST as applicable)"],
             "igst": ["IGST Amount"], "cess": ["Luxury Cess Amount"], "rate": ["IGST Rate", "CGST Rate", "SGST Rate (or UTGST as applicable)"],
             "total": ["Invoice Amount"], "tcs": ["Total TCS Deducted"], "tds": ["TDS Amount"],
             "buyer_gstin": ["Business GST Number"], "buyer_name": ["Business Name"]},
         "events": {"return": ["Credit Note"], "ignore": []},
         "return_no": "cn_no", "original": "item_id"}]},
    {"key": "eco_myntra", "eco": "Myntra", "name": "Myntra sales report", "tabs": [{
        "name": "Sales", "required": ["doc_no", "taxable", "total"],
        "columns": {
            "doc_no": ["Invoice_Number"], "doc_date": ["Packing_Date", "Order_Created_Date"], "order_id": ["Seller_Order_Id", "Order_Code"],
            "item_id": ["Order_Code"], "state": ["Customer_State"], "hsn": ["Hsn"],
            "taxable": ["Taxable_Amount"], "tax": ["Igst_Amount", "Cgst_Amount", "Sgst_Amount"], "igst": ["Igst_Amount"],
            "cess": ["Cess_Amount"], "rate": ["Igst_Rate", "Cgst_Rate", "Sgst_Rate"], "total": ["Total_Amount"],
            "tcs": ["Tcs_Igst_Amount", "Tcs_Cgst_Amount", "Tcs_Sgst_Amount"], "tds": ["tds_amount"],
            "buyer_gstin": ["Buyer_Gstin", "Customer_Gstin"]},
        "events": {}, "return_no": "doc_no", "original": "doc_no"}]},
]

# ---- small readers ---------------------------------------------------------------------------
STATE_CODES = {
    "jammu and kashmir": "01", "himachal pradesh": "02", "punjab": "03", "chandigarh": "04", "uttarakhand": "05", "uttaranchal": "05",
    "haryana": "06", "delhi": "07", "new delhi": "07", "rajasthan": "08", "uttar pradesh": "09", "bihar": "10", "sikkim": "11",
    "arunachal pradesh": "12", "nagaland": "13", "manipur": "14", "mizoram": "15", "tripura": "16", "meghalaya": "17", "assam": "18",
    "west bengal": "19", "jharkhand": "20", "odisha": "21", "orissa": "21", "chhattisgarh": "22", "madhya pradesh": "23",
    "gujarat": "24", "daman and diu": "26", "dadra and nagar haveli": "26", "dadra and nagar haveli and daman and diu": "26",
    "maharashtra": "27", "karnataka": "29", "goa": "30", "lakshadweep": "31", "kerala": "32", "tamil nadu": "33",
    "puducherry": "34", "pondicherry": "34", "andaman and nicobar islands": "35", "andaman and nicobar": "35", "telangana": "36",
    "andhra pradesh": "37", "ladakh": "38"}
ABBR = {v: k for k, v in STATES.items()} | {"TG": "36", "OD": "21", "CT": "22", "UT": "05", "DD": "26", "PB": "03", "NCT": "07"}


def state_code(v: Any) -> str | None:
    """'KARNATAKA', 'Karnataka', 'KA', 'IN-KA', '29' or '29-Karnataka' -> '29'."""
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.upper() in ("NA", "N/A"):
        return None
    m = re.match(r"^(\d{1,2})\b", s)
    if m:
        c = m.group(1).zfill(2)
        return c if c in STATES else None
    s = re.sub(r"^IN-", "", s, flags=re.I).strip()
    if s.upper() in ABBR:
        return ABBR[s.upper()]
    name = re.sub(r"\s+", " ", s.lower().replace("&", " and ")).strip()
    if name in STATE_CODES:
        return STATE_CODES[name]
    return next((c for n, c in STATE_CODES.items() if name.startswith(n)), None)


def to_date(v: Any) -> date | None:
    """Also '2026-04-16T10:54:27.000+05:30', '2026-04-22 00:00:00.0' and '16-04-2026 12:46'."""
    d = parse_date(v)
    if d or v is None:
        return d
    s = str(v).strip().replace("T", " ")
    s = re.sub(r"(\.\d+)?([+-]\d{2}:?\d{2}|Z)?$", "", s)
    d = parse_date(s) or parse_date(s[:10])
    if d:
        return d
    m = re.match(r"^(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4})\b", s)  # "31 Mar 2026 9:05:05 pm UTC"
    if m:
        return parse_date(f"{m.group(1)} {m.group(2)} {m.group(3)}", ["%d %b %Y"])
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def text(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip().strip('"').strip("'").strip()
    if isinstance(v, float) and v.is_integer():
        s = str(int(v))
    return None if not s or s.upper() in ("NA", "N/A", "NULL", "NONE", "-") else s


def snap_rate(taxable: Decimal, tax: Decimal, given: Decimal | None) -> Decimal | None:
    """GST rate of a row: tax / taxable snapped to a slab; else the rate column (a fraction like 0.18 means 18%)."""
    if taxable and tax is not None:
        r = abs(tax) / abs(taxable) * 100
        best = min(GST_RATES, key=lambda s: abs(s - r))
        if abs(best - r) <= max(Decimal("0.6"), best * Decimal("0.03")):
            return best
    if given is not None:
        g = abs(given)
        if 0 < g <= 1 and g * 100 in GST_RATES:
            g = g * 100
        if g in GST_RATES:
            return g
    return None


# ---- layouts ---------------------------------------------------------------------------------
def _norm_layout(lay: dict) -> dict:
    for t in lay.get("tabs", []):
        t["_cols"] = {f: [_hkey(c) for c in (cols if isinstance(cols, list) else [cols]) if c] for f, cols in (t.get("columns") or {}).items()}
        t["_events"] = {_hkey(w): ev for ev in EVENTS for w in (t.get("events") or {}).get(ev, [])}
    return lay


def _header(rows: list[list[Any]], tab: dict) -> tuple[int, dict[str, list[int]]] | None:
    """Row index of the header and, per field, the column positions found; None if a required field is missing."""
    for i, row in enumerate(rows[:30]):
        keys = [_hkey(c) for c in row]
        pos: dict[str, list[int]] = {}
        for f, names in tab["_cols"].items():
            idx = [keys.index(n) for n in names if n in keys]
            if idx:
                pos[f] = idx if FIELDS.get(f, ("", False))[1] or f in ("taxable", "total") else idx[:1]
        if all(f in pos for f in tab.get("required") or []) and len(pos) >= 3:
            return i, pos
    return None


@dataclass
class Row:
    tab: str
    event: str  # sale | return
    doc_no: str | None
    doc_date: date | None
    cn_no: str | None
    cn_date: date | None
    order_id: str | None
    item_id: str | None
    state: str | None
    hsn: str | None
    taxable: Decimal
    tax: Decimal
    igst: Decimal
    cess: Decimal
    rate: Decimal | None
    total: Decimal
    tcs: Decimal
    tds: Decimal
    buyer_gstin: str | None
    buyer_name: str | None
    line: int


@dataclass
class Read:
    layout: dict | None = None
    rows: list[Row] = field(default_factory=list)
    tabs: list[dict] = field(default_factory=list)  # {"sheet", "tab", "rows", "used", "ignored", "unknown": {word: n}}
    unread_sheets: list[str] = field(default_factory=list)


def _val(row: list[Any], pos: dict[str, list[int]], f: str) -> Any:
    idx = pos.get(f)
    if not idx:
        return None
    if FIELDS[f][1]:
        vals = [parse_amount(row[i]) for i in idx if i < len(row)]
        vals = [v for v in vals if v is not None]
        return sum(vals, ZERO) if vals else None
    if f in ("taxable", "total"):
        return next((v for v in (parse_amount(row[i]) for i in idx if i < len(row)) if v is not None), None)
    return row[idx[0]] if idx[0] < len(row) else None


GSTIN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")


def read_with(path: Path, layout: dict) -> Read:
    lay = _norm_layout(dict(layout, tabs=[dict(t) for t in layout.get("tabs", [])]))
    out = Read(layout=layout)
    for sheet, rows in read_sheets(path):
        hit = None
        for tab in lay["tabs"]:
            h = _header(rows, tab)
            if h:
                hit = (tab, h)
                break
        if not hit:
            if any(any(c not in (None, "") for c in r) for r in rows[:5]):
                out.unread_sheets.append(sheet or path.name)
            continue
        tab, (hi, pos) = hit
        info = {"sheet": sheet or path.name, "tab": tab.get("name"), "rows": 0, "used": 0, "ignored": 0, "zero": 0, "unknown": {}}
        fixed = tab.get("event")  # a tab that is all one kind (e.g. "return")
        for n, r in enumerate(rows[hi + 1:], start=hi + 2):
            if not any(c not in (None, "") for c in r):
                continue
            info["rows"] += 1
            word = text(_val(r, pos, "event"))
            if "event" in pos:
                ev = tab["_events"].get(_hkey(word or ""))
                if ev is None:
                    info["unknown"][word or "(blank)"] = info["unknown"].get(word or "(blank)", 0) + 1
                    continue
            else:
                ev = fixed or "sale"
            if ev == "ignore":
                info["ignored"] += 1
                continue
            taxable = _val(r, pos, "taxable")
            total = _val(r, pos, "total")
            tax = _val(r, pos, "tax")
            if taxable is None and total is not None and tax is not None:
                taxable = total - tax
            if tax is None and taxable is not None and total is not None:
                tax = total - taxable
            if not taxable and not total:
                info["zero"] += 1
                continue
            taxable, tax = taxable or ZERO, tax or ZERO
            gst = (text(_val(r, pos, "buyer_gstin")) or "").upper()
            out.rows.append(Row(
                tab=tab.get("name") or "", event=ev, doc_no=text(_val(r, pos, "doc_no")), doc_date=to_date(_val(r, pos, "doc_date")),
                cn_no=text(_val(r, pos, "cn_no")), cn_date=to_date(_val(r, pos, "cn_date")), order_id=text(_val(r, pos, "order_id")),
                item_id=text(_val(r, pos, "item_id")), state=state_code(_val(r, pos, "state")), hsn=text(_val(r, pos, "hsn")),
                taxable=abs(taxable), tax=abs(tax), igst=abs(_val(r, pos, "igst") or ZERO), cess=abs(_val(r, pos, "cess") or ZERO),
                rate=snap_rate(taxable, tax, _val(r, pos, "rate")), total=abs(total if total is not None else taxable + tax),
                tcs=abs(_val(r, pos, "tcs") or ZERO), tds=abs(_val(r, pos, "tds") or ZERO),
                buyer_gstin=gst if GSTIN.match(gst) else None, buyer_name=text(_val(r, pos, "buyer_name")), line=n))
            info["used"] += 1
        out.tabs.append(info)
    return out


def detect(path: Path, layouts: list[dict]) -> Read | None:
    """The layout that reads the most rows of the file (client layouts first when they tie); None if none fits."""
    best, score = None, None
    for i, lay in enumerate(layouts):
        try:
            r = read_with(path, lay)
        except Exception:  # noqa: BLE001 - a layout that can't read this file just doesn't fit
            continue
        if not r.tabs:
            continue
        s = (len(r.tabs), sum(t["rows"] for t in r.tabs), -i)
        if score is None or s > score:
            best, score = r, s
    return best


# ---- documents ---------------------------------------------------------------------------------
@dataclass
class Doc:
    doc_type: str  # invoice | credit_note
    number: str | None
    date: date | None
    eco: str
    state: str | None = None
    inter_state: bool | None = None
    by_rate: dict = field(default_factory=dict)  # rate (Decimal | None) -> taxable
    tax: Decimal = ZERO
    cess: Decimal = ZERO
    total: Decimal = ZERO
    tcs: Decimal = ZERO
    tds: Decimal = ZERO
    order_ids: list = field(default_factory=list)
    item_ids: list = field(default_factory=list)
    hsn: list = field(default_factory=list)
    buyer_gstin: str | None = None
    buyer_name: str | None = None
    original: str | None = None  # credit note: the invoice it reduces
    lines_read: int = 0
    tabs: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def as_extracted(self, layout_key: str | None) -> dict:
        return {"source": "eco", "doc_type": self.doc_type, "eco": self.eco, "layout": layout_key, "original_invoice": self.original,
                "order_ids": self.order_ids[:200], "item_ids": self.item_ids[:200], "hsn": self.hsn[:20],
                "tcs": money(self.tcs), "tds": money(self.tds), "tax": money(self.tax), "rows": self.lines_read, "tabs": self.tabs,
                "buyer_name": self.buyer_name}


def _add(lst: list, v) -> None:
    if v and v not in lst:
        lst.append(v)


def documents(read: Read, eco: str, known_items: dict[str, str] | None = None) -> list[Doc]:
    """Rows -> invoices and credit notes. known_items: order item / order id -> invoice number from earlier uploads."""
    tabs = {t.get("name"): t for t in (read.layout or {}).get("tabs", [])}
    item_to_inv: dict[str, str] = dict(known_items or {})
    for r in read.rows:
        if r.event == "sale" and r.doc_no:
            for k in (r.item_id, r.order_id):
                if k:
                    item_to_inv.setdefault(k, r.doc_no)
    docs: dict[tuple[str, str], Doc] = {}
    for r in read.rows:
        tab = tabs.get(r.tab, {})
        if r.event == "sale":
            dtype, number, when = "invoice", r.doc_no, r.doc_date
        else:
            dtype = "credit_note"
            number = r.cn_no if tab.get("return_no", "cn_no") == "cn_no" else (r.cn_no or r.doc_no)
            when = r.cn_date or r.doc_date
        key = (dtype, number or f"(no number, row {r.line})")
        d = docs.get(key)
        if d is None:
            d = docs[key] = Doc(doc_type=dtype, number=number, date=when, eco=eco)
            if not number:
                d.warnings.append(f"Row {r.line} of {r.tab} has no {'invoice' if dtype == 'invoice' else 'credit note'} number; type it")
        if r.state and not d.state:
            d.state = r.state
        if r.igst:
            d.inter_state = True
        elif r.tax and d.inter_state is None:
            d.inter_state = False
        d.by_rate[r.rate] = d.by_rate.get(r.rate, ZERO) + r.taxable
        d.tax += r.tax
        d.cess += r.cess
        d.total += r.total
        d.tcs += r.tcs
        d.tds += r.tds
        _add(d.order_ids, r.order_id)
        _add(d.item_ids, r.item_id)
        _add(d.hsn, r.hsn)
        _add(d.tabs, r.tab)
        d.buyer_gstin = d.buyer_gstin or r.buyer_gstin
        d.buyer_name = d.buyer_name or r.buyer_name
        d.lines_read += 1
        if dtype == "credit_note" and not d.original:
            how = tab.get("original", "doc_no")
            if how == "doc_no" and r.doc_no and r.doc_no != number:
                d.original = r.doc_no
            else:
                d.original = next((item_to_inv[k] for k in (r.item_id, r.order_id) if k and k in item_to_inv), None)
    for d in docs.values():
        if d.doc_type == "credit_note" and not d.original:
            d.warnings.append("The invoice this credit note reduces wasn't found in this file or earlier uploads; "
                              "it will be posted as an open credit for the customer")
        if None in d.by_rate:
            d.warnings.append("The GST rate of some rows couldn't be worked out; pick the rate")
    return sorted(docs.values(), key=lambda d: (d.doc_type != "invoice", d.date or date.max, d.number or ""))


def summary(read: Read) -> dict:
    unknown: dict[str, int] = {}
    for t in read.tabs:
        for w, n in t["unknown"].items():
            unknown[w] = unknown.get(w, 0) + n
    return {"layout": (read.layout or {}).get("name"), "layout_key": (read.layout or {}).get("key"), "eco": (read.layout or {}).get("eco"),
            "tabs": [{k: v for k, v in t.items()} for t in read.tabs], "unread_sheets": read.unread_sheets, "unknown_events": unknown}


B2C_CHOICES = {"per_eco": "One customer per marketplace (e.g. Amazon B2C)", "common": "One customer for all marketplaces (E-commerce B2C)",
               "per_buyer": "A customer for each buyer, where the report names the buyer"}


def b2c_customer(eco: str, choice: str, buyer_name: str | None) -> tuple[str, str | None]:
    """(customer name, warning) for a sale without a buyer GSTIN."""
    if choice == "common":
        return "E-commerce B2C", None
    if choice == "per_buyer":
        if buyer_name and not re.fullmatch(r"[0-9a-f.\-]{16,}\w*", buyer_name, re.I):
            return buyer_name[:200], None
        return f"{eco} B2C", f"{eco}'s report doesn't name the buyer, so this goes to {eco} B2C"
    return f"{eco} B2C", None


# ---- the app's side: layouts and settings saved per client, reading a batch ---------------------
LAYOUT_KIND = "eco_sales"
SETTINGS_KIND = "eco_settings"


def client_layouts(db, client_id: int) -> list:
    from sqlalchemy import select

    from app.models import SourceProfile

    return list(db.scalars(select(SourceProfile).where(SourceProfile.client_id == client_id, SourceProfile.kind == LAYOUT_KIND)
                           .order_by(SourceProfile.id.desc())))


def layouts_for(db, client_id: int) -> list[dict]:
    """The client's own layouts first (newest first), then the built-in ones."""
    own = [dict(p.config, key=p.key, name=p.name, profile_id=p.id) for p in client_layouts(db, client_id)]
    return own + [dict(b) for b in BUILTIN]


def settings(db, client_id: int) -> dict:
    from sqlalchemy import select

    from app.models import SourceProfile

    p = db.scalar(select(SourceProfile).where(SourceProfile.client_id == client_id, SourceProfile.kind == SETTINGS_KIND))
    return {"b2c": "per_eco", **(p.config if p else {})}


def save_settings(db, firm_id: int, client_id: int, **values) -> dict:
    from sqlalchemy import select

    from app.models import SourceProfile

    p = db.scalar(select(SourceProfile).where(SourceProfile.client_id == client_id, SourceProfile.kind == SETTINGS_KIND))
    if p is None:
        p = SourceProfile(firm_id=firm_id, client_id=client_id, key="eco_settings", name="Marketplace settings", kind=SETTINGS_KIND, config={})
        db.add(p)
    p.config = {**(p.config or {}), **values}
    db.flush()
    return settings(db, client_id)


def check_file(db, client_id: int, path: Path) -> dict:
    """What the app would read from one uploaded report, before anything is saved as invoices."""
    r = detect(path, layouts_for(db, client_id))
    if r is None:
        return {"fits": False, "message": "None of the saved layouts fits this file. Use Map columns to say which column holds what."}
    s = summary(r)
    docs = documents(r, s["eco"] or "Marketplace")
    inv = [d for d in docs if d.doc_type == "invoice"]
    cn = [d for d in docs if d.doc_type == "credit_note"]
    out = {"fits": True, **s, "invoices": len(inv), "credit_notes": len(cn),
           "invoice_total": money(sum((d.total for d in inv), ZERO)), "credit_total": money(sum((d.total for d in cn), ZERO)),
           "from": min((d.date for d in docs if d.date), default=None), "to": max((d.date for d in docs if d.date), default=None),
           "own_layout": bool((r.layout or {}).get("profile_id"))}
    out["from"] = out["from"].isoformat() if out["from"] else None
    out["to"] = out["to"].isoformat() if out["to"] else None
    if s["unknown_events"]:
        out["message"] = ("Some rows carry a type the app doesn't know yet (" + ", ".join(f"{w}: {n}" for w, n in s["unknown_events"].items())
                          + "). Say what each one is, or those rows are left out.")
    return out


def known_items(db, org_id: int) -> dict[str, str]:
    """Order item / order id -> invoice number, from marketplace invoices read before for this org."""
    from sqlalchemy import select

    from app.models import SalesInvoice

    out: dict[str, str] = {}
    for inv in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == org_id, SalesInvoice.source == "eco")):
        ex = inv.extracted or {}
        if ex.get("doc_type") == "invoice" and inv.invoice_no:
            for k in (ex.get("item_ids") or []) + (ex.get("order_ids") or []):
                out.setdefault(k, inv.invoice_no)
    return out
