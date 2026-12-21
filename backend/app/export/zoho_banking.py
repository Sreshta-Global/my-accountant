"""Zoho Books import sheets from an approved banking session.

  customer_payments  credits matched to open invoices      Sales > Payments Received > Import
  vendor_payments    debits matched to open bills          Purchases > Payments Made > Import
  expenses           debits mapped to an expense account   Purchases > Expenses > Import
  journals           everything else (transfers, other income, drawings, tax payments)
                                                           Accountant > Manual Journals > Import

Every row uses the session's bank account as Deposit To / Paid Through, so once
imported, Zoho offers each new transaction as the match for its uncategorized
bank line. Column headers follow Zoho's sample files and must be confirmed with
one test import per org.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from decimal import Decimal

import openpyxl
from openpyxl.styles import Font, PatternFill

from app.banking.suggest import CATEGORIES

COLUMNS = {
    "customer_payments": ["Payment Number", "Date", "Customer Name", "Payment Mode", "Deposit To", "Reference Number", "Amount",
                          "Bank Charges", "Description", "Invoice Number", "Amount Applied to Invoice"],
    "vendor_payments": ["Payment Number", "Date", "Vendor Name", "Payment Mode", "Paid Through", "Reference Number", "Amount",
                        "Description", "Bill Number", "Amount Applied to Bill"],
    "expenses": ["Expense Date", "Expense Account", "Paid Through", "Amount", "Vendor Name", "Reference#", "Description"],
    "journals": ["Journal Date", "Journal Number", "Reference Number", "Notes", "Account", "Contact Name", "Description",
                 "Debit", "Credit"],
}
TITLES = {"customer_payments": "Customer Payments", "vendor_payments": "Vendor Payments", "expenses": "Expenses", "journals": "Manual Journals"}
MODE = {"UPI": "UPI", "NEFT": "Bank Transfer", "RTGS": "Bank Transfer", "IMPS": "Bank Transfer", "CHEQUE": "Check",
        "CARD": "Credit Card", "CASH": "Cash", "NACH": "Bank Transfer"}


@dataclass
class Problem:
    ref: str  # "line:12" or "match:4"
    message: str


def sheet_for(line) -> str | None:
    return CATEGORIES.get(line.category or "", {}).get("sheet")


def _ref(line) -> str:
    return " ".join(filter(None, [line.reference, line.party_ref]))[:100]


def _d(line, fmt):
    return line.date.strftime(fmt) if line.date else ""


def payment_rows(kind: str, session, matches, lines: dict, items: dict, fmt="%Y-%m-%d") -> tuple[list[dict], list[Problem]]:
    rows, problems = [], []
    party_col, acct_col, doc_col, applied_col = (
        ("Customer Name", "Deposit To", "Invoice Number", "Amount Applied to Invoice") if kind == "INV"
        else ("Vendor Name", "Paid Through", "Bill Number", "Amount Applied to Bill"))
    for m in matches:
        ls, its = [lines[i] for i in m.line_ids], [items[i] for i in m.item_ids]
        parties = {i.party for i in its}
        if len(parties) > 1:
            problems.append(Problem(f"match:{m.id}", "Documents belong to different parties; one payment cannot cover them"))
            continue
        party = parties.pop()
        if any(not i.number for i in its):
            problems.append(Problem(f"match:{m.id}", "Document number missing"))
            continue
        if len(ls) == 1:
            remaining = abs(ls[0].amount)
            alloc = []
            for k, it in enumerate(its):
                a = remaining if k == len(its) - 1 else min(it.amount, remaining)
                alloc.append((it.number, a))
                remaining -= a
            per_line = [(ls[0], alloc)]
        else:  # several bank lines pay one document
            per_line = [(l, [(its[0].number, abs(l.amount))]) for l in ls]
        for seq, (l, alloc) in enumerate(per_line, start=1):
            number = f"MA-B{session.id}-{m.id}-{seq}" if len(alloc) > 1 else ""
            for doc, a in alloc:
                rows.append({"Payment Number": number, "Date": _d(l, fmt), party_col: party, "Payment Mode": MODE.get(l.channel or "", "Bank Transfer"),
                             acct_col: bank_name(session, l), "Reference Number": _ref(l), "Amount": float(abs(l.amount)), "Bank Charges": 0,
                             "Description": f"My Accountant banking #{session.id}: {(l.narration or '')[:150]}", doc_col: doc, applied_col: float(a),
                             "_ref": f"match:{m.id}"})
    return rows, problems


def bank_name(session, l) -> str:
    """The line's own bank (a session over every bank account sets it), else the session's."""
    return getattr(l, "bank_name", None) or session.bank_account


def expense_rows(session, lines, accounts: dict, fmt="%Y-%m-%d") -> tuple[list[dict], list[Problem]]:
    rows, problems = [], []
    for l in lines:
        acc = accounts.get(l.account_id)
        if not acc:
            problems.append(Problem(f"line:{l.id}", "No expense account"))
            continue
        rows.append({"Expense Date": _d(l, fmt), "Expense Account": acc.name, "Paid Through": bank_name(session, l),
                     "Amount": float(abs(l.amount)), "Vendor Name": l.contact or "", "Reference#": _ref(l),
                     "Description": (l.notes or l.narration or "")[:250], "_ref": f"line:{l.id}"})
    return rows, problems


def journal_rows(session, lines, accounts: dict, fmt="%Y-%m-%d") -> tuple[list[dict], list[Problem]]:
    rows, problems = [], []
    for l in lines:
        acc = accounts.get(l.account_id)
        if not acc:
            problems.append(Problem(f"line:{l.id}", "No account"))
            continue
        amt = float(abs(l.amount))
        money_in = l.amount > 0
        base = {"Journal Date": _d(l, fmt), "Journal Number": f"MA-B{session.id}-{l.id}", "Reference Number": _ref(l),
                "Notes": f"{CATEGORIES[l.category]['label']}: {(l.narration or '')[:180]}", "_ref": f"line:{l.id}"}
        bank = {**base, "Account": bank_name(session, l), "Contact Name": "", "Description": l.notes or "",
                "Debit": amt if money_in else "", "Credit": "" if money_in else amt}
        other = {**base, "Account": acc.name, "Contact Name": l.contact or "", "Description": l.notes or "",
                 "Debit": "" if money_in else amt, "Credit": amt if money_in else ""}
        rows += [bank, other] if money_in else [other, bank]
    return rows, problems


def total(kind: str, rows: list[dict]) -> Decimal:
    if kind == "journals":
        return sum((Decimal(str(r["Debit"])) for r in rows if r["Debit"] != ""), Decimal(0))
    key = "Amount Applied to Invoice" if kind == "customer_payments" else "Amount Applied to Bill" if kind == "vendor_payments" else "Amount"
    return sum((Decimal(str(r[key])) for r in rows), Decimal(0))


def to_xlsx(kind: str, rows: list[dict], brand: str | None = None) -> bytes:
    cols = COLUMNS[kind]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = TITLES[kind]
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


def to_csv(kind: str, rows: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, COLUMNS[kind], extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")
