"""An invoice from an accepted proposal. It becomes a sales invoice of the firm's own books, checked, approved and posted to
Zoho or Tally from the Sales screens like every other one."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.gstr2b import clean_gstin
from app.export.zoho_bills import STATES
from app.models import Client, Customer, Org, Proposal, ProposalEntity, ProposalVersion, SalesBatch, SalesInvoice, User
from app.portal.view import today
from app.proposals import content as ct
from app.registration.form import STATES as STATE_NAMES
from app.sales import service as sales
from app.sales.eco_read import state_code
from app.zoho.connection import conn_for

SOURCE = "proposal"
# the first code offered; the one used last for the same service comes before it
SAC = ((r"audit", "998221"), (r"payroll", "998223"), (r"account|book.?keep", "998222"), (r"income.?tax|itr|gst|tds", "998231"))
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class LineIn(BaseModel):
    key: str = Field(max_length=80)
    name: ct.Line
    sac: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([0-9]{4}|[0-9]{6}|[0-9]{8})?$")] = ""
    amount: ct.Money


class InvoiceIn(BaseModel):
    org_id: int
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    gstin: Text = ""
    place: str = Field("", max_length=2)
    date: date
    due: date | None = None
    number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=16)] = ""  # rule 46: at most 16 characters
    lines: list[LineIn] = Field(max_length=60)
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


def _accepted(db: Session, p: Proposal) -> ct.Data:
    """What the client accepted, not a change made after it was sent."""
    v = db.scalar(select(ProposalVersion).where(ProposalVersion.proposal_id == p.id, ProposalVersion.version == p.answer["version"]))
    return ct.Data(**(v.data if v else p.data))


def _made(db: Session, p: Proposal) -> list[SalesInvoice]:
    return [x for x in db.scalars(select(SalesInvoice).where(SalesInvoice.firm_id == p.firm_id, SalesInvoice.source == SOURCE, SalesInvoice.order_id == p.number).order_by(SalesInvoice.id))
            if (x.extracted or {}).get("proposal") == p.id]


def _connected(db: Session, o: Org) -> bool:
    return bool(o.tally_company) if o.provider == "tally" else conn_for(db, o.id) is not None


def _same(a: str, b: str) -> bool:
    flat = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())  # noqa: E731
    return flat(a) == flat(b)


def books(db: Session, firm_id: int) -> list[tuple[Org, Client]]:
    rows = db.execute(select(Org, Client).join(Client, Client.id == Org.client_id).where(Org.firm_id == firm_id).order_by(Client.name, Org.id)).all()
    return [(o, c) for o, c in rows if _connected(db, o)]


def _next_number(db: Session, org: Org) -> str:
    """One after the last number given from a proposal."""
    last = db.scalar(select(SalesInvoice.invoice_no).where(SalesInvoice.org_id == org.id, SalesInvoice.source == SOURCE, SalesInvoice.invoice_no.is_not(None), SalesInvoice.status != "skipped").order_by(SalesInvoice.id.desc()).limit(1))
    m = re.search(r"^(.*?)([0-9]+)$", last or "")
    return f"{m[1]}{int(m[2]) + 1:0{len(m[2])}d}" if m else ""


def _customer(db: Session, p: Proposal, org: Org | None) -> dict:
    """The client as it stands in the books, else in this app's own list."""
    name = (p.tracker or {}).get("client_name") or p.data["client"]["name"]
    gstin = None
    if org:
        probe = SalesInvoice(org_id=org.id, customer_name=name)
        customers = list(db.scalars(select(Customer).where(Customer.org_id == org.id)))
        hit = sales.suggest_customer(probe, customers, None)
        c = next((x for x in customers if hit and hit["score"] >= 80 and x.id == hit["id"]), None)
        if c:
            return {"name": c.name, "gstin": c.gstin or "", "place": c.gstin[:2] if c.gstin else state_code(c.place) or "", "found": True}
    for c in db.scalars(select(Client).where(Client.firm_id == p.firm_id)):
        if _same(c.name, name):
            gstin = clean_gstin(c.gstin)
    return {"name": name, "gstin": gstin or "", "place": gstin[:2] if gstin else "", "found": False}


