"""Firm settings, users, grants, clients and orgs. Firm admins manage their own firm;
platform admins (Sreshta) can create firms."""

import re
from urllib.parse import urlsplit
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app import signin, user_access
from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, has_permission, require, require_firm_admin, with_access
from app.core.config import get_settings
from app.core.security import hash_password
from app.core import logo
from app.core.storage import scan_for_viruses, storage
from app.ingest.chart_of_accounts import parse_all_accounts, parse_chart_of_accounts
from app.ingest.parser import ProfileError
from app.models import ACTIONS, MODULES, Client, DepositAccount, Firm, Grant, LedgerAccount, Org, PortalUser, Upload, User, own_books
from app.portal import files
from app.own_books import accounts_template, unconnected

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
    sister_name: str | None = None
    sister_logo_url: str | None = None
    tracker_url: str | None = None


def _tracker_url(v: str | None) -> str | None:
    """The work tracker's address: https only, since staff sign in there. Its own path and query are dropped."""
    v = (v or "").strip()
    if not v:
        return None
    try:
        u = urlsplit(v if "://" in v else f"https://{v}")
        host, port = u.hostname, u.port
    except ValueError:
        host = None
    if not host or "." not in host or u.username or not re.fullmatch(r"[a-z0-9.-]+", host):
        raise HTTPException(400, "That doesn't look like a web address, such as https://tracker.example.com")
    if u.scheme != "https":
        raise HTTPException(400, "The work tracker's address must start with https://")
    return f"https://{host}{f':{port}' if port else ''}"


@router.patch("/firm")
def update_firm(body: FirmSettingsIn, ctx: Ctx = Depends(require_firm_admin)):
    f = ctx.db.get(Firm, _firm_id(ctx))
    before = {"name": f.name, "logo_url": f.logo_url, "primary_color": f.primary_color, "tracker_url": f.tracker_url,
              "sister_name": f.sister_name, "sister_logo_url": f.sister_logo_url}
    new = body.model_dump(exclude_unset=True)
    if "tracker_url" in new:
        new["tracker_url"] = _tracker_url(new["tracker_url"])
    for k in ("sister_name", "sister_logo_url"):
        if k in new:
            new[k] = (new[k] or "").strip() or None
    for k, v in new.items():
        setattr(f, k, v)
    audit(ctx.db, ctx.user, "firm.update", "firm", f.id, before=before, after=new)
    return {"ok": True}


