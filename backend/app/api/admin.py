"""Firm settings, users, grants, clients and orgs. Firm admins manage their own firm;
platform admins (Sreshta) can create firms."""

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select

from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, require_firm_admin
from app.core.security import hash_password
from app.models import ACTIONS, MODULES, Client, Firm, Grant, Org, User

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _firm_id(ctx: Ctx) -> int:
    if ctx.user.firm_id is None:
        raise HTTPException(400, "Platform admins act inside a firm; sign in as a firm user")
    return ctx.user.firm_id


# ---- firms -----------------------------------------------------------------
class FirmIn(BaseModel):
    name: str
    slug: str | None = None
    logo_url: str | None = None
    primary_color: str | None = None
    admin_email: str | None = None
    admin_name: str | None = None
    admin_password: str | None = None


@router.post("/firms")
def create_firm(body: FirmIn, ctx: Ctx = Depends(current_ctx)):
    if not ctx.is_platform_admin:
        raise HTTPException(403, "Platform admin only")
    slug = body.slug or re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")
    f = Firm(name=body.name, slug=slug, logo_url=body.logo_url, primary_color=body.primary_color)
    ctx.db.add(f)
    ctx.db.flush()
    if body.admin_email and body.admin_password:
        ctx.db.add(User(firm_id=f.id, email=body.admin_email.lower(), name=body.admin_name or body.admin_email,
                        password_hash=hash_password(body.admin_password), role="firm_admin"))
    audit(ctx.db, ctx.user, "firm.create", "firm", f.id, firm_id=f.id, after={"name": f.name, "slug": slug})
    return {"id": f.id, "slug": slug}


class FirmSettingsIn(BaseModel):
    name: str | None = None
    logo_url: str | None = None
    primary_color: str | None = None


@router.patch("/firm")
def update_firm(body: FirmSettingsIn, ctx: Ctx = Depends(require_firm_admin)):
    f = ctx.db.get(Firm, _firm_id(ctx))
    before = {"name": f.name, "logo_url": f.logo_url, "primary_color": f.primary_color}
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(f, k, v)
    audit(ctx.db, ctx.user, "firm.update", "firm", f.id, before=before, after=body.model_dump(exclude_unset=True))
    return {"ok": True}


# ---- users and grants ------------------------------------------------------
class UserIn(BaseModel):
    email: str
    name: str
    password: str
    role: str = "member"


@router.get("/users")
def list_users(ctx: Ctx = Depends(require_firm_admin)):
    fid = _firm_id(ctx)
    users = ctx.db.scalars(select(User).where(User.firm_id == fid).order_by(User.name))
    grants = list(ctx.db.scalars(select(Grant).where(Grant.firm_id == fid)))
    return [
        {
            "id": u.id, "email": u.email, "name": u.name, "role": u.role, "is_active": u.is_active,
            "mfa_enabled": bool(u.totp_secret),
            "grants": [{"client_id": g.client_id, "module": g.module, "action": g.action} for g in grants if g.user_id == u.id],
        }
        for u in users
    ]


@router.post("/users")
def create_user(body: UserIn, ctx: Ctx = Depends(require_firm_admin)):
    if body.role not in ("member", "firm_admin"):
        raise HTTPException(400, "Role must be member or firm_admin")
    if ctx.db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "A user with this email exists")
    u = User(firm_id=_firm_id(ctx), email=body.email.lower(), name=body.name, password_hash=hash_password(body.password), role=body.role)
    ctx.db.add(u)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "user.create", "user", u.id, after={"email": u.email, "role": u.role})
    return {"id": u.id}


class UserPatch(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    password: str | None = None


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserPatch, ctx: Ctx = Depends(require_firm_admin)):
    u = ctx.db.get(User, user_id)
    if not u or u.firm_id != _firm_id(ctx):
        raise HTTPException(404, "User not found")
    before = {"role": u.role, "is_active": u.is_active}
    if body.role is not None:
        if body.role not in ("member", "firm_admin"):
            raise HTTPException(400, "Role must be member or firm_admin")
        u.role = body.role
    if body.is_active is not None:
        u.is_active = body.is_active
    if body.password:
        u.password_hash = hash_password(body.password)
    audit(ctx.db, ctx.user, "user.update", "user", u.id, before=before,
          after={"role": u.role, "is_active": u.is_active, "password_reset": bool(body.password)})
    return {"ok": True}


class GrantsIn(BaseModel):
    client_id: int
    permissions: list[str]  # ["reco:view", "reco:prepare", ...]


@router.put("/users/{user_id}/grants")
def set_grants(user_id: int, body: GrantsIn, ctx: Ctx = Depends(require_firm_admin)):
    fid = _firm_id(ctx)
    u = ctx.db.get(User, user_id)
    c = ctx.db.get(Client, body.client_id)
    if not u or u.firm_id != fid or not c or c.firm_id != fid:
        raise HTTPException(404, "User or client not found")
    pairs = set()
    for p in body.permissions:
        m, _, a = p.partition(":")
        if m not in MODULES or a not in ACTIONS:
            raise HTTPException(400, f"Unknown permission {p}")
        pairs.add((m, a))
    before = sorted(f"{g.module}:{g.action}" for g in ctx.db.scalars(select(Grant).where(Grant.user_id == u.id, Grant.client_id == c.id)))
    ctx.db.execute(delete(Grant).where(Grant.user_id == u.id, Grant.client_id == c.id))
    for m, a in sorted(pairs):
        ctx.db.add(Grant(firm_id=fid, user_id=u.id, client_id=c.id, module=m, action=a))
    audit(ctx.db, ctx.user, "grants.set", "user", u.id, client_id=c.id, before={"permissions": before},
          after={"permissions": sorted(f"{m}:{a}" for m, a in pairs)})
    return {"ok": True}


# ---- clients and orgs --------------------------------------------------------
class ClientIn(BaseModel):
    name: str
    gstin: str | None = None
    pan: str | None = None
    state: str | None = None


@router.get("/clients")
def list_clients(ctx: Ctx = Depends(require_firm_admin)):
    cs = ctx.db.scalars(select(Client).where(Client.firm_id == _firm_id(ctx)).order_by(Client.name))
    return [
        {"id": c.id, "name": c.name, "gstin": c.gstin, "pan": c.pan, "state": c.state,
         "orgs": [{"id": o.id, "name": o.name, "provider": o.provider, "external_org_id": o.external_org_id, "fy_start_month": o.fy_start_month} for o in c.orgs]}
        for c in cs
    ]


@router.post("/clients")
def create_client(body: ClientIn, ctx: Ctx = Depends(require_firm_admin)):
    c = Client(firm_id=_firm_id(ctx), **body.model_dump())
    ctx.db.add(c)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "client.create", "client", c.id, client_id=c.id, after=body.model_dump())
    return {"id": c.id}


class OrgIn(BaseModel):
    name: str
    provider: str = "zoho"
    external_org_id: str | None = None
    fy_start_month: int = 4


@router.post("/clients/{client_id}/orgs")
def create_org(client_id: int, body: OrgIn, ctx: Ctx = Depends(require_firm_admin)):
    c = ctx.db.get(Client, client_id)
    if not c or c.firm_id != _firm_id(ctx):
        raise HTTPException(404, "Client not found")
    o = Org(firm_id=c.firm_id, client_id=c.id, **body.model_dump())
    ctx.db.add(o)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "org.create", "org", o.id, client_id=c.id, org_id=o.id, after=body.model_dump())
    return {"id": o.id}
