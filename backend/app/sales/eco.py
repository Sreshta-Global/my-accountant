"""Marketplace reports -> sales documents (invoices, credit notes) and payouts.

Sales: the rows a format reads are folded into one document per number, with taxable values per GST rate.
  Credit notes keep their own number and point at the original invoice. A cancellation of an invoice in the same
  file removes both; a cancellation of an earlier invoice becomes a credit note.

Settlements: rows are grouped into payouts (one bank receipt each: a UTR / NEFT id, or for Amazon a Transfer line
  and the settlement it pays). For each payout:
      sale value settled (+ sales, - refunds), TCS, TDS, net paid
      charges = value - TCS - TDS - net        (commission, fees, shipping, ads ... whatever the marketplace kept)
  so the charges never depend on how a marketplace names its fee columns.
"""

from __future__ import annotations

import re

from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from app.bills.extract import GST_RATES
from app.sales.eco_formats import SALES_FORMATS, SETTLEMENT_FORMATS
from app.sales.eco_read import EcoError, Row, day, find_table, gstin_of, prepared, read_format, read_tables, state_code

CENT = Decimal("0.01")
ZERO = Decimal(0)
GST_CHECK = Decimal("1.00")


def r2(v: Decimal) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def detect(paths: list[Path], formats: dict[str, dict]) -> str | None:
    """The format whose required parts are all in the files (the one with most parts found, if several)."""
    tables = []
    for p in paths:
        tables += read_tables(p)
    best, score = None, 0
    for key, fmt in formats.items():
        found, ok = 0, True
        for part in fmt["parts"]:
            t, _ = find_table(prepared([tables], part)[0], part)
            if t is None and not part.get("optional"):
                ok = False
                break
            found += t is not None
        if ok and found > score:
            best, score = key, found
    return best


# ---- sales ---------------------------------------------------------------------------------------
@dataclass
class EcoDoc:
    doc_type: str  # invoice | credit_note | debit_note
    no: str
    date: date | None = None
    original_no: str | None = None
    order_ids: list[str] = field(default_factory=list)
    item_ids: list[str] = field(default_factory=list)
    customer_name: str | None = None
    buyer_gstin: str | None = None
    state: str | None = None
    hsn: list[str] = field(default_factory=list)
    lines: dict = field(default_factory=dict)  # rate (str) -> taxable
    source: list = field(default_factory=list)  # [(file, sheet, row number)] the document was read from
    parts: dict = field(default_factory=dict)  # (rate, hsn, sku, item) -> [taxable, the report's tax-inclusive amount, qty]
    taxable: Decimal = ZERO
    tax: Decimal = ZERO
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    cess: Decimal = ZERO
    total: Decimal = ZERO
    tcs: Decimal = ZERO
    tds: Decimal = ZERO
    discount: Decimal = ZERO  # information only: what the report shows as discount (the taxable value is already after it)
    shipping: Decimal = ZERO  # information only: shipping charged (already in the taxable value)
    sgst: Decimal = ZERO  # the report's own SGST column (cgst holds CGST + SGST)
    eco_gstin: str | None = None
    seller_gstin: str | None = None
    warehouse: str | None = None  # the report's warehouse / fulfilment-centre code (seller GSTIN from Marketplace settings)
    state_raw: str | None = None  # the ship-to state as the report spells it
    rows: int = 0
    sheet: str | None = None
    warnings: list[str] = field(default_factory=list)
    # each row's own figures, to tell a report that repeats the document total on every row (Flipkart's cash back
    # "Invoice Amount") from one that gives each row its own amount: [reported total, taxable + tax of the row]
    row_totals: list = field(default_factory=list)
    computed_parts: dict = field(default_factory=dict)  # as parts, with each row's taxable + tax as its amount


def slab(rate: Decimal, taxable: Decimal, tax: Decimal) -> str | None:
    """The GST rate as a slab: '18'. Rates given as fractions (0.18) are scaled; a missing rate is worked out from the tax."""
    r = rate
    if ZERO < r < 1:
        r = r * 100
    if r == 0 and taxable and tax:
        r = tax / taxable * 100
    best = min(GST_RATES, key=lambda s: abs(s - r)) if GST_RATES else r
    if abs(best - r) <= Decimal("0.6"):
        r = best
    return format(r2(r).normalize(), "f")


def sku_of(v) -> str | None:
    """Flipkart writes '"SKU:ONEKBHSC14"' in triple quotes: -> 'ONEKBHSC14'."""
    s = re.sub(r'^["\'\s]+|["\'\s]+$', "", str(v or ""))
    s = re.sub(r"^SKU\s*:\s*", "", s, flags=re.I).strip()
    return s[:100] or None