# ---- users and grants ------------------------------------------------------
FROM_TRACKER = "This is set in Work Tracker, under Users. It comes here within a minute."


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
    ruled = user_access.follows(ctx.db, fid)["users"]
    return [
        {
            "id": u.id, "email": u.email, "name": u.name, "role": u.role, "is_active": u.is_active,
            "mfa_enabled": bool(u.totp_secret), "designation": u.designation, "from_tracker": u.id in ruled, "tracker_login": bool(u.tracker_login),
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
    if ctx.db.scalar(select(PortalUser.id).where(PortalUser.email == body.email.lower())):
        raise HTTPException(409, "This email is a client's login")
    u = User(firm_id=_firm_id(ctx), email=body.email.lower(), name=body.name, password_hash=hash_password(body.password), role=body.role)
    ctx.db.add(u)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "user.create", "user", u.id, after={"email": u.email, "role": u.role})
    return {"id": u.id}


class UserPatch(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    password: str | None = None
    designation: str | None = None


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserPatch, ctx: Ctx = Depends(require_firm_admin)):
    u = ctx.db.get(User, user_id)
    if not u or u.firm_id != _firm_id(ctx):
        raise HTTPException(404, "User not found")
    changes = (body.role is not None and body.role != u.role) or (body.is_active is not None and body.is_active != u.is_active)
    if changes:
        if u.id == ctx.user.id:
            raise HTTPException(409, "You can't change your own role or switch yourself off")
        if u.id in user_access.follows(ctx.db, u.firm_id)["users"]:
            raise HTTPException(409, FROM_TRACKER)
        if u.tracker_login and body.is_active is not None and signin.connected(ctx.db, u.firm_id):
            raise HTTPException(409, FROM_TRACKER)
        if body.role == "member" or body.is_active is False:
            user_access.check_admins_left(ctx.db, u.firm_id, u)
    before = {"role": u.role, "is_active": u.is_active, "designation": u.designation}
    if body.role is not None:
        if body.role not in ("member", "firm_admin"):
            raise HTTPException(400, "Role must be member or firm_admin")
        u.role = body.role
    if body.is_active is not None:
        u.is_active = body.is_active
        if u.is_active and u.tracker_login is False:  # let in here again, with a password of their own
            u.tracker_login = None
    if body.designation is not None:
        u.designation = body.designation.strip()[:60] or None
    if body.password and signin.tracker_only(ctx.db, u):
        raise HTTPException(409, "This person signs in with Work Tracker. Reset the password there, under Users.")
    if body.password:
        u.password_hash = hash_password(body.password)
    audit(ctx.db, ctx.user, "user.update", "user", u.id, before=before,
          after={"role": u.role, "is_active": u.is_active, "designation": u.designation, "password_reset": bool(body.password)})
    return {"ok": True}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, ctx: Ctx = Depends(require_firm_admin)):
    """Only someone who has done nothing here. Anyone else is switched off, which keeps their name on their work."""
    u = ctx.db.get(User, user_id)
    if not u or u.firm_id != _firm_id(ctx):
        raise HTTPException(404, "User not found")
    if u.id == ctx.user.id:
        raise HTTPException(409, "You can't delete yourself")
    if u.tracker_login and signin.connected(ctx.db, u.firm_id):
        raise HTTPException(409, "First untick Can use My Accountant for this person in Work Tracker, under Users. Else the login is made again.")
    user_access.remove(ctx.db, ctx.user, u)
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
    ruled = user_access.follows(ctx.db, fid)
    if u.id in ruled["users"] and c.id in ruled["clients"]:
        raise HTTPException(409, FROM_TRACKER)
    pairs = set()
    for p in body.permissions:
        m, _, a = p.partition(":")
        if m not in MODULES or a not in ACTIONS or m == "payroll":
            raise HTTPException(400, f"Unknown permission {p}")
        pairs.add((m, a))
    before = sorted(f"{g.module}:{g.action}" for g in ctx.db.scalars(select(Grant).where(Grant.user_id == u.id, Grant.client_id == c.id)))
    gone = delete(Grant).where(Grant.user_id == u.id, Grant.client_id == c.id)
    ctx.db.execute(gone.where(Grant.module != "payroll") if pairs else gone)  # Payroll is given on its own, and goes with the last of the rest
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
    from app.models import ZohoConnection

    cs = ctx.db.scalars(select(Client).where(Client.firm_id == _firm_id(ctx)).order_by(Client.name))
    ruled = user_access.follows(ctx.db, _firm_id(ctx))["clients"]
    linked = {c.org_id: c.zoho_org_name for c in ctx.db.scalars(select(ZohoConnection).where(ZohoConnection.firm_id == _firm_id(ctx)))}
    return [
        {"id": c.id, "name": c.name, "gstin": c.gstin, "pan": c.pan, "state": c.state, "entity_type": c.entity_type, "partner_id": c.partner_id, "has_logo": bool(c.logo_key), "from_tracker": c.id in ruled,
         "orgs": [{"id": o.id, "name": o.name, "provider": o.provider, "external_org_id": o.external_org_id, "fy_start_month": o.fy_start_month,
                   "zoho_linked": o.id in linked, "zoho_org_name": linked.get(o.id)} for o in c.orgs]}
        for c in cs
    ]


