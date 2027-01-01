"""GST registrations, for the firm's staff: the answers, the checklist, the letters to sign, and what is taken to the portal.

The app never signs in to the GST portal or fills it. A person does that, with everything ready beside it."""

import io
import re
import secrets
import zipfile
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.api.drafting import _file, _run
from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, has_permission, require_any, require_firm_admin, visible_client_ids
from app.core import logo
from app.core.storage import storage
from app.drafting import doc
from app.models import (ChatGroup, ChatMember, ChatMessage, Client, ClientContact, Draft, Firm, Job, PortalAccess, PortalDoc, RegFile, RegItem, Registration, RegRemoved, RegRules, RegTrackerFile, User,
                        utcnow)
from app.portal import files, folders
from app.portal.view import today
from app.registration import fit, form, known, letters, rules, service, sort, source

router = APIRouter(prefix="/api/registrations", tags=["registrations"])
MODULES = ("reco", "banking", "bills", "sales", "compliance")
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _reg(ctx: Ctx, rid: int, action: str = "prepare") -> Registration:
    q = select(Registration).where(Registration.id == rid)
    r = ctx.db.scalar(q.with_for_update() if action != "view" else q)
    if r is None:
        raise HTTPException(404, "Registration not found")
    require_any(ctx, r.client_id, action)
    if action != "view" and r.closed_at:
        raise HTTPException(409, "This registration is closed. Open it again first.")
    return r


def _item(ctx: Ctx, iid: int, action: str = "prepare") -> tuple[Registration, RegItem]:
    i = ctx.db.get(RegItem, iid)
    if i is None:
        raise HTTPException(404, "Document not found")
    r = _reg(ctx, i.registration_id, action)
    ctx.db.refresh(i)
    return r, i


def _handles(ctx: Ctx, r: Registration) -> bool:
    """Who may open an Aadhaar: the person handling it, the reporting partner and firm admins. Anyone who can work on it while nobody is named."""
    if ctx.is_firm_admin or ctx.db.get(Client, r.client_id).partner_id == ctx.user.id:
        return True
    return ctx.user.id == r.handler_id if r.handler_id else _edits(ctx, r)


def _edits(ctx: Ctx, r: Registration) -> bool:
    return any(has_permission(ctx, r.client_id, m, "prepare") for m in MODULES)


def _deletes(ctx: Ctx, r: Registration) -> bool:
    """Firm admins and the reporting partner. One with its GSTIN is a record of finished work, so it stays."""
    return not r.gstin and (ctx.is_firm_admin or ctx.db.get(Client, r.client_id).partner_id == ctx.user.id)


def _tracker_url(ctx: Ctx, r: Registration) -> str | None:
    base = (ctx.db.get(Firm, r.firm_id).tracker_url or "").rstrip("/")
    return f"{base}/registrations/{r.tracker_id}" if base and r.tracker_id else None


def _log(ctx: Ctx, r: Registration, what: str, **after) -> None:
    audit(ctx.db, ctx.user, f"registration.{what}", "registration", r.id, client_id=r.client_id, after=after or None)


# ---- the list -------------------------------------------------------------------------------------------------------
@router.get("")
def listing(ctx: Ctx = Depends(current_ctx)):
    db = ctx.db
    q = select(Registration).where(Registration.firm_id == ctx.firm_id)
    see = visible_client_ids(ctx)
    if see is not None:
        q = q.where(Registration.client_id.in_(see or [0]))
    rows = list(db.scalars(q.order_by(Registration.id.desc())))
    names = dict(db.execute(select(Client.id, Client.name).where(Client.id.in_({r.client_id for r in rows} or {0}))).all())
    who = dict(db.execute(select(User.id, User.name).where(User.id.in_({r.handler_id for r in rows if r.handler_id} or {0}))).all())
    out = []
    for r in rows:
        items = service.items_of(db, r)
        st = service.stage(r, items)
        out.append({"id": r.id, "client_id": r.client_id, "client": names[r.client_id], "about": service.about(r.details), "type": form.TYPES.get(r.details.get("reg_type") or ""), "stage": st,
                    "now": service.NOW[st], "next": service.next_step(r, items), "handler": who.get(r.handler_id) or r.tracker_handler, "source": r.source,
                    "needed_by": r.needed_by.isoformat() if r.needed_by else None, "can_delete": _deletes(ctx, r), "arn": r.arn, "tracker_url": _tracker_url(ctx, r)})
    return out


@router.get("/choices")
def choices(ctx: Ctx = Depends(current_ctx)):
    return CHOICES


CHOICES = {"types": form.TYPES, "entities": form.ENTITIES, "members": form.MEMBER, "premises": form.PREMISES, "agreements": form.AGREEMENTS, "places": form.PLACES, "states": form.STATES,
           "reasons": form.REASONS, "activities": form.ACTIVITIES, "composition": form.COMPOSITION, "looks": rules.LOOKS, "papers": rules.PAPERS}


@router.get("/find")
def find(tracker: int, ctx: Ctx = Depends(current_ctx)):
    """For the button in the work tracker, which knows only its own number."""
    r = ctx.db.scalar(select(Registration).where(Registration.firm_id == ctx.firm_id, Registration.tracker_id == tracker))
    if r is None and ctx.db.scalar(select(RegRemoved.id).where(RegRemoved.firm_id == ctx.firm_id, RegRemoved.tracker_id == tracker).limit(1)):
        raise HTTPException(404, "This registration was deleted in My Accountant. To work on it here again, press New registration.")
    if r is None:
        raise HTTPException(404, "This registration has not reached My Accountant yet. It comes within a minute of being saved in Work Tracker.")
    require_any(ctx, r.client_id, "view")
    return {"id": r.id, "client_id": r.client_id}


