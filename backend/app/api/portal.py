"""The clients' side. Every route takes portal_ctx (or signed_in while setting up), never the staff's current_ctx."""

from datetime import date

import segno
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import firm_branding
from app.core.audit import audit
from app.core.crypto import decrypt, encrypt
from app.core.db import get_db
from app.core.security import hash_password, new_totp_secret, totp_uri, verify_password, verify_totp
from app.models import Client, ClientTask, ClientTaskFile, Firm, PortalBanner, PortalDoc, PortalFolder, PortalRequest
from app.portal import files, folders, shares, tasks, view
from app.portal.auth import MIN_PASSWORD, PortalCtx, by_invite, log, make_token, now, portal_ctx, signed_in

router = APIRouter(prefix="/api/portal", tags=["portal"])


class InviteIn(BaseModel):
    key: str


class WelcomeIn(InviteIn):
    password: str


@router.post("/welcome/check")
def welcome_check(body: InviteIn, db: Session = Depends(get_db)):
    u = by_invite(db, body.key)
    return {"name": u.name, "email": u.email, "firm": firm_branding(db.get(Firm, u.firm_id))}


def _good_password(pw: str, email: str) -> str:
    if len(pw) < MIN_PASSWORD or len(pw.encode()) > 72:
        raise HTTPException(400, f"Use at least {MIN_PASSWORD} characters (and not more than 72)")
    if pw.lower() == email.lower() or len(set(pw)) < 5:
        raise HTTPException(400, "Choose a password that is harder to guess")
    return hash_password(pw)


@router.post("/welcome")
def welcome(body: WelcomeIn, db: Session = Depends(get_db)):
    """The invite link: choose a password and go in. The link works once."""
    u = by_invite(db, body.key)
    u.password_hash = _good_password(body.password, u.email)
    u.invite_hash = u.invite_expires_at = None
    u.failed_logins, u.locked_until, u.last_login_at = 0, None, now()
    u.token_version += 1
    log(db, u, "password_set", "portal_user", u.id)
    return {"token": make_token(u)}


@router.get("/me")
def me(ctx: PortalCtx = Depends(signed_in)):
    cs = ctx.db.scalars(select(Client).where(Client.id.in_(list(ctx.access) or [0])).order_by(Client.name))
    return {"user": {"name": ctx.user.name, "email": ctx.user.email, "mfa_enabled": bool(ctx.user.totp_secret_enc)},
            "needs_mfa": ctx.needs_mfa, "firm": firm_branding(ctx.db.get(Firm, ctx.user.firm_id)),
            "companies": [{"id": c.id, "name": c.name, "level": ctx.access[c.id]} for c in cs]}


@router.post("/mfa/setup")
def mfa_setup(ctx: PortalCtx = Depends(signed_in)):
    if ctx.user.totp_secret_enc:
        raise HTTPException(409, "Your authenticator app is already set up. If you lost it, ask your accountant to reset your login.")
    secret = new_totp_secret()
    ctx.user.totp_pending_enc = encrypt(secret)
    firm = ctx.db.get(Firm, ctx.user.firm_id)
    qr = segno.make(totp_uri(secret, ctx.user.email, firm.name), error="m")
    return {"secret": secret, "qr": qr.svg_data_uri(scale=5, border=2)}


class CodeIn(BaseModel):
    code: str


@router.post("/mfa/enable")
def mfa_enable(body: CodeIn, ctx: PortalCtx = Depends(signed_in)):
    u = ctx.user
    if u.totp_secret_enc or not u.totp_pending_enc:
        raise HTTPException(409, "Start the setup again")
    if not verify_totp(decrypt(u.totp_pending_enc), body.code):
        raise HTTPException(400, "The 6-digit code is wrong")
    u.totp_secret_enc, u.totp_pending_enc = u.totp_pending_enc, None
    log(ctx.db, u, "mfa_enabled", "portal_user", u.id, ip=ctx.ip)
    return {"ok": True}


# ---- one document, by a link. Open to anyone who has it. ------------------------------------------------------------
@router.post("/shared")
def shared(body: InviteIn, db: Session = Depends(get_db)):
    s, d = shares.opened(db, body.key)
    return {"title": d.title, "filename": d.filename, "size": d.size, "until": s.expires_at.isoformat(),
            "company": db.get(Client, s.client_id).name, "firm": firm_branding(db.get(Firm, s.firm_id))}


@router.post("/shared/file")
def shared_file(body: InviteIn, request: Request, db: Session = Depends(get_db)):
    s, d = shares.opened(db, body.key)
    out = files.send(d.filename, d.storage_key)
    audit(db, None, "portal.shared_opened", "portal_doc", d.id, firm_id=s.firm_id, client_id=s.client_id, after={"filename": d.filename},
          ip=request.client.host if request.client else None)
    return out


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/change-password")
def change_password(body: PasswordIn, ctx: PortalCtx = Depends(portal_ctx)):
    u = ctx.user
    if not verify_password(body.current_password, u.password_hash or ""):
        raise HTTPException(400, "Current password is wrong")
    u.password_hash = _good_password(body.new_password, u.email)
    u.token_version += 1  # other devices are signed out
    log(ctx.db, u, "password_changed", "portal_user", u.id, ip=ctx.ip)
    return {"token": make_token(u)}