@router.post("/clients")
def create_client(body: ClientIn, ctx: Ctx = Depends(require_firm_admin)):
    c = Client(firm_id=_firm_id(ctx), **body.model_dump())
    ctx.db.add(c)
    ctx.db.flush()
    ctx.db.add(own_books(c))
    audit(ctx.db, ctx.user, "client.create", "client", c.id, client_id=c.id, after=body.model_dump())
    return {"id": c.id}


def _own_client(ctx: Ctx, client_id: int) -> Client:
    c = ctx.db.get(Client, client_id)
    if not c or c.firm_id != _firm_id(ctx):
        raise HTTPException(404, "Client not found")
    return c


@router.post("/clients/{client_id}/logo")
def set_logo(client_id: int, background: BackgroundTasks, file: UploadFile = File(...), ctx: Ctx = Depends(require_firm_admin)):
    """Printed on the client's payslips and letters. A letter already given keeps the logo it was given with."""
    c = _own_client(ctx, client_id)
    data = logo.clean(*files.read_now(file))
    old, c.logo_key = c.logo_key, files.save(c.firm_id, "logo.png", data)["storage_key"]
    audit(ctx.db, ctx.user, "client.logo", "client", c.id, client_id=c.id, after={"logo": "changed" if old else "added"})
    ctx.db.commit()
    background.add_task(files.remove, [old])
    return {"ok": True}


@router.delete("/clients/{client_id}/logo")
def drop_logo(client_id: int, background: BackgroundTasks, ctx: Ctx = Depends(require_firm_admin)):
    c = _own_client(ctx, client_id)
    old, c.logo_key = c.logo_key, None
    audit(ctx.db, ctx.user, "client.logo", "client", c.id, client_id=c.id, after={"logo": "removed"})
    ctx.db.commit()
    background.add_task(files.remove, [old])
    return {"ok": True}


@router.get("/clients/{client_id}/logo")
def get_logo(client_id: int, ctx: Ctx = Depends(require_firm_admin)):
    data = logo.of(_own_client(ctx, client_id))
    if data is None:
        raise HTTPException(404, "There is no logo")
    return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})


class PartnerIn(BaseModel):
    user_id: int | None


@router.put("/clients/{client_id}/partner")
def set_partner(client_id: int, body: PartnerIn, ctx: Ctx = Depends(require_firm_admin)):
    """The client's reporting partner, who may open every group about this client in Messages."""
    c = ctx.db.get(Client, client_id)
    if not c or c.firm_id != _firm_id(ctx):
        raise HTTPException(404, "Client not found")
    if body.user_id is not None:
        u = ctx.db.get(User, body.user_id)
        if not u or u.firm_id != c.firm_id or not u.is_active:
            raise HTTPException(404, "User not found")
        if u.id not in with_access(ctx.db, c):
            raise HTTPException(400, f"{u.name} has no access to {c.name}. Give it under Admin, Users and permissions, first.")
    before, c.partner_id = c.partner_id, body.user_id
    audit(ctx.db, ctx.user, "client.partner", "client", c.id, client_id=c.id, before={"partner_id": before}, after={"partner_id": c.partner_id})
    return {"ok": True}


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
    o = c.orgs[0] if len(c.orgs) == 1 else None  # the one made with the client, while nothing is connected to it
    if o and unconnected(ctx.db, o) and not o.external_org_id:
        for k, v in body.model_dump().items():
            setattr(o, k, v)
    else:
        o = Org(firm_id=c.firm_id, client_id=c.id, **body.model_dump())
        ctx.db.add(o)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "org.create", "org", o.id, client_id=c.id, org_id=o.id, after=body.model_dump())
    return {"id": o.id}


class OrgBooksIn(BaseModel):
    provider: str | None = None  # zoho | tally
    name: str | None = None  # e.g. the company's name in Tally


