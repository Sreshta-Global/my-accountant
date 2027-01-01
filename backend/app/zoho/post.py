"""Write approved work to Zoho Books, once.

Banking (session read from Zoho, so every line has its uncategorized transaction id):
  accepted match, credit -> invoices   categorize as a customer payment applied to those invoices
  accepted match, debit  -> bills      categorize as a vendor payment applied to those bills
  approved line, expense               categorize as an expense to the chosen account
  approved line, other income / transfer / drawings / contribution
                                       categorize as that transaction type against the chosen account
  tax payments and other journals stay on the Manual Journals sheet (Zoho can't categorize to a journal)
Bills:
  with a vendor     create the bill, then attach the file
  without a vendor  create the expense, then attach the file as its receipt

Every write is a ZohoPost row, committed as "posting" before the call. A unique index allows one
live row per (entity, action), so nothing is posted twice, even after a crash or a double click.
If Zoho gives no answer, the row stays "posting" and must be checked in Zoho before it is cleared.
"""

from __future__ import annotations

import re

import mimetypes
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import set_tenant
from app.core.storage import storage
from app.bills.extract import to_dec
from app.bills.service import buyer_state, gst_cost, gst_problems, line_account, reverse_charge
from app.export.zoho_banking import MODE
from app.export.zoho_bills import STATES
from app.models import (BankLine, BankMatch, BankOpenItem, BankSession, Bill, DepositAccount, LedgerAccount, TdsTax, Upload, User,
                        Vendor, ZohoPost)
from app.zoho.client import ZohoClient, ZohoError

CATEGORIZE = {  # category -> (Zoho transaction_type, money flows from the other account into the bank?)
    "other_income": ("other_income", True),
    "transfer_in": ("transfer_fund", True),
    "transfer_out": ("transfer_fund", False),
    "owner_contribution": ("owner_contribution", True),
    "owner_drawings": ("owner_drawings", False),
}


@dataclass
class Item:
    ref: str
    entity_type: str
    entity_id: int
    action: str
    label: str
    amount: Decimal
    path: str = ""
    body: dict = field(default_factory=dict)
    problem: str | None = None
    attach: tuple | None = None  # (path template with {id}, field name, upload id)
    done: dict | None = None  # an earlier post of the same thing
    last_error: str | None = None  # Zoho's answer the last time this was tried
    params: dict | None = None  # query parameters for the write (e.g. keep our own invoice number)
    extra: dict | None = None  # shown in the preview only

    def out(self) -> dict:
        return {"ref": self.ref, "entity_type": self.entity_type, "entity_id": self.entity_id, "action": self.action, "label": self.label,
                "amount": str(self.amount), "problem": self.problem, "posted": self.done, "attach": bool(self.attach),
                "last_error": self.last_error, **(self.extra or {})}


def _f(d: Decimal) -> float:
    return float(Decimal(d).quantize(Decimal("0.01")))


def _last_error(db: Session, etype: str, eid: int) -> str | None:
    p = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == etype, ZohoPost.entity_id == eid,
                                         ZohoPost.action.notin_(("attach", "open"))).order_by(ZohoPost.id.desc()).limit(1))
    return p.error if p and p.status == "failed" else None


def _existing(db: Session, etype: str, eid: int, action: str | None = None) -> dict | None:
    q = select(ZohoPost).where(ZohoPost.entity_type == etype, ZohoPost.entity_id == eid, ZohoPost.status.in_(("posting", "posted")))
    q = q.where(ZohoPost.action == action) if action else q.where(ZohoPost.action.notin_(("attach", "open")))
    p = db.scalar(q.limit(1))
    return {"status": p.status, "zoho_id": p.zoho_id, "at": p.created_at.isoformat()} if p else None


