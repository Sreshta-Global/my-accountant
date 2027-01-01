"""The firm's work tracker sends each shared client's compliance status here, and reads back what clients sent.

The tracker calls with a key that opens only these routes, for that one firm. This app never calls the tracker, and
nothing here returns anything of a client beyond its name and the files sent for the tracker's own requests."""

import hashlib
import re
import secrets
from dataclasses import dataclass

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import signin, user_access
from app.api.auth import client_pan
from app.core import logo
from app.core.audit import audit
from app.core.db import get_db, set_tenant
from app.core.deps import Ctx, require_firm_admin
from app.drafting import doc, notices
from app.jobs.runner import enqueue
from app.models import AuditEvent, Client, ClientTaskFile, ComplianceItem, Draft, PortalDoc, PortalRequest, RegItem, Registration, TrackerClient, TrackerKey, own_books, utcnow
from app.portal import compliance, files, tasks
from app.portal.view import today
from app.proposals import service as proposals
from app.registration import form, known, outline
from app.registration import service as registration

router = APIRouter(tags=["tracker"])


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


# ---- the key (firm admins) ------------------------------------------------------------------------------------------
def _live(db: Session, firm_id: int) -> TrackerKey | None:
    return db.scalar(select(TrackerKey).where(TrackerKey.firm_id == firm_id, TrackerKey.revoked_at.is_(None)).order_by(TrackerKey.id.desc()))


@router.get("/api/admin/tracker")
def overview(ctx: Ctx = Depends(require_firm_admin)):
    k = _live(ctx.db, ctx.firm_id)
    n = len(list(ctx.db.scalars(select(TrackerClient.id).where(TrackerClient.firm_id == ctx.firm_id))))
    return {"connected": k is not None, "created_at": k.created_at.isoformat() if k else None,
            "last_seen_at": k.last_seen_at.isoformat() if k and k.last_seen_at else None, "clients": n}


@router.post("/api/admin/tracker/key")
def new_key(ctx: Ctx = Depends(require_firm_admin)):
    """Shown once. A new key replaces the old one, which stops working."""
    drop_key(ctx)
    key = "mat_" + secrets.token_urlsafe(32)
    k = TrackerKey(firm_id=ctx.firm_id, key_hash=_hash(key), created_by=ctx.user.id)
    ctx.db.add(k)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "tracker.key.create", "tracker_key", k.id)
    return {"key": key}


@router.delete("/api/admin/tracker/key")
def drop_key(ctx: Ctx = Depends(require_firm_admin)):
    k = _live(ctx.db, ctx.firm_id)
    if k:
        k.revoked_at = utcnow()
        audit(ctx.db, ctx.user, "tracker.key.revoke", "tracker_key", k.id)
        ctx.db.flush()
    return {"ok": True}


# ---- called by the tracker ------------------------------------------------------------------------------------------
@dataclass
class Tracker:
    db: Session
    firm_id: int
    key: TrackerKey
    by: str  # who clicked in the tracker, as it says; kept in the audit trail only

    def log(self, action: str, entity_type: str, entity_id=None, client_id: int | None = None, after: dict | None = None) -> None:
        self.db.add(AuditEvent(firm_id=self.firm_id, client_id=client_id, user_email=f"work tracker: {self.by}"[:254], action=f"tracker.{action}",
                               entity_type=entity_type, entity_id=None if entity_id is None else str(entity_id), after=after))
        self.db.flush()

    def link(self, tracker_id: int) -> TrackerClient | None:
        return self.db.scalar(select(TrackerClient).where(TrackerClient.firm_id == self.firm_id, TrackerClient.tracker_id == tracker_id))


def tracker(authorization: str | None = Header(None), x_tracker_user: str = Header("automatic"), db: Session = Depends(get_db)) -> Tracker:
    key = (authorization or "").removeprefix("Bearer ").strip()
    if not key.startswith("mat_"):
        raise HTTPException(401, "Key missing")
    set_tenant(db, None, True)  # find the key across firms, then work inside its firm only
    k = db.scalar(select(TrackerKey).where(TrackerKey.key_hash == _hash(key)))
    if k is None or k.revoked_at:
        raise HTTPException(401, "This key is not valid. Make a new one in My Accountant, under Connect.")
    set_tenant(db, k.firm_id)
    k.last_seen_at = utcnow()
    return Tracker(db=db, firm_id=k.firm_id, key=k, by=x_tracker_user)