@router.get("/companies/{client_id}/home")
def home(client_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    level = ctx.level(client_id)
    return view.home(ctx.db, ctx.db.get(Client, client_id), level, ctx.user.id)


@router.get("/companies/{client_id}/banners/{banner_id}/image")
def banner_image(client_id: int, banner_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    ctx.level(client_id)
    b = ctx.db.get(PortalBanner, banner_id)
    return view.banner_image(b if b and view.banner_live(b, client_id) else None)


def _mine(ctx: PortalCtx, row):
    """The row, if it is of one of their companies and their level may see it."""
    if row is None or (ctx.level(row.client_id) != "admin" and row.admin_only):
        raise HTTPException(404, "Not found")
    return row


@router.get("/docs/{doc_id}/file")
def download(doc_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    d = _mine(ctx, ctx.db.get(PortalDoc, doc_id))
    out = files.send(d.filename, d.storage_key)
    log(ctx.db, ctx.user, "file_downloaded", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename}, ip=ctx.ip)
    return out


async def _receive(ctx: PortalCtx, f: PortalFolder, uploads: list[UploadFile]) -> dict:
    def note(d: PortalDoc, r: PortalRequest | None) -> None:
        log(ctx.db, ctx.user, "file_sent", "portal_doc", d.id, client_id=d.client_id, ip=ctx.ip,
            after={"filename": d.filename, "sha256": d.sha256, "size": d.size, **({"request": r.title} if r else {"folder": f.name})})

    return await folders.receive(ctx.db, f, uploads, ctx.user.id, note)


@router.post("/docs/{doc_id}/share")
def share(doc_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    d = _mine(ctx, ctx.db.get(PortalDoc, doc_id))
    out = shares.make(ctx.db, d, created_by_portal=ctx.user.id)
    log(ctx.db, ctx.user, "file_shared", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename, "until": out["until"]}, ip=ctx.ip)
    return out


@router.delete("/docs/{doc_id}/share")
def stop_sharing(doc_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    d = _mine(ctx, ctx.db.get(PortalDoc, doc_id))
    n = shares.stop(ctx.db, d)
    log(ctx.db, ctx.user, "share_stopped", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename, "links": n}, ip=ctx.ip)
    return {"ok": True}


@router.post("/requests/{request_id}/files")
async def send_files(request_id: int, files_: list[UploadFile] = File(..., alias="files"), ctx: PortalCtx = Depends(portal_ctx)):
    r = _mine(ctx, ctx.db.get(PortalRequest, request_id))
    if r.status == "accepted":
        raise HTTPException(409, "This request is complete. Ask your accountant to open it again.")
    return await _receive(ctx, folders.for_request(ctx.db, ctx.db.get(Client, r.client_id), r), files_)


# ---- their own folders ----------------------------------------------------------------------------------------------
class FolderIn(BaseModel):
    name: str
    parent_id: int | None = None
    private: bool = False  # for the client admin only


@router.post("/companies/{client_id}/folders")
def make_folder(client_id: int, body: FolderIn, ctx: PortalCtx = Depends(portal_ctx)):
    level = ctx.level(client_id)
    parent = _mine(ctx, ctx.db.get(PortalFolder, body.parent_id)) if body.parent_id else None
    if parent and parent.client_id != client_id:
        raise HTTPException(404, "Not found")
    f = folders.get_or_make(ctx.db, ctx.db.get(Client, client_id), parent, body.name, level=level, private=body.private and level == "admin",
                            created_by_portal=ctx.user.id)
    return {"id": f.id, "name": f.name}


class FolderPatch(BaseModel):
    name: str | None = None
    private: bool | None = None


@router.patch("/folders/{folder_id}")
def change_folder(folder_id: int, body: FolderPatch, ctx: PortalCtx = Depends(portal_ctx)):
    f = _mine(ctx, ctx.db.get(PortalFolder, folder_id))
    level = ctx.level(f.client_id)
    before = {"name": f.name, "private": f.admin_only}
    if body.name is not None:
        if f.request_id:
            raise HTTPException(409, "Your accountant made this folder for a request, so its name stays")
        folders.rename(ctx.db, f, body.name, folders.all_of(ctx.db, f.client_id, level))
    if body.private is not None and body.private != f.admin_only:
        if level != "admin":
            raise HTTPException(403, "Only the company's admin can do this")
        folders.set_private(ctx.db, f, body.private)
    log(ctx.db, ctx.user, "folder_changed", "portal_folder", f.id, client_id=f.client_id, ip=ctx.ip,
        after={"before": before, "name": f.name, "private": f.admin_only})
    return {"ok": True}


@router.delete("/folders/{folder_id}")
def delete_folder(folder_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    f = _mine(ctx, ctx.db.get(PortalFolder, folder_id))
    if f.request_id:
        raise HTTPException(409, "Your accountant asked for documents in this folder, so it stays")
    if not folders.is_empty(ctx.db, f):
        raise HTTPException(409, "Only an empty folder can be deleted")
    log(ctx.db, ctx.user, "folder_deleted", "portal_folder", f.id, client_id=f.client_id, after={"name": f.name}, ip=ctx.ip)
    ctx.db.delete(f)
    return {"ok": True}


@router.get("/folders/{folder_id}/files")
def folder_files(folder_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    f = _mine(ctx, ctx.db.get(PortalFolder, folder_id))
    return [{**folders.file_out(d), "mine": d.uploaded_by_portal == ctx.user.id} for d in folders.files_in(ctx.db, [f.id])]


@router.post("/folders/{folder_id}/files")
async def upload(folder_id: int, files_: list[UploadFile] = File(..., alias="files"), replaces: int | None = Form(None),
                 ctx: PortalCtx = Depends(portal_ctx)):
    """Any time, asked or not. `replaces` is a file wanted again: the new one takes its place."""
    f = _mine(ctx, ctx.db.get(PortalFolder, folder_id))
    old = ctx.db.get(PortalDoc, replaces) if replaces else None
    if replaces and (old is None or old.folder_id != f.id or old.status != "again"):
        raise HTTPException(404, "Not found")
    out = await _receive(ctx, f, files_)
    if old is None:
        return out
    if not out["added"]:
        raise HTTPException(400, "This file is already in the folder")
    _drop(ctx, old)
    return out


def _drop(ctx: PortalCtx, d: PortalDoc) -> None:
    log(ctx.db, ctx.user, "file_removed", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename, "sha256": d.sha256}, ip=ctx.ip)
    key = d.storage_key
    ctx.db.delete(d)
    ctx.db.commit()
    files.remove([key])


@router.delete("/docs/{doc_id}")
def take_back(doc_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    """A file they sent by mistake, until the firm marks it received."""
    d = _mine(ctx, ctx.db.get(PortalDoc, doc_id))
    r = ctx.db.get(PortalRequest, d.request_id) if d.request_id else None
    mine = d.uploaded_by_portal == ctx.user.id or (d.from_client and d.status == "again")
    if not mine or d.status == "received" or (r and r.status == "accepted"):
        raise HTTPException(403, "Only a file you sent yourself can be removed, and only until your accountant has received it")
    if r and r.status == "received" and not ctx.db.scalar(select(PortalDoc.id).where(PortalDoc.request_id == r.id, PortalDoc.id != d.id).limit(1)):
        r.status = "open"
    _drop(ctx, d)
    return {"ok": True}


# ---- tasks they create -----------------------------------------------------------------------------------------------
def _task(ctx: PortalCtx, task_id: int) -> ClientTask:
    t = ctx.db.scalar(select(ClientTask).where(ClientTask.id == task_id).with_for_update())
    if t is None or not tasks.mine(t, ctx.level(t.client_id), ctx.user.id):
        raise HTTPException(404, "Not found")
    return t


@router.post("/companies/{client_id}/tasks")
async def make_task(client_id: int, title: str = Form(...), details: str = Form(""), due_on: date = Form(...),
                    files_: list[UploadFile] = File([], alias="files"), ctx: PortalCtx = Depends(portal_ctx)):
    ctx.level(client_id)
    t = await tasks.create(ctx.db, ctx.db.get(Client, client_id), ctx.user.id, title, details, due_on, view.today(), files_)
    log(ctx.db, ctx.user, "task_created", "client_task", t.id, client_id=client_id, after={"title": t.title, "files": len(files_)}, ip=ctx.ip)
    return {"id": t.id}


@router.post("/tasks/{task_id}/files")
async def task_files(task_id: int, files_: list[UploadFile] = File(..., alias="files"), ctx: PortalCtx = Depends(portal_ctx)):
    t = _task(ctx, task_id)
    n = await tasks.add_files(ctx.db, t, files_)
    log(ctx.db, ctx.user, "task_files_added", "client_task", t.id, client_id=t.client_id, after={"title": t.title, "files": n}, ip=ctx.ip)
    return {"added": n}


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    t = _task(ctx, task_id)
    tasks.cancel(ctx.db, t)
    log(ctx.db, ctx.user, "task_cancelled", "client_task", t.id, client_id=t.client_id, after={"title": t.title}, ip=ctx.ip)
    return {"ok": True}


@router.get("/task-files/{file_id}")
def task_file(file_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    f = ctx.db.get(ClientTaskFile, file_id)
    if f is None:
        raise HTTPException(404, "Not found")
    _task(ctx, f.task_id)
    log(ctx.db, ctx.user, "file_downloaded", "client_task_file", f.id, client_id=f.client_id, after={"filename": f.filename}, ip=ctx.ip)
    return files.send(f.filename, f.storage_key)