def _split_no(no: str | None, kind: str) -> tuple[str | None, str | None]:
    """Flipkart writes a return as 'CREDITNOTE$INVOICE'."""
    if no and "$" in no:
        a, b = no.split("$", 1)
        return (a, b) if kind != "invoice" else (b, None)
    return no, None


def build_docs(rows: list[Row], repeated: str = "auto", tol: Decimal = GST_CHECK) -> tuple[list[EcoDoc], dict]:
    docs: OrderedDict[tuple[str, str], EcoDoc] = OrderedDict()
    info: dict = defaultdict(int)
    for r in rows:
        v = r.values
        kind = r.doc_type
        if kind == "unknown":
            t = info.setdefault("unknown_types", {})
            t[v.get("_type") or "(blank)"] = t.get(v.get("_type") or "(blank)", 0) + 1
            continue
        if kind == "skip":
            t = info.setdefault("not_invoiced", {})
            t[v.get("_type") or "(blank)"] = t.get(v.get("_type") or "(blank)", 0) + 1
            continue
        if kind == "pending" and not v.get("doc_no"):
            v = {**v, "doc_no": v.get("order_id")}  # in transit: no invoice number yet, kept by its order
        no, orig = _split_no(v.get("doc_no"), kind)
        orig = v.get("original_no") or orig
        if kind in ("credit_note", "cancel") and orig and (not no or no == orig) and kind == "credit_note":
            no = None  # the report gives the invoice's number on a return row
        if kind == "credit_note" and not no and orig:
            no = f"CN-{orig}"[:60]
            info["numbered_credit_notes"] += 1
        if not no:
            info["no_number"] += 1
            continue
        amounts = {k: v.get(k) or ZERO for k in ("taxable", "tax", "igst", "cgst", "sgst", "cess", "total", "tcs", "tds")}
        sign = -1 if (amounts["total"] or amounts["taxable"]) < 0 else 1
        amounts = {k: x * sign for k, x in amounts.items()}
        group = "credit_note" if kind == "credit_note" else kind
        key = (group, no)
        d = docs.get(key)
        if d is None:
            d = docs[key] = EcoDoc(kind, no[:60], sheet=r.sheet)
        d.rows += 1
        if len(d.source) < 50:
            d.source.append((r.file, r.sheet, r.row_no))
        d.date = d.date or day(v.get("doc_date"))
        d.original_no = d.original_no or (orig[:60] if orig else None)
        for f, lst in (("order_id", d.order_ids), ("item_id", d.item_ids), ("hsn", d.hsn)):
            x = v.get(f)
            if x and x not in lst:
                lst.append(x)
        d.customer_name = d.customer_name or v.get("customer_name")
        d.buyer_gstin = d.buyer_gstin or gstin_of(v.get("buyer_gstin"))
        d.eco_gstin = d.eco_gstin or gstin_of(v.get("eco_gstin"))
        sg = gstin_of(v.get("seller_gstin"))
        if sg and d.seller_gstin and sg != d.seller_gstin:
            d.warnings.append(f"Rows of this document name two seller GSTINs ({d.seller_gstin}, {sg})")
        d.seller_gstin = d.seller_gstin or sg
        d.state = d.state or state_code(v.get("state"))
        d.state_raw = d.state_raw or (str(v.get("state")).strip()[:60] if v.get("state") else None)
        d.warehouse = d.warehouse or (str(v.get("warehouse")).strip()[:30] if v.get("warehouse") else None)
        if v.get("note") and v["note"] not in d.warnings:  # a remark the report's reader adds (Shopify: store credit, refunds)
            d.warnings.append(str(v["note"])[:300])
        tax = amounts["tax"] or (amounts["igst"] + amounts["cgst"] + amounts["sgst"])
        rate = slab(v.get("rate") or ZERO, amounts["taxable"], tax)
        if amounts["taxable"]:
            d.lines[rate] = d.lines.get(rate, ZERO) + amounts["taxable"]
        own = amounts["taxable"] + tax + amounts["cess"]
        if amounts["taxable"] or amounts["total"]:
            pk = (rate, re.sub(r"\D", "", str(v.get("hsn") or "")), sku_of(v.get("sku")), (str(v.get("item_name") or "").strip() or None))
            part = d.parts.setdefault(pk, [ZERO, ZERO, ZERO])
            part[0] += amounts["taxable"]
            part[1] += amounts["total"] or own
            part[2] += abs(v.get("qty") or ZERO)
            cp = d.computed_parts.setdefault(pk, [ZERO, ZERO, ZERO])
            cp[0] += amounts["taxable"]
            cp[1] += own if amounts["taxable"] else amounts["total"]
            cp[2] += abs(v.get("qty") or ZERO)
        d.row_totals.append((amounts["total"], own))
        d.taxable += amounts["taxable"]
        d.tax += tax
        d.igst += amounts["igst"]
        d.cgst += amounts["cgst"] + amounts["sgst"]
        d.cess += amounts["cess"]
        d.total += amounts["total"] or (amounts["taxable"] + tax + amounts["cess"])
        d.tcs += amounts["tcs"]
        d.tds += amounts["tds"]
        d.sgst += amounts["sgst"]
        d.discount += abs(v.get("discount") or ZERO)
        d.shipping += abs(v.get("shipping") or ZERO)
    out: list[EcoDoc] = []
    invoices = {k[1]: d for k, d in docs.items() if k[0] == "invoice"}
    dropped: set[str] = set()
    for (group, no), d in docs.items():
        if group != "cancel":
            continue
        inv = invoices.get(no)
        if inv and abs(inv.total - d.total) <= GST_CHECK:
            dropped.add(no)
            info["cancelled_in_file"] += 1
        else:
            d.doc_type, d.original_no, d.no = "credit_note", no, f"CN-{no}"[:60]
            d.warnings.append(f"A cancellation of invoice {no}, which isn't in this upload: entered as a credit note against it")
    # a debit note that reverses a cash-back credit note of the same order in this file: both are left out
    reversed_pairs: set = set()
    cns = [(k, d) for k, d in docs.items() if k[0] == "credit_note"]
    for kd, dn in docs.items():
        if kd[0] != "debit_note":
            continue
        for kc, cn in cns:
            if kc in reversed_pairs:
                continue
            same_month = not (dn.date and cn.date) or dn.date.strftime("%Y-%m") == cn.date.strftime("%Y-%m")
            if same_month and set(dn.order_ids) & set(cn.order_ids) and abs(abs(dn.total) - abs(cn.total)) <= GST_CHECK:
                reversed_pairs |= {kd, kc}
                info["cashback_reversed"] += 1
                break
    for (group, no), d in docs.items():
        if group == "invoice" and no in dropped or group == "cancel" and no in dropped:
            continue
        if (group, no) in reversed_pairs:
            continue
        if repeated == "yes" and d.rows > 1 or repeated == "auto" and repeats_total(d):  # every row carries the document's total: each row's amount is its taxable value + tax
            d.total = sum((own for _, own in d.row_totals), ZERO)
            d.parts = d.computed_parts
            info["repeated_total"] += 1
        d.lines = {k: r2(x) for k, x in d.lines.items() if r2(x)}
        for k in ("taxable", "tax", "igst", "cgst", "sgst", "cess", "total", "tcs", "tds", "discount", "shipping"):
            setattr(d, k, r2(getattr(d, k)))
        if not d.total and not d.taxable:
            info["zero_value"] += 1
            continue
        if not d.state:
            d.warnings.append("The ship-to state wasn't in the report; pick the place of supply")
        if d.lines and abs(d.taxable + d.tax + d.cess - d.total) > tol:
            d.warnings.append(f"The report's invoice value {d.total} isn't taxable {d.taxable} + GST {d.tax}: check the invoice")
        expected = sum((t * Decimal(r) / 100 for r, t in d.lines.items()), ZERO)
        if d.lines and abs(r2(expected) - d.tax) > GST_CHECK + d.taxable * Decimal("0.002"):
            d.warnings.append(f"GST in the report is {d.tax}, the rate works out {r2(expected)}: check the rate")
        if d.doc_type == "debit_note":
            d.warnings.append("A debit note: listed here, not posted to Zoho")
        if d.doc_type == "pending":
            d.warnings.append("Shipped but not delivered (in transit) when the report was pulled: not invoiced; "
                              "checked again on the next upload")
        out.append(d)
    info["documents"] = len(out)
    return out, dict(info)


