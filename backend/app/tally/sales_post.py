"""Posting approved sales documents into Tally as vouchers, the same way bills go in (app.tally.post).

Each invoice becomes one voucher of the company's sales voucher type, in accounting-voucher view (every Tally release takes it):

  customer ledger         Dr  the invoice total, with a bill-wise "New Ref" of the invoice number (so receipts can be set against it)
  sales ledger            Cr  each line's taxable value
  Output CGST/SGST/IGST   Cr  the GST (left out under reverse charge)
  Output Cess             Cr  the cess
  round-off ledger        Cr/Dr the invoice's adjustment (and a rupee or less of rounding against the report's total)

A credit note is the same with the sides swapped, of the credit-note voucher type, set "Agst Ref" against the original invoice
when it names one. Debit notes are not posted from here. REMOTEID "myacc-sale-<firm>-<invoice>" keeps Tally from taking a
document twice. Ledgers must already be in Tally (read by Sync from Tally); nothing is created.
"""

from __future__ import annotations

from decimal import Decimal
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Customer, LedgerAccount, Org, SalesInvoice, ZohoPost
from app.tally.post import ACTION, Q, Plan, _entry, settings

ENTITY = "sales_invoice"


def remote_id(inv: SalesInvoice) -> str:
    return f"myacc-sale-{inv.firm_id}-{inv.id}"


def _existing(db: Session, inv: SalesInvoice) -> dict | None:
    p = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == ENTITY, ZohoPost.entity_id == inv.id,
                                         ZohoPost.status.in_(("posting", "posted")), ZohoPost.action.notin_(("attach", "open"))).limit(1))
    if not p:
        return None
    return {"status": p.status, "where": "Tally" if p.action == ACTION else "Zoho", "id": p.zoho_id,
            "how": (p.request or {}).get("how"), "at": p.created_at.isoformat()}


def _last_error(db: Session, inv: SalesInvoice) -> str | None:
    p = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == ENTITY, ZohoPost.entity_id == inv.id, ZohoPost.action == ACTION)
                  .order_by(ZohoPost.id.desc()).limit(1))
    return p.error if p and p.status == "failed" else None


def _d(x) -> Decimal:
    try:
        return Decimal(str(x)) if x not in (None, "") else Decimal(0)
    except Exception:  # noqa: BLE001
        return Decimal(0)