class NewIn(BaseModel):
    client_id: int
    needed_by: date | None = None


def begin(db, c: Client, **kw) -> Registration:
    """Starts with what is on record of the client."""
    r = Registration(firm_id=c.firm_id, client_id=c.id, details=known.start(c), **kw)
    db.add(r)
    db.flush()
    return r


@router.post("")
def create(body: NewIn, ctx: Ctx = Depends(current_ctx)):
    require_any(ctx, body.client_id, "prepare")
    r = begin(ctx.db, ctx.db.get(Client, body.client_id), needed_by=body.needed_by, created_by=ctx.user.id, handler_id=ctx.user.id)
    _log(ctx, r, "create")
    return {"id": r.id}


# ---- the document rules (firm admin). Before /{rid}, so that "rules" is not taken for a number. ----------------------
@router.get("/rules")
def get_rules(ctx: Ctx = Depends(require_firm_admin)):
    x = service.rules_of(ctx.db, ctx.firm_id)
    u = ctx.db.get(User, x["checked_by"]) if x["checked_by"] else None
    return {**x, "checked_on": x["checked_on"].isoformat(), "check_due": x["check_due"].isoformat(), "checked_by": u.name if u else None, "overdue": x["check_due"] < today(),
            "fields": letters.FIELDS, "choices": CHOICES}


class RulesIn(BaseModel):
    items: list[rules.RuleIn] | None = Field(None, max_length=200)  # None: back to the app's own list
    noc: str = Field(max_length=6000)
    undertaking: str = Field(max_length=6000)
    basis: str = Field(max_length=300)
    rev: int


@router.put("/rules")
def put_rules(body: RulesIn, ctx: Ctx = Depends(require_firm_admin)):
    db = ctx.db
    r = _own_rules(ctx)
    if r.rev != body.rev:
        raise HTTPException(409, "Someone else has changed the rules since you opened them. Open the page again.")
    items = [x.model_dump(mode="json") for x in body.items] if body.items is not None else None
    if items is not None and len({x["key"] for x in items}) != len(items):
        raise HTTPException(400, "Two documents have the same key")
    for name, t in (("consent letter", body.noc), ("undertaking", body.undertaking)):
        odd = letters.unknown(t)
        if odd:
            raise HTTPException(400, f"The {name} has {{{odd[0]}}}, which the app can't fill. Take it out or choose one from the list.")
        if not t.strip():
            raise HTTPException(400, f"The {name} is empty")
    before = {x["key"]: x for x in (r.items if r.items is not None else rules.DEFAULTS)}
    now = {x["key"]: x for x in (items if items is not None else rules.DEFAULTS)}
    r.items = None if items == rules.DEFAULTS else items
    r.noc = None if body.noc.strip() == letters.NOC else body.noc.strip()
    r.undertaking = None if body.undertaking.strip() == letters.UNDERTAKING else body.undertaking.strip()
    r.basis = None if body.basis.strip() == rules.BASIS else body.basis.strip() or None
    r.rev += 1
    audit(db, ctx.user, "registration_rules.set", "registration_rules", r.id,
          before={k: v for k, v in before.items() if now.get(k) != v}, after={**{k: v for k, v in now.items() if before.get(k) != v}, "letters_changed": bool(r.noc or r.undertaking)})
    return {"rev": r.rev}


def _own_rules(ctx: Ctx) -> RegRules:
    r = ctx.db.scalar(select(RegRules).where(RegRules.firm_id == ctx.firm_id).with_for_update())
    if r is None:
        r = RegRules(firm_id=ctx.firm_id)
        ctx.db.add(r)
        ctx.db.flush()
    return r


@router.post("/rules/checked")
def rules_checked(ctx: Ctx = Depends(require_firm_admin)):
    """The person has looked at the Department's latest circulars, and the list is right today."""
    r = _own_rules(ctx)
    r.checked_on, r.checked_by = today(), ctx.user.id
    audit(ctx.db, ctx.user, "registration_rules.checked", "registration_rules", r.id)
    return {"ok": True}


# ---- one registration -----------------------------------------------------------------------------------------------
@router.get("/{rid}")
def one(rid: int, ctx: Ctx = Depends(current_ctx)):
    return _out(ctx, _reg(ctx, rid, "view"))


