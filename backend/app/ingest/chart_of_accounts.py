"""Read Zoho Books' Chart of Accounts export to fill an org's Deposit To list.

Zoho only lets a customer payment be deposited to certain account types. Bank,
cash and payment clearing accounts are proposed ticked; credit card and other
current asset accounts are listed but left unticked, because most of them
(advance tax, TDS receivable, deposits...) are not places money is received.
Nothing is saved here: the admin reviews the list and confirms.
"""

from dataclasses import dataclass
from pathlib import Path

from app.ingest.parser import ProfileError, _norm, list_columns, read_table

COLUMNS = {
    "name": ["account name", "name"],
    "type": ["account type", "type"],
    "code": ["account code", "code"],
    "id": ["account id", "id"],
    "status": ["account status", "status"],
    "parent": ["parent account", "parent account name"],
    "currency": ["currency", "currency code"],
}
SUGGESTED = {"bank", "cash", "payment clearing"}
ALLOWED = SUGGESTED | {"credit card", "other current asset"}


@dataclass
class CoaAccount:
    name: str
    account_type: str
    code: str | None
    external_account_id: str | None
    active: bool
    parent: str | None
    currency: str | None

    @property
    def suggested(self) -> bool:
        return self.active and type_key(self.account_type) in SUGGESTED


def type_key(t: str) -> str:
    """'Payment Clearing Account', 'payment_clearing' -> 'payment clearing'."""
    k = _norm(str(t).replace("_", " "))
    return k[: -len(" account")] if k.endswith(" account") else k


def parse_chart_of_accounts(path: Path) -> list[CoaAccount]:
    header_idx, header, _ = list_columns(path)
    norm = [_norm(h) for h in header]
    col = {}
    for field, names in COLUMNS.items():
        col[field] = next((norm.index(n) for n in names if n in norm), None)
    if col["name"] is None or col["type"] is None:
        raise ProfileError("This doesn't look like Zoho's Chart of Accounts export: it needs 'Account Name' and 'Account Type' columns.")

    def cell(r, f):
        i = col[f]
        if i is None or i >= len(r) or r[i] is None:
            return None
        v = str(r[i]).strip()
        return v or None

    out, seen = [], set()
    for r in read_table(path)[header_idx + 1 :]:
        name, typ = cell(r, "name"), cell(r, "type")
        if not name or not typ or type_key(typ) not in ALLOWED or name in seen:
            continue
        seen.add(name)
        status = (cell(r, "status") or "active").lower()
        ext = cell(r, "id")
        if ext and ext.endswith(".0"):  # Excel turned the ID into a number
            ext = ext[:-2]
        out.append(CoaAccount(name, typ, cell(r, "code"), ext, status != "inactive", cell(r, "parent"), cell(r, "currency")))
    order = {"bank": 0, "cash": 1, "payment clearing": 2, "credit card": 3, "other current asset": 4}
    return sorted(out, key=lambda a: (not a.suggested, order[type_key(a.account_type)], a.name.lower()))
