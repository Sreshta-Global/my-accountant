"""Zoho Books Customer Payments import sheet, built only from accepted matches.

One payment per receipt line, so each payment later pairs 1:1 with its line in
Zoho's bank feed. A receipt that pays several invoices becomes one payment with
one row per invoice (same Payment Number), which is how Zoho's importer applies
a payment to more than one invoice.

The column headers are configurable because Zoho's importer lets you map
columns; the defaults follow Zoho's sample file and must be confirmed with one
test import for each new org.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

import openpyxl
from openpyxl.styles import Font, PatternFill

from app.models import Match, Record, RecoSession

DEFAULT_COLUMNS = [
    "Payment Number",
    "Date",
    "Customer Name",
    "Payment Mode",
    "Deposit To",
    "Reference Number",
    "Amount",
    "Bank Charges",
    "Description",
    "Invoice Number",
    "Amount Applied to Invoice",
]
DEFAULT_MODE_MAP = {"UPI TBDS": "UPI", "UPI": "UPI", "Card": "Credit Card", "Bank Transfer": "Bank Transfer", "Cash": "Cash"}


@dataclass
class Problem:
    match_id: int
    message: str


def build_rows(s: RecoSession, matches: list[Match], export_cfg: dict | None = None) -> tuple[list[dict], list[Problem]]:
    cfg = export_cfg or {}
    mode_map = {**DEFAULT_MODE_MAP, **(cfg.get("mode_map") or {})}
    prefix = cfg.get("payment_number_prefix", "")
    date_fmt = cfg.get("date_format", "%Y-%m-%d")
    rows: list[dict] = []
    problems: list[Problem] = []
    applied_per_invoice: dict[str, Decimal] = defaultdict(Decimal)
    balance_per_invoice: dict[str, Decimal | None] = {}
    seq = 0

    if not s.deposit_to:
        return [], [Problem(m.id, "No Deposit To account set") for m in matches]
    for m in matches:
        lefts: list[Record] = [i.record for i in m.items if i.side == "L"]
        rights: list[Record] = [i.record for i in m.items if i.side == "R"]
        bad = [l for l in lefts if l.excluded_reason or not l.target_reference]
        if bad:
            problems.append(Problem(m.id, bad[0].excluded_reason or bad[0].target_note or "No Zoho invoice to apply this to"))
            continue
        customers = {l.target_customer or l.counterparty for l in lefts}
        if len(customers) > 1:
            problems.append(Problem(m.id, "Legs belong to different customers; one payment cannot cover them"))
            continue
        customer = customers.pop()
        mode = mode_map.get(lefts[0].mode or "", lefts[0].mode or "")

        # Amount to apply per invoice: what was received, spread over the legs in leg order.
        per_receipt: list[tuple[Record, list[tuple[str, Decimal]]]] = []
        if len(rights) == 1:
            remaining = rights[0].amount
            alloc = []
            for i, l in enumerate(lefts):
                a = remaining if i == len(lefts) - 1 else min(l.amount, remaining)
                alloc.append((l.target_reference, a))
                remaining -= a
            per_receipt.append((rights[0], _merge(alloc)))
        else:  # split: each receipt is its own payment against the one invoice
            per_receipt = [(r, [(lefts[0].target_reference, r.amount)]) for r in rights]

        for rec, allocs in per_receipt:
            seq += 1
            # Blank lets Zoho auto-number. A payment applied to several invoices needs one shared
            # number across its rows, so those always get one.
            number = f"{prefix or 'MA-'}{s.id}-{m.id}-{seq}" if (prefix or len(allocs) > 1) else ""
            for inv, amt in allocs:
                applied_per_invoice[inv] += amt
                balance_per_invoice.setdefault(inv, next((l.target_balance for l in lefts if l.target_reference == inv), None))
                rows.append(
                    {
                        "Payment Number": number,
                        "Date": rec.date.strftime(date_fmt) if rec.date else "",
                        "Customer Name": customer,
                        "Payment Mode": mode,
                        "Deposit To": s.deposit_to or "",
                        "Reference Number": " ".join(filter(None, [rec.reference, rec.counterparty]))[:100],
                        "Amount": float(rec.amount),
                        "Bank Charges": 0,
                        "Description": f"My Accountant reco #{s.id}, match {m.id}: {m.reason}"[:250],
                        "Invoice Number": inv,
                        "Amount Applied to Invoice": float(amt),
                        "_match_id": m.id,
                    }
                )

    for inv, total in applied_per_invoice.items():
        bal = balance_per_invoice.get(inv)
        if bal is not None and total > bal:
            ids = sorted({r["_match_id"] for r in rows if r["Invoice Number"] == inv})
            problems.extend(Problem(i, f"{inv}: applying {total} but Zoho balance is {bal}") for i in ids)
    bad_ids = {p.match_id for p in problems}
    rows = [r for r in rows if r["_match_id"] not in bad_ids]
    return rows, problems


def _merge(alloc: list[tuple[str, Decimal]]) -> list[tuple[str, Decimal]]:
    out: dict[str, Decimal] = {}
    for inv, a in alloc:
        out[inv] = out.get(inv, Decimal(0)) + a
    return list(out.items())


def to_xlsx(rows: list[dict], columns: list[str] | None = None, brand: str | None = None) -> bytes:
    cols = columns or DEFAULT_COLUMNS
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Customer Payments"
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E79")
    for r in rows:
        ws.append([r.get(c, "") for c in cols])
    for i, c in enumerate(cols, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = max(12, min(40, len(c) + 4))
    if brand:
        wb.properties.creator = brand
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_csv(rows: list[dict], columns: list[str] | None = None) -> bytes:
    cols = columns or DEFAULT_COLUMNS
    buf = io.StringIO()
    w = csv.DictWriter(buf, cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")