# ---- banking ---------------------------------------------------------------------------
def bank_plan(db: Session, s: BankSession) -> list[Item]:
    banks = {d.id: d for d in db.scalars(select(DepositAccount).where(DepositAccount.org_id == s.org_id))}
    lines = {l.id: l for l in db.scalars(select(BankLine).where(BankLine.session_id == s.id))}
    items = {i.id: i for i in db.scalars(select(BankOpenItem).where(BankOpenItem.session_id == s.id))}
    accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == s.org_id))}
    vendors = {v.name: v for v in db.scalars(select(Vendor).where(Vendor.org_id == s.org_id, Vendor.is_active))}
    out: list[Item] = []

    def bank_of(l):  # the line's own account in a session over every account, else the session's
        return banks.get(l.bank_account_id or s.bank_account_id)

    def no_bank(l):
        b = bank_of(l)
        return None if b and b.external_account_id else "The bank account has no Zoho id; run Sync from Zoho in Admin"
    from_file = None if s.source == "zoho" else "This session was read from a file; start it from Zoho to post directly, or use the sheets"
    if s.source == "zoho" and ((s.stats or {}).get("load") or {}).get("directions") != 2:
        from_file = "This session was loaded before a fix and has deposits and withdrawals swapped; start a new session from Zoho"
    matches = db.scalars(select(BankMatch).where(BankMatch.session_id == s.id, BankMatch.status.in_(("accepted", "posted")),
                                                 BankMatch.export_id.is_(None)).order_by(BankMatch.id)).all()
    in_match = set()
    for m in matches:
        in_match.update(m.line_ids)
        ls, its = [lines[i] for i in m.line_ids], [items[i] for i in m.item_ids]
        kind = "customerpayments" if m.kind == "INV" else "vendorpayments"
        it = Item(f"match:{m.id}", "bank_match", m.id, kind, f"{', '.join(i.number or '?' for i in its)} · {its[0].party if its else ''}",
                  sum((abs(l.amount) for l in ls), Decimal(0)))
        it.done = _existing(db, "bank_match", m.id)
        it.last_error = None if it.done else _last_error(db, "bank_match", m.id)
        it.problem = from_file or (no_bank(ls[0]) if ls else None)
        if not it.problem and len(ls) != 1:
            it.problem = "Several bank lines in one match can't be posted through Zoho; use the Payments sheet"
        elif not it.problem and (len({i.party_external_id for i in its}) != 1 or any(not i.external_id for i in its)):
            it.problem = "The documents belong to different parties"
        if not it.problem:
            l = ls[0]
            bank = bank_of(l)
            # a receipt short of the invoice by the customer's TDS: the TDS is recorded as tax deducted on the payment
            withheld = m.difference if m.pass_name == "tds" and m.kind == "INV" and len(its) == 1 and m.difference > 0 else Decimal(0)
            remaining, alloc = abs(l.amount) + withheld, []
            for k, i in enumerate(its):
                a = remaining if k == len(its) - 1 else min(i.amount, remaining)
                alloc.append((i, a))
                remaining -= a
            doc = "invoices" if m.kind == "INV" else "bills"
            body = {"amount": _f(abs(l.amount)), "date": l.date.isoformat(), "payment_mode": MODE.get(l.channel or "", "Bank Transfer"),
                    "reference_number": (l.party_ref or l.reference or "")[:50], "description": (l.narration or "")[:500],
                    doc: [{f"{doc[:-1]}_id": i.external_id, "amount_applied": _f(a)} for i, a in alloc if a > 0]}
            if withheld:
                body["tax_amount_withheld"] = _f(withheld)
                it.extra = {"tds_withheld": str(withheld)}
            if m.kind == "INV":
                body.update(customer_id=its[0].party_external_id, account_id=bank.external_account_id)
            else:
                body.update(vendor_id=its[0].party_external_id, paid_through_account_id=bank.external_account_id)
            it.path, it.body = f"/banktransactions/uncategorized/{l.external_id}/categorize/{kind}", body
        out.append(it)
    for l in sorted(lines.values(), key=lambda x: (x.date or 0, x.id)):
        if l.id in in_match or l.status not in ("approved", "posted") or l.export_id:
            continue
        acc = accounts.get(l.account_id)
        it = Item(f"line:{l.id}", "bank_line", l.id, l.category or "", f"{l.party or l.narration or ''}"[:80], abs(l.amount))
        it.done = _existing(db, "bank_line", l.id)
        it.last_error = None if it.done else _last_error(db, "bank_line", l.id)
        bank = bank_of(l)
        it.problem = from_file or no_bank(l) or (None if acc and acc.external_account_id else "The account has no Zoho id; run Sync from Zoho")
        base = {"date": l.date.isoformat() if l.date else None, "amount": _f(abs(l.amount)),
                "reference_number": (l.party_ref or l.reference or "")[:50], "description": (l.narration or "")[:500]}
        if it.problem:
            pass
        elif l.category == "expense":
            it.action = "expense"
            body = {**base, "account_id": acc.external_account_id, "paid_through_account_id": bank.external_account_id}
            v = vendors.get(l.contact or "")
            if v and v.external_contact_id:
                body["vendor_id"] = v.external_contact_id
            it.path, it.body = f"/banktransactions/uncategorized/{l.external_id}/categorize/expenses", body
        elif l.category in CATEGORIZE:
            ttype, inward = CATEGORIZE[l.category]
            it.action = ttype
            body = {**base, "transaction_type": ttype,
                    "from_account_id": acc.external_account_id if inward else bank.external_account_id,
                    "to_account_id": bank.external_account_id if inward else acc.external_account_id}
            it.path, it.body = f"/banktransactions/uncategorized/{l.external_id}/categorize", body
        else:
            it.problem = "Post this one with the Manual Journals sheet: Zoho can't categorize a bank line as a journal"
        out.append(it)
    return out


# ---- bills ------------------------------------------------------------------------------
def tax_ids(z: ZohoClient) -> dict:
    """{("intra"|"inter", rate): tax_id} from the org's Zoho taxes."""
    out = {}
    for t in z.get_all("/settings/taxes", "taxes"):
        try:
            rate = Decimal(str(t.get("tax_percentage"))).normalize()
        except Exception:  # noqa: BLE001
            continue
        kind = (t.get("tax_specific_type") or "").lower()
        if t.get("tax_type") == "tax_group":
            out.setdefault(("intra", rate), t["tax_id"])
        elif kind == "igst" or (t.get("tax_name") or "").upper().startswith("IGST"):
            out.setdefault(("inter", rate), t["tax_id"])
    return out