def repeats_total(d: EcoDoc) -> bool:
    """True when a document of several rows gives the same total on each row and the rows' own taxable + tax add up
    to that one total (not to the sum of the totals)."""
    if d.rows < 2 or len(d.row_totals) < 2:
        return False
    reported = {r for r, _ in d.row_totals}
    if len(reported) != 1 or not next(iter(reported)):
        return False
    one = next(iter(reported))
    own = sum((o for _, o in d.row_totals), ZERO)
    return abs(own - one) <= GST_CHECK and abs(own - one * len(d.row_totals)) > GST_CHECK


def read_sales(paths: list[Path], fmt: dict) -> tuple[list[EcoDoc], dict]:
    rows, _ = read_format(paths, fmt)
    docs, info = build_docs(rows, fmt.get("repeated_total") or "auto", Decimal(str(fmt.get("tolerance") or GST_CHECK)))
    info["rows"] = len(rows)
    if not docs:
        raise EcoError("No invoices or credit notes were found in the file with this format")
    return docs, info


# ---- settlements ------------------------------------------------------------------------------------
@dataclass
class Line:
    ref: str | None
    date: date | None
    order_id: str | None
    doc_no: str | None
    value: Decimal
    tcs: Decimal
    tds: Decimal
    net: Decimal
    kind: str | None = None
    note: str | None = None
    group: str | None = None
    sheet: str | None = None


