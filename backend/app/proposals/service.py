"""Proposals from the first draft to the work in the tracker.

The tracker sends its services, clients and people here, collects what was accepted, and says how far each piece of work is.
This app never calls it. What a client sees is always the last version sent, never the draft staff are changing."""

import base64
import hashlib
import io
import json
import re
import secrets
from datetime import date, timedelta
from pathlib import Path

import segno
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt, encrypt
from app.core.db import set_tenant
from app.models import Firm, Proposal, ProposalEntity, ProposalList, ProposalPackage, ProposalService, ProposalVersion, utcnow
from app.portal import files
from app.portal.view import today
from app.proposals import content as ct
from app.proposals import pdf, starter

PICTURES = ("logo", "cover", "intro", "about", "qr")
BANK = ("account_name", "account_no", "bank", "ifsc", "upi", "upi_name")
VALID_DAYS = 15


# ---- the firm's own set-up ---------------------------------------------------------------------------------------------
def lists(db: Session, firm_id: int) -> ProposalList:
    """The firm's row, with the first firm details and packages put in the first time."""
    row = db.scalar(select(ProposalList).where(ProposalList.firm_id == firm_id).with_for_update())
    if row is None:
        row = ProposalList(firm_id=firm_id, seeded=False)
        db.add(row)
    if not row.seeded:
        firm = db.get(Firm, firm_id)
        db.add_all([ProposalEntity(firm_id=firm_id, pictures={}, **e) for e in starter.entities(firm.slug, firm.name, firm.sister_name)])
        db.add_all([ProposalPackage(firm_id=firm_id, data=ct.Pack(**p).model_dump(mode="json")) for p in starter.PACKAGES])
        row.seeded = True
        db.flush()
    return row


def services(row: ProposalList) -> list[dict]:
    return (row.data or {}).get("services", [])


def own_services(db: Session, firm_id: int) -> list[dict]:
    """Services that the firm added here, which the tracker does not have."""
    rows = [(s.ref, ct.Own(**s.setup["own"])) for s in db.scalars(select(ProposalService).where(ProposalService.firm_id == firm_id).order_by(ProposalService.id)) if s.setup.get("own")]
    return [{"ref": ref, "kind": o.kind, "name": o.name, "frequency": None, "own": True, "task": o.task} for ref, o in rows if not o.gone]


def setups(db: Session, firm_id: int, row: ProposalList) -> dict[str, ct.Setup]:
    own = {s.ref: s.setup for s in db.scalars(select(ProposalService).where(ProposalService.firm_id == firm_id))}
    return {ref: ct.Setup(**x) for ref, x in own.items() if x.get("own")} | {s["ref"]: ct.Setup(**(own.get(s["ref"]) or starter.service(s["name"], s["kind"], s.get("frequency"), s.get("docs", [])))) for s in services(row)}


def bank_of(e: ProposalEntity | ProposalVersion) -> dict:
    return json.loads(decrypt(e.bank_enc)) if e.bank_enc else {}


def set_bank(e: ProposalEntity, bank: dict) -> None:
    e.bank_enc = encrypt(json.dumps({k: bank.get(k) or "" for k in BANK} | {"own_qr": bool(bank.get("own_qr"))}))


def pictures(e_details: dict, keys: dict, bank: dict) -> dict[str, bytes]:
    out = {k: files.load(v) for k, v in keys.items() if v and (k != "qr" or bank.get("own_qr"))}
    built_in = e_details.get("logo")
    if "logo" not in out and built_in in ("sreshta", "msh"):
        out["logo"] = (Path(pdf.ASSETS) / f"{built_in}.png").read_bytes()
    return out


def fy(d: date) -> str:
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{(y + 1) % 100:02d}"


def take_number(db: Session, e: ProposalEntity) -> str:
    db.refresh(e, with_for_update=True)
    year = fy(today())
    if e.no_fy and e.no_fy != year:
        e.next_no = 1
    e.no_fy = year
    while True:
        n = f"{e.prefix}/{year}/{e.next_no:03d}"
        e.next_no += 1
        if db.scalar(select(Proposal.id).where(Proposal.firm_id == e.firm_id, Proposal.number == n)) is None:
            return n


