"""A GST registration in the client's own login. Only for the company's admin: it holds identity papers of the owners."""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.registration import CHOICES, begin, letter_file
from app.core.db import set_tenant
from app.jobs.runner import enqueue
from app.models import Client, Job, RegFile, RegItem, Registration, utcnow
from app.portal import files, folders
from app.portal.auth import PortalCtx, log, portal_ctx
from app.registration import form, service

router = APIRouter(prefix="/api/portal", tags=["portal"])
OPEN = 5  # of one client at a time


def _reg(ctx: PortalCtx, rid: int, lock: bool = True) -> Registration:
    q = select(Registration).where(Registration.id == rid)
    r = ctx.db.scalar(q.with_for_update() if lock else q)
    if r is None or r.closed_at or ctx.level(r.client_id) != "admin":
        raise HTTPException(404, "Not found")
    return r


def _item(ctx: PortalCtx, iid: int, lock: bool = True) -> tuple[Registration, RegItem]:
    i = ctx.db.get(RegItem, iid)
    if i is None:
        raise HTTPException(404, "Not found")
    r = _reg(ctx, i.registration_id, lock)
    ctx.db.refresh(i)
    if i not in service.shown(r, [i]):
        raise HTTPException(404, "Not found")
    return r, i


@router.post("/companies/{client_id}/registration")
def start(client_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    """The client asks for a GST registration and answers the questions at once. The firm is told through its own list and the tracker."""
    if ctx.level(client_id) != "admin":
        raise HTTPException(403, "Please ask your company's admin to start this, as it needs the owners' papers")
    c = ctx.db.scalar(select(Client).where(Client.id == client_id).with_for_update())
    now = [r for r in ctx.db.scalars(select(Registration).where(Registration.client_id == client_id, Registration.closed_at.is_(None), Registration.gstin.is_(None))) if not r.arn]
    mine = next((r for r in now if not r.confirmed_at), None)
    if mine:
        mine.open_to_client = True
        return {"id": mine.id}
    if len(now) >= OPEN:
        raise HTTPException(400, "There are several open already. Please talk to your accountant.")
    r = begin(ctx.db, c, source="client", open_to_client=True, created_by_portal=ctx.user.id)
    log(ctx.db, ctx.user, "registration_started", "registration", r.id, client_id=client_id, ip=ctx.ip)
    return {"id": r.id}


@router.get("/registrations/{rid}")
def one(rid: int, ctx: PortalCtx = Depends(portal_ctx)):
    r = _reg(ctx, rid, lock=False)
    return {**service.client_view(ctx.db, r), "choices": {k: CHOICES[k] for k in ("types", "entities", "members", "premises", "agreements", "states", "reasons", "activities", "composition")}}


class AnswersIn(BaseModel):
    details: form.DetailsIn
    rev: int
    done: bool = False


@router.put("/registrations/{rid}/answers")
def answers(rid: int, body: AnswersIn, ctx: PortalCtx = Depends(portal_ctx)):
    r = _reg(ctx, rid)
    if not r.open_to_client:
        raise HTTPException(409, "Your accountant has your answers and is working with them. Please tell them if something should change.")
    if r.rev != body.rev:
        raise HTTPException(409, "Your accountant has changed something here since you opened it. Please open the page again.")
    d = form.clean(body.details)
    left = [g for g in form.core_gaps(d) if g != "Type of registration"]  # the firm advises on that one
    if body.done and left:
        raise HTTPException(400, f"Please also answer: {', '.join(left)}")
    r.details, r.rev = d, r.rev + 1
    if body.done:
        r.answered_at = utcnow()
        log(ctx.db, ctx.user, "registration_answered", "registration", r.id, client_id=r.client_id, ip=ctx.ip)
    return {"rev": r.rev}


@router.post("/registration-items/{iid}/files")
async def send_files(iid: int, uploads: list[UploadFile] = File(..., alias="files"), ctx: PortalCtx = Depends(portal_ctx)):
    r, i = _item(ctx, iid)
    if i.status == "ok" or r.arn:
        raise HTTPException(409, "Your accountant has accepted this already. Please talk to them if it should change.")
    if folders.full():
        raise HTTPException(507, "We can't take more files just now. Please tell your accountant that the storage is full.")
    good = [await files.read(u) for u in uploads[: service.MAX_FILES]]
    old = service.files_of(ctx.db, [i]).get(i.id, []) if i.status == "again" else []
    new = [f for name, data in good if (f := service.keep(ctx.db, i, name, files.save(r.firm_id, name, data), uploaded_by_portal=ctx.user.id))]
    if old and not new:
        raise HTTPException(400, "This is the same file as before. Please send a new one.")
    gone = [f.storage_key for f in old]
    for f in old:  # the new one takes the place of what was sent back
        ctx.db.delete(f)
    log(ctx.db, ctx.user, "registration_file_sent", "registration", r.id, client_id=r.client_id, after={"item": i.name, "files": [f.filename for f in new]}, ip=ctx.ip)
    jobs = []
    for f in new:
        j = Job(firm_id=f.firm_id, client_id=f.client_id, type="registration_read", message="Queued")
        ctx.db.add(j)
        ctx.db.flush()
        f.job_id = j.id
        jobs.append((j.id, j.firm_id))
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id)
    files.remove(gone)
    for j in jobs:
        enqueue(*j)
    return {"added": len(new)}


@router.delete("/registration-files/{fid}")
def take_back(fid: int, ctx: PortalCtx = Depends(portal_ctx)):
    f = ctx.db.get(RegFile, fid)
    if f is None:
        raise HTTPException(404, "Not found")
    r, i = _item(ctx, f.item_id)
    if i.status == "ok" or r.arn or f.uploaded_by_portal is None:
        raise HTTPException(409, "Your accountant has this already, so it stays")
    log(ctx.db, ctx.user, "registration_file_removed", "registration", r.id, client_id=r.client_id, after={"item": i.name, "file": f.filename}, ip=ctx.ip)
    key = service.drop(ctx.db, i, f)
    ctx.db.commit()
    files.remove([key])
    return {"ok": True}


@router.get("/registration-items/{iid}/letter.pdf")
def letter(iid: int, ctx: PortalCtx = Depends(portal_ctx)):
    r, i = _item(ctx, iid, lock=False)
    return letter_file(ctx.db, r, i, "pdf")


class OtpIn(BaseModel):
    mobile: str = Field("", max_length=12)
    email: str = Field("", max_length=12)


@router.post("/registrations/{rid}/otp")
def otp(rid: int, body: OtpIn, ctx: PortalCtx = Depends(portal_ctx)):
    r = _reg(ctx, rid)
    if not (body.mobile.strip() or body.email.strip()):
        raise HTTPException(400, "Type the code first")
    service.otp_give(r, body.mobile, body.email)
    log(ctx.db, ctx.user, "registration_otp", "registration", r.id, client_id=r.client_id, ip=ctx.ip)  # that it was given, never the code
    return {"ok": True}