@router.put("/orgs/{org_id}/books")
def set_org_books(org_id: int, body: OrgBooksIn, ctx: Ctx = Depends(require_firm_admin)):
    """Which books system a company keeps its accounts in (Connect › Zoho / Tally), and its name there."""
    from app.models import ZohoConnection

    o = ctx.db.get(Org, org_id)
    if not o or o.firm_id != _firm_id(ctx):
        raise HTTPException(404, "Company not found")
    before = {"provider": o.provider, "name": o.name}
    if body.provider is not None:
        if body.provider not in ("zoho", "tally"):
            raise HTTPException(400, "Books system must be zoho or tally")
        if body.provider == "tally" and ctx.db.scalar(select(ZohoConnection.id).where(ZohoConnection.org_id == o.id)):
            raise HTTPException(409, "It is linked to a Zoho organization. Unlink it in Connect › Zoho first.")
        o.provider = body.provider
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(400, "Name is required")
        o.name = body.name.strip()[:200]
    audit(ctx.db, ctx.user, "org.books", "org", o.id, client_id=o.client_id, org_id=o.id, before=before,
          after={"provider": o.provider, "name": o.name})
    return {"ok": True}


# ---- deleting a client (app data only; nothing in Zoho changes) ----------------
KEEP = {"audit_events", "clients", "orgs"}  # the audit trail stays; clients/orgs go last


def _client_tables(org_ids: list[int]):
    """(table, where) for every table holding this client's rows, children before parents."""
    from app.core.db import Base

    for t in reversed(Base.metadata.sorted_tables):
        if t.name in KEEP:
            continue
        if "client_id" in t.c and t.c.client_id.foreign_keys:
            yield t, lambda t, cid: t.c.client_id == cid
        elif "org_id" in t.c and t.c.org_id.foreign_keys:
            yield t, lambda t, cid, o=org_ids: t.c.org_id.in_(o or [0])


def _client_for_delete(ctx: Ctx, client_id: int) -> tuple[Client, list[int]]:
    c = ctx.db.get(Client, client_id)
    if not c or c.firm_id != _firm_id(ctx):
        raise HTTPException(404, "Client not found")
    return c, [o.id for o in c.orgs]


def _delete_counts(ctx: Ctx, cid: int, org_ids: list[int]) -> dict[str, int]:
    out = {}
    for t, where in _client_tables(org_ids):
        n = ctx.db.scalar(select(func.count()).select_from(t).where(where(t, cid))) or 0
        if n:
            out[t.name] = n
    return out


def _delete_blockers(ctx: Ctx, cid: int, org_ids: list[int]) -> list[str]:
    from app.models import ZohoConnection, ZohoPost

    out = []
    if org_ids and ctx.db.scalar(select(ZohoConnection.id).where(ZohoConnection.org_id.in_(org_ids)).limit(1)):
        out.append("It is linked to a Zoho organization. Unlink it in Connect › Zoho first.")
    posted = ctx.db.scalar(select(func.count()).select_from(ZohoPost).where(ZohoPost.client_id == cid, ZohoPost.status.in_(("posting", "posted"))))
    if posted:
        out.append(f"{posted} entr{'ies were' if posted != 1 else 'y was'} posted to Zoho from it; the record of those posts must stay.")
    return out


@router.get("/clients/{client_id}/delete-preview")
def delete_preview(client_id: int, ctx: Ctx = Depends(require_firm_admin)):
    c, org_ids = _client_for_delete(ctx, client_id)
    return {"id": c.id, "name": c.name, "orgs": [o.name for o in c.orgs], "counts": _delete_counts(ctx, c.id, org_ids),
            "blockers": _delete_blockers(ctx, c.id, org_ids)}


class DeleteClientIn(BaseModel):
    confirm_name: str


