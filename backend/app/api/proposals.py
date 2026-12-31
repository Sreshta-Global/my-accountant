"""Proposals: for firm admins only. The client's side is at the end and opens with the key in the link."""

import base64
import io
import secrets
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import pdf as shots
from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import Ctx, require_firm_admin
from app.models import AuditEvent, Proposal, ProposalEntity, ProposalPackage, ProposalService, utcnow
from app.portal import files
from app.portal.view import today
from app.proposals import content as ct
from app.proposals import invoice
from app.proposals import service as sv
from app.proposals import starter

router = APIRouter(tags=["proposals"])
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


def _own(ctx: Ctx, kind, id_: int, lock=False):
    q = select(kind).where(kind.id == id_, kind.firm_id == ctx.firm_id)
    x = ctx.db.scalar(q.with_for_update() if lock else q)
    if x is None:
        raise HTTPException(404, "Not found")
    return x


# ---- set-up ------------------------------------------------------------------------------------------------------------
@router.get("/api/proposal-setup")
def setup(ctx: Ctx = Depends(require_firm_admin)):
    row = sv.lists(ctx.db, ctx.firm_id)
    own = sv.setups(ctx.db, ctx.firm_id, row)
    d = row.data or {}
    return {"at": row.at and row.at.isoformat(), "clients": d.get("clients", []), "entity_types": d.get("entity_types", []), "partners": d.get("partners", []), "staff": d.get("staff", []),
            "services": [{**s, "setup": own[s["ref"]].model_dump(mode="json")} for s in [*sv.own_services(ctx.db, ctx.firm_id), *sv.services(row)]],
            "packages": [{"id": x.id, "data": x.data} for x in ctx.db.scalars(select(ProposalPackage).where(ProposalPackage.firm_id == ctx.firm_id).order_by(ProposalPackage.id))],
            "entities": [{"id": e.id, "name": e.name, "prefix": e.prefix} for e in _entities(ctx)]}


def _entities(ctx: Ctx):
    return list(ctx.db.scalars(select(ProposalEntity).where(ProposalEntity.firm_id == ctx.firm_id).order_by(ProposalEntity.id)))


def _new_name(ctx: Ctx, name: str, but: str = "") -> None:
    for s in [*sv.own_services(ctx.db, ctx.firm_id), *sv.services(sv.lists(ctx.db, ctx.firm_id))]:
        if s["ref"] != but and " ".join(s["name"].lower().split()) == " ".join(name.lower().split()):
            raise HTTPException(409, f"{s['name']} is already in the list" + ("" if s.get("own") else ", from Work Tracker") + ". Choose it there, or use another name.")


@router.post("/api/proposal-setup/services")
def add_service(body: dict, ctx: Ctx = Depends(require_firm_admin)):
    """A service that the tracker doesn't have. It starts with the usual text for its name."""
    own = sv.parse(ct.Own, {**body, "gone": False})
    _new_name(ctx, own.name)
    if len(sv.own_services(ctx.db, ctx.firm_id)) >= 200:
        raise HTTPException(422, "There are too many services. Delete one that you don't use.")
    x = ProposalService(firm_id=ctx.firm_id, ref=f"own:{secrets.token_hex(6)}", setup=ct.Setup(**starter.service(own.name, own.kind, "monthly", [])).model_dump(mode="json") | {"own": own.model_dump()})
    ctx.db.add(x)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "proposal.service.create", "proposal_service", x.ref, after={"name": own.name})
    return {"ref": x.ref, "kind": own.kind, "name": own.name, "frequency": None, "own": True, "task": own.task, "setup": ct.Setup(**x.setup).model_dump(mode="json")}


