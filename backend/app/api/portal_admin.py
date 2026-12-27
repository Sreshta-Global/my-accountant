"""The firm's side of the client portal: logins, company folder, document requests, banners, View as client."""

import io
import re
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, require_any, require_firm_admin
from app.core.storage import storage
from app.models import Client, ClientTaskFile, PortalAccess, PortalBanner, PortalDoc, PortalRequest, PortalUser, User
from app.portal import compliance, files, folders, shares, view
from app.portal.auth import new_invite

router = APIRouter(prefix="/api", tags=["portal-admin"])


def _client(ctx: Ctx, client_id: int, action: str = "prepare") -> Client:
    require_any(ctx, client_id, action)
    return ctx.db.get(Client, client_id)


def _user_out(u: PortalUser, level: str) -> dict:
    state = "off" if not u.is_active else "active" if u.password_hash else "invited"
    return {"id": u.id, "name": u.name, "email": u.email, "level": level, "state": state, "mfa_enabled": bool(u.totp_secret_enc),
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None}


@router.get("/clients/{client_id}/portal")
def overview(client_id: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, client_id, "view")
    users = ctx.db.execute(select(PortalUser, PortalAccess.level).join(PortalAccess, PortalAccess.portal_user_id == PortalUser.id)
                           .where(PortalAccess.client_id == c.id).order_by(PortalUser.name)).all()
    return {"categories": view.CATEGORIES, "requests": view.requests_out(ctx.db, view.requests(ctx.db, c.id, "admin")),
            "folder": view.company_folder(ctx.db, c.id, "admin"), "users": [_user_out(u, lv) for u, lv in users]}


@router.get("/clients/{client_id}/portal/preview")
def preview(client_id: int, level: str = "admin", ctx: Ctx = Depends(current_ctx)):
    if level not in ("admin", "staff"):
        raise HTTPException(400, "Level must be admin or staff")
    return view.home(ctx.db, _client(ctx, client_id, "view"), level)


@router.get("/portal-task-files/{file_id}")
def task_file(file_id: int, ctx: Ctx = Depends(current_ctx)):
    f = ctx.db.get(ClientTaskFile, file_id)
    if f is None:
        raise HTTPException(404, "File not found")
    _client(ctx, f.client_id, "view")
    out = files.send(f.filename, f.storage_key)
    audit(ctx.db, ctx.user, "portal_doc.download", "client_task_file", f.id, client_id=f.client_id, after={"filename": f.filename})
    return out


# ---- logins (firm admins only) ------------------------------------------------------------------------------------
class PortalUserIn(BaseModel):
    name: str
    email: EmailStr
    level: str


def _level(v: str) -> str:
    if v not in ("admin", "staff"):
        raise HTTPException(400, "Access must be admin or staff")
    return v


@router.post("/clients/{client_id}/portal/users")
def add_user(client_id: int, body: PortalUserIn, ctx: Ctx = Depends(require_firm_admin)):
    """A new login, or one more company for a person who already has one. Returns the invite key once, when one is needed."""
    c = _client(ctx, client_id)
    email, level = body.email.strip().lower(), _level(body.level)
    if not body.name.strip():
        raise HTTPException(400, "Enter the person's name")
    if ctx.db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise HTTPException(409, "This email is a staff login. Use the client's own email.")
    u = ctx.db.scalar(select(PortalUser).where(PortalUser.email == email))
    key = None
    if u is None:
        u = PortalUser(firm_id=c.firm_id, email=email, name=body.name.strip()[:200], created_by=ctx.user.id)
        ctx.db.add(u)
        key = new_invite(u)
        try:
            with ctx.db.begin_nested():
                ctx.db.flush()
        except IntegrityError as e:  # another firm's client has it; its row is hidden from here
            raise HTTPException(409, "This email can't be used") from e
    elif ctx.db.scalar(select(PortalAccess.id).where(PortalAccess.portal_user_id == u.id, PortalAccess.client_id == c.id)):
        raise HTTPException(409, "This person already has a login for this company")
    elif not u.is_active:
        raise HTTPException(409, "This person's login is switched off. Switch it on from the company where they already have it.")
    elif not u.password_hash:  # never used their link; a new one replaces it
        key = new_invite(u)
    ctx.db.add(PortalAccess(firm_id=c.firm_id, portal_user_id=u.id, client_id=c.id, level=level))
    audit(ctx.db, ctx.user, "portal_user.add", "portal_user", u.id, client_id=c.id, after={"email": u.email, "level": level})
    return {"id": u.id, "invite_key": key}