def bill_plan(db: Session, bills: list[Bill], taxes: dict | None) -> list[Item]:
    out = []
    org_id = bills[0].org_id if bills else None
    accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org_id))}
    vendors = {v.id: v for v in db.scalars(select(Vendor).where(Vendor.org_id == org_id))}
    deps = {d.id: d for d in db.scalars(select(DepositAccount).where(DepositAccount.org_id == org_id))}
    unreg = bool(bills) and gst_cost(db, bills[0])  # no GSTIN, no ITC: the GST is part of the cost
    tds = {t.id: t for t in db.scalars(select(TdsTax).where(TdsTax.org_id == org_id))}
    for b in bills:
        action = "bill" if b.vendor_id else "expense"
        v = vendors.get(b.vendor_id) if b.vendor_id else None
        it = Item(f"bill:{b.id}", "bill", b.id, action, f"{b.bill_no or b.filename} · {v.name if v else 'expense'}", b.total or Decimal(0))
        it.done = _existing(db, "bill", b.id)
        it.last_error = None if it.done else _last_error(db, "bill", b.id)
        accs = [accounts.get(line_account(b, ln)) for ln in b.lines or []] or [accounts.get(b.account_id)]
        acc = accs[0]
        t = tds.get(b.tds_tax_id) if b.tds_tax_id else None
        if b.status not in ("approved", "posted") or b.export_id:
            it.problem = "Approve it first" if b.status == "draft" else "Already in an import sheet"
        elif any(not a or not a.external_account_id for a in accs):
            it.problem = "The account has no Zoho id; run Sync from Zoho"
        elif b.tds_tax_id and not (t and t.external_id):
            it.problem = "The TDS has no Zoho id; run Sync from Zoho"
        elif v and not v.external_contact_id:
            it.problem = "The vendor has no Zoho id; run Sync from Zoho"
        elif not v and not (deps.get(b.paid_through_id) and deps[b.paid_through_id].external_account_id):
            it.problem = "Paid Through has no Zoho id; run Sync from Zoho"
        elif not it.done and not unreg and (gp := gst_problems(db, b)):
            it.problem = gp[0] + ". Send it back to review to fix"
        out.append(it)
        if it.problem:
            continue
        lines = []
        for k, (ln, la) in enumerate(zip(b.lines or [], accs)):
            rate = Decimal(str(ln.get("rate") or 0)).normalize()
            tid = None
            if rate and not unreg:
                tid = (taxes or {}).get(("inter" if b.inter_state else "intra", rate))
                if not tid:
                    it.problem = f"No Zoho tax found for {'IGST' if b.inter_state else 'GST'} {rate}% (Settings › Taxes)"
                    break
            what = f"Bill {b.bill_no}" if b.bill_no else (b.filename or "")
            desc = (ln.get("description") or "").strip() or f"{what} · {v.name if v else (b.supplier_name or '')}".strip(" ·")
            taxable, qty, unit = Decimal(ln["taxable"]), to_dec(ln.get("qty")), to_dec(ln.get("unit_rate"))
            if unreg:  # the line's GST (and the bill's cess, on the last line) is booked with the expense
                gst = (taxable * rate / 100).quantize(Decimal("0.01"))
                taxable += gst + ((b.cess or Decimal(0)) if k == len(b.lines) - 1 else Decimal(0))
                desc = f"{desc} (incl. GST {rate}%)" if rate else desc
            if unreg or not (qty and unit and abs(qty * unit - taxable) <= Decimal("0.05")):
                qty, unit = Decimal(1), taxable  # Zoho multiplies quantity by rate: keep the line's amount exact
            line = {"account_id": la.external_account_id, "description": desc[:2000], "rate": float(unit), "quantity": float(qty)}
            if qty == 1:
                line["quantity"] = 1
            if tid and reverse_charge(b):
                line["reverse_charge_tax_id"] = tid  # how Zoho keeps an RCM line: no tax charged, the GST self-assessed
            elif tid:
                line["tax_id"] = tid
            if ln.get("discount") and not unreg:
                line["discount"] = _f(Decimal(ln["discount"]))
            if ln.get("itc") and v:
                line["itc_eligibility"] = ln["itc"]
            if ln.get("hsn"):
                line["hsn_or_sac"] = str(ln["hsn"])
            lines.append(line)
        if it.problem:
            continue
        if v:
            it.path = "/bills"
            it.body = {"vendor_id": v.external_contact_id, "bill_number": b.bill_no, "date": b.bill_date.isoformat(),
                       "due_date": (b.due_date or b.bill_date).isoformat(), "is_inclusive_tax": False, "line_items": lines,
                       "adjustment": _f(b.adjustment or 0), "adjustment_description": "Round off", "notes": b.notes or ""}
            src, dst = STATES.get((b.vendor_gstin or "")[:2]), STATES.get(buyer_state(db, b) or "")
            if src:
                it.body["source_of_supply"] = src
            if dst:
                it.body["destination_of_supply"] = dst
            if reverse_charge(b):
                it.body["is_reverse_charge_applied"] = True
            if b.reference_no:
                it.body["reference_number"] = b.reference_no
            if b.location_id:
                it.body["location_id"] = b.location_id
            if any(ln.get("discount") for ln in b.lines or []):
                it.body["discount_type"] = "item_level"
            elif b.discount or b.discount_percent:
                it.body.update(discount_type="entity_level", is_discount_before_tax=b.discount_before_tax is not False,
                               discount=f"{format(Decimal(b.discount_percent).normalize(), 'f')}%" if b.discount_percent else _f(b.discount))
            if t:
                it.body["tds_tax_id"] = t.external_id  # Zoho works out the TDS on the bill and books it to its TDS account
            it.attach = ("/bills/{id}/attachment", "attachment", b.upload_id) if b.upload_id else None
        else:
            it.path = "/expenses"
            it.body = {"account_id": acc.external_account_id, "paid_through_account_id": deps[b.paid_through_id].external_account_id,
                       "date": b.bill_date.isoformat(), "amount": _f(b.total), "is_inclusive_tax": True,
                       "reference_number": b.bill_no or "", "description": (b.notes or b.supplier_name or b.filename or "")[:500]}
            if lines and lines[0].get("tax_id") and not unreg:
                it.body["tax_id"] = lines[0]["tax_id"]
            if b.vendor_gstin:
                it.body["gst_no"] = b.vendor_gstin
            if b.location_id:
                it.body["location_id"] = b.location_id
            it.attach = ("/expenses/{id}/receipt", "receipt", b.upload_id) if b.upload_id else None
    return out


# ---- sales invoices ----------------------------------------------------------------------
def _seller_problem(db: Session, inv) -> str | None:
    from app.sales.eco_service import seller_problem

    return seller_problem(db, inv)


def _location_problem(db: Session, inv) -> str | None:
    from app.sales.eco_service import location_problem

    return location_problem(db, inv)


def sales_location(db: Session, inv) -> str | None:
    """The Zoho location a sales document is posted under: the one tied to the GSTIN it was sold under."""
    from app.models import Org
    from app.sales.eco_service import location_of

    return location_of(db, db.get(Org, inv.org_id), (getattr(inv, "extracted", None) or {}).get("seller_gstin"))


def merchants(z: ZohoClient) -> list[dict]:
    """Zoho's e-commerce operators (Settings › E-commerce operators): one per marketplace and state, with its GSTIN."""
    return [{"id": str(m["merchant_id"]), "name": m.get("merchant_name") or "", "gstin": (m.get("gst_no") or "").strip().upper()}
            for m in z.get("/merchants").get("merchants") or []]