@router.post("/clients/{client_id}/delete")
def delete_client(client_id: int, body: DeleteClientIn, background: BackgroundTasks, ctx: Ctx = Depends(require_firm_admin)):
    """Deletes the client, its orgs and all their data in the app. Zoho is not touched; the audit trail is kept."""
    c, org_ids = _client_for_delete(ctx, client_id)
    if body.confirm_name.strip().lower() != c.name.strip().lower():
        raise HTTPException(400, "Type the client's name exactly to confirm")
    blockers = _delete_blockers(ctx, c.id, org_ids)
    if blockers:
        raise HTTPException(409, " ".join(blockers))
    counts = _delete_counts(ctx, c.id, org_ids)
    keys: list[str] = [c.logo_key] if c.logo_key else []
    for t, where in _client_tables(org_ids):
        if "storage_key" in t.c:
            keys += [k for k in ctx.db.scalars(select(t.c.storage_key).where(where(t, c.id))) if k]
    name, orgs = c.name, [o.name for o in c.orgs]
    try:
        with ctx.db.begin_nested():
            for t, where in _client_tables(org_ids):
                ctx.db.execute(delete(t).where(where(t, c.id)))
            ctx.db.execute(delete(Org).where(Org.client_id == c.id))
            ctx.db.execute(delete(Client).where(Client.id == c.id))
    except IntegrityError:
        raise HTTPException(409, "Another client still uses something of this one (for example a file layout); nothing was deleted")
    ctx.db.expunge(c)
    audit(ctx.db, ctx.user, "client.delete", "client", client_id, client_id=client_id,
          before={"name": name, "orgs": orgs, "counts": counts, "files": len(keys)})
    ctx.db.commit()  # files are removed only once the delete is saved
    background.add_task(_remove_files, keys)  # after the response, so a failed delete keeps its files
    return {"ok": True, "deleted": counts, "files": len(keys)}


def _remove_files(keys: list[str]) -> None:
    for k in keys:
        try:
            storage.path(k).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass


# ---- deposit accounts (Zoho "Deposit To") ---------------------------------------
def _dep_out(d: DepositAccount) -> dict:
    return {"id": d.id, "org_id": d.org_id, "name": d.name, "default_profile_id": d.default_profile_id, "is_active": d.is_active,
            "account_type": d.account_type, "external_account_id": d.external_account_id, "invoice_ref_regex": d.invoice_ref_regex}


@router.get("/orgs/{org_id}/deposit-accounts", tags=["admin"])
def list_deposit_accounts(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """Readable by anyone who can view the org's client (needed to start a reco)."""
    o = ctx.db.get(Org, org_id)
    if not o:
        raise HTTPException(404, "Org not found")
    require(ctx, o.client_id, "reco", "view")
    return [_dep_out(d) for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == o.id).order_by(DepositAccount.name))]


class DepositAccountIn(BaseModel):
    name: str
    default_profile_id: int | None = None


@router.post("/orgs/{org_id}/deposit-accounts")
def create_deposit_account(org_id: int, body: DepositAccountIn, ctx: Ctx = Depends(require_firm_admin)):
    o = ctx.db.get(Org, org_id)
    if not o or o.firm_id != _firm_id(ctx):
        raise HTTPException(404, "Org not found")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Enter the account name exactly as it appears in Zoho")
    if ctx.db.scalar(select(DepositAccount).where(DepositAccount.org_id == o.id, DepositAccount.name == name)):
        raise HTTPException(409, "This account is already listed")
    d = DepositAccount(firm_id=o.firm_id, org_id=o.id, name=name, default_profile_id=body.default_profile_id)
    ctx.db.add(d)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "deposit_account.create", "deposit_account", d.id, client_id=o.client_id, org_id=o.id, after=_dep_out(d))
    return _dep_out(d)


class DepositAccountPatch(BaseModel):
    name: str | None = None
    default_profile_id: int | None = None
    is_active: bool | None = None
    # Only invoices whose number matches this pattern settle into this account (e.g. "^D" or "TBDS"); empty = any.
    invoice_ref_regex: str | None = None