def _portal_user(ctx: Ctx, client_id: int, user_id: int) -> tuple[PortalUser, PortalAccess]:
    _client(ctx, client_id)
    a = ctx.db.scalar(select(PortalAccess).where(PortalAccess.client_id == client_id, PortalAccess.portal_user_id == user_id))
    if a is None:
        raise HTTPException(404, "Login not found")
    return ctx.db.get(PortalUser, user_id), a


class PortalUserPatch(BaseModel):
    level: str | None = None
    is_active: bool | None = None


@router.patch("/clients/{client_id}/portal/users/{user_id}")
def change_user(client_id: int, user_id: int, body: PortalUserPatch, ctx: Ctx = Depends(require_firm_admin)):
    u, a = _portal_user(ctx, client_id, user_id)
    before = {"level": a.level, "is_active": u.is_active}
    if body.level is not None:
        a.level = _level(body.level)
    if body.is_active is not None:
        u.is_active = body.is_active
        u.token_version += 1
    audit(ctx.db, ctx.user, "portal_user.change", "portal_user", u.id, client_id=client_id, before=before,
          after={"level": a.level, "is_active": u.is_active})
    return {"ok": True}


@router.delete("/clients/{client_id}/portal/users/{user_id}")
def remove_user(client_id: int, user_id: int, ctx: Ctx = Depends(require_firm_admin)):
    """Takes this company away from the person. Other companies of theirs stay."""
    u, a = _portal_user(ctx, client_id, user_id)
    ctx.db.delete(a)
    audit(ctx.db, ctx.user, "portal_user.remove", "portal_user", u.id, client_id=client_id, before={"email": u.email, "level": a.level})
    return {"ok": True}


@router.post("/clients/{client_id}/portal/users/{user_id}/reset")
def reset_user(client_id: int, user_id: int, ctx: Ctx = Depends(require_firm_admin)):
    """A new invite link; the old password and authenticator stop working and every device is signed out."""
    u, _ = _portal_user(ctx, client_id, user_id)
    u.password_hash = u.totp_secret_enc = u.totp_pending_enc = u.locked_until = None
    u.failed_logins = 0
    u.token_version += 1
    key = new_invite(u)
    audit(ctx.db, ctx.user, "portal_user.reset", "portal_user", u.id, client_id=client_id)
    return {"invite_key": key}


# ---- company folder -----------------------------------------------------------------------------------------------
def _category(v: str) -> str:
    if v not in view.CATEGORIES:
        raise HTTPException(400, "Pick a type from the list")
    return v


@router.post("/clients/{client_id}/portal/docs")
async def add_doc(client_id: int, file: UploadFile = File(...), category: str = Form(...), title: str = Form(""),
                  expires_on: date | None = Form(None), admin_only: bool = Form(True), ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, client_id)
    _category(category)
    name, data = await files.read(file)
    d = PortalDoc(firm_id=c.firm_id, client_id=c.id, category=category, title=(title.strip() or name)[:200], expires_on=expires_on,
                  admin_only=admin_only, uploaded_by=ctx.user.id, **files.save(c.firm_id, name, data))
    ctx.db.add(d)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "portal_doc.add", "portal_doc", d.id, client_id=c.id,
          after={"title": d.title, "filename": name, "category": category, "admin_only": admin_only, "sha256": d.sha256})
    return view.doc_out(d)


def _doc(ctx: Ctx, doc_id: int, action: str = "prepare") -> PortalDoc:
    d = ctx.db.get(PortalDoc, doc_id)
    if d is None:
        raise HTTPException(404, "File not found")
    _client(ctx, d.client_id, action)
    return d


class DocPatch(BaseModel):
    title: str | None = None
    category: str | None = None
    expires_on: date | None = None
    admin_only: bool | None = None


