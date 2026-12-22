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
SETOFF = "setoff"  # output tax, GST payable and electronic cash/credit ledgers: a journal touching one is a set-off
KEY = "itc_ledgers"
SETOFF_RE = re.compile(r"output|gst\s*payable|electronic\s*(cash|credit)|cash\s*ledger|credit\s*ledger|gst\s*cash|set[\s-]*off", re.I)
TAXISH = re.compile(r"gst|cess|\bitc\b|input|tax credit|receivable.*tax|tax.*receivable|electronic\s*(cash|credit)", re.I)
NOT_ITC = re.compile(r"output|payable|tds|tcs|liabilit|not due", re.I)


def taxish(name: str) -> bool:
    """A ledger that may hold tax: kept from uploaded ledger files and offered in the mapping."""
    return bool(name and TAXISH.search(name))


def looks_itc(name: str) -> bool:
    """A ledger that looks like input tax (flagged when it isn't counted)."""
    return taxish(name) and not NOT_ITC.search(name) and not SETOFF_RE.search(name)


def get_map(org: Org, reg: str) -> dict[str, list[str]] | None:
    """head -> ledger names saved for this registration ("" = the main GSTIN); None when none is saved."""
    m = ((org.zoho_calls or {}).get(KEY) or {}).get(reg)
    return {h: list(m.get(h) or []) for h in HEADS + (SETOFF,)} if m else None


def set_map(db: Session, org: Org, reg: str, mapping: dict[str, list[str]] | None) -> None:
    fresh = db.execute(select(Org.zoho_calls).where(Org.id == org.id)).scalar() or {}
    cur = dict(fresh)
    maps = dict(cur.get(KEY) or {})
    if mapping and any(mapping.get(h) for h in HEADS + (SETOFF,)):
        maps[reg] = {h: sorted({n.strip() for n in mapping.get(h) or [] if n and n.strip()}) for h in HEADS + (SETOFF,)}
    else:
        maps.pop(reg, None)
    cur[KEY] = maps
    org.zoho_calls = cur


def head_fn(mapping: dict[str, list[str]] | None) -> Callable[[str], str | None]:
    """name -> head: by the saved mapping when there is one (only the ledgers in it count), else by the name."""
    if not mapping or not any(mapping.get(h) for h in HEADS):  # nothing mapped to a head (only set-off ledgers): by the name
        return itc_head
    by = {n.strip().lower(): h for h in HEADS for n in mapping.get(h) or []}
    return lambda name: by.get((name or "").strip().lower())


def setoff_fn(mapping: dict[str, list[str]] | None) -> Callable[[str], bool]:
    """name -> whether it is a set-off ledger: those mapped as such, else (none mapped) by its name."""
    picked = {n.strip().lower() for n in (mapping or {}).get(SETOFF) or []}
    if picked:
        return lambda name: (name or "").strip().lower() in picked
    return lambda name: bool(name and SETOFF_RE.search(name))


def split_setoff(entries: list[dict], is_setoff: Callable[[str], bool]) -> tuple[list[dict], list[dict]]:
    """The ITC ledgers' entries (those with a head) less the lines of set-off journals: a journal (any entry that isn't a bill,
    expense or vendor credit) that also touches a set-off ledger uses ITC to pay output tax; it is no reversal. Entries are
    grouped by their transaction ("txn"). Returns (kept, set-off lines)."""
    from app.audit.recon import DOC_TXN

    hits = {e["txn"] for e in entries if e.get("txn") and is_setoff(e["ledger"])}
    hits |= {e["txn"] for e in entries if e.get("txn") and e.get("head") and is_setoff(e.get("against") or "")}
    kept, setoff = [], []
    for e in entries:
        if not e.get("head"):
            continue
        doc = str(e.get("type") or "").lower().strip() in DOC_TXN
        (setoff if (not doc and e.get("txn") in hits) else kept).append(e)
    return kept, setoff


def unmapped(names: list[str], fn: Callable[[str], str | None]) -> list[str]:
    return sorted({n for n in names if looks_itc(n) and not fn(n)})