@router.delete("/api/proposal-setup/services/{ref}")
def drop_service(ref: str, ctx: Ctx = Depends(require_firm_admin)):
    """Only one of the firm's own. A proposal that has it keeps it."""
    x = ctx.db.scalar(select(ProposalService).where(ProposalService.firm_id == ctx.firm_id, ProposalService.ref == ref))
    if x is None or not x.setup.get("own"):
        raise HTTPException(404, "Not found")
    x.setup = {**x.setup, "own": {**x.setup["own"], "gone": True}}
    audit(ctx.db, ctx.user, "proposal.service.delete", "proposal_service", ref, before={"name": x.setup["own"]["name"]})
    return {"ok": True}


@router.put("/api/proposal-setup/services/{ref}")
def put_service(ref: str, body: dict, ctx: Ctx = Depends(require_firm_admin)):
    row = sv.lists(ctx.db, ctx.firm_id)
    x = ctx.db.scalar(select(ProposalService).where(ProposalService.firm_id == ctx.firm_id, ProposalService.ref == ref))
    if x is not None and x.setup.get("own"):
        own = sv.parse(ct.Own, {**x.setup["own"], **(body.get("own") or {}), "gone": x.setup["own"].get("gone", False)})
        _new_name(ctx, own.name, but=ref)
        x.setup = sv.parse(ct.Setup, body).model_dump(mode="json") | {"own": own.model_dump()}
        audit(ctx.db, ctx.user, "proposal.service", "proposal_service", ref, after={"name": own.name})
        return {"ok": True}
    if ref not in {s["ref"] for s in sv.services(row)}:
        raise HTTPException(404, "This service is not in Work Tracker any more")
    if x is None:
        x = ProposalService(firm_id=ctx.firm_id, ref=ref)
        ctx.db.add(x)
    x.setup = sv.parse(ct.Setup, body).model_dump(mode="json")
    audit(ctx.db, ctx.user, "proposal.service", "proposal_service", ref)
    return {"ok": True}


@router.post("/api/proposal-setup/packages")
def add_package(body: dict, ctx: Ctx = Depends(require_firm_admin)):
    x = ProposalPackage(firm_id=ctx.firm_id, data=sv.parse(ct.Pack, body).model_dump(mode="json"))
    ctx.db.add(x)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "proposal.package.create", "proposal_package", x.id, after={"name": x.data["name"]})
    return {"id": x.id}


@router.put("/api/proposal-setup/packages/{pid}")
def put_package(pid: int, body: dict, ctx: Ctx = Depends(require_firm_admin)):
    x = _own(ctx, ProposalPackage, pid)
    x.data, x.updated_at = sv.parse(ct.Pack, body).model_dump(mode="json"), utcnow()
    audit(ctx.db, ctx.user, "proposal.package", "proposal_package", x.id, after={"name": x.data["name"]})
    return {"id": x.id}


@router.delete("/api/proposal-setup/packages/{pid}")
def drop_package(pid: int, ctx: Ctx = Depends(require_firm_admin)):
    x = _own(ctx, ProposalPackage, pid)
    audit(ctx.db, ctx.user, "proposal.package.delete", "proposal_package", x.id, before={"name": x.data["name"]})
    ctx.db.delete(x)
    return {"ok": True}


@router.get("/api/proposal-setup/firms")
def firms(ctx: Ctx = Depends(require_firm_admin)):
    sv.lists(ctx.db, ctx.firm_id)
    return [_firm(e) for e in _entities(ctx)]


def _firm(e: ProposalEntity) -> dict:
    bank = sv.bank_of(e)
    return {"id": e.id, "name": e.name, "prefix": e.prefix, "next_no": e.next_no, "details": e.details, "bank": bank, "has": {k: bool(e.pictures.get(k)) or (k == "logo" and bool(e.details.get("logo"))) for k in sv.PICTURES},
            "qr": sv.svg(sv.pdf.upi_link(bank, "", None).replace("&tn=", "")) if bank.get("upi") else "", "updated_at": e.updated_at.isoformat()}


class BankIn(BaseModel):
    account_name: Text = ""
    account_no: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9 ]{0,34}$")] = ""
    bank: Text = ""
    ifsc: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^([A-Za-z]{4}0[A-Za-z0-9]{6})?$")] = ""
    upi: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([A-Za-z0-9._-]{2,256}@[A-Za-z0-9.-]{2,64})?$")] = ""
    upi_name: Text = ""
    own_qr: bool = False