ECO_REQUIRED = ("amazon", "flipkart", "myntra", "meesho", "jiomart", "nykaa", "ajio", "snapdeal", "tata cliq", "firstcry")


def operator_for(db: Session, inv, ops: list[dict] | None) -> tuple[dict | None, str | None]:
    """(the e-commerce operator a marketplace document goes under, or why there is none). GSTR-1 reports supplies through
    an operator against its GSTIN in the seller's state, so: the operator GSTIN the report gives, else the operator named
    after the marketplace whose GSTIN is in the state the sale was made from."""
    if ops is None or getattr(inv, "source", None) != "eco":
        return None, None
    mp = (getattr(inv, "marketplace", None) or "").strip()
    key = re.sub(r"[^a-z]", "", mp.lower())
    ex = getattr(inv, "extracted", None) or {}
    from app.sales import eco_rules
    from app.sales.eco_service import settings

    chosen = eco_rules.channel(settings(db, inv.org_id), mp)["operators"] if getattr(inv, "org_id", None) else {}
    pick = chosen.get((ex.get("seller_gstin") or "").strip().upper()) or chosen.get("*")
    if pick:  # the company's own choice for this channel and GSTIN
        hit = [o for o in ops if o["id"] == pick or o["name"].strip().lower() == pick.lower()]
        return (hit[0], None) if hit else (None, f"Marketplace settings name e-commerce operator \"{pick}\" for {mp}, which Zoho "
                                                  "doesn't have (Settings › E-commerce operators)")
    given = (ex.get("eco_gstin") or "").strip().upper()
    if given:
        hit = [o for o in ops if o["gstin"] == given]
        if hit:
            return hit[0], None
        return None, (f"GSTR-1 needs the e-commerce operator: Zoho has none with {mp}'s GSTIN {given}. Add it in Zoho "
                      "(Settings › E-commerce operators) and post again")
    named = [o for o in ops if key and re.sub(r"[^a-z]", "", o["name"].lower()).startswith(key)]
    if not named and not any(mp.lower().startswith(w) for w in ECO_REQUIRED):
        return None, None  # direct sales, the website: no operator
    from app.models import Client

    c = db.get(Client, inv.client_id)
    seller = (ex.get("seller_gstin") or (c.gstin if c else "") or "").strip().upper()
    state = seller[:2]
    here = [o for o in named if o["gstin"][:2] == state]
    if len(here) == 1:
        return here[0], None
    if len(here) > 1:
        return None, f"Zoho has {len(here)} {mp} operators for state {state} ({', '.join(o['name'] for o in here)}): keep one"
    return None, (f"GSTR-1 needs the e-commerce operator: Zoho has no {mp} operator with a GSTIN for state {state or '?'}"
                  f"{' (it has ' + ', '.join(o['name'] for o in named) + ')' if named else ''}. Add {mp}'s GSTIN for that state "
                  "in Zoho (Settings › E-commerce operators) and post again")


def _eco_holds(db: Session, inv) -> list[str]:
    from app.sales.eco_service import hsn_problem, zoho_problems

    from app.sales.eco_service import rule_problems

    out = zoho_problems(inv)
    if hp := hsn_problem(db, inv):
        out.append(hp)
    return out + rule_problems(db, inv)


def _eco_hsn_one(db: Session, inv, code: str) -> str:
    from app.sales.eco_service import settings

    return settings(db, inv.org_id)["hsn_map"].get(code, code)


def _eco_hsn(db: Session, inv) -> list[str]:
    from app.sales.eco_service import hsn_codes

    return hsn_codes(db, inv)


def _gross_lines(inv) -> list[Decimal]:
    """Each line's tax-inclusive amount; the last line takes the rounding, so they add up to the report's total exactly."""
    out = []
    for ln in inv.lines or []:
        r = Decimal(str(ln.get("rate") or 0))
        out.append(Decimal(str(ln["gross"])) if ln.get("gross") else (Decimal(str(ln["taxable"])) * (1 + r / 100)).quantize(Decimal("0.01")))
    if out and inv.total is not None:
        out[-1] += Decimal(inv.total) - sum(out)
    return out


def original_states(db: Session, z: ZohoClient, invs: list) -> None:
    """Look up in Zoho the place of supply of the original invoices that marketplace credit notes reduce, where not known yet."""
    for inv in invs:
        o = (inv.extracted or {}).get("original_zoho") or {}
        if (inv.doc_type == "credit_note" and inv.source == "eco" and inv.status == "approved" and o.get("invoice_id")
                and not o.get("place_of_supply")):
            try:
                pos = (z.get(f"/invoices/{o['invoice_id']}").get("invoice") or {}).get("place_of_supply")
            except ZohoError:
                continue
            if pos:
                inv.extracted = {**inv.extracted, "original_zoho": {**o, "place_of_supply": pos}}


def credit_notes_in_zoho(z: ZohoClient, items: list[Item]) -> None:
    """Just before posting: a marketplace credit note whose reference ("Amazon BLR8-C-47") Zoho already has is not posted
    again (another upload of the same report may have posted it)."""
    for it in items:
        ref = (it.body or {}).get("reference_number") if it.action == "creditnote" else None
        if it.problem or it.done or not ref or "creditnote_number" in it.body:
            continue
        try:
            hits = [h for h in z.get("/creditnotes", reference_number=ref).get("creditnotes") or []
                    if (h.get("reference_number") or "").strip() == ref and str(h.get("status") or "").lower() != "void"]
        except ZohoError:
            continue
        if hits:
            it.problem = f"Already in Zoho as credit note {hits[0].get('creditnote_number')} ({ref})"