@router.get("/api/tracker/state")
def state(t: Tracker = Depends(tracker)):
    return {**compliance.state(t.db, t.firm_id), "tasks": tasks.for_tracker(t.db, t.firm_id),
            "drafts": notices.drafts_for_tracker(t.db, t.firm_id), "details": True, "people": True, "registrations": registration.for_tracker(t.db, t.firm_id),
            "proposals": proposals.for_tracker(t.db, t.firm_id),
            "pans": sorted({p for c in t.db.scalars(select(Client).where(Client.firm_id == t.firm_id)) if (p := client_pan(c))})}


@router.get("/api/tracker/clients")
def clients(t: Tracker = Depends(tracker)):
    """Clients here that aren't matched yet, to pick from when the PAN doesn't settle it."""
    taken = select(TrackerClient.client_id).where(TrackerClient.firm_id == t.firm_id)
    return [{"id": c.id, "name": c.name, "pan": client_pan(c)}
            for c in t.db.scalars(select(Client).where(Client.firm_id == t.firm_id, Client.id.not_in(taken)).order_by(Client.name))]


class AddRow(BaseModel):
    id: int
    name: str = Field(min_length=1, max_length=200)
    pan: str = Field(pattern=r"^[A-Z]{5}\d{4}[A-Z]$")
    gstin: str | None = Field(None, max_length=20)


class AddIn(BaseModel):
    clients: list[AddRow] = Field(max_length=3000)
    save: bool = False


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("private", "pvt").replace("limited", "ltd").replace("&", "and"))


@router.post("/api/tracker/clients/add")
def add_clients(body: AddIn, t: Tracker = Depends(tracker)):
    """Which of these are here, and, with save, adds the ones that a person ticked in the tracker.

    there: the same PAN is here, so nothing is added. no_pan: here by name without a PAN, which save fills in.
    other_pan: here by name with a different PAN, left for a person. new: save adds it."""
    pans, names = {}, {}
    for c in t.db.scalars(select(Client).where(Client.firm_id == t.firm_id).order_by(Client.id)):
        if client_pan(c):
            pans.setdefault(client_pan(c), c)
        names.setdefault(_plain(c.name), []).append(c)
    out = []
    for x in body.clients:
        same = names.get(_plain(x.name), [])
        c, how = pans.get(x.pan), "there"
        if c is None and same:
            blank = [y for y in same if not client_pan(y)]
            c, how = (blank[0], "no_pan") if len(blank) == 1 else (same[0], "other_pan")
        elif c is None:
            how = "new"
        done = body.save and how in ("new", "no_pan")
        if done:
            gstin = (x.gstin or "").strip().upper()
            gstin = gstin if re.fullmatch(r"\d{2}[A-Z0-9]{13}", gstin) and gstin[2:12] == x.pan else None
            if c is None:
                c = Client(firm_id=t.firm_id, name=x.name.strip(), pan=x.pan, gstin=gstin)
                t.db.add(c)
                names.setdefault(_plain(c.name), []).append(c)
            else:
                c.pan, c.gstin = x.pan, c.gstin or gstin
            t.db.flush()
            if how == "new":
                t.db.add(own_books(c))
            pans[x.pan] = c
            t.log("client.create" if how == "new" else "client.pan", "client", c.id, c.id, {"name": c.name, "pan": c.pan, "gstin": c.gstin})
        out.append({"id": x.id, "how": how, "done": done, "name": c.name if c else None})
    return {"clients": out}


class ClientIn(BaseModel):
    pan: str | None = Field(None, max_length=12)
    items: list[compliance.ItemIn] = Field(max_length=1500)


@router.put("/api/tracker/clients/{tracker_id}")
def put_client(tracker_id: int, body: ClientIn, t: Tracker = Depends(tracker)):
    """All the items of one shared client. Matched on PAN the first time; without a match nothing is kept."""
    link = t.link(tracker_id)
    if link is None:
        pan = (body.pan or "").strip().upper()
        same = [c for c in t.db.scalars(select(Client).where(Client.firm_id == t.firm_id)) if pan and client_pan(c) == pan]
        free = [c for c in same if t.db.scalar(select(TrackerClient.id).where(TrackerClient.client_id == c.id)) is None]
        if len(same) != 1 or not free:
            return {"matched": None, "same_pan": len(same)}
        link = _connect(t, tracker_id, free[0])
    ids = [i.task_id for i in body.items]
    clash = t.db.scalar(select(ComplianceItem.id).where(ComplianceItem.task_id.in_(ids or [0]), ComplianceItem.client_id != link.client_id).limit(1))
    if len(set(ids)) != len(ids) or clash:
        raise HTTPException(409, "A task is listed twice")
    compliance.store(t.db, link, body.items)
    return {"matched": {"id": link.client_id, "name": t.db.get(Client, link.client_id).name}}