# ---- a proposal --------------------------------------------------------------------------------------------------------
def status(p: Proposal) -> str:
    if p.status == "sent":
        return "expired" if p.valid_until and p.valid_until < today() else "opened" if p.opened_at else "sent"
    return p.status


def data(p: Proposal) -> ct.Data:
    return ct.Data(**p.data)


def store(p: Proposal, d: ct.Data) -> None:
    p.data, p.rev, p.updated_at = d.model_dump(mode="json"), p.rev + 1, utcnow()


def new(db: Session, firm_id: int, e: ProposalEntity, user_id: int) -> Proposal:
    d = ct.Data(terms=e.details.get("terms", []), gst_rate=e.details.get("gst_rate", 18), valid_until=today() + timedelta(days=VALID_DAYS), advance_year=True)
    p = Proposal(firm_id=firm_id, entity_id=e.id, number=take_number(db, e), data=d.model_dump(mode="json"), created_by=user_id)
    db.add(p)
    db.flush()
    return p


def last(db: Session, p: Proposal) -> ProposalVersion | None:
    return db.scalar(select(ProposalVersion).where(ProposalVersion.proposal_id == p.id, ProposalVersion.version == p.version)) if p.version else None


def draw(db: Session, p: Proposal, sending=False) -> bytes:
    """The PDF of the draft as it is now."""
    e = db.get(ProposalEntity, p.entity_id)
    bank = bank_of(e)
    d = data(p)
    v = last(db, p)
    same = v and v.data == p.data and p.status != "draft"
    try:
        return pdf.make(d, number=p.number, version=p.version + (0 if same and not sending else 1), on=today(), entity={"name": e.name, "details": e.details}, bank=bank, pictures=pictures(e.details, e.pictures, bank))
    except Exception as x:  # one line far too long for the page
        if type(x).__name__ == "LayoutError":
            raise HTTPException(422, "One of the texts is too long for a page. Split it into shorter lines.") from x
        raise


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def key_of(p: Proposal) -> str | None:
    return decrypt(p.key_enc) if p.key_enc else None


def _shown(entity: dict) -> dict:
    """Without what a client never sees."""
    return {**entity, "details": {k: v for k, v in entity["details"].items() if k != "books_org"}}


def send(db: Session, p: Proposal, user_id: int) -> bool:
    """Freezes what is there now as the next version. The link stays the same. False when nothing changed since the last one."""
    d = data(p)
    if p.status in ("accepted", "declined"):
        raise HTTPException(409, f"This proposal is already {p.status}. Make a new one with Copy.")
    if missing := ct.ready(d):
        raise HTTPException(422, missing[0])
    if d.valid_until is None or d.valid_until < today():
        raise HTTPException(422, "Choose a date in the future for Valid until")
    e = db.get(ProposalEntity, p.entity_id)
    bank = bank_of(e)
    if d.pages.payment and not (bank.get("account_no") or bank.get("upi")):
        raise HTTPException(422, f"Fill the bank account or UPI ID of {e.name} in Firm details first, or untick Payment details")
    entity = {"name": e.name, "details": e.details, "pictures": e.pictures}
    v = last(db, p)
    if v and p.status == "sent" and v.data == p.data and _shown(v.entity) == _shown(entity) and bank_of(v) == bank:
        return False
    made = draw(db, p, sending=True)
    p.version += 1
    db.add(ProposalVersion(firm_id=p.firm_id, proposal_id=p.id, version=p.version, data=p.data, entity=entity, bank_enc=e.bank_enc, pdf_key=files.save(p.firm_id, "proposal.pdf", made)["storage_key"], sent_by=user_id))
    if p.key_enc is None:
        key = secrets.token_urlsafe(32)
        p.key_hash, p.key_enc = _hash(key), encrypt(key)
    p.status, p.valid_until, p.sent_at, p.opened_at, p.answer = "sent", d.valid_until, utcnow(), None, None
    db.flush()
    return True