def _out(ctx: Ctx, r: Registration) -> dict:
    db = ctx.db
    came = sort.rows_of(db, r)  # first: one that is placed meanwhile shows as still being read, not as gone
    c, items, rl = db.get(Client, r.client_id), service.items_of(db, r), service.rules_of(db, r.firm_id)
    got = service.files_of(db, items)
    st, inside = service.stage(r, items), _handles(ctx, r)
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_({x for x in (r.handler_id, *(i.checked_by for i in items)) if x} or {0}))).all())
    drafts = {d.id: d.status for d in db.scalars(select(Draft).where(Draft.id.in_([i.draft_id for i in items if i.draft_id] or [0])))}
    ok, n = service.counted(items)
    login = db.scalar(select(PortalAccess.id).where(PortalAccess.client_id == c.id, PortalAccess.level == "admin").limit(1)) is not None

    def item(i: RegItem) -> dict:
        text = service.letter(db, r, i) if i.paper else None
        return {"id": i.id, "key": i.key, "name": i.name, "help": i.help, "must": i.must, "private": i.private, "photo": i.photo, "upload": i.upload, "paper": i.paper, "off": i.off,
                "own": i.key.startswith("own:"), "status": i.status, "reply": i.reply, "checked_by": names.get(i.checked_by), "locked": i.private and not inside,
                "letter": text, "draft_id": i.draft_id, "draft": drafts.get(i.draft_id), "sent_at": i.sent_at.isoformat() if i.sent_at else None,
                "files": [{"id": f.id, "filename": f.filename, "size": f.size, "state": f.state, "found": f.found, "from_client": f.uploaded_by_portal is not None, "from_tracker": f.tracker_file_id is not None,
                           "at": f.created_at.isoformat()} for f in got.get(i.id, [])]}

    edits = _edits(ctx, r) and not r.closed_at
    full, filled = known.fill(r.details, c.tracker_details) if edits and not r.arn else (None, [])
    return {"id": r.id, "client_id": r.client_id, "client": c.name, "filled": {"details": full, "what": filled, "gaps": form.gaps(full)} if filled else None, "title": service.title(r), "about": service.about(r.details), "type": form.TYPES.get(r.details.get("reg_type") or ""),
            "stage": st, "now": service.NOW[st], "next": service.next_step(r, items), "source": r.source, "handler_id": r.handler_id, "handler": names.get(r.handler_id) or r.tracker_handler,
            "needed_by": r.needed_by.isoformat() if r.needed_by else None, "details": r.details, "rev": r.rev, "gaps": form.gaps(r.details), "open_to_client": r.open_to_client,
            "answered_at": service._iso(r.answered_at), "confirmed": r.confirmed_at is not None, "list_sent_at": service._iso(r.list_sent_at), "items": [item(i) for i in items],
            "tracker_files": sort.shown(came, items, inside),
            "ready": ok, "needed": n, "changed": service.changed(r, items, rl["items"]), "basis": rl["basis"], "login": login, "address": form.address(r.details),
            "sheet": form.sheet(r.details) if st not in ("details",) else [], "otp": service.otp(r), "can_edit": edits, "closed": r.closed_at is not None,
            "closed_note": r.closed_note, "tracker_url": _tracker_url(ctx, r), "can_delete": _deletes(ctx, r),
            "signs_by": "digital signature (DSC)" if r.details.get("entity") in ("company", "opc", "llp") else "DSC, e-sign or EVC",
            **{k: service._iso(v) for k, v in service.dates(r).items()},
            **{k: getattr(r, k) for k in ("trn", "arn", "gstin", "query_note")}, **{k: service._iso(getattr(r, k)) for k in ("trn_on", "arn_on", "query_on", "replied_on", "gstin_on", "bank_added_on")}}


class DetailsPut(BaseModel):
    details: form.DetailsIn
    needed_by: date | None = None
    rev: int
    confirm: bool = False


@router.put("/{rid}/details")
def put_details(rid: int, body: DetailsPut, ctx: Ctx = Depends(current_ctx)):
    r = _reg(ctx, rid)
    if r.arn:
        raise HTTPException(409, "The application is filed, so its answers stay as they were")
    if r.rev != body.rev:
        raise HTTPException(409, "The client or someone else has changed these answers since you opened them. Copy what you typed, then open the page again.")
    d = form.clean(body.details)
    if body.confirm and form.core_gaps(d):
        raise HTTPException(400, f"Still open: {', '.join(form.core_gaps(d))}")
    old = r.details
    r.details, r.needed_by, r.rev = d, body.needed_by, r.rev + 1
    if body.confirm:
        r.confirmed_at, r.open_to_client = r.confirmed_at or utcnow(), False
        service.sync(ctx.db, r, service.rules_of(ctx.db, r.firm_id)["items"])
        _recheck(ctx, r, old)
        _sort(ctx, r)
    _log(ctx, r, "confirm" if body.confirm else "details", changed=[k for k in d if d[k] != old.get(k)])
    return {"rev": r.rev, "gaps": form.gaps(d)}


def _recheck(ctx: Ctx, r: Registration, old: dict) -> None:
    """The files are looked at again when the answers they are compared with have changed. What a person ticked stays."""
    if old == r.details:
        return
    items = [i for i in service.items_of(ctx.db, r) if i.status == "check" and not i.off]
    jobs = [_read(ctx, f) for fs in service.files_of(ctx.db, items).values() for f in fs]
    if jobs:
        _run(ctx, jobs)


def _sort(ctx: Ctx, r: Registration) -> None:
    """Files from the work tracker that have no place yet are tried again with the list as it is now."""
    jobs = sort.queue(ctx.db, r, [f for f in sort.rows_of(ctx.db, r) if f.state == "new"], ctx.user.id)
    if jobs:
        _run(ctx, jobs)