def _connect(t: Tracker, tracker_id: int, c: Client) -> TrackerClient:
    link = TrackerClient(firm_id=t.firm_id, tracker_id=tracker_id, client_id=c.id)
    t.db.add(link)
    t.log("client.match", "client", c.id, c.id, {"tracker_id": tracker_id, "name": c.name})
    return link


class LinkIn(BaseModel):
    """Either a client that is here, or one to add. Both are a person's click in the tracker, never automatic."""

    client_id: int | None = None
    name: str | None = Field(None, max_length=200)
    pan: str | None = Field(None, max_length=12)
    gstin: str | None = Field(None, max_length=20)


@router.post("/api/tracker/clients/{tracker_id}/link")
def link_client(tracker_id: int, body: LinkIn, t: Tracker = Depends(tracker)):
    if t.link(tracker_id):
        raise HTTPException(409, "This client is already connected")
    if body.client_id is not None:
        c = t.db.get(Client, body.client_id)
        if c is None or c.firm_id != t.firm_id:
            raise HTTPException(404, "Client not found")
        if t.db.scalar(select(TrackerClient.id).where(TrackerClient.client_id == c.id)):
            raise HTTPException(409, f"{c.name} is already connected to another client in the tracker")
    else:
        name, pan = (body.name or "").strip(), (body.pan or "").strip().upper() or None
        if not name:
            raise HTTPException(400, "The client's name is missing")
        for x in t.db.scalars(select(Client).where(Client.firm_id == t.firm_id)):
            if x.name.strip().lower() == name.lower() or (pan and client_pan(x) == pan):
                raise HTTPException(409, f"{x.name} is already in My Accountant. Choose it from the list instead.")
        c = Client(firm_id=t.firm_id, name=name, pan=pan, gstin=(body.gstin or "").strip().upper() or None)
        t.db.add(c)
        t.db.flush()
        t.db.add(own_books(c))
        t.log("client.create", "client", c.id, c.id, {"name": name})
    _connect(t, tracker_id, c)
    return {"matched": {"id": c.id, "name": c.name}}


@router.delete("/api/tracker/clients/{tracker_id}")
def unshare(tracker_id: int, t: Tracker = Depends(tracker)):
    link = t.link(tracker_id)
    if link:
        t.log("client.unshare", "client", link.client_id, link.client_id)
        compliance.forget(t.db, link)
    return {"ok": True}


def _request(t: Tracker, task_id: int) -> PortalRequest:
    r = t.db.scalar(select(PortalRequest).join(ComplianceItem, ComplianceItem.request_id == PortalRequest.id)
                    .where(ComplianceItem.firm_id == t.firm_id, ComplianceItem.task_id == task_id))
    if r is None:
        raise HTTPException(404, "Nothing is asked for this task now")
    return r


class AnswerIn(BaseModel):
    accept: bool
    reply: str | None = Field(None, max_length=500)  # what is missing, when asking again


@router.post("/api/tracker/tasks/{task_id}/answer")
def answer(task_id: int, body: AnswerIn, t: Tracker = Depends(tracker)):
    r = _request(t, task_id)
    reply = (body.reply or "").strip()
    if not body.accept and not reply:
        raise HTTPException(400, "Tell the client what is missing")
    r.status, r.reply, r.accepted_at = ("accepted", None, utcnow()) if body.accept else ("open", reply, None)
    t.log("request.accept" if body.accept else "request.ask_again", "portal_request", r.id, r.client_id, {"reply": r.reply})
    return {"ok": True}


@router.get("/api/tracker/tasks/{task_id}/files/{doc_id}")
def file(task_id: int, doc_id: int, t: Tracker = Depends(tracker)):
    r = _request(t, task_id)
    d = t.db.get(PortalDoc, doc_id)
    if d is None or d.request_id != r.id:
        raise HTTPException(404, "File not found")
    out = files.send(d.filename, d.storage_key)
    t.log("file.download", "portal_doc", d.id, d.client_id, {"filename": d.filename})
    return out