def _align_cn(db: Session, inv) -> None:
    """A marketplace credit note goes in with its original invoice's place of supply (Zoho refuses it otherwise)."""
    from app.models import SalesInvoice
    from app.sales.eco_service import ZOHO_TO_GST, align_to_original

    ex = inv.extracted or {}
    z = ex.get("pos_mismatch", {}).get("zoho") or (ex.get("original_zoho") or {}).get("place_of_supply")
    if z:
        align_to_original(db, inv, ZOHO_TO_GST.get(z), (ex.get("original_zoho") or {}).get("invoice_number") or inv.ref_invoice_no)
        return
    if inv.ref_invoice_no:
        o = db.scalar(select(SalesInvoice).where(SalesInvoice.org_id == inv.org_id, SalesInvoice.invoice_no == inv.ref_invoice_no,
                                                 SalesInvoice.doc_type == "invoice", SalesInvoice.status.in_(("approved", "posted")))
                      .order_by(SalesInvoice.id.desc()).limit(1))
        if o is not None:
            align_to_original(db, inv, o.place_of_supply, o.invoice_no)


def _original_zoho_id(db: Session, inv) -> str | None:
    """The Zoho id of the invoice a credit note reduces: found in Zoho when the batch was read, or posted from here since."""
    from app.models import SalesInvoice

    ex = getattr(inv, "extracted", None) or {}
    if (ex.get("original_zoho") or {}).get("invoice_id"):
        return ex["original_zoho"]["invoice_id"]
    if not inv.ref_invoice_no:
        return None
    for o in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == inv.org_id, SalesInvoice.invoice_no == inv.ref_invoice_no,
                                                   SalesInvoice.doc_type == "invoice")):
        if (o.extracted or {}).get("in_zoho", {}).get("invoice_id"):
            return o.extracted["in_zoho"]["invoice_id"]
        p = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "sales_invoice", ZohoPost.entity_id == o.id,
                                             ZohoPost.action == "invoice", ZohoPost.status == "posted").order_by(ZohoPost.id.desc()).limit(1))
        if p and p.zoho_id:
            return p.zoho_id
    return None


OPEN_PATHS = {"invoice": "/invoices/{id}/status/sent", "creditnote": "/creditnotes/{id}/status/open"}


def mark_open(db: Session, z: ZohoClient, posts: list, *, user: User, client_id: int, org_id: int, firm_id: int,
              platform: bool) -> list[dict]:
    """Zoho keeps an invoice or credit note made through the API as a draft: mark each posted one sent / open, once
    (a ZohoPost "open" row per document)."""
    out = []
    for p in posts:
        path = OPEN_PATHS.get(p.action)
        if not path or not p.zoho_id or _existing(db, p.entity_type, p.entity_id, "open"):
            continue
        it = Item(f"open:{p.entity_id}", p.entity_type, p.entity_id, "open", (p.response or {}).get("number") or p.zoho_id,
                  Decimal(0), path=path.format(id=p.zoho_id))
        rec = ZohoPost(firm_id=firm_id, client_id=client_id, org_id=org_id, entity_type=p.entity_type, entity_id=p.entity_id,
                       action="open", request={"path": it.path}, status="posting", posted_by=user.id)
        db.add(rec)
        try:
            _commit(db, firm_id, platform)
        except IntegrityError:
            db.rollback()
            set_tenant(db, firm_id, platform)
            continue
        try:
            d = z.post(it.path, {})
            rec.status, rec.zoho_id, rec.response = "posted", p.zoho_id, {"message": d.get("message")}
            out.append({"number": it.label, "result": "sent"})
        except ZohoError as e:
            msg = str(e)
            kind = "invoice" if p.action == "invoice" else "creditnote"
            try:  # a credit note applied in full is already closed: then there is nothing to do
                now = (z.get(path.format(id=p.zoho_id).rsplit("/status", 1)[0]).get(kind) or {}).get("status")
            except ZohoError:
                now = None
            if now and str(now).lower() != "draft":
                rec.status, rec.zoho_id, rec.response = "posted", p.zoho_id, {"message": f"Already {now} in Zoho"}
                out.append({"number": it.label, "result": "sent", "message": f"Already {now}"})
            else:
                rec.status, rec.error = "failed", msg[:2000]
                out.append({"number": it.label, "result": "failed", "message": msg[:200]})
        _commit(db, firm_id, platform)
    return out


def zoho_items(z: ZohoClient) -> list[dict]:
    """Zoho's active sales items: [{id, name, sku}]."""
    out = []
    for r in z.get_all("/items", "items"):
        if str(r.get("status") or "active").lower() == "active":
            out.append({"id": str(r.get("item_id")), "name": (r.get("name") or "").strip(), "sku": (r.get("sku") or "").strip()})
    return out


def item_for(db: Session, inv, ln: dict, zitems: list[dict], acc) -> tuple[dict | None, str | None]:
    """The Zoho item of a marketplace line: the SKU's mapping in Marketplace settings, else the Zoho item with that SKU
    or that name, else the default item (Marketplace settings; or the item named like the income account, "Sales")."""
    from app.sales.eco_service import settings

    cfg = settings(db, inv.org_id)
    by_id = {x["id"]: x for x in zitems}
    by_name = {x["name"].lower(): x for x in zitems if x["name"]}
    by_sku = {x["sku"].lower(): x for x in zitems if x["sku"]}

    def find(key: str | None) -> dict | None:
        k = (key or "").strip()
        return by_id.get(k) or by_name.get(k.lower()) if k else None

    sku, name = ln.get("sku"), ln.get("name")
    if ln.get("item") and (hit := find(ln["item"])):  # the product master's item
        return hit, None
    if ln.get("item"):
        return None, f"The product master maps {sku or name} to Zoho item \"{ln['item']}\", which Zoho doesn't have: fix the name"
    if sku and (hit := find((cfg.get("item_map") or {}).get(sku))):
        return hit, None
    if sku and (hit := by_sku.get(sku.lower()) or by_name.get(sku.lower())):
        return hit, None
    if name and (hit := by_name.get(name.lower())):
        return hit, None
    if hit := find(cfg.get("default_item")) if cfg.get("default_item") else (find(acc.name) if acc else None):
        return {**hit, "_default": True}, None  # the SKU isn't mapped: posted with the default item, listed as a warning
    want = cfg.get("default_item") or (acc.name if acc else "")
    return None, (f"No Zoho item for SKU {sku or '(none)'} and no item named \"{want}\" in Zoho: map the SKU or pick a default item "
                  f"in Sales › Marketplace settings › Items")


