"""Customers missing from Zoho: list them from a sales batch, and create them in Zoho on the user's confirm.

Before creating, Zoho's customer list is read again: a customer already there with the same GSTIN is linked, not
created twice. Each customer is created once per org (the Zoho write log refuses a second create for the same key).
With a GSTIN the customer is a registered business; without one, a consumer.
"""

from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.export.zoho_bills import STATES
from app.ingest.vendors import clean_gstin
from app.models import Customer, Org, SalesBatch, SalesInvoice, User, ZohoPost
from app.zoho import post as zp
from app.zoho import sync
from app.zoho.client import ZohoClient

TREATMENTS = {"business_gst": "Registered business", "consumer": "Consumer"}


def _key(gstin: str | None, name: str) -> str:
    return gstin or "name:" + hashlib.sha1(name.strip().lower().encode()).hexdigest()[:16]


def missing(db: Session, b: SalesBatch) -> list[dict]:
    """Draft invoices with no customer whose buyer isn't in the org's customer list, grouped by GSTIN (else by name)."""
    customers = db.scalars(select(Customer).where(Customer.org_id == b.org_id, Customer.is_active)).all()
    have = {c.gstin for c in customers if c.gstin}
    groups: dict[str, dict] = {}
    for inv in db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status == "draft",
                                                     SalesInvoice.customer_id.is_(None)).order_by(SalesInvoice.id)):
        g = clean_gstin(inv.customer_gstin)
        name = (inv.customer_name or "").strip()
        if g in have or (not g and not name):
            continue
        k = _key(g, name)
        if k not in groups:
            groups[k] = {"key": k, "gstin": g, "name": name or None, "state": STATES.get(g[:2] if g else (inv.place_of_supply or "")),
                         "gst_treatment": "business_gst" if g else "consumer", "invoice_ids": [], "total": 0}
        groups[k]["invoice_ids"].append(inv.id)
        groups[k]["total"] = float(groups[k]["total"]) + float(inv.total or 0)
    out = list(groups.values())
    for x in out:
        x["treatment_label"] = TREATMENTS[x["gst_treatment"]]
    return out


def create(db: Session, z: ZohoClient, b: SalesBatch, asks: list[dict], *, user: User, platform: bool) -> list[dict]:
    """asks: [{gstin?, name, invoice_ids?}]. Returns one result per ask."""
    org = db.get(Org, b.org_id)
    sync.sync_customers(db, org, z)  # Zoho's list as it is now, so nothing is created twice
    customers = db.scalars(select(Customer).where(Customer.org_id == b.org_id)).all()
    by_gstin = {c.gstin: c for c in customers if c.gstin and c.is_active}
    by_name = {c.name.strip().lower(): c for c in customers if c.is_active}
    drafts = db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status == "draft")).all()
    results = []
    for a in asks:
        g, name = clean_gstin(a.get("gstin")), (a.get("name") or "").strip()[:200]
        ids = set(a.get("invoice_ids") or [])
        targets = [x for x in drafts if x.customer_id is None and ((g and clean_gstin(x.customer_gstin) == g) or x.id in ids)]
        res = {"gstin": g, "name": name}

        def assign(c: Customer) -> int:
            for x in targets:
                x.customer_id = c.id
            db.flush()
            return len(targets)

        if g and g in by_gstin:
            c = by_gstin[g]
            results.append({**res, "result": "found", "customer_id": c.id, "invoices": assign(c),
                            "message": f"Already in Zoho as {c.name}; picked on the invoices"})
            continue
        if not name:
            results.append({**res, "result": "skipped", "message": "Type the customer's name"})
            continue
        if name.lower() in by_name:
            c = by_name[name.lower()]
            results.append({**res, "result": "skipped", "customer_id": c.id,
                            "message": f"Zoho already has a customer named {c.name} ({c.gstin or 'no GSTIN'}). Pick it on the invoice, "
                                       "or change the name if it's a different customer"})
            continue
        action = f"create:{_key(g, name)}"[:40]
        prev = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "customer", ZohoPost.entity_id == b.org_id,
                                                ZohoPost.action == action, ZohoPost.status.in_(("posting", "posted"))))
        if prev:
            c = next((x for x in customers if prev.zoho_id and x.external_contact_id == prev.zoho_id), None)
            if c:
                results.append({**res, "result": "found", "customer_id": c.id, "invoices": assign(c), "message": f"Created earlier as {c.name}"})
            else:
                results.append({**res, "result": "skipped", "message": "Already sent to Zoho; run Sync from Zoho if it doesn't show"})
            continue
        state = STATES.get(g[:2]) if g else (STATES.get(targets[0].place_of_supply or "") if targets else None)
        treatment = "business_gst" if g else "consumer"
        body = {"contact_name": name, "company_name": name if g else "", "contact_type": "customer", "gst_treatment": treatment}
        if g:
            body["gst_no"] = g
        if state:
            body["place_of_contact"] = state
        it = zp.Item(f"customer:{action}", "customer", b.org_id, action, f"Customer {name}", 0, path="/contacts", body=body)
        made: dict = {}

        def on_posted(item, zoho_id):
            c = Customer(firm_id=b.firm_id, org_id=b.org_id, name=name, company_name=name if g else None, gstin=g, pan=g[2:12] if g else None,
                         gst_treatment=treatment, place=state, external_contact_id=zoho_id, is_active=True)
            db.add(c)
            db.flush()
            made["c"] = c
            made["n"] = assign(c)
            by_name[name.lower()] = c
            if g:
                by_gstin[g] = c

        (r,) = zp.execute(db, z, [it], user=user, client_id=b.client_id, org_id=b.org_id, firm_id=b.firm_id, platform=platform,
                          on_posted=on_posted)
        if r["result"] == "posted" and made:
            results.append({**res, "result": "created", "customer_id": made["c"].id, "zoho_id": r.get("zoho_id"), "invoices": made["n"],
                            "message": f"Created in Zoho; picked on {made['n']} invoice{'s' if made['n'] != 1 else ''}"})
        else:
            msg = r.get("message") or ""
            if "not authorized" in msg.lower():
                msg = ("Zoho didn't allow creating customers with the current sign-in. A firm admin needs to sign in again: "
                       "Admin › Zoho Books › Sign in again")
            results.append({**res, "result": r["result"], "message": msg})
    return results
