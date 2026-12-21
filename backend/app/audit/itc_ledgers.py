"""Which ledgers are the books' input tax (ITC) ledgers, head by head, for GSTR-3B vs Books.

By default a ledger counts by its name (Input CGST / SGST / UTGST / IGST / Cess, see registers.itc_head). A company whose
ledgers are named otherwise (Tally's "CGST Receivable", "Input CGST @9%" and the like) maps them here, per GSTIN: several
ledgers may go to one head and are added together. The mapping is kept on the org row under orgs.zoho_calls["itc_ledgers"]
(a JSON column that needed no migration; move it to a column of its own with the next migration).
"""

from __future__ import annotations

import re
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.registers import itc_head
from app.models import Org

HEADS = ("cgst", "sgst", "igst", "cess")
KEY = "itc_ledgers"
TAXISH = re.compile(r"gst|cess|\bitc\b|input|tax credit|receivable.*tax|tax.*receivable", re.I)
NOT_ITC = re.compile(r"output|payable|tds|tcs|liabilit|not due", re.I)


def taxish(name: str) -> bool:
    """A ledger that may hold tax: kept from uploaded ledger files and offered in the mapping."""
    return bool(name and TAXISH.search(name))


def looks_itc(name: str) -> bool:
    """A ledger that looks like input tax (flagged when it isn't counted)."""
    return taxish(name) and not NOT_ITC.search(name)


def get_map(org: Org, reg: str) -> dict[str, list[str]] | None:
    """head -> ledger names saved for this registration ("" = the main GSTIN); None when none is saved."""
    m = ((org.zoho_calls or {}).get(KEY) or {}).get(reg)
    return {h: list(m.get(h) or []) for h in HEADS} if m else None


def set_map(db: Session, org: Org, reg: str, mapping: dict[str, list[str]] | None) -> None:
    fresh = db.execute(select(Org.zoho_calls).where(Org.id == org.id)).scalar() or {}
    cur = dict(fresh)
    maps = dict(cur.get(KEY) or {})
    if mapping and any(mapping.get(h) for h in HEADS):
        maps[reg] = {h: sorted({n.strip() for n in mapping.get(h) or [] if n and n.strip()}) for h in HEADS}
    else:
        maps.pop(reg, None)
    cur[KEY] = maps
    org.zoho_calls = cur


def head_fn(mapping: dict[str, list[str]] | None) -> Callable[[str], str | None]:
    """name -> head: by the saved mapping when there is one (only the ledgers in it count), else by the name."""
    if not mapping:
        return itc_head
    by = {n.strip().lower(): h for h in HEADS for n in mapping.get(h) or []}
    return lambda name: by.get((name or "").strip().lower())


def unmapped(names: list[str], fn: Callable[[str], str | None]) -> list[str]:
    return sorted({n for n in names if looks_itc(n) and not fn(n)})