class DetailsIn(BaseModel):
    address: Text = ""
    website: Text = ""
    email: Text = ""
    phone: Text = ""
    gstin: Text = ""
    signatory: Text = ""
    designation: Text = ""
    intro: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1100)] = ""
    about: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] = ""
    offers: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]] = Field(default_factory=list, max_length=6)
    terms: list[ct.Line] = Field(default_factory=list, max_length=30)
    gst_rate: Annotated[float, Field(ge=0, le=40)] = 18
    books_org: int | None = None  # whose books its invoices go to


class FirmIn(BaseModel):
    name: Name
    prefix: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z0-9-]{1,12}$")]
    next_no: int = Field(ge=1, le=99999)
    details: DetailsIn
    bank: BankIn


WORDS = {"account_no": "The account number can have only digits", "ifsc": "The IFSC has 11 characters, like ABCD0123456", "upi": "The UPI ID looks like name@bank", "prefix": "Proposal numbers can start with letters and digits only"}


@router.put("/api/proposal-setup/firms/{eid}")
def put_firm(eid: int, body: dict, ctx: Ctx = Depends(require_firm_admin)):
    try:
        b = FirmIn(**body)
    except ValueError as x:
        e = x.errors()[0]  # type: ignore[attr-defined]
        raise HTTPException(422, WORDS.get(str(e["loc"][-1]), f"Check {str(e['loc'][-1]).replace('_', ' ')}: {e['msg']}")) from x
    e = _own(ctx, ProposalEntity, eid)
    old, now = sv.bank_of(e), b.bank.model_dump()
    e.name, e.prefix, e.next_no = b.name, b.prefix, b.next_no
    e.details = {**b.details.model_dump(), "logo": e.details.get("logo")}
    sv.set_bank(e, now)
    e.updated_by, e.updated_at = ctx.user.id, utcnow()
    # which bank fields changed is kept, never what they are
    audit(ctx.db, ctx.user, "proposal.firm", "proposal_entity", e.id, after={"name": e.name, "bank_changed": [k for k in now if (old.get(k) or "") != (now[k] or "")]})
    return _firm(e)


@router.post("/api/proposal-setup/firms/{eid}/pictures/{what}")
def add_picture(eid: int, what: str, file: UploadFile, ctx: Ctx = Depends(require_firm_admin)):
    e = _own(ctx, ProposalEntity, eid)
    if what not in sv.PICTURES:
        raise HTTPException(404, "Not found")
    name, data = files.read_now(file)
    if not name.lower().endswith((".png", ".jpg", ".jpeg")):
        raise HTTPException(400, "Choose a PNG or JPG picture")
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > 60_000_000:
            raise HTTPException(400, "This picture is too large. Choose a smaller one.")
        im = im.convert("RGBA" if what == "logo" else "RGB")
    except (OSError, ValueError) as x:
        raise HTTPException(400, "This picture can't be read. Save it again and retry.") from x
    im.thumbnail((1800, 1800))
    out = io.BytesIO()
    im.save(out, "JPEG" if what in ("cover", "intro", "about") else "PNG", quality=85)
    # older versions that were sent still use the picture before this one, so it is kept
    e.pictures = {**e.pictures, what: files.save(ctx.firm_id, what, out.getvalue())["storage_key"]}
    e.updated_by, e.updated_at = ctx.user.id, utcnow()
    audit(ctx.db, ctx.user, "proposal.firm.picture", "proposal_entity", e.id, after={"picture": what})
    return _firm(e)


@router.delete("/api/proposal-setup/firms/{eid}/pictures/{what}")
def drop_picture(eid: int, what: str, ctx: Ctx = Depends(require_firm_admin)):
    e = _own(ctx, ProposalEntity, eid)
    e.pictures = {k: v for k, v in e.pictures.items() if k != what}
    audit(ctx.db, ctx.user, "proposal.firm.picture", "proposal_entity", e.id, after={"removed": what})
    return _firm(e)