def start(db: Session, p: Proposal, e: ProposalEntity, org_id: int | None) -> dict:
    if p.status != "accepted":
        raise HTTPException(409, "An invoice can be made once the client has accepted")
    d, c = _accepted(db, p), ct.Choice(**p.answer["choice"])
    all_books = books(db, p.firm_id)
    ids = {o.id for o, _ in all_books}
    chosen = next((x for x in (org_id, e.details.get("books_org"), next((o.id for o, cl in all_books if _same(cl.name, e.name)), None)) if x in ids), None)
    org = db.get(Org, chosen) if chosen else None
    made = _made(db, p)
    done: dict[str, Decimal] = {}
    for x in made:
        if x.status != "skipped":
            for ln in x.lines or []:
                done[ln.get("key") or ""] = done.get(ln.get("key") or "", Decimal(0)) + Decimal(ln["taxable"])
    fees = ct.fees(d, c)
    # an advance of a fixed amount belongs to no service: it is taken off the fees in their order, the one-time ones first
    rest = done.get("advance", Decimal(0))
    for x in sorted(fees, key=lambda x: x["per"] != "once"):
        part = min(rest, max(Decimal(0), Decimal(x["fee"]) - done.get(x["key"], Decimal(0))))
        rest -= part
        done[x["key"]] = done.get(x["key"], Decimal(0)) + part
    used: dict[str, str] = {}
    if org:
        for x in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == org.id, SalesInvoice.source == SOURCE).order_by(SalesInvoice.id.desc()).limit(200)):
            for ln in x.lines or []:
                if ln.get("hsn"):
                    used.setdefault(ln.get("key") or "", ln["hsn"])
    t = ct.totals(d, c)
    lines = [{**x, "invoiced": str(done.get(x["key"], Decimal(0))), "sac": used.get(x["key"]) or next((s for r, s in SAC if re.search(r, x["name"], re.I)), "998224")} for x in fees]
    return {"number": p.number, "firm": e.name, "gst_rate": str(d.gst_rate.normalize()), "advance": str(t["advance"]), "advance_kind": d.advance, "advance_sac": used.get("advance") or "998224", "lines": lines,
            "books": [{"org_id": o.id, "client_id": cl.id, "name": cl.name, "provider": o.provider, "state": cl.gstin[:2] if cl.gstin else None} for o, cl in all_books], "org_id": chosen,
            "customer": _customer(db, p, org), "next": _next_number(db, org) if org and org.provider == "tally" else "", "states": [{"code": state_code(n), "name": n} for n in STATE_NAMES] + [{"code": "97", "name": "Other Territory"}], "today": today().isoformat(),
            "invoices": [{"id": x.id, "batch_id": x.batch_id, "client_id": x.client_id, "org_id": x.org_id, "number": x.invoice_no, "date": x.invoice_date and x.invoice_date.isoformat(), "total": str(x.total),
                          "status": x.status, "provider": db.get(Org, x.org_id).provider} for x in made]}


def make(db: Session, p: Proposal, e: ProposalEntity, body: InvoiceIn, user: User) -> SalesInvoice:
    if p.status != "accepted":
        raise HTTPException(409, "An invoice can be made once the client has accepted")
    hit = next(((o, c) for o, c in books(db, p.firm_id) if o.id == body.org_id), None)
    if hit is None:
        raise HTTPException(422, "Choose the books this invoice goes to")
    org, client = hit
    d = _accepted(db, p)
    lines = [x for x in body.lines if x.amount]
    if not lines:
        raise HTTPException(422, "Fill the amount of at least one line")
    gstin = clean_gstin(body.gstin)
    if body.gstin and not gstin:
        raise HTTPException(422, "Check the GSTIN: it has 15 characters")
    if body.place not in STATES:
        raise HTTPException(422, "Choose the place of supply")
    if d.gst_rate and not client.gstin:
        raise HTTPException(422, f"Fill the GSTIN of {client.name} under Clients first. It decides between IGST and CGST with SGST.")
    if org.provider == "tally" and not body.number:
        raise HTTPException(422, "Type the invoice number, as Tally takes it from here")
    if body.due and body.due < body.date:
        raise HTTPException(422, "The due date is before the invoice date")
    b = SalesBatch(firm_id=p.firm_id, client_id=client.id, org_id=org.id, name=f"Proposal {p.number}, {body.name}"[:200], status="ready", source=SOURCE, created_by=user.id, stats={})
    db.add(b)
    db.flush()
    rate = f"{d.gst_rate.normalize():f}"
    inv = SalesInvoice(firm_id=p.firm_id, client_id=client.id, org_id=org.id, batch_id=b.id, source=SOURCE, kind="B2B" if gstin else "B2C", filename=f"Proposal {p.number}", customer_name=body.name, customer_gstin=gstin,
                       invoice_no=body.number or None, invoice_date=body.date, due_date=body.due, place_of_supply=body.place, inter_state=bool(client.gstin) and client.gstin[:2] != body.place,
                       lines=[{"taxable": f"{x.amount:.2f}", "rate": rate, "key": x.key, "description": x.name, "hsn": x.sac} for x in lines], order_id=p.number, notes=body.notes or None,
                       extracted={"proposal": p.id, "hsn": sorted({x.sac for x in lines if x.sac})}, warnings=[], cess=Decimal(0), adjustment=Decimal(0), read_quality="good")
    taxable, tax = sales.computed(inv)
    inv.total = taxable + tax
    db.add(inv)
    db.flush()
    sales.suggest_all(db, b)
    if inv.invoice_no:
        sales.in_zoho_check(db, b, [inv])
    sales.mark_duplicates(db, b)
    sales.stats(db, b)
    if e.details.get("books_org") != org.id:
        e.details = {**e.details, "books_org": org.id}
    return inv
