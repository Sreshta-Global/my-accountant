"""The item table of a bill: one line per row (description, HSN/SAC, quantity, rate, amount, GST %).

Bills print their items in many layouts, so the rows are read loosely and then checked: the amounts must add up to the bill's
taxable value (or, where the rows carry tax-inclusive amounts, to the total). When they don't, no lines are returned and the bill
keeps one line per GST rate, with a note saying so.
"""

from __future__ import annotations

import re
from decimal import Decimal

from app.bills.extract import GST_RATES, money

HEAD_ITEM = re.compile(r"\b(description|particulars|item|items|product|services?|goods|details|nature\s+of\s+service)\b", re.I)
HEAD_NUM = re.compile(r"\b(amount|amt|value|total|rate|price|qty|quantity|hsn|sac)\b", re.I)
STOP = re.compile(r"^\W*(sub\s*-?\s*total|total|taxable|net\s+amount|amount\s+chargeable|amount\s+in\s+words|c\.?\s?gst|s\.?\s?gst|"
                  r"i\.?\s?gst|u\.?\s?t?gst|tax\s+amount|round|grand|less|add|discount|bank|terms|declaration|e\.?\s?&\s?o\.?\s?e|"
                  r"hsn\s*/?\s*sac\b.*taxable)", re.I)
MONEY = re.compile(r"(?<![\d.,])-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}(?![\d%])")
PCT = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%")
INT = re.compile(r"(?<![\d.,])(\d{1,8})(?![\d.,%])")
SERIAL = re.compile(r"^\s*(?:\d{1,3}[.)]?|[ivx]{1,4}[.)])\s+", re.I)
TOL = Decimal("1.00")
QTY_TAIL = re.compile(r"(?<=\s)(\d{1,6}(?:\.\d{1,3})?)\s*(?:nos?\.?|pcs?\.?|units?|kgs?|ltrs?|hrs?|days?|months?)?\s*$", re.I)


def _d(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def _row(line: str, codes: set[str], hsn_col: bool) -> dict | None:
    monies = [(m.start(), _d(m.group(0))) for m in MONEY.finditer(line)]
    if not monies:
        return None
    first = monies[0][0]
    pct = [Decimal(p) for p in PCT.findall(line)]
    rate = next((p for p in pct if p in GST_RATES), None)
    ints = [m.group(1) for m in INT.finditer(line)]
    hsn = next((i for i in ints if i in codes), None)
    if hsn is None and hsn_col:  # only where the table has an HSN/SAC column
        hsn = next((i for i in ints if len(i) in (4, 6, 8) and not i.startswith("0")), None)
    head = line[:first]
    if hsn:
        head = re.sub(rf"\b{hsn}\b", " ", head)
    head = PCT.sub(" ", head)
    qty = None
    desc = SERIAL.sub("", head)  # the serial number is not a quantity
    m = QTY_TAIL.search(desc)
    if m:
        qty = Decimal(m.group(1))
        desc = desc[:m.start()]
    desc = re.sub(r"\s{2,}", " ", desc).strip(" -:|,")
    vals = [v for _, v in monies]
    return {"description": desc, "hsn": hsn, "rate": rate, "values": vals, "qty": qty}


def _pick_taxable(r: dict, rate: Decimal | None) -> tuple[Decimal, Decimal | None, Decimal | None]:
    """(amount before tax, quantity, unit rate) of a row: the last amount, unless the row shows tax-inclusive figures."""
    vals = r["values"]
    amt = vals[-1]
    qty, unit = None, None
    if len(vals) >= 2 and rate:
        # "... taxable  tax  total": the last is taxable + tax
        for i in range(len(vals) - 1):
            t = vals[i]
            if abs(t * (1 + rate / 100) - amt) <= Decimal("0.05") * max(1, len(vals)):
                amt = t
                break
    q = r["qty"]
    if q and q > 0:
        unit = next((v for v in vals if v != amt and abs(v * q - amt) <= Decimal("0.05")), None)
        if unit is not None:
            qty = q
        elif q == 1:
            qty, unit = q, amt
    return amt, qty, unit


def find_items(lines: list[str], taxable: Decimal | None, total: Decimal | None, bill_rate: str | None,
               codes: list[str] | None = None) -> tuple[list[dict] | None, str | None]:
    """(lines, note). lines: [{taxable, rate, description, hsn, qty, unit_rate}] adding up to the taxable value; None if unsure."""
    codes_set = set(codes or [])
    start = None
    for i, ln in enumerate(lines):
        if HEAD_ITEM.search(ln) and HEAD_NUM.search(ln) and not MONEY.search(ln):
            start = i
            break
    if start is None:
        return None, None
    hsn_col = bool(re.search(r"\b(hsn|sac)\b", lines[start], re.I))
    rows: list[dict] = []
    pending: list[str] = []
    for ln in lines[start + 1:start + 120]:
        if STOP.search(ln) or (HEAD_ITEM.search(ln) and HEAD_NUM.search(ln) and not MONEY.search(ln)):
            break
        r = _row(ln, codes_set, hsn_col)
        if r is None:
            text = ln.strip()
            if not text or len(text) > 140:
                continue
            if rows and not pending and len(rows[-1]["description"]) < 120 and not re.match(r"^\W*$", text):
                rows[-1]["more"].append(text)
            else:
                pending.append(text)
            continue
        if pending:
            r["description"] = " ".join([*pending, r["description"]]).strip()
        pending = []
        r["more"] = []
        rows.append(r)
    if not rows:
        return None, None
    brate = Decimal(bill_rate) if bill_rate not in (None, "") else None
    out = []
    for r in rows:
        rate = r["rate"] if r["rate"] is not None else brate
        amt, qty, unit = _pick_taxable(r, rate)
        desc = " ".join([r["description"], *r["more"]]).strip()[:300]
        out.append({"taxable": money(amt), "rate": (format(rate.normalize(), "f") if rate is not None else None), "description": desc or None,
                    "hsn": r["hsn"], "qty": (format(qty.normalize(), "f") if qty else None), "unit_rate": (money(unit) if unit else None)})
    got = sum((Decimal(x["taxable"]) for x in out), Decimal(0))
    if taxable is not None and abs(got - taxable) <= TOL * len(out):
        pass
    elif taxable is None and total is not None and abs(got - total) <= TOL * len(out):
        pass
    else:
        what = f"the bill's taxable value {money(taxable)}" if taxable is not None else "the bill total"
        return None, (f"Read {len(out)} item line{'s' if len(out) != 1 else ''} adding up to {money(got)}, not {what}; "
                      "one line per GST rate is used instead. Correct the lines if needed")
    if any(x["rate"] is None for x in out):
        if brate is None:
            return None, "The item lines don't show a GST rate and the bill's rate isn't clear; one line per GST rate is used"
    return out, None