@router.patch("/portal-docs/{doc_id}")
def change_doc(doc_id: int, body: DocPatch, ctx: Ctx = Depends(current_ctx)):
    d = _doc(ctx, doc_id)
    if d.from_client:
        raise HTTPException(400, "This is the client's own file")
    before = view.doc_out(d)
    new = body.model_dump(exclude_unset=True)
    if new.get("category") is not None:
        d.category = _category(new["category"])
    if (new.get("title") or "").strip():
        d.title = new["title"].strip()[:200]
    if "expires_on" in new:
        d.expires_on = new["expires_on"]
    if new.get("admin_only") is not None:
        d.admin_only = new["admin_only"]
    audit(ctx.db, ctx.user, "portal_doc.change", "portal_doc", d.id, client_id=d.client_id, before=before, after=view.doc_out(d))
    return view.doc_out(d)


@router.get("/portal-docs/{doc_id}/file")
def download_doc(doc_id: int, ctx: Ctx = Depends(current_ctx)):
    d = _doc(ctx, doc_id, "view")
    out = files.send(d.filename, d.storage_key)
    audit(ctx.db, ctx.user, "portal_doc.download", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename})
    return out


@router.post("/portal-docs/{doc_id}/share")
def share_doc(doc_id: int, ctx: Ctx = Depends(current_ctx)):
    """A link to one master document, to send by WhatsApp or email."""
    d = _doc(ctx, doc_id)
    out = shares.make(ctx.db, d, created_by=ctx.user.id)
    audit(ctx.db, ctx.user, "portal_doc.share", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename, "until": out["until"]})
    return out


@router.delete("/portal-docs/{doc_id}/share")
def stop_sharing(doc_id: int, ctx: Ctx = Depends(current_ctx)):
    d = _doc(ctx, doc_id)
    n = shares.stop(ctx.db, d)
    audit(ctx.db, ctx.user, "portal_doc.share_stopped", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename, "links": n})
    return {"ok": True}


@router.delete("/portal-docs/{doc_id}")
def delete_doc(doc_id: int, ctx: Ctx = Depends(current_ctx)):
    d = _doc(ctx, doc_id)
    if d.from_client:
        raise HTTPException(400, "This is the client's own file")
    audit(ctx.db, ctx.user, "portal_doc.delete", "portal_doc", d.id, client_id=d.client_id, before=view.doc_out(d))
    key = d.storage_key
    ctx.db.delete(d)
    ctx.db.commit()
    files.remove([key])
    return {"ok": True}


# ---- document requests --------------------------------------------------------------------------------------------
class RequestIn(BaseModel):
    title: str
    note: str | None = None
    period: str | None = None
    due_on: date | None = None
    admin_only: bool = False


def _period(v: str | None) -> str | None:
    if v and not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", v):
        raise HTTPException(400, "The month must look like 2026-12")
    return v or None


@router.post("/clients/{client_id}/portal/requests")
def add_request(client_id: int, body: RequestIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, client_id)
    if not body.title.strip():
        raise HTTPException(400, "Say which document you need")
    r = PortalRequest(firm_id=c.firm_id, client_id=c.id, title=body.title.strip()[:200], note=(body.note or "").strip() or None,
                      period=_period(body.period), due_on=body.due_on, admin_only=body.admin_only, created_by=ctx.user.id)
    ctx.db.add(r)
    ctx.db.flush()
    f = folders.for_request(ctx.db, c, r)
    audit(ctx.db, ctx.user, "portal_request.add", "portal_request", r.id, client_id=c.id, after=body.model_dump())
    return view.request_out(r, [], 0, f.id)


class SetIn(BaseModel):
    titles: list[str] = Field(min_length=1, max_length=30)
    period: str | None = None
    note: str | None = None
    due_on: date | None = None
    admin_only: bool = False


@router.post("/clients/{client_id}/portal/requests/set")
def add_set(client_id: int, body: SetIn, ctx: Ctx = Depends(current_ctx)):
    """Several papers in one go, usually a month's. Each is a request with its own folder. What that month already has is not repeated."""
    c = _client(ctx, client_id)
    period = _period(body.period)
    have = {t.lower() for t in ctx.db.scalars(select(PortalRequest.title).where(PortalRequest.client_id == c.id, PortalRequest.period == period))}
    n = 0
    for t in dict.fromkeys(x.strip()[:200] for x in body.titles):
        if t and t.lower() not in have:
            r = PortalRequest(firm_id=c.firm_id, client_id=c.id, title=t, note=(body.note or "").strip() or None, period=period,
                              due_on=body.due_on, admin_only=body.admin_only, created_by=ctx.user.id)
            ctx.db.add(r)
            ctx.db.flush()
            folders.for_request(ctx.db, c, r)
            n += 1
    audit(ctx.db, ctx.user, "portal_request.set", "client", c.id, client_id=c.id, after={**body.model_dump(mode="json"), "count": n})
    return {"added": n}