@router.patch("/deposit-accounts/{dep_id}")
def update_deposit_account(dep_id: int, body: DepositAccountPatch, ctx: Ctx = Depends(require_firm_admin)):
    d = ctx.db.get(DepositAccount, dep_id)
    if not d or d.firm_id != _firm_id(ctx):
        raise HTTPException(404, "Account not found")
    before = _dep_out(d)
    rx = (body.invoice_ref_regex or "").strip() if "invoice_ref_regex" in body.model_fields_set else None
    if rx:
        try:
            re.compile(rx)
        except re.error as e:
            raise HTTPException(400, f"The invoice series pattern is not valid: {e}") from e
    if "invoice_ref_regex" in body.model_fields_set:
        body.invoice_ref_regex = rx or None
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(d, k, v.strip() if isinstance(v, str) else v)
    o = ctx.db.get(Org, d.org_id)
    audit(ctx.db, ctx.user, "deposit_account.update", "deposit_account", d.id, client_id=o.client_id, org_id=o.id, before=before, after=_dep_out(d))
    return _dep_out(d)


# ---- fill the list from Zoho's Chart of Accounts export ---------------------------
def _admin_org(ctx: Ctx, org_id: int) -> Org:
    o = ctx.db.get(Org, org_id)
    if not o or o.firm_id != _firm_id(ctx):
        raise HTTPException(404, "Org not found")
    return o


def _coa_accounts(ctx: Ctx, o: Org, upload_id: int):
    u = ctx.db.get(Upload, upload_id)
    if not u or u.client_id != o.client_id:
        raise HTTPException(404, "Upload not found")
    try:
        return u, parse_chart_of_accounts(storage.path(u.storage_key))
    except ProfileError as e:
        raise HTTPException(400, str(e)) from e


def _coa_preview(ctx: Ctx, o: Org, u: Upload, accounts) -> dict:
    existing = {d.name: d for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == o.id))}
    return {
        "upload_id": u.id,
        "filename": u.filename,
        "accounts": [
            {"name": a.name, "account_type": a.account_type, "code": a.code, "external_account_id": a.external_account_id,
             "active_in_zoho": a.active, "parent": a.parent, "currency": a.currency,
             "suggested": a.suggested and a.name not in existing, "already_listed": a.name in existing}
            for a in accounts
        ],
    }


@router.get("/chart-of-accounts/template")
def chart_of_accounts_template(ctx: Ctx = Depends(require_firm_admin)):
    """For a client without Zoho or Tally: a usual list of accounts in Excel, to change and upload."""
    return Response(accounts_template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="chart-of-accounts.xlsx"'})


@router.post("/orgs/{org_id}/deposit-accounts/chart-of-accounts")
async def preview_chart_of_accounts(org_id: int, file: UploadFile = File(...), ctx: Ctx = Depends(require_firm_admin)):
    """Step 1: upload Zoho's Chart of Accounts export. Nothing is added yet; the admin picks from the list."""
    o = _admin_org(ctx, org_id)
    name = Path(file.filename or "chart_of_accounts.csv").name
    if Path(name).suffix.lower() not in {".xlsx", ".xlsm", ".csv", ".txt"}:
        raise HTTPException(400, "Upload the Chart of Accounts as .xlsx or .csv (from Zoho: Accountant > Chart of Accounts > Export, or our Excel list)")
    data = await file.read()
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"{name} is larger than {get_settings().max_upload_mb} MB")
    key, sha = storage.save(o.firm_id, name, data)
    u = Upload(firm_id=o.firm_id, client_id=o.client_id, filename=name, storage_key=key, sha256=sha,
               size=len(data), scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
    ctx.db.add(u)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "upload.create", "upload", u.id, client_id=o.client_id, org_id=o.id,
          after={"filename": name, "size": len(data), "purpose": "chart_of_accounts"})
    _, accounts = _coa_accounts(ctx, o, u.id)
    if not accounts:
        raise HTTPException(400, "No bank, cash, payment clearing, credit card or other current asset accounts were found in this file")
    return _coa_preview(ctx, o, u, accounts)


class CoaImportIn(BaseModel):
    upload_id: int
    names: list[str]