def _read(ctx: Ctx, f: RegFile) -> Job:
    job = Job(firm_id=f.firm_id, client_id=f.client_id, type="registration_read", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    f.job_id, f.state = job.id, "reading"
    ctx.db.flush()
    return job


@router.post("/{rid}/update-list")
def update_list(rid: int, ctx: Ctx = Depends(current_ctx)):
    """A person takes over what the rules ask for now."""
    r = _reg(ctx, rid)
    rl = service.rules_of(ctx.db, r.firm_id)["items"]
    diff = service.changed(r, service.items_of(ctx.db, r), rl)
    if diff:
        service.sync(ctx.db, r, rl)
        _log(ctx, r, "list_updated", **diff)
        _sort(ctx, r)
    return {"ok": True}


class HandlerIn(BaseModel):
    user_id: int | None


@router.put("/{rid}/handler")
def set_handler(rid: int, body: HandlerIn, ctx: Ctx = Depends(current_ctx)):
    r = _reg(ctx, rid)
    if body.user_id is not None and body.user_id not in {p["id"] for p in _people(ctx, r)}:
        raise HTTPException(404, "This person can't open the client")
    _log(ctx, r, "handler", handler=body.user_id)
    r.handler_id = body.user_id
    return {"ok": True}


def _people(ctx: Ctx, r: Registration) -> list[dict]:
    from app.core.deps import with_access

    ids = with_access(ctx.db, ctx.db.get(Client, r.client_id))
    return [{"id": u.id, "name": u.name} for u in ctx.db.scalars(select(User).where(User.id.in_(ids or {0})).order_by(User.name))]


@router.get("/{rid}/people")
def people(rid: int, ctx: Ctx = Depends(current_ctx)):
    return _people(ctx, _reg(ctx, rid, "view"))


@router.get("/{rid}/client-view")
def client_view(rid: int, ctx: Ctx = Depends(current_ctx)):
    """The page as the client sees it."""
    return service.client_view(ctx.db, _reg(ctx, rid, "view"))


# ---- to the client --------------------------------------------------------------------------------------------------
class SendIn(BaseModel):
    what: Literal["questions", "list", "letter", "again"]
    how: Literal["login", "email", "whatsapp"]
    item_id: int | None = None


@router.post("/{rid}/send")
def send(rid: int, body: SendIn, ctx: Ctx = Depends(current_ctx)):
    """Shows it in the client's login, and gives the message for email or WhatsApp, which a person then sends."""
    r = _reg(ctx, rid)
    db = ctx.db
    c = db.get(Client, r.client_id)
    items = service.items_of(db, r)
    i = next((x for x in items if x.id == body.item_id), None)
    if body.what == "questions":
        if r.confirmed_at:
            raise HTTPException(409, "The answers are confirmed already")
        r.open_to_client, r.answered_at = True, None
        ask = ["Please answer a few questions about your business for the GST registration."]
    elif body.what == "list":
        if not r.confirmed_at:
            raise HTTPException(409, "Save the details first, so that the list is right")
        r.list_sent_at = r.list_sent_at or utcnow()
        want = [x for x in items if not x.off and not x.paper and x.status in ("missing", "again")]
        if not want:
            raise HTTPException(400, "Nothing on the list is waiting for the client")
        ask = ["For the GST registration we need these documents:", "", *[_line(n, x) for n, x in enumerate(want, 1)]]
    else:
        if i is None or i.off:
            raise HTTPException(404, "Document not found")
        if body.what == "again":
            if i.status != "again":
                raise HTTPException(409, "Say first what is wrong with it")
            ask = [f"Please send this again for the GST registration: {i.name}.", i.reply or ""]
        else:
            if not i.paper or service.letter(db, r, i) is None:
                raise HTTPException(409, "This letter is not ready yet")
            i.sent_at = i.sent_at or utcnow()
            ask = [f"Please get this signed for the GST registration: {_plain(i)}.", "Print it, have it signed, and send back a clear scan of the whole page."]
    _log(ctx, r, f"send_{body.what}", how=body.how, item=i.name if i else None)
    text = "\n".join(["Dear Sir / Madam,", "", *ask]).strip()
    end = "Please open your client login, then GST registration."
    group = _tell(ctx, c, "\n".join(ask).strip() + "\n\n" + end) if body.how == "login" else None
    contacts = [{"name": x.name, "email": x.email, "mobile": x.mobile} for x in db.scalars(select(ClientContact).where(ClientContact.client_id == c.id).order_by(ClientContact.id))]
    return {"subject": f"GST registration of {c.name}", "text": f"{text}\n\nYou can send it in your client login, or reply here with the file.", "contacts": contacts, "group": group}


def _line(n: int, i: RegItem) -> str:
    return f"{n}. {i.name}" + ("" if i.must else " (can come later)") + (f"\n   {i.reply if i.status == 'again' and i.reply else i.help}" if (i.reply and i.status == "again") or i.help else "")


def _plain(i: RegItem) -> str:
    return re.sub(r",? signed$", "", i.name)


def _tell(ctx: Ctx, c: Client, text: str) -> str | None:
    """Also written in the newest group with the client that this person is in. The groups are only between those people."""
    g = ctx.db.scalar(select(ChatGroup).join(ChatMember, ChatMember.group_id == ChatGroup.id).where(
        ChatGroup.client_id == c.id, ChatGroup.with_client, ChatMember.user_id == ctx.user.id, ChatMember.left_at.is_(None)).order_by(ChatGroup.id.desc()).limit(1))
    if g is None:
        return None
    m = ChatMessage(firm_id=g.firm_id, client_id=g.client_id, group_id=g.id, user_id=ctx.user.id, body=text[:4000])
    ctx.db.add(m)
    ctx.db.flush()
    ctx.db.scalar(select(ChatMember).where(ChatMember.group_id == g.id, ChatMember.user_id == ctx.user.id)).read_id = m.id
    return g.name


@router.get("/{rid}/checklist.pdf")
def checklist_pdf(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _reg(ctx, rid, "view")
    if not r.confirmed_at:
        raise HTTPException(409, "Save the details first, so that the list is right")
    c, firm = ctx.db.get(Client, r.client_id), ctx.db.get(Firm, r.firm_id)
    esc = doc.escape
    rows = "".join(f"<tr><td>{n}</td><td><b>{esc(i.name)}</b>{'<br>' + esc(i.help) if i.help else ''}</td><td>{'Needed' if i.must else 'Can come later'}</td></tr>"
                   for n, i in enumerate((x for x in service.items_of(ctx.db, r) if not x.off), 1))
    kind = ", ".join(x for x in (form.TYPES.get(r.details["reg_type"]), service.about(r.details), form.PLACES.get(form.place(r.details))) if x)
    html = (f"<h3>Documents for GST registration</h3><p><b>{esc(c.name)}</b><br>{esc(kind)}</p><table><tr><th>No.</th><th>Document</th><th>When</th></tr>{rows}</table>"
            f"<p>Photos as JPG. All other papers as PDF or clear photos, every page complete.</p><p>{esc(firm.name)}</p>")
    _log(ctx, r, "list_downloaded")
    return _file(doc.pdf(doc.blocks(html), "Documents for GST registration"), f"GST registration documents, {fit.safe(c.name)}.pdf", "application/pdf")


# ---- the documents --------------------------------------------------------------------------------------------------
class ItemIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    help: str = Field("", max_length=400)
    must: bool = True


@router.post("/{rid}/items")
def add_item(rid: int, body: ItemIn, ctx: Ctx = Depends(current_ctx)):
    r = _reg(ctx, rid)
    if not r.confirmed_at:
        raise HTTPException(409, "Save the details first")
    i = RegItem(firm_id=r.firm_id, client_id=r.client_id, registration_id=r.id, key=f"own:{secrets.token_hex(6)}", position=500, name=" ".join(body.name.split()), help=body.help.strip() or None, must=body.must)
    ctx.db.add(i)
    ctx.db.flush()
    _log(ctx, r, "item_added", name=i.name)
    return {"id": i.id}


@router.delete("/items/{iid}")
def remove_item(iid: int, ctx: Ctx = Depends(current_ctx)):
    r, i = _item(ctx, iid)
    if not i.key.startswith("own:"):
        raise HTTPException(409, "This one comes from the document rules")
    fs = service.files_of(ctx.db, [i]).get(i.id, [])
    if fs:
        raise HTTPException(409, "Remove its files first")
    _log(ctx, r, "item_removed", name=i.name)
    ctx.db.delete(i)
    return {"ok": True}


def _locked(ctx: Ctx, r: Registration, i: RegItem) -> None:
    if i.private and not _handles(ctx, r):
        raise HTTPException(403, "Only the person handling this registration, the reporting partner and firm admins can open an Aadhaar")


@router.post("/items/{iid}/files")
async def upload(iid: int, uploads: list[UploadFile] = File(..., alias="files"), ctx: Ctx = Depends(current_ctx)):
    r, i = _item(ctx, iid)
    good = [await files.read(u) for u in uploads[: service.MAX_FILES]]
    new = [f for name, data in good if (f := service.keep(ctx.db, i, name, files.save(r.firm_id, name, data), uploaded_by=ctx.user.id))]
    _log(ctx, r, "file_added", item=i.name, files=[f.filename for f in new])
    _run(ctx, [_read(ctx, f) for f in new])
    return {"added": len(new)}


@router.get("/{rid}/client-files")
def client_files(rid: int, q: str = "", ctx: Ctx = Depends(current_ctx)):
    """What came by the login, WhatsApp or email, and the Master Documents."""
    r = _reg(ctx, rid, "view")
    rows = select(PortalDoc).where(PortalDoc.client_id == r.client_id, PortalDoc.cleared_at.is_(None))
    for w in q.split()[:8]:
        rows = rows.where(or_(PortalDoc.filename.icontains(w, autoescape=True), PortalDoc.title.icontains(w, autoescape=True)))
    tree = {f.id: f for f in folders.all_of(ctx.db, r.client_id)}
    return [{"id": p.id, "filename": p.filename, "size": p.size, "at": p.created_at.isoformat(),
             "where": " / ".join(folders.path_of(tree, p.folder_id)) if p.folder_id else "Master Documents"} for p in ctx.db.scalars(rows.order_by(PortalDoc.id.desc()).limit(60))]


class PickIn(BaseModel):
    doc_id: int


@router.post("/items/{iid}/pick")
def pick(iid: int, body: PickIn, ctx: Ctx = Depends(current_ctx)):
    r, i = _item(ctx, iid)
    p = ctx.db.get(PortalDoc, body.doc_id)
    if p is None or p.client_id != r.client_id or p.cleared_at:
        raise HTTPException(404, "File not found")
    f = service.keep(ctx.db, i, p.filename, {"storage_key": storage.again(p.storage_key), "sha256": p.sha256, "size": p.size}, uploaded_by=ctx.user.id)
    if f is None:
        raise HTTPException(409, "This file is there already")
    _log(ctx, r, "file_added", item=i.name, files=[f.filename])
    _run(ctx, [_read(ctx, f)])
    return {"ok": True}


def _tracker_file(ctx: Ctx, tid: int, action: str = "prepare") -> tuple[Registration, RegTrackerFile]:
    f = ctx.db.get(RegTrackerFile, tid)
    if f is None or f.state == "placed":
        raise HTTPException(404, "File not found. It may have been placed already.")
    r = _reg(ctx, f.registration_id, action)
    if f.private and not _handles(ctx, r):
        raise HTTPException(403, "Only the person handling this registration, the reporting partner and firm admins can open an Aadhaar")
    return r, f


@router.get("/tracker-files/{tid}")
def tracker_file(tid: int, ctx: Ctx = Depends(current_ctx)):
    r, f = _tracker_file(ctx, tid, "view")
    out = files.give(f.filename, source.data(ctx.db, f))
    _log(ctx, r, "file_opened", file=f.filename)
    return out


class PlaceIn(BaseModel):
    item_ids: list[int] = Field(max_length=40)  # empty: not needed here


@router.post("/tracker-files/{tid}/place")
def place_tracker_file(tid: int, body: PlaceIn, ctx: Ctx = Depends(current_ctx)):
    """A person says which documents it is, or that it isn't needed."""
    r, f = _tracker_file(ctx, tid)
    items = [i for i in service.items_of(ctx.db, r) if i.id in body.item_ids and not i.off]
    if len(items) != len(set(body.item_ids)):
        raise HTTPException(404, "Document not found")
    if f.state == "sorting":
        raise HTTPException(409, "The app is still reading this file")
    for i in items:
        _locked(ctx, r, i)
    if not items:
        f.state = "aside"
        _log(ctx, r, "file_aside", file=f.filename)
        return {"ok": True}
    new = sort.place(ctx.db, r, f, items, uploaded_by=ctx.user.id)
    _log(ctx, r, "file_added", item=", ".join(i.name for i in items), files=[f.filename])
    _run(ctx, [_read(ctx, n) for n in new])
    return {"ok": True}


class MoveIn(BaseModel):
    item_id: int


@router.post("/files/{fid}/move")
def move_file(fid: int, body: MoveIn, ctx: Ctx = Depends(current_ctx)):
    """It came under the wrong document."""
    r, i, f = _reg_file(ctx, fid)
    to = ctx.db.get(RegItem, body.item_id)
    if to is None or to.registration_id != r.id or to.off or to.id == i.id:
        raise HTTPException(404, "Document not found")
    if r.arn:
        raise HTTPException(409, "The application is filed, so its papers stay")
    _locked(ctx, r, to)
    n = service.keep(ctx.db, to, f.filename, {"storage_key": storage.again(f.storage_key) if f.storage_key else None, "sha256": f.sha256, "size": f.size}, tracker_file_id=f.tracker_file_id, uploaded_by=f.uploaded_by,
                     uploaded_by_portal=f.uploaded_by_portal)
    key = service.drop(ctx.db, i, f)
    _log(ctx, r, "file_moved", item=i.name, to=to.name, file=f.filename)
    if n:
        _run(ctx, [_read(ctx, n)])
    else:
        ctx.db.commit()
    files.remove([key])
    return {"ok": True}


def _reg_file(ctx: Ctx, fid: int, action: str = "prepare") -> tuple[Registration, RegItem, RegFile]:
    f = ctx.db.get(RegFile, fid)
    if f is None:
        raise HTTPException(404, "File not found")
    r, i = _item(ctx, f.item_id, action)
    _locked(ctx, r, i)
    return r, i, f


@router.get("/files/{fid}")
def get_file(fid: int, ctx: Ctx = Depends(current_ctx)):
    r, i, f = _reg_file(ctx, fid, "view")
    out = files.give(f.filename, source.data(ctx.db, f))
    _log(ctx, r, "file_opened", item=i.name, file=f.filename)
    return out


@router.delete("/files/{fid}")
def remove_file(fid: int, ctx: Ctx = Depends(current_ctx)):
    r, i, f = _reg_file(ctx, fid)
    if r.arn:
        raise HTTPException(409, "The application is filed, so its papers stay")
    _log(ctx, r, "file_removed", item=i.name, file=f.filename)
    key = service.drop(ctx.db, i, f)
    ctx.db.commit()
    files.remove([key])
    return {"ok": True}


SIGNED = {"names": "Names and address match the documents", "all": "Everyone who must sign has signed", "clear": "The whole page is readable"}


class OkIn(BaseModel):
    seen: list[str] = Field(default_factory=list, max_length=5)  # for a signed letter: each of SIGNED


@router.post("/items/{iid}/ok")
def ok(iid: int, body: OkIn, ctx: Ctx = Depends(current_ctx)):
    """A person has opened it and it is right."""
    r, i = _item(ctx, iid)
    _locked(ctx, r, i)
    if not service.files_of(ctx.db, [i]).get(i.id):
        raise HTTPException(409, "There is no file yet")
    if i.paper and set(SIGNED) - set(body.seen):
        raise HTTPException(400, f"Check first: {next(v for k, v in SIGNED.items() if k not in body.seen)}")
    i.status, i.reply, i.checked_by, i.checked_at = "ok", None, ctx.user.id, utcnow()
    _log(ctx, r, "ok", item=i.name)
    return {"ok": True}


@router.post("/items/{iid}/undo")
def undo(iid: int, ctx: Ctx = Depends(current_ctx)):
    r, i = _item(ctx, iid)
    if i.status == "ok":
        i.status, i.checked_by, i.checked_at = "check", None, None
        _log(ctx, r, "undo", item=i.name)
    return {"ok": True}


class AgainIn(BaseModel):
    reply: str = Field(min_length=3, max_length=300)


@router.post("/items/{iid}/again")
def again(iid: int, body: AgainIn, ctx: Ctx = Depends(current_ctx)):
    r, i = _item(ctx, iid)
    i.status, i.reply, i.checked_by, i.checked_at = "again", " ".join(body.reply.split()), None, None
    if i.paper:
        i.sent_at = i.sent_at or utcnow()
    _log(ctx, r, "again", item=i.name, reply=i.reply)
    return {"ok": True}


# ---- the letters ----------------------------------------------------------------------------------------------------
@router.get("/items/{iid}/letter.{kind}")
def letter(iid: int, kind: Literal["docx", "pdf"], ctx: Ctx = Depends(current_ctx)):
    r, i = _item(ctx, iid, "view")
    return letter_file(ctx.db, r, i, kind)


def letter_file(db, r: Registration, i: RegItem, kind: str) -> Response:
    t = service.letter(db, r, i) if i.paper else None
    if t is None:
        raise HTTPException(409, "This letter is not ready yet")
    c = db.get(Client, r.client_id)
    bs, name = doc.blocks(t["html"]), f"{fit.safe(_plain(i))}, {fit.safe(c.name)}"
    mine = logo.of(c) if i.paper != "noc" else None  # the owner of the premises writes that one, not the client
    return _file(doc.word(bs, logo=mine), f"{name}.docx", WORD) if kind == "docx" else _file(doc.pdf(bs, name, logo=mine), f"{name}.pdf", "application/pdf")


@router.post("/items/{iid}/draft")
def start_draft(iid: int, ctx: Ctx = Depends(current_ctx)):
    """A resolution or an authorisation is written under Drafting, with the person's own AI login and the private details hidden."""
    r, i = _item(ctx, iid)
    if i.paper not in ("resolution", "authority"):
        raise HTTPException(409, "This letter is filled by itself")
    if i.draft_id and ctx.db.get(Draft, i.draft_id):
        return {"id": i.draft_id}
    c = ctx.db.get(Client, r.client_id)
    d = Draft(firm_id=r.firm_id, client_id=r.client_id, kind=i.paper, title=f"{_plain(i)}, GST registration of {c.name}"[:300], facts=letters.facts(r.details, i.paper), created_by=ctx.user.id)
    ctx.db.add(d)
    ctx.db.flush()
    i.draft_id = d.id
    audit(ctx.db, ctx.user, "draft.start", "draft", d.id, client_id=d.client_id, after={"registration": r.id, "paper": i.paper})
    return {"id": d.id}


# ---- at the portal --------------------------------------------------------------------------------------------------
class OtpIn(BaseModel):
    wanted: Literal["mobile", "email", "both"]


@router.post("/{rid}/otp")
def ask_otp(rid: int, body: OtpIn, ctx: Ctx = Depends(current_ctx)):
    """The client is asked in their login. What they type is shown here for ten minutes and is then gone."""
    r = _reg(ctx, rid)
    service.otp_ask(r, body.wanted)
    group = _tell(ctx, ctx.db.get(Client, r.client_id), "The GST portal has sent an OTP. Please open your client login, then GST registration, and type it there. It is valid for 10 minutes.")
    _log(ctx, r, "otp_asked", wanted=body.wanted)
    return {**service.otp(r), "group": group}


@router.delete("/{rid}/otp")
def otp_used(rid: int, ctx: Ctx = Depends(current_ctx)):
    service.otp_clear(_reg(ctx, rid))
    return {"ok": True}


def _uploads(ctx: Ctx, r: Registration) -> list[RegItem]:
    return [i for i in service.items_of(ctx.db, r) if i.upload and not i.off and i.status == "ok"]


def _made(ctx: Ctx, r: Registration, i: RegItem) -> tuple[str, bytes, bool]:
    _locked(ctx, r, i)
    return fit.ready(_plain(i), i.photo, [(f.filename, source.data(ctx.db, f)) for f in service.files_of(ctx.db, [i]).get(i.id, [])])


@router.get("/{rid}/uploads")
def uploads_list(rid: int, ctx: Ctx = Depends(current_ctx)):
    """Each file as the portal takes it: named, in the right format and small enough."""
    r = _reg(ctx, rid, "view")
    out = []
    for i in _uploads(ctx, r):
        try:
            name, data, fits = _made(ctx, r, i)
            out.append({"item_id": i.id, "name": name, "size": len(data), "problem": None if fits else f"Larger than the portal's limit of {'100 KB' if i.photo else '1 MB'}. Ask for a smaller scan."})
        except HTTPException as e:
            out.append({"item_id": i.id, "name": i.name, "size": None, "problem": e.detail})
    return out


@router.get("/{rid}/uploads.zip")
def uploads_zip(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _reg(ctx, rid, "view")
    b, seen = io.BytesIO(), set()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_STORED) as z:
        for i in _uploads(ctx, r):
            name, data, _ = _made(ctx, r, i)
            z.writestr(name if name not in seen else f"{i.id} {name}", data)
            seen.add(name)
    if not seen:
        raise HTTPException(409, "No document is ready yet")
    _log(ctx, r, "uploads_downloaded", files=sorted(seen))
    return _file(b.getvalue(), f"For the GST portal, {fit.safe(ctx.db.get(Client, r.client_id).name)}.zip", "application/zip")


@router.get("/items/{iid}/upload")
def upload_one(iid: int, ctx: Ctx = Depends(current_ctx)):
    r, i = _item(ctx, iid, "view")
    name, data, _ = _made(ctx, r, i)
    _log(ctx, r, "uploads_downloaded", files=[name])
    return _file(data, name, "application/octet-stream")


class PortalIn(BaseModel):
    """What the portal gave. Only what is sent is changed; null empties it."""

    trn: str | None = Field(None, max_length=20)
    trn_on: date | None = None
    arn: str | None = Field(None, max_length=20)
    arn_on: date | None = None
    query_on: date | None = None
    query_note: str | None = Field(None, max_length=4000)
    replied_on: date | None = None
    gstin: str | None = Field(None, max_length=20)
    gstin_on: date | None = None
    bank_added_on: date | None = None


@router.put("/{rid}/portal")
def put_portal(rid: int, body: PortalIn, ctx: Ctx = Depends(current_ctx)):
    r = _reg(ctx, rid)
    new = body.model_dump(exclude_unset=True)
    for k in ("trn", "arn", "gstin"):
        if k in new:
            new[k] = re.sub(r"\s", "", new[k] or "").upper() or None
    if new.get("trn") and not re.fullmatch(r"[A-Z0-9]{15}", new["trn"]):
        raise HTTPException(400, "A TRN has 15 letters and numbers")
    if new.get("arn") and not re.fullmatch(r"[A-Z0-9]{15}", new["arn"]):
        raise HTTPException(400, "An ARN has 15 letters and numbers")
    if new.get("gstin") and not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]", new["gstin"]):
        raise HTTPException(400, "This does not look like a GSTIN. It has 15 letters and numbers, such as 29ABCDE1234F1Z5.")
    if new.get("gstin") and r.details["pan"] and new["gstin"][2:12] != r.details["pan"]:
        raise HTTPException(400, f"The PAN inside this GSTIN is {new['gstin'][2:12]}, but the form says {r.details['pan']}")
    if any(isinstance(v, date) and v > today() for v in new.values()):
        raise HTTPException(400, "The date can't be in the future")
    if new.get("arn") and not r.confirmed_at:
        raise HTTPException(409, "Save the details first")
    for k in ("trn", "arn", "gstin"):  # the day it was typed, unless told otherwise
        if new.get(k):
            new.setdefault(f"{k}_on", getattr(r, f"{k}_on") or today())
        elif k in new:
            new[f"{k}_on"] = None
    if new.get("query_on") and new["query_on"] != r.query_on:
        new.setdefault("replied_on", None)
    for k, v in new.items():
        setattr(r, k, v)
    note = None
    c = ctx.db.get(Client, r.client_id)
    if new.get("gstin") and not c.gstin:
        c.gstin, note = new["gstin"], "The GSTIN is also saved on the client now."
        audit(ctx.db, ctx.user, "client.gstin", "client", c.id, client_id=c.id, before={"gstin": None}, after={"gstin": c.gstin})
    if r.arn or r.gstin:
        service.otp_clear(r)
        r.open_to_client = False
    _log(ctx, r, "portal", **{k: v.isoformat() if isinstance(v, date) else v for k, v in new.items()})
    return {"ok": True, "note": note}


@router.post("/{rid}/certificate")
async def certificate(rid: int, uploads: list[UploadFile] = File(..., alias="files"), ctx: Ctx = Depends(current_ctx)):
    """The certificate goes into the client's Master Documents, for the company's admin."""
    r = _reg(ctx, rid)
    if not r.gstin:
        raise HTTPException(409, "Save the GSTIN first")
    for u in uploads[:3]:
        name, data = await files.read(u)
        d = PortalDoc(firm_id=r.firm_id, client_id=r.client_id, category="GST", title=f"GST registration certificate, {r.gstin}"[:200], admin_only=True, uploaded_by=ctx.user.id,
                      **files.save(r.firm_id, name, data))
        ctx.db.add(d)
        ctx.db.flush()
        audit(ctx.db, ctx.user, "portal_doc.add", "portal_doc", d.id, client_id=r.client_id, after={"filename": name, "title": d.title})
    return {"ok": True}


class CloseIn(BaseModel):
    note: str = Field(min_length=3, max_length=300)


@router.post("/{rid}/close")
def close(rid: int, body: CloseIn, ctx: Ctx = Depends(current_ctx)):
    r = _reg(ctx, rid)
    r.closed_at, r.closed_note, r.open_to_client = utcnow(), body.note.strip(), False
    service.otp_clear(r)
    _log(ctx, r, "close", note=r.closed_note)
    return {"ok": True}


@router.delete("/{rid}")
def delete_one(rid: int, ctx: Ctx = Depends(current_ctx)):
    """For good, with its papers. The work tracker keeps its own, and does not bring it back here."""
    r = _reg(ctx, rid, "view")
    ctx.db.refresh(r, with_for_update=True)
    if r.gstin:
        raise HTTPException(409, "The GSTIN has come, so this registration stays as the record")
    if not _deletes(ctx, r):
        raise HTTPException(403, "Only firm admins and the reporting partner can delete a registration")
    audit(ctx.db, ctx.user, "registration.delete", "registration", r.id, client_id=r.client_id, before={"title": service.title(r), "source": r.source, "tracker_id": r.tracker_id, "arn": r.arn})
    keys = service.remove(ctx.db, r)
    ctx.db.commit()
    files.remove(keys)
    return {"ok": True}


@router.post("/{rid}/reopen")
def reopen(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _reg(ctx, rid, "view")
    if not _edits(ctx, r):
        raise HTTPException(403, "You do not have prepare permission on this client")
    r.closed_at = r.closed_note = None
    _log(ctx, r, "reopen")
    return {"ok": True}