def invoice_plan(db: Session, invs: list, taxes: dict | None, ops: list[dict] | None = None,
                 zitems: list[dict] | None = None) -> list[Item]:
    """Approved sales invoices -> Zoho invoices, keeping our own invoice numbers. No files are attached.
    ops: Zoho's e-commerce operators, zitems: Zoho's items, for marketplace documents (None: not looked up)."""
    from app.models import Customer
    from app.sales.service import gst_problems as sales_gst_problems

    out = []
    org_id = invs[0].org_id if invs else None
    accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org_id))}
    customers = {c.id: c for c in db.scalars(select(Customer).where(Customer.org_id == org_id))}
    for inv in invs:
        c = customers.get(inv.customer_id)
        doc = getattr(inv, "doc_type", None) or "invoice"
        if doc == "credit_note" and inv.source == "eco" and inv.status == "approved" and not _existing(db, "sales_invoice", inv.id):
            _align_cn(db, inv)
        what = {"credit_note": "Credit note ", "debit_note": "Debit note "}.get(doc, "")
        it = Item(f"invoice:{inv.id}", "sales_invoice", inv.id, "creditnote" if doc == "credit_note" else "invoice",
                  f"{what}{inv.invoice_no or inv.filename} · {c.name if c else '?'}", inv.total or Decimal(0))
        it.done = _existing(db, "sales_invoice", inv.id)
        it.last_error = None if it.done else _last_error(db, "sales_invoice", inv.id)
        it.extra = {"source": (inv.extracted or {}).get("from_rows") or inv.filename}
        acc = accounts.get(inv.account_id)
        if inv.status not in ("approved", "posted"):
            it.problem = "Approve it first"
        elif doc == "debit_note" and not (inv.extracted or {}).get("post_dn"):
            it.problem = "Debit notes aren't posted from here; enter it in Zoho"
        elif inv.source == "eco" and (sp := _seller_problem(db, inv)):
            it.problem = sp
        elif not it.done and (lp := _location_problem(db, inv)):
            it.problem = lp
        elif not c or not c.external_contact_id:
            it.problem = "The customer has no Zoho id; run Sync from Zoho"
        elif not acc or not acc.external_account_id:
            it.problem = "The account has no Zoho id; run Sync from Zoho"
        elif not STATES.get(inv.place_of_supply or ""):
            it.problem = "Pick the place of supply"
        elif not it.done and (op := operator_for(db, inv, ops))[1]:
            it.problem = op[1]
        elif not it.done and inv.source == "eco" and (hp := _eco_holds(db, inv)):
            it.problem = hp[0]
        elif not it.done and (gp := sales_gst_problems(db, inv)):
            it.problem = gp[0] + ". Send it back to review to fix"
        out.append(it)
        if it.problem:
            continue
        eco = inv.source == "eco"
        incl = eco and (inv.extracted or {}).get("inclusive", True) is not False  # a channel set to prices without GST: taxable value as rate
        codes = _eco_hsn(db, inv) if eco else [x for x in ((inv.extracted or {}).get("hsn") or []) if isinstance(x, str)]
        gross = _gross_lines(inv) if eco else None
        lines = []
        for li, ln in enumerate(inv.lines or []):
            rate = Decimal(str(ln.get("rate") or 0)).normalize()
            tid = None
            if rate:
                tid = (taxes or {}).get(("inter" if inv.inter_state else "intra", rate))
                if not tid:
                    it.problem = f"No Zoho tax found for {'IGST' if inv.inter_state else 'GST'} {rate}% (Settings › Taxes)"
                    break
            line = {"account_id": acc.external_account_id, "name": f"{what or 'Invoice '}{inv.invoice_no}"[:100],
                    "description": f"{acc.name} · {inv.customer_name or c.name}"[:200],
                    "rate": float(gross[li]) if incl else float(Decimal(ln["taxable"])), "quantity": 1}
            if tid:
                line["tax_id"] = tid
            if eco and zitems is not None:
                zi, ip = item_for(db, inv, ln, zitems, acc)
                if ip:
                    it.problem = ip
                    break
                line["item_id"] = zi["id"]
                if zi.get("_default") and ln.get("sku"):
                    it.extra = {**(it.extra or {}), "unmapped_skus": sorted({*(it.extra or {}).get("unmapped_skus", []), ln["sku"]})}
                line.pop("name")
                line["description"] = (ln.get("name") or ln.get("sku") or line["description"])[:2000]
            if eco and ln.get("hsn"):
                line["hsn_or_sac"] = _eco_hsn_one(db, inv, ln["hsn"])
            elif inv.source == "proposal":
                line["name"] = (ln.get("description") or line["name"])[:100]
                line["description"] = (ln.get("description") or "") if len(ln.get("description") or "") > 100 else f"Proposal {inv.order_id}"
                if ln.get("hsn"):
                    line["hsn_or_sac"] = ln["hsn"]
            elif len(codes) == 1:
                line["hsn_or_sac"] = codes[0]
            lines.append(line)
        if it.problem:
            continue
        it.params = {"ignore_auto_number_generation": "true"}
        it.body = {"customer_id": c.external_contact_id, "date": inv.invoice_date.isoformat(),
                   "place_of_supply": STATES[inv.place_of_supply], "is_inclusive_tax": False, "line_items": lines,
                   "adjustment": _f(inv.adjustment or 0), "adjustment_description": "Round off", "notes": inv.notes or ""}
        if incl:  # the report's invoice value as the tax-inclusive rate, so Zoho's total is the report's total
            it.body.update(is_inclusive_tax=True, adjustment=0)
            it.body.pop("adjustment_description")
        loc = sales_location(db, inv)
        if loc:
            it.body["location_id"] = loc
        operator, _ = operator_for(db, inv, ops)
        if operator:  # the supply is through this e-commerce operator (GSTR-1 table 14)
            it.body["merchant_id"] = operator["id"]
            it.extra = {**(it.extra or {}), "operator": f"{operator['name']} · {operator['gstin']}"}
        if doc == "credit_note":
            it.path = "/creditnotes"
            if inv.ref_invoice_no:
                it.body["notes"] = (f"Against invoice {inv.ref_invoice_no}. " + (inv.notes or "")).strip()
            if eco:
                # Zoho numbers it; the marketplace's own number is the reference ("Amazon BLR8-C-47"), and it is made
                # against the original invoice so Zoho applies it there
                from app.sales.eco_service import cn_reference

                it.params = {}
                it.body["reference_number"] = cn_reference(inv.marketplace, inv.invoice_no)
                orig = _original_zoho_id(db, inv)
                if inv.ref_invoice_no and not orig:
                    it.problem = f"The original invoice {inv.ref_invoice_no} isn't in Zoho yet: post it first"
                elif orig:
                    it.params["invoice_id"] = orig
                    it.extra = {**(it.extra or {}), "against": inv.ref_invoice_no}
            else:
                it.body["creditnote_number"] = inv.invoice_no
                it.body["reference_number"] = (getattr(inv, "ref_invoice_no", None) or "")[:50]
            continue
        it.path = "/invoices"
        if inv.invoice_no or inv.source != "proposal":
            it.body["invoice_number"] = inv.invoice_no
        else:
            it.params = {}  # Zoho gives the next number of its own series
        if doc == "debit_note":
            it.body["notes"] = (f"Debit note reversing credit note {(inv.extracted or {}).get('reverses') or ''}. " + (inv.notes or "")).strip()
        if getattr(inv, "order_id", None):
            it.body["reference_number"] = inv.order_id[:50]
        if inv.due_date:
            it.body["due_date"] = inv.due_date.isoformat()
        if (inv.extracted or {}).get("reverse_charge"):
            it.body["is_reverse_charge_applied"] = True
    return out


