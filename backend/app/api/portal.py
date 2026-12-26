"""The clients' side. Every route takes portal_ctx (or signed_in while setting up), never the staff's current_ctx."""

import segno
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import firm_branding
from app.core.crypto import decrypt, encrypt
from app.core.db import get_db
from app.core.security import hash_password, new_totp_secret, totp_uri, verify_password, verify_totp
from app.models import Client, Firm, PortalBanner, PortalDoc, PortalRequest
from app.portal import files, view
from app.portal.auth import MIN_PASSWORD, PortalCtx, by_invite, log, make_token, now, portal_ctx, signed_in

router = APIRouter(prefix="/api/portal", tags=["portal"])
MAX_FILES = 50  # on one request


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
    return view.home(ctx.db, ctx.db.get(Client, client_id), level)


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


@router.post("/requests/{request_id}/files")
async def send_files(request_id: int, files_: list[UploadFile] = File(..., alias="files"), ctx: PortalCtx = Depends(portal_ctx)):
    r = _mine(ctx, ctx.db.get(PortalRequest, request_id))
    if r.status == "accepted":
        raise HTTPException(409, "This request is complete. Ask your accountant to open it again.")
    have = len(list(ctx.db.scalars(select(PortalDoc.id).where(PortalDoc.request_id == r.id))))
    if have + len(files_) > MAX_FILES:
        raise HTTPException(400, f"At most {MAX_FILES} files can be sent for one request")
    good = [await files.read(f) for f in files_]  # all are checked before any is kept
    for name, data in good:
        d = PortalDoc(firm_id=r.firm_id, client_id=r.client_id, request_id=r.id, title=name[:200], admin_only=r.admin_only,
                      uploaded_by_portal=ctx.user.id, **files.save(r.firm_id, name, data))
        ctx.db.add(d)
        ctx.db.flush()
        log(ctx.db, ctx.user, "file_sent", "portal_doc", d.id, client_id=r.client_id,
            after={"filename": name, "sha256": d.sha256, "size": d.size, "request": r.title}, ip=ctx.ip)
    r.status, r.reply = "received", None
    return {"ok": True}


@router.delete("/docs/{doc_id}")
def take_back(doc_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    """A file they sent by mistake, until the firm accepts the request."""
    d = _mine(ctx, ctx.db.get(PortalDoc, doc_id))
    r = ctx.db.get(PortalRequest, d.request_id) if d.request_id else None
    if d.uploaded_by_portal != ctx.user.id or r is None or r.status == "accepted":
        raise HTTPException(403, "Only a file you sent yourself can be removed, and only until it is accepted")
    log(ctx.db, ctx.user, "file_removed", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename}, ip=ctx.ip)
    key = d.storage_key
    ctx.db.delete(d)
    ctx.db.flush()
    if not ctx.db.scalar(select(PortalDoc.id).where(PortalDoc.request_id == r.id).limit(1)):
        r.status = "open"
    ctx.db.commit()
    files.remove([key])
    return {"ok": True}