class CopyIn(BaseModel):
    from_period: str
    to_period: str


def _shift(d: date | None, months: int) -> date | None:
    """The same day some months later; the month's last day where that day doesn't exist."""
    if d is None:
        return None
    from calendar import monthrange

    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, monthrange(y, m + 1)[1]))


@router.post("/clients/{client_id}/portal/requests/copy")
def copy_requests(client_id: int, body: CopyIn, ctx: Ctx = Depends(current_ctx)):
    """One month's list asked again for another month, due dates moved along. What that month already has is not repeated."""
    c = _client(ctx, client_id)
    a, b = _period(body.from_period), _period(body.to_period)
    if not a or not b or a == b:
        raise HTTPException(400, "Pick two different months")
    months = (int(b[:4]) - int(a[:4])) * 12 + int(b[5:]) - int(a[5:])
    rows = list(ctx.db.scalars(select(PortalRequest).where(PortalRequest.client_id == c.id, PortalRequest.period.in_([a, b])).order_by(PortalRequest.id)))
    have = {r.title.lower() for r in rows if r.period == b}
    n = 0
    for r in rows:
        if r.period == a and r.title.lower() not in have:
            new = PortalRequest(firm_id=c.firm_id, client_id=c.id, title=r.title, note=r.note, period=b, due_on=_shift(r.due_on, months),
                                admin_only=r.admin_only, created_by=ctx.user.id)
            ctx.db.add(new)
            ctx.db.flush()
            folders.for_request(ctx.db, c, new)
            n += 1
    audit(ctx.db, ctx.user, "portal_request.copy", "client", c.id, client_id=c.id, after={"from": a, "to": b, "count": n})
    return {"added": n}


class RequestPatch(BaseModel):
    status: str | None = None  # accepted, or open to ask again
    reply: str | None = None


@router.patch("/portal-requests/{request_id}")
def change_request(request_id: int, body: RequestPatch, ctx: Ctx = Depends(current_ctx)):
    r = ctx.db.get(PortalRequest, request_id)
    if r is None:
        raise HTTPException(404, "Request not found")
    _client(ctx, r.client_id)
    if body.status not in ("accepted", "open"):
        raise HTTPException(400, "Status must be accepted or open")
    before = {"status": r.status}
    if body.status == "accepted":
        compliance.accept(ctx.db, r)
    else:
        r.status, r.reply, r.accepted_at = "open", (body.reply or "").strip() or None, None
    audit(ctx.db, ctx.user, "portal_request.change", "portal_request", r.id, client_id=r.client_id, before=before,
          after={"status": r.status, "reply": r.reply})
    return {"ok": True}


@router.delete("/portal-requests/{request_id}")
def delete_request(request_id: int, ctx: Ctx = Depends(current_ctx)):
    r = ctx.db.get(PortalRequest, request_id)
    if r is None:
        raise HTTPException(404, "Request not found")
    _client(ctx, r.client_id)
    if ctx.db.scalar(select(PortalDoc.id).where(PortalDoc.request_id == r.id).limit(1)):
        raise HTTPException(409, "The client has sent files for this request, so it stays")
    audit(ctx.db, ctx.user, "portal_request.delete", "portal_request", r.id, client_id=r.client_id, before={"title": r.title, "period": r.period})
    folders.forget_request(ctx.db, r)
    ctx.db.delete(r)
    return {"ok": True}


# ---- banners (firm admins only; staff can see them) -----------------------------------------------------------------
def _banner_out(b: PortalBanner) -> dict:
    return {**view.banner_out(b), "client_ids": b.client_ids or [], "is_active": b.is_active,
            "starts_on": b.starts_on.isoformat() if b.starts_on else None, "ends_on": b.ends_on.isoformat() if b.ends_on else None}


@router.get("/portal-banners")
def list_banners(ctx: Ctx = Depends(require_firm_admin)):
    return [_banner_out(b) for b in ctx.db.scalars(select(PortalBanner).where(PortalBanner.firm_id == ctx.firm_id)
                                                   .order_by(PortalBanner.position, PortalBanner.id))]