# ---- the list of documents for a GST registration --------------------------------------------------------------------
def _outline(t: Tracker, body: outline.OutlineIn) -> tuple[dict, list[dict], dict]:
    r = t.db.scalar(select(Registration).where(Registration.firm_id == t.firm_id, Registration.tracker_id == body.registration)) if body.registration else None
    had = r.details if r else form.blank()
    entity = had["entity"] or known.entity_of(body.entity_name) if body.entity is None else body.entity
    reg_type = had["reg_type"] if body.reg_type is None else body.reg_type
    # rented without saying if there is an agreement isn't decided yet
    place = (form.place(had) if had["premises"] != "rented" or had["agreement"] else "") if body.place is None else body.place
    if entity and entity not in form.ENTITIES or reg_type and reg_type not in form.TYPES or place and place not in form.PLACES:
        raise HTTPException(422, "Unknown choice")
    named = [p for p in had["people"] if p["name"]] or [{"name": p.name, "signs": p.signs, "member": True} for p in body.people]
    premises, _, agreement = place.partition("_")
    d = {**had, "entity": entity, "reg_type": reg_type, "premises": premises, "agreement": agreement, "people": named}
    rl = registration.rules_of(t.db, t.firm_id)
    groups = outline.outline(rl["items"], d, today()) if entity else []
    if r and groups:  # what staff added to this one by hand
        own = t.db.scalars(select(RegItem).where(RegItem.registration_id == r.id, RegItem.key.startswith("own:"), RegItem.off.is_(False)).order_by(RegItem.id))
        groups[0]["items"] += [{"name": i.name, "help": i.help or "", "must": i.must, "paper": False} for i in own]
    return d, groups, rl


@router.post("/api/tracker/checklist")
def checklist(body: outline.OutlineIn, t: Tracker = Depends(tracker)):
    """Nothing is saved or sent here: a person sends it from the tracker. The client need not be in this app."""
    d, groups, rl = _outline(t, body)
    return {"entity": d["entity"], "reg_type": d["reg_type"], "place": form.place(d), "groups": groups, "text": outline.text(body.name, body.firm, d, groups, rl["basis"]) if groups else "", "subject": f"Documents for GST registration, {body.name}",
            "basis": rl["basis"], "checked_on": rl["checked_on"].isoformat(), "overdue": rl["check_due"] < today(),
            "choices": {"entity": form.ENTITIES, "reg_type": form.TYPES, "place": form.PLACES}}


@router.post("/api/tracker/checklist.pdf")
def checklist_pdf(body: outline.OutlineIn, t: Tracker = Depends(tracker)):
    d, groups, rl = _outline(t, body)
    if not groups:
        raise HTTPException(400, "Choose the type of entity first")
    page = outline.html(body.name, body.firm, d, groups, rl["basis"], today())
    return Response(doc.pdf(doc.blocks(page), "Documents for GST registration"), media_type="application/pdf")


# ---- who may use this app, and signing in with the tracker (app.signin) ----------------------------------------------
@router.put("/api/tracker/people")
def put_people(body: signin.PeopleIn, t: Tracker = Depends(tracker)):
    return {"people": signin.people(t.db, t.firm_id, body, t.log)}


@router.post("/api/tracker/sign-in")
def sign_in(body: signin.AskIn, t: Tracker = Depends(tracker)):
    return {"code": signin.ask(t.db, t.firm_id, body)}


# ---- who opens which client ------------------------------------------------------------------------------------------
@router.get("/api/tracker/access")
def access(t: Tracker = Depends(tracker)):
    return user_access.report(t.db, t.firm_id)


@router.put("/api/tracker/access")
def put_access(body: user_access.AccessIn, t: Tracker = Depends(tracker)):
    """The tracker's whole list. From the first time on it rules here, and Admin only shows it."""
    return user_access.apply(t.db, t.firm_id, t.key, body, t.log)


@router.delete("/api/tracker/access")
def stop_access(t: Tracker = Depends(tracker)):
    """Everyone keeps what they have, and it is set in Admin again."""
    if t.key.access is not None:
        t.key.access = None
        t.log("access.stop", "tracker_key", t.key.id)
    return {"ok": True}