@dataclass
class Payout:
    ref: str
    date: date | None
    bank: Decimal = ZERO  # the amount that reached the bank
    sales: Decimal = ZERO
    refunds: Decimal = ZERO
    tcs: Decimal = ZERO
    tds: Decimal = ZERO
    charges: Decimal = ZERO
    orders: list[dict] = field(default_factory=list)  # [{order_id, doc_no, value, tcs, tds, net}]
    others: list[dict] = field(default_factory=list)  # charges and credits not tied to an order: [{what, net, lines}]
    lines: int = 0
    group: str | None = None
    problems: list[str] = field(default_factory=list)

    def out(self) -> dict:
        return {"ref": self.ref, "date": self.date.isoformat() if self.date else None, "bank": str(self.bank), "sales": str(self.sales),
                "refunds": str(self.refunds), "tcs": str(self.tcs), "tds": str(self.tds), "charges": str(self.charges),
                "orders": self.orders, "others": self.others, "lines": self.lines, "group": self.group, "problems": self.problems}


def _lines(rows: list[Row]) -> list[Line]:
    out = []
    for r in rows:
        v = r.values
        out.append(Line(ref=(v.get("payout_ref") or "").strip() or None, date=day(v.get("payout_date")), order_id=v.get("order_id"),
                        doc_no=_split_no(v.get("doc_no"), "invoice")[0] if v.get("doc_no") else None,
                        value=v.get("value") or ZERO, tcs=v.get("tcs") or ZERO, tds=v.get("tds") or ZERO, net=v.get("net") or ZERO,
                        kind=v.get("line_type"), note=v.get("note"), group=v.get("group"), sheet=r.sheet))
    return out


# money the marketplace pays back with no sale in it: stock it lost or damaged ("FBA Inventory Reimbursement ...",
# "Reimbursement issued for lost ..."), or its own charges ("Fulfillment Fee Refund", "... Weight Handling Fee Reversal")
REIMBURSEMENT = re.compile(r"reimburs|fee refund|fee reversal", re.I)


def is_reimbursement(ln: Line) -> bool:
    """The marketplace paying back for stock it lost or damaged: no sale in it, money in."""
    return not ln.value and bool(REIMBURSEMENT.search(f"{ln.kind or ''} {ln.note or ''}"))