def plan(db: Session, org: Org, invs: list[SalesInvoice]) -> list[Plan]:
    st = settings(db, org)
    led = st["ledgers"]
    accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id))}
    customers = {c.id: c for c in db.scalars(select(Customer).where(Customer.org_id == org.id))}
    out = []
    for inv in invs:
        doc = inv.doc_type or "invoice"
        cn = doc == "credit_note"
        c = customers.get(inv.customer_id) if inv.customer_id else None
        what = {"credit_note": "Credit note ", "debit_note": "Debit note "}.get(doc, "")
        p = Plan(inv.id, f"{what}{inv.invoice_no or inv.filename or inv.id} · {c.name if c else (inv.customer_name or '?')}",
                 inv.total or Decimal(0))
        p.done = _existing(db, inv)
        p.last_error = None if p.done else _last_error(db, inv)
        out.append(p)
        if not org.tally_company:
            p.problem = "This company isn't linked to a Tally company (Connect › Tally)"
            continue
        if inv.status not in ("approved", "posted"):
            p.problem = "Approve it first" if inv.status == "draft" else "Skipped"
            continue
        if doc == "debit_note":
            p.problem = "Debit notes aren't posted from here; enter it in Tally"
            continue
        if not inv.invoice_date:
            p.problem = "The document has no date"
            continue
        if c is None:
            p.problem = "Pick the customer"
            continue
        if not c.external_contact_id:
            p.problem = f"Customer “{c.name}” isn't a ledger read from Tally: create it in Tally, then run Sync from Tally"
            continue
        acc = accounts.get(inv.account_id)
        if not acc:
            p.problem = "Pick the sales ledger"
            continue
        if not acc.external_account_id:
            p.problem = f"Ledger “{acc.name}” isn't from Tally; run Sync from Tally"
            continue
        p.vtype = st["credit_type"] if cn else st["sales_type"]
        sign = Decimal(1) if cn else Decimal(-1)  # an invoice credits sales and tax; a credit note debits them
        rcm = bool((inv.extracted or {}).get("reverse_charge"))
        entries: list[dict] = []
        missing: list[str] = []

        def add(ledger, amt, **kw):
            amt = Decimal(amt).quantize(Q)
            if amt:
                entries.append({"ledger": ledger, "amount": amt, **kw})

        if not inv.lines:
            p.problem = "The document has no lines"
            continue
        taxable = cgst = sgst = igst = Decimal(0)
        for ln in inv.lines:
            t, r = _d(ln.get("taxable")), _d(ln.get("rate"))
            taxable += t
            gst = (t * r / 100).quantize(Q)
            if rcm or not gst:
                continue
            if inv.inter_state:
                igst += gst
            else:
                half = (gst / 2).quantize(Q)
                cgst, sgst = cgst + half, sgst + gst - half
        add(acc.name, sign * taxable)
        for role, amt, label in (("out_cgst", cgst, "Output CGST"), ("out_sgst", sgst, "Output SGST"), ("out_igst", igst, "Output IGST"),
                                 ("out_cess", _d(inv.cess), "Output Cess")):
            if amt:
                add(led[role], sign * amt) if led.get(role) else missing.append(label)
        if rcm:
            p.notes.append("Reverse charge: the customer pays the GST, so no output GST is on this voucher")
        computed = taxable + cgst + sgst + igst + _d(inv.cess) + _d(inv.adjustment)
        rnd = _d(inv.adjustment)
        if inv.total is not None and abs(inv.total - computed) <= Decimal("1.00"):
            rnd += inv.total - computed  # the report's own rounding
        elif inv.total is not None:
            p.notes.append(f"The voucher comes to {computed:,.2f}, but the document's total is {inv.total:,.2f}")
        if rnd:
            add(led["round_off"], sign * rnd) if led.get("round_off") else missing.append("Round off")
        if missing:
            p.problem = "Pick the Tally ledger for " + ", ".join(missing) + " in Post to Tally › Settings"
            continue
        total = -sum((e["amount"] for e in entries), Decimal(0))
        if cn and inv.ref_invoice_no:
            add(c.name, total, bill_ref=inv.ref_invoice_no[:60], bill_type="Agst Ref")
        else:
            add(c.name, total, bill_ref=(inv.invoice_no or f"MA-S-{inv.id}")[:60])
        p.entries = entries
    return out


def voucher_xml(inv: SalesInvoice, p: Plan, party: str | None) -> str:
    d = inv.invoice_date.strftime("%Y%m%d")
    cn = (inv.doc_type or "invoice") == "credit_note"
    narr = " · ".join(filter(None, [f"Against invoice {inv.ref_invoice_no}" if cn and inv.ref_invoice_no else None,
                                    f"{'Proposal' if inv.source == 'proposal' else 'Order'} {inv.order_id}" if inv.order_id else None,
                                    ", ".join(x["description"] for x in inv.lines if x.get("description"))[:300] or None if inv.source == "proposal" else None, (inv.notes or "").strip()[:300] or None,
                                    f"My Accountant sales {inv.id}"]))
    x = (f'<VOUCHER REMOTEID="{remote_id(inv)}" VCHTYPE="{escape(p.vtype)}" ACTION="Create" OBJVIEW="Accounting Voucher View">'
         f"<DATE>{d}</DATE><EFFECTIVEDATE>{d}</EFFECTIVEDATE><VOUCHERTYPENAME>{escape(p.vtype)}</VOUCHERTYPENAME>"
         "<PERSISTEDVIEW>Accounting Voucher View</PERSISTEDVIEW>")
    if inv.invoice_no:
        x += f"<VOUCHERNUMBER>{escape(inv.invoice_no)}</VOUCHERNUMBER><REFERENCE>{escape(inv.invoice_no)}</REFERENCE>"
    if party:
        x += f"<PARTYLEDGERNAME>{escape(party)}</PARTYLEDGERNAME>"
    if inv.customer_gstin:
        x += f"<PARTYGSTIN>{escape(inv.customer_gstin)}</PARTYGSTIN>"
    x += f"<NARRATION>{escape(narr)}</NARRATION>"
    ents = sorted(p.entries, key=lambda e: 0 if e.get("bill_ref") else 1)  # party first
    return x + "".join(_entry(e) for e in ents) + "</VOUCHER>"


def party_of(db: Session, inv: SalesInvoice) -> str | None:
    c = db.get(Customer, inv.customer_id) if inv.customer_id else None
    return c.name if c else None
