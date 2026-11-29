"""Vendors missing from Zoho: list them from a bills batch, and create them in Zoho on the user's confirm.

Before creating, Zoho's vendor list is read again: a vendor already there with the same GSTIN is linked, not created
twice. Each vendor is created once per org (the Zoho write log refuses a second create for the same GSTIN or name).
"""

from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.service import buyer_state
from app.export.zoho_bills import STATES
from app.ingest.vendors import clean_gstin
from app.models import Bill, BillBatch, Org, User, Vendor, ZohoPost
from app.zoho import post as zp
from app.zoho import sync
from app.zoho.client import ZohoClient

TREATMENTS = {"business_gst": "Registered business", "business_none": "Unregistered business"}


def _key(gstin: str | None, name: str) -> str:
    return gstin or "name:" + hashlib.sha1(name.strip().lower().encode()).hexdigest()[:16]


def missing(db: Session, b: BillBatch) -> list[dict]:
    """Draft bills with no vendor whose supplier isn't in the org's vendor list, grouped by GSTIN (else by name)."""
    vendors = db.scalars(select(Vendor).where(Vendor.org_id == b.org_id, Vendor.is_active)).all()
    have_gstin = {v.gstin for v in vendors if v.gstin}
    groups: dict[str, dict] = {}
    for bill in db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft", Bill.vendor_id.is_(None)).order_by(Bill.id)):
        g = clean_gstin(bill.vendor_gstin)
        name = (bill.supplier_name or "").strip()
        if g in have_gstin or (not g and not name):
            continue
        k = _key(g, name)
        if k not in groups:
            groups[k] = {"key": k, "gstin": g, "name": name or None, "state": STATES.get(g[:2]) if g else STATES.get(buyer_state(db, bill) or ""),
                         "gst_treatment": "business_gst" if g else "business_none", "bill_ids": [], "total": 0}
        groups[k]["bill_ids"].append(bill.id)
        groups[k]["total"] = float(groups[k]["total"]) + float(bill.total or 0)
    out = list(groups.values())
    for x in out:
        x["treatment_label"] = TREATMENTS[x["gst_treatment"]]
    return out


def create(db: Session, z: ZohoClient, b: BillBatch, asks: list[dict], *, user: User, platform: bool) -> list[dict]:
    """asks: [{gstin?, name, bill_ids?}]. Returns one result per ask."""
    org = db.get(Org, b.org_id)
    sync.sync_vendors(db, org, z)  # Zoho's list as it is now, so nothing is created twice
    vendors = db.scalars(select(Vendor).where(Vendor.org_id == b.org_id)).all()
    by_gstin = {v.gstin: v for v in vendors if v.gstin and v.is_active}
    by_name = {v.name.strip().lower(): v for v in vendors if v.is_active}
    drafts = db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft")).all()
    results = []
    for a in asks:
        g, name = clean_gstin(a.get("gstin")), (a.get("name") or "").strip()[:200]
        ids = set(a.get("bill_ids") or [])
        targets = [x for x in drafts if x.vendor_id is None and ((g and clean_gstin(x.vendor_gstin) == g) or x.id in ids)]
        res = {"gstin": g, "name": name}

        def assign(v: Vendor) -> int:
            for x in targets:
                x.vendor_id = v.id
            db.flush()
            return len(targets)

        if g and g in by_gstin:
            v = by_gstin[g]
            results.append({**res, "result": "found", "vendor_id": v.id, "bills": assign(v),
                            "message": f"Already in Zoho as {v.name}; picked on the bills"})
            continue
        if not name:
            results.append({**res, "result": "skipped", "message": "Type the vendor's name"})
            continue
        if name.lower() in by_name:
            v = by_name[name.lower()]
            results.append({**res, "result": "skipped", "vendor_id": v.id,
                            "message": f"Zoho already has a vendor named {v.name} ({v.gstin or 'no GSTIN'}). Pick it on the bill, "
                                       "or change the name if it's a different vendor"})
            continue
        action = f"create:{_key(g, name)}"[:40]
        prev = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "vendor", ZohoPost.entity_id == b.org_id,
                                                ZohoPost.action == action, ZohoPost.status.in_(("posting", "posted"))))
        if prev:
            v = next((x for x in vendors if prev.zoho_id and x.external_contact_id == prev.zoho_id), None)
            if v:
                results.append({**res, "result": "found", "vendor_id": v.id, "bills": assign(v), "message": f"Created earlier as {v.name}"})
            else:
                results.append({**res, "result": "skipped", "message": "Already sent to Zoho; run Sync from Zoho if it doesn't show"})
            continue
        state = STATES.get(g[:2]) if g else STATES.get(buyer_state(db, targets[0]) or "") if targets else None
        body = {"contact_name": name, "company_name": name, "contact_type": "vendor",
                "gst_treatment": "business_gst" if g else "business_none"}
        if g:
            body["gst_no"] = g
        if state:
            body["place_of_contact"] = state
        it = zp.Item(f"vendor:{action}", "vendor", b.org_id, action, f"Vendor {name}", 0, path="/contacts", body=body)
        made: dict = {}

        def on_posted(item, zoho_id):
            v = Vendor(firm_id=b.firm_id, org_id=b.org_id, name=name, company_name=name, gstin=g, pan=g[2:12] if g else None,
                       gst_treatment=body["gst_treatment"], place=state, external_contact_id=zoho_id, is_active=True)
            db.add(v)
            db.flush()
            made["v"] = v
            made["n"] = assign(v)
            by_name[name.lower()] = v
            if g:
                by_gstin[g] = v

        (r,) = zp.execute(db, z, [it], user=user, client_id=b.client_id, org_id=b.org_id, firm_id=b.firm_id, platform=platform,
                          on_posted=on_posted)
        if r["result"] == "posted" and made:
            results.append({**res, "result": "created", "vendor_id": made["v"].id, "zoho_id": r.get("zoho_id"), "bills": made["n"],
                            "message": f"Created in Zoho; picked on {made['n']} bill{'s' if made['n'] != 1 else ''}"})
        else:
            msg = r.get("message") or ""
            if "not authorized" in msg.lower():
                msg = ("Zoho didn't allow creating vendors with the current sign-in. A firm admin needs to sign in again: "
                       "Admin › Zoho Books › Sign in again")
            results.append({**res, "result": r["result"], "message": msg})
    return results