def _payout(ref: str, when: date | None, lines: list[Line], group: str | None = None) -> Payout:
    p = Payout(ref=ref[:80], date=when, group=group, lines=len(lines))
    orders: OrderedDict[str, dict] = OrderedDict()
    others: OrderedDict[str, dict] = OrderedDict()
    for ln in lines:
        if is_reimbursement(ln):
            what = ("Reimbursement · " + (ln.note or ln.kind or ""))[:100]
            x = others.setdefault(what, {"what": what, "net": ZERO, "lines": 0, "value": ZERO, "tcs": ZERO, "tds": ZERO,
                                         "reimbursement": True, "orders": []})
            x["lines"] += 1
            x["net"] += ln.net
            if ln.order_id and len(x["orders"]) < 20:
                x["orders"].append(ln.order_id)
            continue
        if ln.order_id or ln.doc_no:
            o = orders.setdefault(ln.order_id or ln.doc_no, {"order_id": ln.order_id, "doc_no": ln.doc_no, "value": ZERO, "tcs": ZERO,
                                                               "tds": ZERO, "net": ZERO, "sold": ZERO, "refunded": ZERO})
            o["doc_no"] = o["doc_no"] or ln.doc_no
            # a sale and its refund in one payout: the invoice is paid and the credit note set against it, so keep both
            o["sold" if ln.value > 0 else "refunded"] += abs(ln.value)
            for k in ("value", "tcs", "tds", "net"):
                o[k] += getattr(ln, k)
        else:
            what = (ln.kind or ln.sheet or "Other") + (f" · {ln.note}" if ln.note and len(ln.note) <= 60 else "")
            x = others.setdefault(what[:100], {"what": what[:100], "net": ZERO, "lines": 0, "value": ZERO, "tcs": ZERO, "tds": ZERO})
            x["lines"] += 1
            for k in ("value", "tcs", "tds", "net"):
                x[k] += getattr(ln, k)
    sales = refunds = tcs = tds = net = ZERO
    for o in list(orders.values()) + list(others.values()):
        for k in ("value", "tcs", "tds", "net", "sold", "refunded"):
            if k in o:
                o[k] = r2(o[k])
        sales += o["sold"] if "sold" in o else max(o["value"], ZERO)
        refunds += o["refunded"] if "refunded" in o else max(-o["value"], ZERO)
        tcs += o["tcs"]
        tds += o["tds"]
        net += o["net"]
    back = sum((x["net"] for x in others.values() if x.get("reimbursement")), ZERO)
    p.sales, p.refunds, p.tcs, p.tds, p.bank = sales, refunds, tcs, tds, net
    p.charges = sales - refunds - tcs - tds - (net - back)  # a reimbursement is neither a sale nor a charge
    p.orders = [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in o.items()} for o in orders.values() if any(o[k] for k in ("value", "tcs", "tds", "net", "sold", "refunded"))]
    p.others = [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in o.items()} for o in others.values()]
    return p


def build_payouts(rows: list[Row], fmt: dict) -> tuple[list[Payout], dict]:
    lines = _lines(rows)
    info: dict = {"lines": len(lines)}
    if fmt.get("payouts") == "transfers":
        kinds = {k.lower() for k in fmt.get("transfer_types") or ["Transfer"]}
        transfers = [l for l in lines if (l.kind or "").lower() in kinds]
        groups: OrderedDict[str, list[Line]] = OrderedDict()
        for l in lines:
            if (l.kind or "").lower() not in kinds and l.group:
                groups.setdefault(l.group, []).append(l)
        nets = {g: r2(sum((l.net for l in ls), ZERO)) for g, ls in groups.items()}
        used: set[str] = set()
        out = []
        for t in sorted(transfers, key=lambda x: x.date or date.min):
            amount = r2(-t.net)
            g = next((g for g, n in nets.items() if g not in used and n == amount), None)
            if g is None:  # off by rounding
                g = next((g for g, n in nets.items() if g not in used and abs(n - amount) <= CENT * 2), None)
            if g is None:
                p = Payout(ref=f"Transfer {t.date or ''} {amount}", date=t.date, bank=amount, group=t.group)
                p.problems.append("The settlement this transfer pays isn't in the file (it started before the report's dates): "
                                  "download a report that starts earlier")
                out.append(p)
                continue
            used.add(g)
            p = _payout(f"Amazon settlement {g}", t.date, groups[g], group=g)
            p.bank = amount
            back = sum((Decimal(str(x["net"])) for x in p.others if x.get("reimbursement")), ZERO)
            p.charges = p.sales - p.refunds - p.tcs - p.tds - (p.bank - back)
            out.append(p)
        pending = [g for g in groups if g not in used]
        info["not_paid_out"] = [{"group": g, "net": str(nets[g]), "lines": len(groups[g])} for g in pending]
        return out, info
    by: OrderedDict[str, list[Line]] = OrderedDict()
    for l in lines:
        if l.ref:
            by.setdefault(l.ref, []).append(l)
    info["no_reference"] = sum(1 for l in lines if not l.ref)
    out = []
    for ref, ls in by.items():
        when = max((l.date for l in ls if l.date), default=None)
        out.append(_payout(ref, when, ls))
    out.sort(key=lambda p: (p.date or date.min, p.ref))
    return out, info


def read_settlement(paths: list[Path], fmt: dict) -> tuple[list[Payout], dict]:
    rows, _ = read_format(paths, fmt)
    payouts, info = build_payouts(rows, fmt)
    if fmt.get("web_payments"):
        from app.sales.web_payments import tag_methods

        tag_methods(payouts)
    if not payouts:
        raise EcoError("No payouts (UTR / NEFT references) were found in the file with this format")
    return payouts, info


def formats_for(kind: str) -> dict[str, dict]:
    return SALES_FORMATS if kind == "sales" else SETTLEMENT_FORMATS