# ---- executing -------------------------------------------------------------------------
def plain_error(msg: str, it) -> str:
    """Zoho's refusals that need a word of explanation."""
    low = msg.lower()
    if "already been created for this vendor" in low or ("already exists" in low and "bill" in low):
        return ("Zoho already has a bill with this number for this vendor (entered there directly, or posted before). "
                "Set this bill aside, or if it is a different bill, correct its number. Zoho said: " + msg)
    if "invoice number already exists" in low or ("already exists" in low and "invoice" in low):
        return "Zoho already has an invoice with this number. Set it aside, or correct the number. Zoho said: " + msg
    return msg


def _zoho_id(d: dict) -> str | None:
    for k, idk in (("customerpayment", "payment_id"), ("payment", "payment_id"), ("vendorcredit", "vendor_credit_id"), ("vendorpayment", "payment_id"), ("expense", "expense_id"),
                   ("bill", "bill_id"), ("banktransaction", "transaction_id"), ("contact", "contact_id"), ("invoice", "invoice_id"),
                   ("creditnote", "creditnote_id"), ("journal", "journal_id")):
        if isinstance(d.get(k), dict) and d[k].get(idk):
            return str(d[k][idk])
    return None


def take_numbers(db: Session, items: list[Item]) -> None:
    """The numbers that Zoho gave to invoices sent without one."""
    from app.models import SalesInvoice

    for it in items:
        inv = db.get(SalesInvoice, it.entity_id)
        if inv.status == "posted" and not inv.invoice_no:
            rec = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == it.entity_type, ZohoPost.entity_id == inv.id, ZohoPost.action == it.action, ZohoPost.status == "posted"))
            inv.invoice_no = rec and (rec.response or {}).get("number")
    db.flush()


def _commit(db: Session, firm_id: int, platform: bool) -> None:
    db.commit()
    set_tenant(db, firm_id, platform)


def execute(db: Session, z: ZohoClient, items: list[Item], *, user: User, client_id: int, org_id: int, firm_id: int,
            platform: bool, on_posted) -> list[dict]:
    """Post the given items one by one. on_posted(item, zoho_id) marks the app's own row."""
    results = []
    for it in items:
        if it.problem or it.done:
            results.append({**it.out(), "result": "skipped", "message": it.problem or "Already posted"})
            continue
        rec = ZohoPost(firm_id=firm_id, client_id=client_id, org_id=org_id, entity_type=it.entity_type, entity_id=it.entity_id,
                       action=it.action, request={"path": it.path, "body": it.body,
                                                  **({"source": it.extra["source"]} if (it.extra or {}).get("source") else {})},
                       status="posting", posted_by=user.id)
        db.add(rec)
        try:
            _commit(db, firm_id, platform)
        except IntegrityError:  # someone else is posting it right now
            db.rollback()
            set_tenant(db, firm_id, platform)
            results.append({**it.out(), "result": "skipped", "message": "Already being posted"})
            continue
        try:
            d = z.post(it.path, it.body, params=it.params) if it.params else z.post(it.path, it.body)
        except ZohoError as e:
            e = ZohoError(plain_error(str(e), it), e.status, e.code)
            rec.status, rec.error = "failed", str(e)[:2000]
            audit(db, user, "zoho.post_failed", it.entity_type, it.entity_id, client_id=client_id, org_id=org_id,
                  after={"action": it.action, "error": rec.error})
            _commit(db, firm_id, platform)
            results.append({**it.out(), "result": "failed", "message": str(e)})
            continue
        except httpx.HTTPError as e:  # no answer: Zoho may or may not have it
            rec.error = f"No answer from Zoho ({type(e).__name__}). Check in Zoho before posting again."
            _commit(db, firm_id, platform)
            results.append({**it.out(), "result": "unknown", "message": rec.error})
            continue
        rec.status, rec.zoho_id = "posted", _zoho_id(d)
        doc = next((d[k] for k in ("invoice", "creditnote", "bill", "customerpayment", "vendorpayment", "journal") if isinstance(d.get(k), dict)), {})
        rec.response = {"message": d.get("message"), "zoho_id": rec.zoho_id, "total": doc.get("total"),
                        "number": doc.get("invoice_number") or doc.get("creditnote_number") or doc.get("bill_number")}
        on_posted(it, rec.zoho_id)
        audit(db, user, "zoho.post", it.entity_type, it.entity_id, client_id=client_id, org_id=org_id,
              after={"action": it.action, "zoho_id": rec.zoho_id, **({"amount": it.amount} if it.entity_type != "pay_month" else {})})  # salaries are private
        _commit(db, firm_id, platform)
        res = {**it.out(), "result": "posted", "zoho_id": rec.zoho_id, "message": d.get("message")}
        if it.attach and rec.zoho_id:
            res["attachment"] = _attach(db, z, it, rec.zoho_id, user=user, client_id=client_id, org_id=org_id, firm_id=firm_id, platform=platform)
        results.append(res)
    return results