@router.get("/api/proposal-setup/firms/{eid}/pictures/{what}")
def picture(eid: int, what: str, ctx: Ctx = Depends(require_firm_admin)):
    e = _own(ctx, ProposalEntity, eid)
    got = sv.pictures(e.details, e.pictures, {"own_qr": True}).get(what)
    if got is None:
        raise HTTPException(404, "There is no picture")
    return Response(got, media_type="image/png" if got.startswith(b"\x89PNG") else "image/jpeg", headers={"Cache-Control": "no-store"})


# ---- proposals ---------------------------------------------------------------------------------------------------------
@router.get("/api/proposals")
def index(ctx: Ctx = Depends(require_firm_admin)):
    sv.lists(ctx.db, ctx.firm_id)
    firm = {e.id: e.name for e in _entities(ctx)}
    out = []
    for p in ctx.db.scalars(select(Proposal).where(Proposal.firm_id == ctx.firm_id).order_by(Proposal.id.desc())):
        d = p.data
        t = p.tracker or {}
        done = [w for w in t.get("progress") or [] if w["status"] == "completed"]
        out.append({"id": p.id, "number": p.number, "client": d["client"]["name"], "new": not d["client"]["tracker_id"] and not t.get("client"), "entity_id": p.entity_id, "entity": firm.get(p.entity_id, ""),
                    "for": [*([d["pack"]["name"]] if d.get("pack") else []), *[s["name"] for s in d["services"]]], "status": sv.status(p), "sent_at": p.sent_at and p.sent_at.isoformat(), "opened_at": p.opened_at and p.opened_at.isoformat(),
                    "valid_until": d.get("valid_until") if p.status == "draft" else p.valid_until and p.valid_until.isoformat(), "work": len(t.get("work", [])), "made": bool(t.get("made")), "adding": bool(t.get("add")),
                    "problem": t.get("problem"), "done": len(done), "answer": p.answer and {"name": p.answer["name"], "at": p.answer["at"], "reason": p.answer.get("reason")}})
    return out


class NewIn(BaseModel):
    entity_id: int


@router.post("/api/proposals")
def create(body: NewIn, ctx: Ctx = Depends(require_firm_admin)):
    p = sv.new(ctx.db, ctx.firm_id, _own(ctx, ProposalEntity, body.entity_id), ctx.user.id)
    audit(ctx.db, ctx.user, "proposal.create", "proposal", p.id, after={"number": p.number})
    return {"id": p.id}


@router.get("/api/proposals/{pid}")
def one(pid: int, ctx: Ctx = Depends(require_firm_admin)):
    return sv.out(ctx.db, _own(ctx, Proposal, pid), sv.lists(ctx.db, ctx.firm_id))


class PutIn(BaseModel):
    rev: int
    data: dict
    entity_id: int | None = None


@router.put("/api/proposals/{pid}")
def put(pid: int, body: PutIn, ctx: Ctx = Depends(require_firm_admin)):
    p = _own(ctx, Proposal, pid, lock=True)
    if p.status in ("accepted", "declined"):
        raise HTTPException(409, f"This proposal is {p.status} and can't be changed. Make a new one with Copy.")
    if body.rev != p.rev:
        raise HTTPException(409, "Someone else changed this proposal. Open it again to see their changes.")
    if body.entity_id and body.entity_id != p.entity_id:
        if p.version:
            raise HTTPException(409, "It was already sent by the other firm. Make a new one with Copy.")
        old, e = _own(ctx, ProposalEntity, p.entity_id), _own(ctx, ProposalEntity, body.entity_id)
        p.entity_id, p.number = e.id, sv.take_number(ctx.db, e)
        if body.data.get("terms") == old.details.get("terms"):
            body.data["terms"] = e.details.get("terms", [])
    row = sv.lists(ctx.db, ctx.firm_id)
    d = sv.parse(ct.Data, body.data)
    ct.refresh_docs(d, sv.setups(ctx.db, ctx.firm_id, row))
    sv.store(p, d)
    ctx.db.flush()
    return sv.out(ctx.db, p, row)