def filename(p: Proposal, d: ct.Data) -> str:
    return re.sub(r"[^\w .&-]+", " ", f"Proposal {p.number.replace('/', '-')} {d.client.name}").strip()[:120] + ".pdf"


# ---- the client's side -------------------------------------------------------------------------------------------------
def opened(db: Session, key: str, lock=False) -> tuple[Proposal, ProposalVersion]:
    set_tenant(db, None, True)  # the key says which firm
    q = select(Proposal).where(Proposal.key_hash == _hash(key))
    p = db.scalar(q.with_for_update() if lock else q)
    if p is None or p.status == "withdrawn":
        raise HTTPException(410, "This proposal is not open any more. Please ask the person who sent it.")
    set_tenant(db, p.firm_id)
    return p, last(db, p)


def quote(d: ct.Data, c: ct.Choice, v: ProposalVersion, number: str) -> dict:
    """The totals, documents and payment for one choice. The payment QR carries the advance."""
    c = ct.tidy(d, c)
    t = ct.totals(d, c)
    bank = bank_of(v)
    pay = None
    if d.pages.payment and (bank.get("account_no") or bank.get("upi")):
        pay = {k: bank.get(k) or "" for k in BANK}
        pay["link"] = pdf.upi_link(bank, number, t["advance_total"]) if bank.get("upi") else ""
        own = v.entity.get("pictures", {}).get("qr") if bank.get("own_qr") else None
        pay["qr"] = "own" if own else svg(pay["link"]) if pay["link"] else ""
    return {"choice": c.model_dump(mode="json"), "totals": ct.money_out(t), "docs": ct.stages(d, c) if d.pages.docs else [], "pay": pay}


def svg(text: str) -> str:
    b = io.BytesIO()
    segno.make(text, error="m").save(b, kind="svg", border=2, xmldecl=False, svgns=True, omitsize=True)
    return "data:image/svg+xml;base64," + base64.b64encode(b.getvalue()).decode()


def answer(db: Session, p: Proposal, v: ProposalVersion, c: ct.Choice, *, name: str, designation: str, how: str, staff: str | None = None) -> None:
    d = ct.Data(**v.data)
    c = ct.tidy(d, c)
    if d.pack and not c.option:
        raise HTTPException(422, "Choose a package first")
    p.answer = {"name": name, "designation": designation, "at": utcnow().isoformat(), "on": today().isoformat(), "how": how, "staff": staff, "version": v.version, "choice": c.model_dump(mode="json")}
    bank = bank_of(v)
    made = pdf.make(d, number=p.number, version=v.version, on=today(), entity=v.entity, bank=bank, pictures=pictures(v.entity.get("details", {}), v.entity.get("pictures", {}), bank), choice=c, answer=p.answer)
    p.answer_pdf = files.save(p.firm_id, "accepted.pdf", made)["storage_key"]
    p.status = "accepted"
    p.tracker = {"client": d.client.tracker_id, "work": ct.work(d, c), "made": False}
    db.flush()


# ---- the tracker's side ------------------------------------------------------------------------------------------------
class ServiceIn(BaseModel):
    ref: ct.Key
    kind: str = Field(pattern="^(registration|onetime|recurring)$")
    name: str = Field(min_length=1, max_length=200)
    frequency: str | None = Field(None, max_length=20)
    docs: list[str] = Field(default_factory=list, max_length=60)


class NamedIn(BaseModel):
    id: int
    name: str = Field(max_length=200)


class ClientIn(NamedIn):
    entity: str | None = Field(None, max_length=200)
    contact: str | None = Field(None, max_length=200)
    mobile: str | None = Field(None, max_length=40)
    email: str | None = Field(None, max_length=200)
    address: str | None = Field(None, max_length=500)


class ListsIn(BaseModel):
    services: list[ServiceIn] = Field(max_length=2000)
    clients: list[ClientIn] = Field(max_length=5000)
    entity_types: list[str] = Field(max_length=200)
    partners: list[NamedIn] = Field(max_length=500)
    staff: list[NamedIn] = Field(max_length=500)


