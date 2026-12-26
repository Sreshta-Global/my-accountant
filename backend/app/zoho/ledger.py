"""A ledger's entries from Zoho Books.

GET /chartofaccounts/transactions answers some organizations with an empty body (seen on Neuron, Dec-2026), so the entries
come from the Account Transactions report instead: GET /reports/accounttransaction (singular; the plural answers 404) for a
date range. The report ignores account_id and lists every account, so the rows are filtered here by account."""

from __future__ import annotations

from datetime import date
from typing import Callable

SKIP = {"opening_balance", "closing_balance", "opening balance", "closing balance"}


def _amt(v) -> float:
    try:
        return float(str(v or 0).replace(",", ""))
    except ValueError:
        return 0.0


def _rows(d: dict) -> list[dict]:
    """The report's entry rows, however Zoho nests them (account_transactions[].account_transactions[])."""
    out = []
    for blk in d.get("account_transactions") or []:
        if isinstance(blk, dict) and isinstance(blk.get("account_transactions"), list):
            out.extend(x for x in blk["account_transactions"] if isinstance(x, dict))
        elif isinstance(blk, dict):
            out.append(blk)
    return out


def report_rows(get: Callable[..., dict], start: date, end: date, accounts: set[str] | None = None,
                max_pages: int = 250) -> list[dict]:
    """Entries from start to end (on the given account ids, or every account), as
    {date, account_id, account_name, type, number, reference, party, description, debit, credit}."""
    out, read = [], 0
    for page in range(1, max_pages + 1):
        d = get("/reports/accounttransaction", filter_by="TransactionDate.CustomDate", from_date=start.isoformat(),
                to_date=end.isoformat(), response_option=1, usestate="false", page=page, per_page=200) or {}
        rows = _rows(d)
        read += len(rows)
        for x in rows:
            when = str(x.get("date") or x.get("transaction_date") or "")[:10]
            kind = str(x.get("transaction_type") or "").strip()
            aid = str(x.get("account_id") or "")
            if not when or kind.lower() in SKIP or (accounts is not None and aid not in accounts):
                continue
            out.append({"date": when, "account_id": aid, "transaction_id": str(x.get("transaction_id") or x.get("entity_id") or ""), "account_name": x.get("account_name") or "", "type": kind,
                        "number": x.get("entity_number") or x.get("transaction_number") or x.get("entry_number") or "",
                        "reference": x.get("reference_number") or "", "party": x.get("contact_name") or x.get("payee") or "",
                        "description": x.get("description") or x.get("transaction_details") or "",
                        "debit": _amt(x.get("debit") or x.get("debit_amount")), "credit": _amt(x.get("credit") or x.get("credit_amount"))})
        pc = d.get("page_context") or {}
        # Zoho can call a page the last when it isn't (seen on the chart of accounts), so its own total is checked too
        if not pc.get("has_more_page") and not (rows and read < int(_amt(pc.get("total")))):
            break
    return out


def as_txn(r: dict) -> dict:
    """A report row in the shape /chartofaccounts/transactions gives, for code written against that."""
    return {"transaction_date": r["date"], "date": r["date"], "transaction_type": r["type"], "entry_number": r["number"],
            "transaction_number": r["number"], "reference_number": r["reference"], "payee": r["party"], "description": r["description"],
            "debit_amount": r["debit"], "credit_amount": r["credit"], "account_id": r["account_id"], "account_name": r["account_name"],
            "transaction_id": r.get("transaction_id")}