# ---- tasks clients created -------------------------------------------------------------------------------------------
class TasksIn(BaseModel):
    items: list[tasks.TaskStatusIn] = Field(max_length=500)


@router.post("/api/tracker/client-tasks")
def task_status(body: TasksIn, t: Tracker = Depends(tracker)):
    """How far the tracker is with each. What isn't there any more is passed over."""
    tasks.store(t.db, t.firm_id, body.items)
    return {"ok": True}


@router.get("/api/tracker/client-tasks/{task_id}/files/{file_id}")
def task_file(task_id: int, file_id: int, t: Tracker = Depends(tracker)):
    f = t.db.get(ClientTaskFile, file_id)
    if f is None or f.task_id != task_id or f.firm_id != t.firm_id:
        raise HTTPException(404, "File not found")
    out = files.send(f.filename, f.storage_key)
    t.log("file.download", "client_task_file", f.id, f.client_id, {"filename": f.filename})
    return out


# ---- notices, and the replies written to them ------------------------------------------------------------------------
class NoticesIn(BaseModel):
    clients: list[notices.NoticeClientIn] = Field(max_length=5000)


@router.put("/api/tracker/notices")
def put_notices(body: NoticesIn, t: Tracker = Depends(tracker)):
    """Every notice the tracker has. They are for the firm's staff here; a client never sees them."""
    return notices.store(t.db, t.firm_id, body.clients)


@router.put("/api/tracker/notices/{notice_id}/files/{file_id}")
def put_notice_file(notice_id: int, file_id: int, body: notices.NoticeFileIn, t: Tracker = Depends(tracker)):
    f = notices.add_file(t.db, t.firm_id, notice_id, file_id, body)
    t.log("notice.file", "tracker_notice_file", f.id, f.client_id, {"filename": f.filename})
    return {"ok": True}


@router.get("/api/tracker/notices/{notice_id}/reply")
def approved_reply(notice_id: int, t: Tracker = Depends(tracker)):
    """The approved reply as a PDF, to be kept with the notice."""
    d = t.db.scalar(select(Draft).where(Draft.firm_id == t.firm_id, Draft.tracker_notice == notice_id, Draft.status == "approved"))
    if d is None:
        raise HTTPException(404, "There is no approved reply to this notice")
    t.log("draft.collect", "draft", d.id, d.client_id, {"approval": d.approvals})
    return Response(doc.pdf(doc.blocks(d.body), d.title, logo=logo.of(t.db.get(Client, d.client_id))), media_type="application/octet-stream")


# ---- GST registrations -----------------------------------------------------------------------------------------------
class RegistrationsIn(BaseModel):
    clients: list[registration.TrackerRegClientIn] = Field(max_length=5000)


@router.put("/api/tracker/registrations")
def put_registrations(body: RegistrationsIn, t: Tracker = Depends(tracker)):
    """Every GST registration the tracker has. Its status there stays its own; here the papers are gathered."""
    out, jobs = registration.store(t.db, t.firm_id, body.clients)
    jobs = [(j.id, j.firm_id) for j in jobs]
    t.db.commit()
    set_tenant(t.db, t.firm_id)
    for j in jobs:
        enqueue(*j)
    return out


class DetailsIn(BaseModel):
    clients: list[known.ClientIn] = Field(max_length=5000)


@router.put("/api/tracker/details")
def put_details(body: DetailsIn, t: Tracker = Depends(tracker)):
    """What the tracker has on its clients, so that a GST registration doesn't ask for it again."""
    known.store(t.db, t.firm_id, body.clients)
    return {"ok": True}


# ---- proposals -------------------------------------------------------------------------------------------------------
@router.put("/api/tracker/lists")
def put_lists(body: proposals.ListsIn, t: Tracker = Depends(tracker)):
    """The services, clients and people to choose from in a proposal."""
    proposals.take_lists(t.db, t.firm_id, body)
    return {"ok": True}


class ProposalsIn(BaseModel):
    items: list[proposals.ProgressIn] = Field(max_length=500)


@router.post("/api/tracker/proposals")
def put_progress(body: ProposalsIn, t: Tracker = Depends(tracker)):
    """The work that was made for accepted proposals, and how far it is."""
    proposals.progress(t.db, t.firm_id, body.items)
    return {"ok": True}