@router.post("/orgs/{org_id}/deposit-accounts/import")
def import_chart_of_accounts(org_id: int, body: CoaImportIn, ctx: Ctx = Depends(require_firm_admin)):
    """Step 2: add the ticked accounts. Names must come from the uploaded file, so nothing is typed by hand.
    Accounts already listed that appear in the file get their Zoho type and ID filled in; nothing is removed."""
    o = _admin_org(ctx, org_id)
    u, accounts = _coa_accounts(ctx, o, body.upload_id)
    by_name = {a.name: a for a in accounts}
    unknown = [n for n in body.names if n not in by_name]
    if unknown:
        raise HTTPException(400, f"Not in the uploaded Chart of Accounts: {', '.join(unknown)}")
    existing = {d.name: d for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == o.id))}
    added, updated = [], []
    # Accounts already listed by hand are linked to their Zoho entry whenever the file has them.
    for n in dict.fromkeys([*body.names, *(n for n in existing if n in by_name)]):
        a = by_name[n]
        d = existing.get(n)
        if d:
            before = _dep_out(d)
            if (d.account_type, d.external_account_id) != (a.account_type, a.external_account_id or d.external_account_id):
                d.account_type, d.external_account_id = a.account_type, a.external_account_id or d.external_account_id
                audit(ctx.db, ctx.user, "deposit_account.update", "deposit_account", d.id, client_id=o.client_id, org_id=o.id,
                      before=before, after=_dep_out(d))
                updated.append(n)
            continue
        d = DepositAccount(firm_id=o.firm_id, org_id=o.id, name=n, account_type=a.account_type, external_account_id=a.external_account_id)
        ctx.db.add(d)
        ctx.db.flush()
        audit(ctx.db, ctx.user, "deposit_account.create", "deposit_account", d.id, client_id=o.client_id, org_id=o.id,
              after={**_dep_out(d), "source": "chart_of_accounts", "upload_id": u.id})
        added.append(n)
    ledgers = _sync_ledger_accounts(ctx, o, parse_all_accounts(storage.path(u.storage_key)))
    audit(ctx.db, ctx.user, "deposit_account.import", "org", o.id, client_id=o.client_id, org_id=o.id,
          after={"upload_id": u.id, "filename": u.filename, "added": added, "updated": updated, "ledger_accounts": ledgers})
    return {"added": added, "updated": updated, "ledger_accounts": ledgers}


def _sync_ledger_accounts(ctx: Ctx, o: Org, accounts) -> dict:
    """Keep the org's full chart of accounts. Accounts missing from a newer export are marked inactive, never deleted."""
    have = {a.name: a for a in ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == o.id))}
    added = changed = 0
    for a in accounts:
        row = have.pop(a.name, None)
        vals = {"account_type": a.account_type, "code": a.code, "parent": a.parent, "is_active": a.active,
                "external_account_id": a.external_account_id or (row.external_account_id if row else None)}
        if row is None:
            ctx.db.add(LedgerAccount(firm_id=o.firm_id, org_id=o.id, name=a.name, **vals))
            added += 1
        elif any(getattr(row, k) != v for k, v in vals.items()):
            for k, v in vals.items():
                setattr(row, k, v)
            changed += 1
    for row in have.values():
        if row.is_active:
            row.is_active = False
            changed += 1
    ctx.db.flush()
    return {"added": added, "changed": changed, "total": len(accounts)}


@router.get("/orgs/{org_id}/ledger-accounts")
def list_ledger_accounts(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = ctx.db.get(Org, org_id)
    if not o:
        raise HTTPException(404, "Org not found")
    if not any(has_permission(ctx, o.client_id, m, "view") for m in ("banking", "bills", "reco")):
        raise HTTPException(403, "Not allowed")
    rows = ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == o.id).order_by(LedgerAccount.account_type, LedgerAccount.name))
    return [{"id": a.id, "name": a.name, "account_type": a.account_type, "code": a.code, "parent": a.parent,
             "is_active": a.is_active, "external_account_id": a.external_account_id} for a in rows]
