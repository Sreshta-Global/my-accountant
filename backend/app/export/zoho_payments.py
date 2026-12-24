"""Zoho Books Customer Payments import sheet, built only from accepted matches.

One payment per receipt line (or recorded cash receipt), so each payment later pairs
1:1 with its line in Zoho's bank feed. Each payment goes to its own statement's
Deposit To account. A receipt that pays several invoices becomes one payment with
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

from app.ingest.parser import parse_amount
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


@dataclass
class Payment:
    """One customer payment: a receipt line (or a recorded cash receipt) applied to its invoice.

    Whatever the invoice cannot take (it is already settled by the other modes, or the customer paid
    more) stays on the payment unapplied: Zoho keeps it as the customer's advance (excess payment).
    """

    match_id: int
    key: str  # unique within the match: "r<record id>" for a receipt line, "l<record id>" for a recorded leg
    date: object
    customer: str
    mode: str
    deposit_to: str
    deposit_account_id: int | None
    reference: str
    amount: Decimal
    description: str
    applications: list[tuple[str, Decimal]]
    advance: Decimal = Decimal(0)
    number: str = ""
    invoice: str = ""  # the invoice the receipt was for, even when nothing could be applied to it


def _balance_of(l: Record) -> Decimal | None:
    """What the invoice can still take: Zoho's balance when the Zoho export was loaded, else the billing sheet's total."""
    if l.target_balance is not None:
        return l.target_balance
    return parse_amount((l.raw or {}).get("_invoice_total"))


def build_payments(s: RecoSession, matches: list[Match], export_cfg: dict | None = None, *,
                   deposits: dict[int, tuple[int | None, str | None]] | None = None,
                   balances: dict[str, Decimal] | None = None) -> tuple[list[Payment], list[Problem]]:
    """deposits: statement id -> (Deposit To id, name). balances: invoice -> amount Zoho can still take, when known
    better than the records (live from Zoho before posting). Each invoice is capped once across every mode."""
    cfg = export_cfg or {}
    mode_map = {**DEFAULT_MODE_MAP, **(cfg.get("mode_map") or {})}
    prefix = cfg.get("payment_number_prefix", "")
    deposits = deposits or {}
    out: list[Payment] = []
    problems: list[Problem] = []
    room: dict[str, Decimal | None] = {}  # invoice -> what it can still take in this run

    def take(inv: str, want: Decimal, leg: Record) -> Decimal:
        if inv not in room:
            room[inv] = balances[inv] if balances is not None and inv in balances else _balance_of(leg)
        left = room[inv]
        if left is None:
            return want
        got = max(Decimal(0), min(want, left))
        room[inv] = left - got
        return got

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
        customer = customers.pop() or ""
        mode = mode_map.get(lefts[0].mode or "", lefts[0].mode or "")
        if m.kind == "recorded":
            dep_id, dep = m.deposit_account_id, m.deposit_to
        else:
            dep_id, dep = deposits.get(rights[0].statement_id, (None, None)) if rights else (None, None)
            if not dep and s.deposit_to:  # sessions from before statements had their own account
                dep_id, dep = s.deposit_account_id, s.deposit_to
        if not dep:
            problems.append(Problem(m.id, "No Deposit To account for this statement"))
            continue

        # What each receipt pays: spread over the legs in leg order (several legs, one receipt), or each
        # receipt on the one leg (split). A recorded cash leg is its own receipt.
        receipts: list[tuple[str, object, str, Decimal, list[tuple[Record, Decimal]]]] = []
        if m.kind == "recorded":
            for l in lefts:
                receipts.append((f"l{l.id}", l.date, l.reference or "", l.amount, [(l, l.amount)]))
        elif len(rights) == 1:
            r = rights[0]
            remaining, alloc = r.amount, []
            for k, l in enumerate(lefts):
                a = remaining if k == len(lefts) - 1 else min(l.amount, remaining)
                alloc.append((l, a))
                remaining -= a
            receipts.append((f"r{r.id}", r.date, " ".join(filter(None, [r.reference, r.counterparty])), r.amount, alloc))
        else:
            receipts = [(f"r{r.id}", r.date, " ".join(filter(None, [r.reference, r.counterparty])), r.amount, [(lefts[0], r.amount)])
                        for r in rights]

        for key, when, ref, amount, alloc in receipts:
            apps: dict[str, Decimal] = {}
            for l, a in alloc:
                got = take(l.target_reference, a, l) if a > 0 else Decimal(0)
                if got > 0:
                    apps[l.target_reference] = apps.get(l.target_reference, Decimal(0)) + got
            applied = sum(apps.values(), Decimal(0))
            p = Payment(m.id, key, when, customer, mode, dep, dep_id, ref[:100], amount,
                        f"My Accountant reco #{s.id}, match {m.id}: {m.reason}"[:250], list(apps.items()), amount - applied,
                        invoice=alloc[0][0].target_reference if alloc else "")
            # Blank lets Zoho auto-number. A payment applied to several invoices needs one shared number across its rows.
            if prefix or len(apps) > 1:
                p.number = f"{prefix or 'MA-'}{s.id}-{m.id}-{key}"
            out.append(p)
    return out, problems


def build_rows(s: RecoSession, matches: list[Match], export_cfg: dict | None = None, *,
               deposits: dict[int, tuple[int | None, str | None]] | None = None) -> tuple[list[dict], list[Problem]]:
    """Rows of Zoho's Customer Payments import: one per invoice a payment applies to (one with no invoice for a payment
    that is all advance). _advance on a payment's first row is the part Zoho keeps as the customer's excess payment."""
    date_fmt = (export_cfg or {}).get("date_format", "%Y-%m-%d")
    pays, problems = build_payments(s, matches, export_cfg, deposits=deposits)
    rows: list[dict] = []
    for p in pays:
        base = {
            "Payment Number": p.number,
            "Date": p.date.strftime(date_fmt) if p.date else "",
            "Customer Name": p.customer,
            "Payment Mode": p.mode,
            "Deposit To": p.deposit_to,
            "Reference Number": p.reference,
            "Amount": float(p.amount),
            "Bank Charges": 0,
            "Description": p.description,
            "_match_id": p.match_id,
        }
        # Zoho keeps Amount minus what the rows apply as the customer's excess payment (advance).
        apps = p.applications or [("", Decimal(0))]
        for k, (inv, amt) in enumerate(apps):
            rows.append({**base, "Invoice Number": inv, "Amount Applied to Invoice": float(amt),
                         "_advance": float(p.advance) if k == 0 else 0.0})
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