@router.delete("/api/proposals/{pid}")
def drop(pid: int, ctx: Ctx = Depends(require_firm_admin)):
    p = _own(ctx, Proposal, pid)
    if p.version:
        raise HTTPException(409, "This was sent to the client, so it is kept. Withdraw it instead.")
    audit(ctx.db, ctx.user, "proposal.delete", "proposal", p.id, before={"number": p.number})
    ctx.db.delete(p)
    return {"ok": True}


@router.post("/api/proposals/{pid}/copy")
def copy(pid: int, body: NewIn, ctx: Ctx = Depends(require_firm_admin)):
    p = _own(ctx, Proposal, pid)
    e = _own(ctx, ProposalEntity, body.entity_id)
    n = sv.new(ctx.db, ctx.firm_id, e, ctx.user.id)
    n.data = {**p.data, "valid_until": n.data["valid_until"], **({"terms": n.data["terms"], "gst_rate": n.data["gst_rate"]} if e.id != p.entity_id else {})}
    audit(ctx.db, ctx.user, "proposal.create", "proposal", n.id, after={"number": n.number, "copy_of": p.number})
    return {"id": n.id}


@router.get("/api/proposals/{pid}/pages")
def pages(pid: int, ctx: Ctx = Depends(require_firm_admin)):
    """The draft as pictures, to look through before sending."""
    data = sv.draw(ctx.db, _own(ctx, Proposal, pid))
    out = []
    for im in shots.pictures(data, 100, range(shots.count(data))):
        b = io.BytesIO()
        im.convert("RGB").save(b, "JPEG", quality=82)
        out.append("data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode())
    return {"pages": out}


def _pdf(ctx_db: Session, p: Proposal, accepted: bool) -> Response:
    v = sv.last(ctx_db, p)
    key = p.answer_pdf if accepted and p.answer_pdf else v.pdf_key
    return files.send(sv.filename(p, ct.Data(**v.data)), key)


@router.get("/api/proposals/{pid}/pdf")
def staff_pdf(pid: int, what: str = "draft", ctx: Ctx = Depends(require_firm_admin)):
    p = _own(ctx, Proposal, pid)
    if what == "draft" or not p.version:
        return files.give(sv.filename(p, sv.data(p)), sv.draw(ctx.db, p))
    return _pdf(ctx.db, p, what == "accepted")


@router.post("/api/proposals/{pid}/send")
def send(pid: int, ctx: Ctx = Depends(require_firm_admin)):
    """Makes the version the client sees, and the message with its link. A person sends the message."""
    p = _own(ctx, Proposal, pid, lock=True)
    if sv.send(ctx.db, p, ctx.user.id):
        audit(ctx.db, ctx.user, "proposal.send", "proposal", p.id, after={"number": p.number, "version": p.version})
    d = sv.data(p)
    e = _own(ctx, ProposalEntity, p.entity_id)
    link = f"{get_settings().frontend_url}/proposal#{sv.key_of(p)}"
    what = d.pack.name if d.pack else d.services[0].name if len(d.services) == 1 else "the services you asked for"
    text = (f"Dear {d.client.contact or d.client.name},\n\nHere is our proposal for {what}, {p.number}{f' (version {p.version})' if p.version > 1 else ''}.\n\n"
            f"You can read it, {'choose your package, ' if d.pack and len(ct.offered(d)) > 1 else ''}see the documents we need, and accept it here:\n{link}\n\nIt is valid until {d.valid_until:%d-%b-%Y}.\n\nRegards,\n{e.name}")
    return {"link": link, "text": text, "subject": f"Proposal {p.number} from {e.name}", "proposal": sv.out(ctx.db, p, sv.lists(ctx.db, ctx.firm_id))}


@router.post("/api/proposals/{pid}/withdraw")
def withdraw(pid: int, ctx: Ctx = Depends(require_firm_admin)):
    p = _own(ctx, Proposal, pid, lock=True)
    if p.status != "sent":
        raise HTTPException(409, "Only a proposal that is with the client can be withdrawn")
    p.status = "withdrawn"
    audit(ctx.db, ctx.user, "proposal.withdraw", "proposal", p.id)
    return sv.out(ctx.db, p, sv.lists(ctx.db, ctx.firm_id))


class ManualIn(BaseModel):
    name: Name
    designation: Text = ""
    how: Annotated[str, StringConstraints(strip_whitespace=True, pattern="^(on the phone|on paper|by email|in a meeting)$")]
    choice: ct.Choice = Field(default_factory=ct.Choice)


@router.post("/api/proposals/{pid}/accept")
def accept_for(pid: int, body: ManualIn, ctx: Ctx = Depends(require_firm_admin)):
    """The client said yes in another way than the link."""
    p = _own(ctx, Proposal, pid, lock=True)
    if p.status != "sent":
        raise HTTPException(409, "Send the proposal first. Only a proposal that is with the client can be accepted.")
    sv.answer(ctx.db, p, sv.last(ctx.db, p), body.choice, name=body.name, designation=body.designation, how=body.how, staff=ctx.user.name)
    audit(ctx.db, ctx.user, "proposal.accept", "proposal", p.id, after={"by": body.name, "how": body.how})
    return sv.out(ctx.db, p, sv.lists(ctx.db, ctx.firm_id))


class AddIn(BaseModel):
    """A client of the tracker, or one to add there. Both are a person's click, never automatic."""

    client: int | None = None
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    entity_type: str = Field("", max_length=200)
    partner: int | None = None
    employee: int | None = None


@router.post("/api/proposals/{pid}/client")
def set_client(pid: int, body: AddIn, ctx: Ctx = Depends(require_firm_admin)):
    p = _own(ctx, Proposal, pid, lock=True)
    t = p.tracker or {}
    if p.status != "accepted" or t.get("made"):
        raise HTTPException(409, "The work of this proposal is already in Work Tracker" if t.get("made") else "The client hasn't accepted yet")
    d = (sv.lists(ctx.db, ctx.firm_id).data) or {}
    if body.client:
        if body.client not in {c["id"] for c in d.get("clients", [])}:
            raise HTTPException(404, "This client is not in Work Tracker any more")
        p.tracker = {**t, "client": body.client, "add": None, "problem": None}
    else:
        if not body.name or body.entity_type not in d.get("entity_types", []) or body.partner not in {x["id"] for x in d.get("partners", [])}:
            raise HTTPException(422, "Fill the name, type and partner")
        c = p.data["client"]
        p.tracker = {**t, "problem": None, "client": None, "add": {"name": body.name, "entity_type": body.entity_type, "partner": body.partner, "employee": body.employee, **{k: c.get(k) or "" for k in ("contact", "mobile", "email", "address")}}}
    audit(ctx.db, ctx.user, "proposal.client", "proposal", p.id, after={"client": body.client, "add": body.name or None})
    return sv.out(ctx.db, p, sv.lists(ctx.db, ctx.firm_id))


class TaskIn(BaseModel):
    title: Name
    ref: ct.KeyOrNone = ""
    due: date
    employee: int | None = None
    steps: list[ct.Line] = Field(default_factory=list, max_length=60)


@router.post("/api/proposals/{pid}/task")
def add_task(pid: int, body: TaskIn, ctx: Ctx = Depends(require_firm_admin)):
    """One more task for the tracker, beside those that acceptance made."""
    p = _own(ctx, Proposal, pid, lock=True)
    if p.status != "accepted":
        raise HTTPException(409, "Tasks can be added once the client has accepted")
    if body.due < today():
        raise HTTPException(422, "The due date has passed. Choose today or later.")
    d = sv.lists(ctx.db, ctx.firm_id).data or {}
    if body.employee and body.employee not in {x["id"] for x in d.get("staff", [])}:
        raise HTTPException(422, "This person is not in Work Tracker any more")
    if body.ref and body.ref not in {s["ref"] for s in d.get("services", []) if s["kind"] != "recurring"}:
        raise HTTPException(422, "This service is not in Work Tracker any more")
    t = p.tracker or {}
    work = t.get("work", [])
    if len(work) >= 90:
        raise HTTPException(422, "This proposal has too many tasks. Add it in Work Tracker.")
    n = 1 + sum(w["key"].startswith("more:") for w in work)
    p.tracker = {**t, "work": [*work, {"key": f"more:{n}", "ref": body.ref, "title": body.title, "steps": body.steps, "docs": [], "days": max(1, (body.due - today()).days), "due": "days", "waits": "",
                                       "company": False, "start": None, "on": body.due.isoformat(), "employee": body.employee}]}
    audit(ctx.db, ctx.user, "proposal.task", "proposal", p.id, after={"title": body.title, "due": body.due.isoformat()})
    return sv.out(ctx.db, p, sv.lists(ctx.db, ctx.firm_id))


@router.get("/api/proposals/{pid}/invoice")
def invoice_start(pid: int, org_id: int | None = None, ctx: Ctx = Depends(require_firm_admin)):
    """What an invoice can be made from, and the invoices made so far."""
    p = _own(ctx, Proposal, pid)
    return invoice.start(ctx.db, p, _own(ctx, ProposalEntity, p.entity_id), org_id)


@router.post("/api/proposals/{pid}/invoice")
def make_invoice(pid: int, body: invoice.InvoiceIn, ctx: Ctx = Depends(require_firm_admin)):
    """An invoice to check in Sales. Nothing goes to Zoho or Tally from here."""
    p = _own(ctx, Proposal, pid, lock=True)
    inv = invoice.make(ctx.db, p, _own(ctx, ProposalEntity, p.entity_id), body, ctx.user)
    audit(ctx.db, ctx.user, "proposal.invoice", "proposal", p.id, client_id=inv.client_id, org_id=inv.org_id, after={"batch": inv.batch_id, "invoice_no": inv.invoice_no, "total": str(inv.total)})
    return {"batch_id": inv.batch_id, "client_id": inv.client_id, "org_id": inv.org_id}


# ---- the client --------------------------------------------------------------------------------------------------------
class KeyIn(BaseModel):
    key: str = Field(max_length=200)


class ChoiceIn(KeyIn):
    choice: ct.Choice = Field(default_factory=ct.Choice)


class AcceptIn(ChoiceIn):
    version: int
    name: Name
    designation: Text = ""
    agree: bool


class DeclineIn(KeyIn):
    version: int
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


def _log(db: Session, p: Proposal, action: str, request: Request, after: dict | None = None) -> None:
    db.add(AuditEvent(firm_id=p.firm_id, user_email="client, by the proposal's link", action=f"proposal.{action}", entity_type="proposal", entity_id=str(p.id), after=after, ip=request.client.host if request.client else None))


def _live(p: Proposal, version: int) -> None:
    if p.status != "sent":
        raise HTTPException(409, f"This proposal is already {p.status}.")
    if sv.status(p) == "expired":
        raise HTTPException(409, "This proposal has expired. Please ask for a new date.")
    if version != p.version:
        raise HTTPException(409, "This proposal was updated just now. Open the link again and read the new version.")


@router.post("/api/portal/proposal")
def see(body: KeyIn, request: Request, db: Session = Depends(get_db)):
    p, v = sv.opened(db, body.key)
    if p.status == "sent" and p.opened_at is None:
        p.opened_at = utcnow()
        _log(db, p, "open", request, {"version": p.version})
    d = ct.Data(**v.data)
    chosen = ct.Choice(**p.answer["choice"]) if p.status == "accepted" else ct.tidy(d, ct.Choice(option=next((o.key for o in ct.offered(d) if o.best), "")))
    det = v.entity["details"]
    pack = d.pack and {"name": d.pack.name, "note": d.pack.note, "excludes": d.pack.excludes, "options": [{"key": o.key, "name": o.name, "about": o.about, "fee": str(o.fee), "best": o.best} for o in ct.offered(d)],
                       "groups": [{"name": g.name, "lines": [{"name": x.name, "on": x.on} for x in g.lines]} for g in d.pack.groups if g.lines], "extras": [{"key": x.key, "name": x.name, "help": x.help, "fee": str(x.fee), "many": x.many} for x in d.pack.extras]}
    return {"number": p.number, "version": p.version, "status": sv.status(p), "client": d.client.name, "contact": d.client.contact, "valid_until": p.valid_until.isoformat(), "gst_rate": str(d.gst_rate.normalize()), "advance": d.advance,
            "firm": {"name": v.entity["name"], "email": det.get("email"), "phone": det.get("phone"), "address": det.get("address"), "website": det.get("website")}, "pack": pack, "remarks": d.remarks, "terms": d.terms,
            "services": [{"ref": s.ref, "name": s.name, "optional": s.optional, "after": ct.names(d).get(s.waits), "start": s.start and s.start.isoformat(), "note": s.fee.note, "fee": ct.fee_rows(s.fee), "scope": [x.model_dump() for x in s.scope if x.lines] if d.pages.scope else []} for s in d.services],
            "answer": p.answer and {k: p.answer.get(k) for k in ("name", "at")}, "quote": sv.quote(d, chosen, v, p.number)}


@router.post("/api/portal/proposal/logo")
def client_logo(body: KeyIn, db: Session = Depends(get_db)):
    _, v = sv.opened(db, body.key)
    return _shown(sv.pictures(v.entity["details"], {"logo": v.entity["pictures"].get("logo")}, {}).get("logo"))


@router.post("/api/portal/proposal/qr")
def client_qr(body: KeyIn, db: Session = Depends(get_db)):
    """The bank's own QR picture, where the firm uses that one."""
    _, v = sv.opened(db, body.key)
    return _shown(sv.pictures({}, {"qr": v.entity["pictures"].get("qr")}, sv.bank_of(v)).get("qr"))


def _shown(data: bytes | None) -> Response:
    if data is None:
        raise HTTPException(404, "There is no picture")
    return Response(data, media_type="image/png" if data.startswith(b"\x89PNG") else "image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/api/portal/proposal/quote")
def quote(body: ChoiceIn, db: Session = Depends(get_db)):
    p, v = sv.opened(db, body.key)
    return sv.quote(ct.Data(**v.data), body.choice, v, p.number)


@router.post("/api/portal/proposal/pdf")
def client_pdf(body: KeyIn, db: Session = Depends(get_db)):
    p, _ = sv.opened(db, body.key)
    return _pdf(db, p, True)


@router.post("/api/portal/proposal/accept")
def accept(body: AcceptIn, request: Request, db: Session = Depends(get_db)):
    p, v = sv.opened(db, body.key, lock=True)
    _live(p, body.version)
    if not body.agree:
        raise HTTPException(422, "Tick the box to accept")
    sv.answer(db, p, v, body.choice, name=body.name, designation=body.designation, how="link")
    _log(db, p, "accept", request, {"by": body.name, "designation": body.designation, "version": p.version, "choice": p.answer["choice"]})
    return {"ok": True}


@router.post("/api/portal/proposal/decline")
def decline(body: DeclineIn, request: Request, db: Session = Depends(get_db)):
    p, _ = sv.opened(db, body.key, lock=True)
    _live(p, body.version)
    p.status, p.answer = "declined", {"name": "The client", "at": utcnow().isoformat(), "reason": body.reason}
    _log(db, p, "decline", request, {"reason": body.reason})
    return {"ok": True}