def _banner_image(data: bytes) -> str:
    """Its extension. Read with Pillow so that only a real picture is kept."""
    from PIL import Image

    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "Keep the banner picture under 5 MB")
    try:
        with Image.open(io.BytesIO(data)) as im:
            kind = im.format
            im.verify()
    except Exception as e:  # Pillow raises many kinds
        raise HTTPException(400, "The banner must be a JPG, PNG or WebP picture") from e
    ext = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(kind or "")
    if not ext:
        raise HTTPException(400, "The banner must be a JPG, PNG or WebP picture")
    return ext


@router.post("/portal-banners")
async def add_banner(title: str = Form(""), text: str = Form(""), link_url: str = Form(""), starts_on: date | None = Form(None),
                     ends_on: date | None = Form(None), client_ids: list[int] = Form([]), image: UploadFile | None = File(None),
                     ctx: Ctx = Depends(require_firm_admin)):
    named = title.strip() or (re.sub(r"\.\w+$", "", image.filename).strip() if image is not None and image.filename else "")
    if not named:
        raise HTTPException(400, "Choose a picture, or give the banner a title")
    link = link_url.strip()
    if link and not re.fullmatch(r"https://[^\s\"'<>]{3,480}", link):
        raise HTTPException(400, "The link must start with https://")
    if starts_on and ends_on and ends_on < starts_on:
        raise HTTPException(400, "The last day is before the first day")
    if client_ids:
        mine = set(ctx.db.scalars(select(Client.id).where(Client.firm_id == ctx.firm_id, Client.id.in_(client_ids))))
        if mine != set(client_ids):
            raise HTTPException(404, "Client not found")
    key = None
    if image is not None and image.filename:
        data = await image.read()
        key, _ = storage.save(ctx.firm_id, "banner" + _banner_image(data), data)
    last = ctx.db.scalar(select(func.max(PortalBanner.position)).where(PortalBanner.firm_id == ctx.firm_id)) or 0
    b = PortalBanner(firm_id=ctx.firm_id, title=named[:120], text=text.strip()[:300] or None, link_url=link or None, storage_key=key,
                     client_ids=sorted(set(client_ids)) or None, starts_on=starts_on, ends_on=ends_on, position=last + 1)
    ctx.db.add(b)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "portal_banner.add", "portal_banner", b.id, after=_banner_out(b))
    return _banner_out(b)


def _banner(ctx: Ctx, banner_id: int) -> PortalBanner:
    b = ctx.db.get(PortalBanner, banner_id)
    if b is None or b.firm_id != ctx.firm_id:
        raise HTTPException(404, "Banner not found")
    return b


class BannerPatch(BaseModel):
    is_active: bool | None = None
    move: Literal["up", "down"] | None = None


@router.patch("/portal-banners/{banner_id}")
def change_banner(banner_id: int, body: BannerPatch, ctx: Ctx = Depends(require_firm_admin)):
    b = _banner(ctx, banner_id)
    if body.is_active is not None:
        b.is_active = body.is_active
    if body.move:
        rows = list(ctx.db.scalars(select(PortalBanner).where(PortalBanner.firm_id == ctx.firm_id).order_by(PortalBanner.position, PortalBanner.id)))
        at = rows.index(b)
        to = at + (-1 if body.move == "up" else 1)
        if 0 <= to < len(rows):
            rows[at], rows[to] = rows[to], rows[at]
        for n, x in enumerate(rows, 1):
            x.position = n
    audit(ctx.db, ctx.user, "portal_banner.change", "portal_banner", b.id, after={"is_active": b.is_active, "position": b.position})
    return _banner_out(b)


@router.delete("/portal-banners/{banner_id}")
def delete_banner(banner_id: int, ctx: Ctx = Depends(require_firm_admin)):
    b = _banner(ctx, banner_id)
    audit(ctx.db, ctx.user, "portal_banner.delete", "portal_banner", b.id, before=_banner_out(b))
    key = b.storage_key
    ctx.db.delete(b)
    ctx.db.commit()
    files.remove([key] if key else [])
    return {"ok": True}


@router.get("/portal-banners/{banner_id}/image")
def banner_image(banner_id: int, ctx: Ctx = Depends(current_ctx)):
    """Any staff of the firm: it is what their clients see (View as client)."""
    return view.banner_image(_banner(ctx, banner_id))