def take_lists(db: Session, firm_id: int, body: ListsIn) -> None:
    row = lists(db, firm_id)
    row.data, row.at = body.model_dump(mode="json"), utcnow()


def waiting(t: dict) -> list[dict]:
    """What the tracker hasn't made yet: everything, or the tasks added after the rest was made."""
    known = {w["key"] for w in t.get("progress") or []}
    return [w for w in t.get("work", []) if not t.get("made") or w["key"].startswith("more:") and w["key"] not in known]


def for_tracker(db: Session, firm_id: int) -> list[dict]:
    """Accepted, with a client chosen, and something of it not made there yet."""
    out = []
    for p in db.scalars(select(Proposal).where(Proposal.firm_id == firm_id, Proposal.status == "accepted").order_by(Proposal.id)):
        t = p.tracker or {}
        if not (t.get("client") or t.get("add")) or not waiting(t):
            continue
        out.append({"id": p.id, "number": p.number, "accepted_on": p.answer["on"], "accepted_by": ", ".join(x for x in (p.answer["name"], p.answer.get("designation")) if x),
                    "client": t.get("client"), "add": t.get("add"), "work": t.get("work", [])})
    return out


class WorkIn(BaseModel):
    key: ct.Key
    status: str = Field(max_length=20)
    label: str = Field(max_length=120)
    due: date | None = None


class ProgressIn(BaseModel):
    id: int
    client: int | None = None
    client_name: str | None = Field(None, max_length=200)
    problem: str | None = Field(None, max_length=300)
    work: list[WorkIn] = Field(default_factory=list, max_length=100)


def progress(db: Session, firm_id: int, items: list[ProgressIn]) -> None:
    for x in items:
        p = db.scalar(select(Proposal).where(Proposal.firm_id == firm_id, Proposal.id == x.id, Proposal.status == "accepted"))
        if p is None:
            continue
        t = dict(p.tracker or {})
        if x.problem:
            t |= {"problem": x.problem, "add": None} if t.get("add") else {"problem": x.problem}
        else:
            t |= {"made": True, "add": None, "problem": None, "client": x.client, "client_name": x.client_name, "progress": [w.model_dump(mode="json") for w in x.work]}
        p.tracker = t


def out(db: Session, p: Proposal, row: ProposalList) -> dict:
    v = last(db, p)
    final = p.status in ("accepted", "declined") and v is not None
    d = ct.Data(**v.data) if final else data(p)  # a change that was never sent is not what the client answered
    all_on = ct.Choice(services=[s.ref for s in d.services])
    sums = {o.key: ct.money_out(ct.totals(d, ct.Choice(option=o.key, services=all_on.services))) for o in ct.offered(d)} or {"": ct.money_out(ct.totals(d, all_on))}
    return {"id": p.id, "number": p.number, "entity_id": p.entity_id, "status": status(p), "rev": p.rev, "version": p.version, "data": v.data if final else p.data, "sums": sums, "missing": ct.ready(d), "alike": ct.alike(d),
            "names": ct.names(d), "changed": bool(v and p.status == "sent" and v.data != p.data), "sent_at": p.sent_at and p.sent_at.isoformat(), "opened_at": p.opened_at and p.opened_at.isoformat(),
            "answer": p.answer, "tracker": p.tracker and {k: p.tracker.get(k) for k in ("client", "client_name", "made", "add", "problem", "progress")} | {"waiting": [{"title": w["title"], "due": w.get("on")} for w in waiting(p.tracker)]}, "work": len((p.tracker or {}).get("work", []))}


def parse(kind: type[BaseModel], raw: dict):
    """What was typed, or the first thing wrong with it in plain words."""
    try:
        return kind(**raw)
    except ValidationError as x:
        e = x.errors()[0]
        where = " ".join(str(y) for y in e["loc"] if not isinstance(y, int)).replace("_", " ")
        raise HTTPException(422, f"Check {where}: {e['msg']}") from x
