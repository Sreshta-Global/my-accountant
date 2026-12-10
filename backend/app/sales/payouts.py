"""Marketplace settlement reports -> payouts: what reached the bank, for which invoices, and what the marketplace kept.

The user's rule (10-Dec-2026): platform fees, ads and other marketplace charges are never booked as expenses from a
settlement. They are booked from the marketplace's own fee invoices as bills. From the settlement, each payout gives:
  - a customer receipt into the chosen bank at GROSS, applied to the invoices it settles; TDS 194-O as tax withheld
  - a vendor payment to the marketplace from the SAME bank for what it kept (fees, ads, recoveries less any credits),
    applied to its open bills, or left as an advance to the marketplace when no bill is there yet
  - one journal moving the TCS the marketplace collected from the bank to TCS receivable
  - a refund (from the same bank) for a credit note whose invoice was already paid
so the net bank movement equals the payout.

What the marketplace kept is worked out as gross sale - TCS - TDS - settled amount, per order line, plus every
non-order line (ads, storage, subscription, reimbursements as credits). That needs no fee-by-fee mapping, so a
renamed fee column changes nothing.

Each marketplace has its own settlement layout (built in): Amazon's transaction report (CSV with a preamble;
payout = settlement id, its bank transfer found by amount), Flipkart's settlement workbook (NEFT ID per row on
Orders, Ads, Storage_Recall, Non_Order_SPF, MP Fee Rebate, TDS, TCS_Recovery), Myntra's settlement workbook (UTR
per row, prepaid and postpaid paid separately; non-order deductions tab).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.ingest.parser import _hkey, parse_amount, read_sheets
from app.sales.marketplace import text, to_date

ZERO = Decimal(0)
CENT = Decimal("0.01")


@dataclass
class Line:
    ref: str  # payout reference: UTR / NEFT ID / settlement id
    when: date | None
    kind: str  # order | refund | other
    order_id: str | None = None
    item_id: str | None = None
    sale: Decimal = ZERO  # gross from the buyer (refunds negative); None-like zero for non-order lines
    tcs: Decimal = ZERO  # collected by the marketplace (positive = kept)
    tds: Decimal = ZERO
    net: Decimal = ZERO  # what this line added to the payout
    note: str = ""


@dataclass
class Parsed:
    eco: str
    lines: list[Line] = field(default_factory=list)
    transfers: list[tuple[date | None, Decimal, str]] = field(default_factory=list)  # Amazon: (date, amount, description)
    sheets: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _a(v: Any) -> Decimal:
    return parse_amount(v) or ZERO


def _find_header(rows: list[list[Any]], need: list[str], scan: int = 40) -> tuple[int, dict[str, int]] | None:
    want = [_hkey(n) for n in need]
    for i, row in enumerate(rows[:scan]):
        keys = [_hkey(c) for c in row]
        if all(any(k.startswith(w) for k in keys) for w in want):
            pos: dict[str, int] = {}
            for j, k in enumerate(keys):
                if k and k not in pos:
                    pos[k] = j
            return i, pos
    return None


def _col(row: list[Any], pos: dict[str, int], *names: str) -> Any:
    for n in names:
        h = _hkey(n)
        j = pos.get(h)
        if j is None:
            j = next((p for k, p in pos.items() if k.startswith(h)), None)
        if j is not None and j < len(row):
            return row[j]
    return None


# ---- Amazon ---------------------------------------------------------------------------------------------
AMZ_SALE = ["product sales", "shipping credits", "gift wrap credits", "promotional rebates", "Total sales tax liable(GST before adjusting TCS)"]


def amazon(sheets) -> Parsed | None:
    out = Parsed("Amazon")
    found = False
    for name, rows in sheets:
        h = _find_header(rows, ["date/time", "settlement id", "type", "order id", "total"])
        if not h:
            continue
        found = True
        hi, pos = h
        n = 0
        for r in rows[hi + 1:]:
            if not r or _hkey(r[0]) == "datetime":
                continue
            sid = text(_col(r, pos, "settlement id"))
            typ = (text(_col(r, pos, "type")) or "").strip()
            when = to_date(re.sub(r"\s*UTC$", "", str(_col(r, pos, "date/time") or "")))
            total = _a(_col(r, pos, "total"))
            if not sid:
                continue
            n += 1
            if typ.lower() == "transfer":
                out.transfers.append((when, -total, text(_col(r, pos, "description")) or ""))
                continue
            sale = sum((_a(_col(r, pos, c)) for c in AMZ_SALE), ZERO)
            tcs = -sum((_a(_col(r, pos, c)) for c in ("TCS-CGST", "TCS-SGST", "TCS-IGST")), ZERO)
            tds = -_a(_col(r, pos, "TDS (Section 194-O)"))
            kind = "order" if typ.lower() == "order" else "refund" if typ.lower() == "refund" else "other"
            if kind == "other":
                sale = tcs = tds = ZERO  # a fee, reimbursement or adjustment: all of it is what the marketplace kept or gave back
            out.lines.append(Line(ref=sid, when=when, kind=kind, order_id=text(_col(r, pos, "order id")), sale=sale, tcs=tcs, tds=tds,
                                  net=total, note=typ if kind == "other" else ""))
        out.sheets.append({"sheet": name or "transactions", "rows": n})
    return out if found else None


# ---- Flipkart -------------------------------------------------------------------------------------------
FK_OTHER = {"ads": "Ads", "storagerecall": "Storage and recall", "nonorderspf": "Seller protection fund", "mpfeerebate": "MP fee rebate",
            "tds": "TDS claim", "tcsrecovery": "TCS recovery"}


def flipkart(sheets) -> Parsed | None:
    out = Parsed("Flipkart")
    by = {_hkey(n or ""): (n, rows) for n, rows in sheets}
    if "orders" not in by:
        return None
    name, rows = by["orders"]
    h = _find_header(rows, ["NEFT ID", "Payment Date", "Bank Settlement Value", "Order item ID", "Sale Amount"])
    if not h:
        return None
    hi, pos = h
    n = 0
    for r in rows[hi + 1:]:
        ref = text(_col(r, pos, "NEFT ID"))
        if not ref:
            continue
        n += 1
        sale = _a(_col(r, pos, "Sale Amount")) + _a(_col(r, pos, "Refund"))
        net = _a(_col(r, pos, "Bank Settlement Value"))
        tcs, tds = -_a(_col(r, pos, "TCS")), -_a(_col(r, pos, "TDS"))
        kind = "refund" if sale < 0 else "order"
        out.lines.append(Line(ref=ref.strip(), when=to_date(_col(r, pos, "Payment Date")), kind=kind, order_id=text(_col(r, pos, "Order ID")),
                              item_id=text(_col(r, pos, "Order item ID")), sale=sale, tcs=tcs, tds=tds, net=net))
    out.sheets.append({"sheet": name, "rows": n})
    for key, label in FK_OTHER.items():
        if key not in by:
            continue
        sname, srows = by[key]
        h = _find_header(srows, ["NEFT ID", "Settlement Value"])
        if not h:
            continue
        hi, pos = h
        n = 0
        for r in srows[hi + 1:]:
            ref = text(_col(r, pos, "NEFT ID"))
            val = _col(r, pos, "Settlement Value")
            if not ref or val in (None, ""):
                continue
            n += 1
            out.lines.append(Line(ref=ref.strip(), when=to_date(_col(r, pos, "Payment Date", " Payment Date")), kind="other",
                                  order_id=text(_col(r, pos, "Order ID")), net=_a(val), note=label))
        out.sheets.append({"sheet": sname, "rows": n})
    return out


# ---- Myntra ---------------------------------------------------------------------------------------------
def myntra(sheets) -> Parsed | None:
    out = Parsed("Myntra")
    found = False
    for name, rows in sheets:
        key = _hkey(name or "")
        if key in ("forwardsettled", "reversesettled"):
            h = _find_header(rows, ["seller_order_id", "Settled_Amount_Postpaid", "UTR_Number_Prepaid"])
            if not h:
                continue
            found = True
            hi, pos = h
            n = 0
            for r in rows[hi + 1:]:
                oid = text(_col(r, pos, "seller_order_id"))
                if not oid:
                    continue
                n += 1
                paid = {s: _a(_col(r, pos, f"Seller_Product_Amount_{s}")) for s in ("Postpaid", "Prepaid")}
                whole = sum(paid.values(), ZERO)
                cust = _a(_col(r, pos, "Customer_Paid_Amount"))
                for side in ("Postpaid", "Prepaid"):
                    settled = _a(_col(r, pos, f"Settled_Amount_{side}"))
                    utr = text(_col(r, pos, f"UTR_Number_{side}"))
                    if not utr or (not settled and not paid[side]):
                        continue
                    share = (paid[side] / whole) if whole else (Decimal(1) if side == "Postpaid" else ZERO)
                    sign = -1 if key == "reversesettled" else 1
                    tcs, tds = _a(_col(r, pos, f"tcs_amount_{side}")), _a(_col(r, pos, f"tds_amount_{side}"))
                    out.lines.append(Line(ref=utr, when=to_date(_col(r, pos, f"settlement_date_{side.lower()}_payment")),
                                          kind="refund" if sign < 0 else "order", order_id=oid, item_id=text(_col(r, pos, "order_release_id")),
                                          sale=(cust * share * sign).quantize(CENT), tcs=tcs * sign, tds=tds * sign, net=settled,
                                          note=f"customer paid share {side.lower()}"))
            out.sheets.append({"sheet": name, "rows": n})
        elif key in ("settlednonorderdeduction", "nonorderdeduction"):
            h = _find_header(rows, ["Settlement_Amount", "UTR"])
            if not h:
                continue
            hi, pos = h
            n = 0
            for r in rows[hi + 1:]:
                utr = text(_col(r, pos, "UTR"))
                if not utr:
                    continue
                n += 1
                out.lines.append(Line(ref=utr, when=to_date(_col(r, pos, "Settlement_Date")), kind="other", net=_a(_col(r, pos, "Settlement_Amount")),
                                      note=text(_col(r, pos, "Settlement_Description")) or "Non-order deduction"))
            out.sheets.append({"sheet": name, "rows": n})
    return out if found else None


READERS = (amazon, flipkart, myntra)


def read(path: Path) -> Parsed | None:
    sheets = read_sheets(path)
    for fn in READERS:
        try:
            p = fn(sheets)
        except Exception:  # noqa: BLE001 - a reader that can't read this file just doesn't fit
            p = None
        if p and p.lines:
            return p
    return None


# ---- payouts -------------------------------------------------------------------------------------------------
@dataclass
class Payout:
    eco: str
    ref: str
    when: date | None
    net: Decimal = ZERO  # sum of lines = what the bank should get
    sale: Decimal = ZERO
    tcs: Decimal = ZERO
    tds: Decimal = ZERO
    kept: Decimal = ZERO  # fees etc. the marketplace kept (credits reduce it)
    orders: dict = field(default_factory=dict)  # order key -> {"sale","tds","tcs","item_ids","kind"}
    others: list = field(default_factory=list)  # (note, amount)
    bank: dict | None = None  # the transfer seen for it (Amazon)
    lines: int = 0


def payouts(p: Parsed) -> list[Payout]:
    out: dict[str, Payout] = {}
    for ln in p.lines:
        po = out.get(ln.ref)
        if po is None:
            po = out[ln.ref] = Payout(eco=p.eco, ref=ln.ref, when=ln.when)
        if ln.when and (po.when is None or ln.when > po.when):
            po.when = ln.when
        po.lines += 1
        po.net += ln.net
        if ln.kind == "other":
            po.kept += -ln.net
            po.others.append((ln.note, str(ln.net)))
            continue
        po.sale += ln.sale
        po.tcs += ln.tcs
        po.tds += ln.tds
        po.kept += ln.sale - ln.tcs - ln.tds - ln.net
        key = ln.order_id or ln.item_id or "?"
        o = po.orders.setdefault(key, {"sale": ZERO, "tds": ZERO, "tcs": ZERO, "item_ids": [], "order_id": ln.order_id})
        o["sale"] += ln.sale
        o["tds"] += ln.tds
        o["tcs"] += ln.tcs
        if ln.item_id and ln.item_id not in o["item_ids"]:
            o["item_ids"].append(ln.item_id)
    res = sorted(out.values(), key=lambda x: (x.when or date.min, x.ref))
    # Amazon: a settlement is paid by a later transfer of exactly its net amount
    if p.transfers:
        free = list(p.transfers)
        for po in res:
            hit = next((t for t in free if abs(t[1] - po.net) <= CENT and (t[0] is None or po.when is None or t[0] >= po.when)), None)
            if hit:
                free.remove(hit)
                po.bank = {"date": hit[0].isoformat() if hit[0] else None, "amount": str(hit[1].quantize(CENT)), "description": hit[2]}
                po.when = hit[0] or po.when
    return res


def as_dict(po: Payout) -> dict:
    q = lambda d: str(Decimal(d).quantize(CENT))  # noqa: E731
    return {"eco": po.eco, "ref": po.ref, "date": po.when.isoformat() if po.when else None, "net": q(po.net), "sale": q(po.sale),
            "tcs": q(po.tcs), "tds": q(po.tds), "kept": q(po.kept), "lines": po.lines, "bank": po.bank,
            "orders": [{"key": k, "order_id": v["order_id"], "item_ids": v["item_ids"][:20], "sale": q(v["sale"]), "tds": q(v["tds"]),
                        "tcs": q(v["tcs"])} for k, v in po.orders.items()],
            "others": [[n, a] for n, a in po.others[:500]], "others_count": len(po.others)}


def summary(p: Parsed, pos: list[Payout]) -> dict:
    tot = lambda f: str(sum((getattr(x, f) for x in pos), ZERO).quantize(CENT))  # noqa: E731
    return {"eco": p.eco, "sheets": p.sheets, "payouts": len(pos), "net": tot("net"), "sale": tot("sale"), "tcs": tot("tcs"),
            "tds": tot("tds"), "kept": tot("kept"), "from": min((x.when for x in pos if x.when), default=None),
            "to": max((x.when for x in pos if x.when), default=None), "unpaid": sum(1 for x in pos if p.transfers and not x.bank)}


def by_ref_group(pos: list[Payout]) -> dict[str, list[Payout]]:
    g: dict[str, list[Payout]] = defaultdict(list)
    for x in pos:
        g[x.ref].append(x)
    return g
