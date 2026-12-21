"""The expense head a vendor's bills were booked to in Zoho before: read from its latest bills and expenses (read only).

Kept on the vendor (Vendor.history) for a week, so each vendor costs a few Zoho calls at most once a week.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Bill, LedgerAccount, Vendor
from app.zoho.client import ZohoClient, ZohoError

log = logging.getLogger(__name__)
MAX_AGE = timedelta(days=7)
BILLS, EXPENSES = 2, 3  # how many recent documents to look at per vendor


def _fresh(v: Vendor) -> bool:
    try:
        return bool(v.history) and datetime.now(timezone.utc) - datetime.fromisoformat(v.history["at"]) < MAX_AGE
    except (KeyError, ValueError, TypeError):
        return False


def read_vendor(z: ZohoClient, v: Vendor, names: dict[str, str]) -> dict:
    """{account_ext, account, label, docs, lines, tds_ext, location_ext}: the most used account on the vendor's latest bills and expenses
    (newest first on a tie), each bill line's description and account, and the TDS on the latest bill that had one."""
    seen: Counter = Counter()
    lines: list[dict] = []
    tds_ext, tds_label = None, None
    location_ext = None
    first: dict[str, int] = {}
    label: dict[str, str] = {}
    order = 0
    bills = z.get("/bills", vendor_id=v.external_contact_id, sort_column="date", sort_order="D", per_page=BILLS + 3).get("bills") or []
    for bl in [b for b in bills if str(b.get("status") or "").lower() != "void"][:BILLS]:
        d = z.get(f"/bills/{bl['bill_id']}").get("bill") or {}
        if location_ext is None and d.get("location_id"):
            location_ext = str(d["location_id"])
        if tds_ext is None and d.get("tds_tax_id"):
            tds_ext = str(d["tds_tax_id"])
            tds_label = f"bill {bl.get('bill_number') or ''} of {bl.get('date') or ''}".strip()
        for li in d.get("line_items") or []:
            a = str(li.get("account_id") or "")
            text = " ".join(filter(None, [li.get("name"), li.get("description")])).strip()
            if a and text:
                lines.append({"text": text[:200], "account_ext": a, "hsn": li.get("hsn_or_sac") or None})
            if a:
                seen[a] += 1
                first.setdefault(a, order)
                label.setdefault(a, f"bill {bl.get('bill_number') or ''} of {bl.get('date') or ''}".strip())
        order += 1
    try:
        exps = z.get("/expenses", vendor_id=v.external_contact_id, sort_column="date", sort_order="D", per_page=EXPENSES).get("expenses") or []
    except ZohoError:
        exps = []
    for e in exps[:EXPENSES]:
        a = str(e.get("account_id") or "")
        if a:
            seen[a] += 1
            first.setdefault(a, order)
            label.setdefault(a, f"expense of {e.get('date') or ''}".strip())
        order += 1
    out = {"at": datetime.now(timezone.utc).isoformat(), "docs": order, "lines": lines[:20]}
    if tds_ext:
        out.update(tds_ext=tds_ext, tds_label=tds_label)
    if location_ext:
        out["location_ext"] = location_ext  # the branch the vendor's latest bill is under
    if seen:
        best = max(seen, key=lambda a: (seen[a], -first[a]))
        out.update(account_ext=best, account=names.get(best), label=label[best], uses=seen[best])
    return out


def fill(db: Session, z: ZohoClient | None, org_id: int, vendor_ids, limit: int = 40) -> int:
    """Read Zoho history for these vendors where it's missing or older than a week. Never fails the caller."""
    if z is None:
        return 0
    names = {a.external_account_id: a.name for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org_id))
             if a.external_account_id}
    n = 0
    for v in db.scalars(select(Vendor).where(Vendor.org_id == org_id, Vendor.id.in_(list(vendor_ids) or [0]))):
        if n >= limit or not v.external_contact_id or _fresh(v):
            continue
        try:
            v.history = read_vendor(z, v, names)
            n += 1
        except (ZohoError, httpx.HTTPError) as e:  # history is a nicety: the bill still reads without it
            log.info("vendor history not read for vendor %s: %s", v.id, type(e).__name__)
            break
    db.flush()
    return n


def zoho_for(db: Session, org_id: int) -> ZohoClient | None:
    from app.zoho.connection import client_for

    try:
        return client_for(db, org_id)
    except ZohoError:
        return None


def fill_for_bills(db: Session, org_id: int, bills: list[Bill]) -> int:
    """For draft bills with a vendor whose account is still open: none yet, or only suggested (not saved by a person)."""
    ids = {b.vendor_id for b in bills if b.vendor_id and b.status == "draft" and (b.account_id is None or not b.edited)}
    return fill(db, zoho_for(db, org_id), org_id, ids) if ids else 0