def _attach(db, z, it: Item, zoho_id: str, *, user, client_id, org_id, firm_id, platform) -> str:
    tmpl, fld, upload_id = it.attach
    up = db.get(Upload, upload_id)
    rec = ZohoPost(firm_id=firm_id, client_id=client_id, org_id=org_id, entity_type=it.entity_type, entity_id=it.entity_id,
                   action="attach", request={"path": tmpl.format(id=zoho_id), "file": up.filename}, status="posting", posted_by=user.id)
    db.add(rec)
    _commit(db, firm_id, platform)
    mime = mimetypes.guess_type(up.filename)[0] or "application/octet-stream"
    try:
        z.post(tmpl.format(id=zoho_id), files={fld: (Path(up.filename).name, storage.path(up.storage_key).read_bytes(), mime)})
        rec.status, rec.zoho_id = "posted", zoho_id
        msg = "attached"
    except (ZohoError, httpx.HTTPError) as e:
        rec.status, rec.error = "failed", str(e)[:2000]
        msg = f"entry created, but the file was not attached: {e}"
    _commit(db, firm_id, platform)
    return msg


# ---- reconciliation (billing sheet / statements) -----------------------------------------
def reco_plan(db: Session, s, matches: list, deposits: dict, z: ZohoClient | None) -> list[Item]:
    """Customer payments for accepted reco matches, checked against Zoho's open invoices right now.

    Each invoice takes at most its live balance across all modes; the rest of a receipt stays on the payment
    as the customer's advance. A receipt whose invoice is not open in Zoho (paid, void, or another number)
    is held back, because posting it would pay the invoice twice.
    """
    from app.export import zoho_payments
    from app.zoho.sync import _open_docs

    live: dict[str, dict] = {}
    if z is not None:
        for r in _open_docs(z, "/invoices", "invoices", ["Status.Unpaid", "Status.PartiallyPaid", "Status.OverDue"]):
            if r.get("invoice_number"):
                live[r["invoice_number"]] = r
    balances = {k: Decimal(str(v.get("balance") or 0)).quantize(Decimal("0.01")) for k, v in live.items()}
    pays, problems = zoho_payments.build_payments(s, matches, (s.rules_snapshot or {}).get("export"), deposits=deposits,
                                                  balances=balances)
    bad = {p.match_id: p.message for p in problems}
    accounts = {d.id: d for d in db.scalars(select(DepositAccount).where(DepositAccount.org_id == s.org_id))}
    out: list[Item] = []
    for m in matches:
        if m.id in bad:
            it = Item(f"reco:{m.id}", "reco_match", m.id, "customerpayment", f"Match {m.id}", Decimal(0))
            it.problem = bad[m.id]
            out.append(it)
    for p in pays:
        label = f"{p.invoice or 'advance'} · {p.customer} · {p.mode}"
        it = Item(f"reco:{p.match_id}:{p.key}", "reco_match", p.match_id, f"customerpayment:{p.key}", label, p.amount)
        prev = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "reco_match", ZohoPost.entity_id == p.match_id,
                                                ZohoPost.action == it.action, ZohoPost.status.in_(("posting", "posted"))))
        it.done = {"status": prev.status, "zoho_id": prev.zoho_id, "at": prev.created_at.isoformat()} if prev else None
        if not it.done:
            last = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "reco_match", ZohoPost.entity_id == p.match_id,
                                                    ZohoPost.action == it.action).order_by(ZohoPost.id.desc()).limit(1))
            it.last_error = last.error if last and last.status == "failed" else None
        dep = accounts.get(p.deposit_account_id)
        inv = live.get(p.invoice)
        if z is None:
            it.problem = "Not connected to Zoho for this company"
        elif not dep or not dep.external_account_id:
            it.problem = f"{p.deposit_to} has no Zoho id; run Sync from Zoho in Admin"
        elif inv is None:
            it.problem = f"{p.invoice or 'The invoice'} is not open in Zoho (already paid, void, or numbered differently); check it there"
        else:
            body = {"customer_id": str(inv.get("customer_id")), "payment_mode": p.mode, "amount": _f(p.amount),
                    "date": p.date.isoformat() if p.date else None, "reference_number": (p.reference or "")[:50],
                    "description": p.description[:500], "account_id": dep.external_account_id,
                    "invoices": [{"invoice_id": str(live[n]["invoice_id"]), "amount_applied": _f(a)} for n, a in p.applications if n in live]}
            it.path, it.body = "/customerpayments", body
            if p.advance > 0:
                it.label += f" (advance {_f(p.advance):,.2f})"
        it.extra = {"advance": str(p.advance), "applied": [[n, str(a)] for n, a in p.applications], "deposit_to": p.deposit_to,
                    "date": p.date.isoformat() if p.date else None, "invoice": p.invoice, "customer": p.customer, "mode": p.mode}
        out.append(it)
    return out
