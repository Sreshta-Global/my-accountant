from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import signin
from app.core.audit import audit
from app.core.db import get_db, set_tenant
from app.core.deps import Ctx, current_ctx, visible_client_ids
from app.core.security import create_token, hash_password, new_totp_secret, totp_uri, verify_password, verify_totp
from app.models import ACTIONS, MODULES, Client, Firm, Grant, User, ZohoConnection

router = APIRouter(prefix="/api", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str
    totp: str | None = None


def firm_branding(firm: Firm | None) -> dict:
    if firm is None:
        return {"name": "My Accountant", "logo_url": None, "primary_color": None, "slug": None, "sister": None}
    sister = {"name": firm.sister_name, "logo_url": firm.sister_logo_url} if firm.sister_name else None
    return {"name": firm.name, "logo_url": firm.logo_url, "primary_color": firm.primary_color, "slug": firm.slug, "sister": sister}


def client_pan(c: Client) -> str | None:
    """The client's PAN; where none is entered, the one inside its GSTIN (characters 3 to 12)."""
    pan = (c.pan or "").strip().upper()
    g = (c.gstin or "").strip().upper()
    return pan or (g[2:12] if len(g) == 15 else None)


@router.get("/branding")
def branding(firm: str | None = None, db: Session = Depends(get_db)):
    """Public: the login page shows the firm's own name and logo (e.g. /login?firm=sreshta). With no firm named, the only firm there is."""
    if firm:
        f = db.scalar(select(Firm).where(Firm.slug == firm))
    else:
        firms = db.scalars(select(Firm).limit(2)).all()
        f = firms[0] if len(firms) == 1 else None
    return {**firm_branding(f), "tracker_login": signin.address(db, f)}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.strip().lower()))
    ip = request.client.host if request.client else None
    if not user:  # perhaps a client: they sign in on the same page, to their own screens
        from app.portal.auth import login as portal_login

        found = portal_login(db, body.email, body.password, body.totp, ip)
        if found:
            return found
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        if user:
            set_tenant(db, user.firm_id, user.role == "platform_admin")
            audit(db, user, "auth.login_failed", "user", user.id, ip=ip)
        raise HTTPException(401, "Email or password is wrong")
    if user.totp_secret:
        if not body.totp:
            return {"mfa_required": True}
        if not verify_totp(user.totp_secret, body.totp):
            raise HTTPException(401, "The 6-digit code is wrong")
    set_tenant(db, user.firm_id, user.role == "platform_admin")
    if signin.tracker_only(db, user):
        raise HTTPException(403, signin.USE_BUTTON)
    audit(db, user, "auth.login", "user", user.id, ip=ip)
    return {"token": create_token(user.id)}


@router.post("/auth/tracker")
def login_with_tracker(body: signin.FinishIn, request: Request, db: Session = Depends(get_db)):
    """The way back from the work tracker, with the code it was given."""
    return signin.finish(db, body, request.client.host if request.client else None)


@router.get("/auth/me")
def me(ctx: Ctx = Depends(current_ctx)):
    u = ctx.user
    ids = visible_client_ids(ctx)
    q = select(Client).order_by(Client.name)
    if not ctx.is_platform_admin:
        q = q.where(Client.firm_id == u.firm_id)
    if ids is not None:
        q = q.where(Client.id.in_(ids))
    clients = list(ctx.db.scalars(q))
    grants: dict[int, list[str]] = {}
    if not ctx.is_firm_admin:
        for g in ctx.db.scalars(select(Grant).where(Grant.user_id == u.id)):
            grants.setdefault(g.client_id, []).append(f"{g.module}:{g.action}")
    linked = set(ctx.db.scalars(select(ZohoConnection.org_id)))  # only this firm's: row-level security
    all_perms = [f"{m}:{a}" for m in MODULES for a in ACTIONS]
    return {
        "user": {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "mfa_enabled": bool(u.totp_secret)},
        "firm": {**firm_branding(u.firm), "tracker_url": u.firm.tracker_url if u.firm else None,
                 "sister_name": u.firm.sister_name if u.firm else None, "sister_logo_url": u.firm.sister_logo_url if u.firm else None},
        "clients": [
            {
                "id": c.id,
                "name": c.name,
                "pan": client_pan(c),
                "orgs": [{"id": o.id, "name": o.name, "external_org_id": o.external_org_id, "provider": o.provider,
                          "books": "tally" if o.provider == "tally" else "zoho" if o.id in linked else None} for o in c.orgs],
                "permissions": all_perms if ctx.is_firm_admin else grants.get(c.id, []),
            }
            for c in clients
        ],
    }


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/auth/change-password")
def change_password(body: PasswordIn, ctx: Ctx = Depends(current_ctx)):
    if not verify_password(body.current_password, ctx.user.password_hash):
        raise HTTPException(400, "Current password is wrong")
    if len(body.new_password) < 10:
        raise HTTPException(400, "Use at least 10 characters")
    ctx.user.password_hash = hash_password(body.new_password)
    audit(ctx.db, ctx.user, "auth.password_changed", "user", ctx.user.id, ip=ctx.ip)
    return {"ok": True}


@router.post("/auth/mfa/setup")
def mfa_setup(ctx: Ctx = Depends(current_ctx)):
    secret = new_totp_secret()
    issuer = ctx.user.firm.name if ctx.user.firm else "My Accountant"
    return {"secret": secret, "otpauth_uri": totp_uri(secret, ctx.user.email, issuer)}


class MfaEnableIn(BaseModel):
    secret: str
    code: str


@router.post("/auth/mfa/enable")
def mfa_enable(body: MfaEnableIn, ctx: Ctx = Depends(current_ctx)):
    if not verify_totp(body.secret, body.code):
        raise HTTPException(400, "The 6-digit code is wrong")
    ctx.user.totp_secret = body.secret
    audit(ctx.db, ctx.user, "auth.mfa_enabled", "user", ctx.user.id, ip=ctx.ip)
    return {"ok": True}
