"""Zoho Books: the firm's API client, connecting an org, syncing masters, and posting approved work."""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.core.audit import audit
from app.core.config import get_settings
from app.core.crypto import encrypt
from app.core.db import db_session, set_tenant
from app.core.deps import Ctx, current_ctx, require, require_any, require_firm_admin
from app.jobs.runner import enqueue
from app.models import (BankLine, BankMatch, BankSession, Bill, BillBatch, Client, DepositAccount, Job, Org, RuleSet, User, ZohoApp,
                        ZohoConnection, ZohoLogin, ZohoPost, own_books)
from app.own_books import add_vendors, unconnected
from app.zoho import client as zc
from app.zoho import post as zp
from app.zoho import sync
from app.zoho import usage
from app.zoho.connection import app_for, client_for, conn_for, login_of, logins_for, sees

router = APIRouter(prefix="/api", tags=["zoho"])


def _org(ctx: Ctx, org_id: int) -> Org:
    o = ctx.db.get(Org, org_id)
    if not o or (o.firm_id != ctx.user.firm_id and not ctx.is_platform_admin):
        raise HTTPException(404, "Org not found")
    return o


def _zerr(e: Exception) -> HTTPException:
    if isinstance(e, httpx.HTTPError):
        return HTTPException(502, f"Couldn't reach Zoho ({type(e).__name__}); check the internet connection and try again")
    return HTTPException(502, f"Zoho: {e}")


def _conn_out(db, org: Org) -> dict:
    conn = conn_for(db, org.id)
    if not conn:
        return {"status": "not_linked"}
    login = login_of(db, conn)
    status = "connected" if login and login.status == "connected" else "signin_needed"
    return {"status": status, "zoho_org_id": conn.zoho_org_id, "zoho_org_name": conn.zoho_org_name, "last_sync": conn.last_sync,
            "login_label": _label(login) if login else None, "zoho_calls": usage.status(org),
            "last_error": None if status == "connected" else (login.last_error if login else
                                                              "Sign in to the Zoho account that has this organization (Connect › Zoho)")}


# ---- firm API client ---------------------------------------------------------------
class AppIn(BaseModel):
    data_center: str = "in"
    client_id: str
    client_secret: str | None = None  # write-only; leave empty to keep the saved one
    redirect_uri: str | None = None


def _default_redirect() -> str:
    return get_settings().public_api_url.rstrip("/") + "/api/zoho/callback"


@router.get("/admin/zoho-app")
def get_app(ctx: Ctx = Depends(require_firm_admin)):
    a = app_for(ctx.db, ctx.user.firm_id)
    return {"data_center": a.data_center if a else "in", "client_id": a.client_id if a else "", "has_secret": bool(a),
            "redirect_uri": a.redirect_uri if a else _default_redirect(), "data_centers": list(zc.DCS),
            "homepage": get_settings().frontend_url}


@router.put("/admin/zoho-app")
def put_app(body: AppIn, ctx: Ctx = Depends(require_firm_admin)):
    if body.data_center not in zc.DCS:
        raise HTTPException(400, "Unknown Zoho data center")
    a = app_for(ctx.db, ctx.user.firm_id)
    if not body.client_id.strip():
        raise HTTPException(400, "Client ID is required")
    if a is None and not body.client_secret:
        raise HTTPException(400, "Client Secret is required")
    if a is None:
        a = ZohoApp(firm_id=ctx.user.firm_id, updated_by=ctx.user.id, client_id="", client_secret_enc="", redirect_uri="")
        ctx.db.add(a)
    a.data_center, a.client_id = body.data_center, body.client_id.strip()
    a.redirect_uri = (body.redirect_uri or _default_redirect()).strip()
    if body.client_secret:
        a.client_secret_enc = encrypt(body.client_secret.strip())
    a.updated_by = ctx.user.id
    audit(ctx.db, ctx.user, "zoho.app_update", "zoho_app", None, after={"data_center": a.data_center, "client_id": a.client_id,
                                                                         "secret_changed": bool(body.client_secret)})
    return {"ok": True}


# ---- the firm's sign-in and its list of Zoho organizations -----------------------------
def _orgs_of(o: list[dict]) -> list[dict]:
    return [{"organization_id": str(x.get("organization_id")), "name": x.get("name"), "gst_no": x.get("gst_no") or None,
             "is_default": bool(x.get("is_default_org"))} for x in o]


SCOPE_LABELS = {"ZohoBooks.contacts.CREATE": "create vendors and customers", "ZohoBooks.invoices.CREATE": "create sales invoices",
                "ZohoBooks.creditnotes.READ": "read credit notes", "ZohoBooks.debitnotes.READ": "read vendor credits",
                "ZohoBooks.reports.READ": "read reports (the trial balance)", "ZohoBooks.creditnotes.CREATE": "create credit notes",
                "ZohoBooks.creditnotes.UPDATE": "apply credit notes to invoices", "ZohoBooks.accountants.CREATE": "create journals",
                "ZohoBooks.invoices.UPDATE": "update draft invoices", "ZohoBooks.debitnotes.CREATE": "create vendor credits",
                "ZohoBooks.customerpayments.READ": "read customer payments"}
LATER = {"ZohoBooks.contacts.CREATE", "ZohoBooks.invoices.CREATE", "ZohoBooks.creditnotes.READ", "ZohoBooks.debitnotes.READ",
         "ZohoBooks.reports.READ", "ZohoBooks.creditnotes.CREATE", "ZohoBooks.creditnotes.UPDATE", "ZohoBooks.accountants.CREATE",
         "ZohoBooks.invoices.UPDATE", "ZohoBooks.debitnotes.CREATE", "ZohoBooks.customerpayments.READ"}


def missing_scopes(login: ZohoLogin) -> list[str]:
    """Permissions the app now asks for that this sign-in wasn't granted (it predates them)."""
    # sign-ins from before this was recorded had the list as it was then: everything except creating vendors and invoices
    have = set(login.scopes.split(",")) if login.scopes else set(zc.SCOPES.split(",")) - LATER
    return [SCOPE_LABELS.get(s, s) for s in zc.SCOPES.split(",") if s not in have]


def _label(login: ZohoLogin) -> str:
    dc = login.data_center or next((k for k, (acc, _) in zc.DCS.items() if acc == login.accounts_domain), "")
    return login.label or f"Zoho account {login.id}" + (f" ({DC_NAMES.get(dc, dc)})" if dc else "")


DC_NAMES = {"in": "India", "com": "US", "eu": "EU", "au": "Australia", "jp": "Japan", "ca": "Canada", "sa": "Saudi Arabia", "uk": "UK"}


def _login_out(login: ZohoLogin) -> dict:
    return {"id": login.id, "label": _label(login), "data_center": login.data_center, "status": login.status,
            "connected_at": login.connected_at.isoformat(), "last_error": login.last_error,
            "organizations_at": login.organizations_at.isoformat() if login.organizations_at else None,
            "organizations": len(login.organizations or []), "missing_scopes": missing_scopes(login)}


def _overview(ctx: Ctx) -> dict:
    fid = ctx.user.firm_id
    logins = logins_for(ctx.db, fid)
    links = {c.zoho_org_id: c for c in ctx.db.scalars(select(ZohoConnection).where(ZohoConnection.firm_id == fid))}
    orgs = ctx.db.scalars(select(Org).where(Org.firm_id == fid).order_by(Org.name)).all()
    clients = {c.id: c for c in ctx.db.scalars(select(Client).where(Client.firm_id == fid))}
    by_id = {o.id: o for o in orgs}
    linked_org = {c.org_id: c.zoho_org_id for c in links.values()}

    def app_org(o: Org) -> dict:
        return {"org_id": o.id, "org_name": o.name, "client_id": o.client_id, "client_name": clients[o.client_id].name if o.client_id in clients else None,
                "zoho_calls": usage.status(o)}

    def norm(t: str | None) -> str:
        return re.sub(r"[^a-z0-9]", "", (t or "").lower().replace("zoho books", ""))

    free = [o for o in orgs if o.id not in linked_org and o.provider != "tally"]
    zoho, seen = [], set()
    # every organization any sign-in sees, once (a connected sign-in first)
    for login in sorted(logins, key=lambda lg: lg.status != "connected"):
        for z in login.organizations or []:
            if z["organization_id"] in seen:
                continue
            seen.add(z["organization_id"])
            c = links.get(z["organization_id"])
            sug = None
            if not c:  # only a suggestion for the dropdown; nothing is linked until an admin clicks Link
                gst = z.get("gst_no")
                sug = next((o for o in free if o.external_org_id == z["organization_id"]), None) \
                    or next((o for o in free if gst and clients.get(o.client_id) and clients[o.client_id].gstin == gst), None) \
                    or next((o for o in free if norm(z["name"]) and norm(z["name"]) in (norm(o.name), norm(clients[o.client_id].name if o.client_id in clients else ""))), None)
            zoho.append({**z, "login_id": (c.login_id if c and c.login_id else login.id),
                         "linked": {**app_org(by_id[c.org_id]), "last_sync": c.last_sync} if c and c.org_id in by_id else None,
                         "suggested_org_id": sug.id if sug else None})
    # links to organizations no sign-in sees now
    for zid, c in links.items():
        if zid not in seen and c.org_id in by_id:
            zoho.append({"organization_id": zid, "name": c.zoho_org_name, "gst_no": None, "is_default": False, "missing": True,
                         "login_id": c.login_id, "linked": {**app_org(by_id[c.org_id]), "last_sync": c.last_sync}})
    return {"logins": [_login_out(lg) for lg in logins],
            "login": _login_out(logins[0]) if logins else None,  # older screens
            "organizations": zoho,
            # companies that can be linked: Zoho orgs (Tally companies are listed under Connect › Tally instead)
            "app_orgs": [{**app_org(o), "zoho_org_id": linked_org.get(o.id)} for o in orgs if o.provider != "tally"],
            # companies with no books org at all yet; linking one adds its Zoho org
            "app_clients_without_org": [{"client_id": c.id, "client_name": c.name} for c in sorted(clients.values(), key=lambda c: c.name.lower())
                                        if not any(o.client_id == c.id for o in orgs)],
            "data_centers": [{"code": k, "name": DC_NAMES.get(k, k)} for k in zc.DCS]}


@router.get("/admin/zoho")
def overview(ctx: Ctx = Depends(require_firm_admin)):
    return _overview(ctx)


class ConnectIn(BaseModel):
    data_center: str | None = None  # where this Zoho account lives; default: the API client's
    login_id: int | None = None  # sign in again to this one; none: add another Zoho account
    label: str | None = None


@router.post("/admin/zoho/connect")
def connect(body: ConnectIn | None = None, ctx: Ctx = Depends(require_firm_admin)):
    body = body or ConnectIn()
    a = app_for(ctx.db, ctx.user.firm_id)
    if not a:
        raise HTTPException(400, "Save the firm's Zoho API client first (Client ID and Secret)")
    login = None
    if body.login_id is not None:
        login = ctx.db.get(ZohoLogin, body.login_id)
        if not login or login.firm_id != ctx.user.firm_id:
            raise HTTPException(404, "Zoho sign-in not found")
    dc = body.data_center or (login.data_center if login else None) or a.data_center
    if dc not in zc.DCS:
        raise HTTPException(400, "Unknown Zoho data center")
    s = get_settings()
    state = jwt.encode({"purpose": "zoho_state", "firm": ctx.user.firm_id, "sub": str(ctx.user.id), "n": secrets.token_hex(8),
                        "login": login.id if login else None, "dc": dc, "label": (body.label or "").strip()[:120] or None,
                        "exp": datetime.now(timezone.utc) + timedelta(minutes=15)}, s.jwt_secret, s.jwt_algorithm)
    return {"url": zc.auth_url(a, state)}


def _back(**q) -> RedirectResponse:
    return RedirectResponse(f"{get_settings().frontend_url.rstrip('/')}/connect?{urlencode({'tab': 'zoho', **q})}", status_code=303)


@router.get("/zoho/callback")
def callback(request: Request):
    """Zoho sends the browser here after sign-in. The signed state says which firm and user started it, and whether it
    signs in again to an existing Zoho account or adds another one."""
    qp = request.query_params
    s = get_settings()
    try:
        st = jwt.decode(qp.get("state", ""), s.jwt_secret, algorithms=[s.jwt_algorithm])
        assert st.get("purpose") == "zoho_state"
    except (jwt.PyJWTError, AssertionError):
        return _back(zoho="error", msg="The sign-in link expired or is not valid; click Connect again")
    if qp.get("error"):
        return _back(zoho="error", msg=f"Zoho sign-in was not completed ({qp.get('error')})")
    with db_session(st["firm"]) as db:
        user = db.get(User, int(st["sub"]))
        a = app_for(db, st["firm"])
        if not user or not a or user.firm_id != st["firm"] or user.role not in ("firm_admin", "platform_admin"):
            return _back(zoho="error", msg="Not allowed")
        try:
            tok = zc.exchange_code(a, qp.get("code", ""), qp.get("accounts-server"), st.get("dc"))
            probe = ZohoLogin(firm_id=st["firm"], api_domain=tok["api_domain"], accounts_domain=tok["accounts_domain"],
                              refresh_token_enc=encrypt(tok["refresh_token"]), access_token_enc=encrypt(tok["access_token"]),
                              access_expires_at=datetime.now(timezone.utc) + timedelta(seconds=int(tok.get("expires_in", 3600))))
            found = _orgs_of(zc.ZohoClient(probe, a).organizations())
            ids = {o["organization_id"] for o in found}
            existing = logins_for(db, st["firm"])
            login = next((lg for lg in existing if st.get("login") and lg.id == st["login"]), None)
            same = None
            if login is None:  # the same Zoho account signing in again is recognised by what it sees
                same = login = next((lg for lg in existing if lg.accounts_domain == tok["accounts_domain"] and ids
                                     and {o["organization_id"] for o in lg.organizations or []} == ids), None)
            if login is not None and not same:  # signing in again: it must be the account the links were made with
                linked = {c.zoho_org_id: c for c in db.scalars(select(ZohoConnection).where(ZohoConnection.login_id == login.id))}
                lost = [k for k in linked if k not in ids]
                if lost:
                    names = {o.get("organization_id"): o.get("name") for o in login.organizations or []}
                    db.rollback()
                    return _back(zoho="error", msg=(
                        f"Zoho signed in an account ({tok['accounts_domain'].replace('https://', '')}) that doesn't see "
                        f"{', '.join(names.get(k) or k for k in lost[:4])}{' and more' if len(lost) > 4 else ''}. Nothing was changed. "
                        "Sign out of Zoho in this browser (or use a private window), then Sign in again as the account that owns them."))
            if login is None:
                login = ZohoLogin(firm_id=st["firm"], connected_by=user.id, api_domain="", accounts_domain="", refresh_token_enc="")
                db.add(login)
            dc = next((k for k, (acc, _) in zc.DCS.items() if acc == tok["accounts_domain"]), st.get("dc"))
            login.api_domain, login.accounts_domain, login.data_center = tok["api_domain"], tok["accounts_domain"], dc
            login.refresh_token_enc, login.access_token_enc, login.access_expires_at = probe.refresh_token_enc, probe.access_token_enc, probe.access_expires_at
            login.status, login.connected_by, login.connected_at, login.last_error = "connected", user.id, datetime.now(timezone.utc), None
            login.scopes = zc.SCOPES
            if st.get("label") and not same:  # adding another account but Zoho signed in the one already here: keep its name
                login.label = st["label"]
            login.organizations, login.organizations_at = found, datetime.now(timezone.utc)
            db.flush()
            # links whose sign-in was removed come back to this one if it sees their organization
            for c in db.scalars(select(ZohoConnection).where(ZohoConnection.firm_id == st["firm"], ZohoConnection.login_id.is_(None))):
                if c.zoho_org_id in ids:
                    c.login_id = login.id
            audit(db, user, "zoho.connect", "zoho_login", login.id,
                  after={"organizations": len(found), "api_domain": login.api_domain, "label": login.label, "same_account": bool(same)})
            same_label = _label(login) if same else None
        except (zc.ZohoError, httpx.HTTPError) as e:
            db.rollback()  # keep no half-made sign-in
            return _back(zoho="error", msg=str(_zerr(e).detail))
        n = len(found)
    if same_label:
        return _back(zoho="same", account=same_label, n=str(n))
    return _back(zoho="connected", n=str(n))


def _login(ctx: Ctx, login_id: int) -> ZohoLogin:
    login = ctx.db.get(ZohoLogin, login_id)
    if not login or login.firm_id != ctx.user.firm_id:
        raise HTTPException(404, "Zoho sign-in not found")
    return login


def _refresh(ctx: Ctx, login: ZohoLogin) -> None:
    a = app_for(ctx.db, ctx.user.firm_id)
    if not a:
        raise HTTPException(400, "Save the firm's Zoho API client first")
    try:
        login.organizations = _orgs_of(zc.ZohoClient(login, a).organizations())
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    login.organizations_at = datetime.now(timezone.utc)
    ctx.db.flush()


@router.post("/admin/zoho/organizations/refresh")
def refresh_orgs(ctx: Ctx = Depends(require_firm_admin)):
    """Every sign-in's list of organizations, read again."""
    logins = logins_for(ctx.db, ctx.user.firm_id)
    if not logins:
        raise HTTPException(400, "Sign in to Zoho first")
    for lg in logins:
        _refresh(ctx, lg)
    return _overview(ctx)


@router.post("/admin/zoho/logins/{login_id}/refresh")
def refresh_login(login_id: int, ctx: Ctx = Depends(require_firm_admin)):
    _refresh(ctx, _login(ctx, login_id))
    return _overview(ctx)


class LoginIn(BaseModel):
    label: str


@router.put("/admin/zoho/logins/{login_id}")
def rename_login(login_id: int, body: LoginIn, ctx: Ctx = Depends(require_firm_admin)):
    login = _login(ctx, login_id)
    login.label = body.label.strip()[:120] or None
    ctx.db.flush()
    return _overview(ctx)


class LinkIn(BaseModel):
    zoho_org_id: str
    org_id: int | None = None  # a company already in the app
    client_id: int | None = None  # a client in the app with no books org yet: its Zoho org is added
    new_client: bool = False  # or: the admin chose to add this Zoho company as a new client (only ever on their click)


@router.post("/admin/zoho/links")
def link(body: LinkIn, ctx: Ctx = Depends(require_firm_admin)):
    fid = ctx.user.firm_id
    logins = sorted(logins_for(ctx.db, fid), key=lambda lg: lg.status != "connected")
    login = next((lg for lg in logins if sees(lg, body.zoho_org_id)), None)
    z = next((x for x in (login.organizations if login else None) or [] if x["organization_id"] == body.zoho_org_id), None)
    if not z:
        raise HTTPException(400, "That Zoho organization is not visible to any of the firm's Zoho sign-ins")
    if ctx.db.scalar(select(ZohoConnection).where(ZohoConnection.firm_id == fid, ZohoConnection.zoho_org_id == z["organization_id"])):
        raise HTTPException(409, f"{z['name']} is already linked to a company in the app; unlink it first")
    if body.new_client:
        gst = z.get("gst_no")
        c = Client(firm_id=fid, name=(z["name"] or "").strip()[:200] or z["organization_id"], gstin=gst,
                   pan=gst[2:12] if gst and len(gst) == 15 else None)
        ctx.db.add(c)
        ctx.db.flush()
        o = Org(firm_id=fid, client_id=c.id, name=f"{c.name} (Zoho Books)", provider="zoho", external_org_id=z["organization_id"], fy_start_month=4)
        ctx.db.add(o)
        ctx.db.flush()
        audit(ctx.db, ctx.user, "client.create", "client", c.id, client_id=c.id, after={"name": c.name, "gstin": c.gstin, "from_zoho": z["organization_id"]})
    elif body.client_id and not body.org_id:
        c = ctx.db.get(Client, body.client_id)
        if not c or c.firm_id != fid:
            raise HTTPException(400, "Pick the company in the app")
        o = c.orgs[0] if len(c.orgs) == 1 and unconnected(ctx.db, c.orgs[0]) else None  # the one made with the client
        if c.orgs and not o:
            raise HTTPException(409, f"{c.name} already has a books company; pick that one instead")
        o = o or own_books(c)
        o.external_org_id = z["organization_id"]
        ctx.db.add(o)
        ctx.db.flush()
    else:
        o = ctx.db.get(Org, body.org_id) if body.org_id else None
        if not o or o.firm_id != fid:
            raise HTTPException(400, "Pick the company in the app")
        if o.provider == "tally":
            raise HTTPException(409, f"{o.name} is set as a Tally company; change it to Zoho in Connect › Tally first")
        if conn_for(ctx.db, o.id):
            raise HTTPException(409, f"{o.name} is already linked to a Zoho organization; unlink it first")
        o.external_org_id = z["organization_id"]
    ctx.db.add(ZohoConnection(firm_id=fid, org_id=o.id, zoho_org_id=z["organization_id"], zoho_org_name=z["name"], login_id=login.id,
                              linked_by=ctx.user.id))
    audit(ctx.db, ctx.user, "zoho.link", "org", o.id, client_id=o.client_id, org_id=o.id,
          after={"zoho_org_id": z["organization_id"], "zoho_org_name": z["name"], "new_client": body.new_client, "login": _label(login)})
    ctx.db.flush()
    return _overview(ctx)


@router.delete("/admin/zoho/links/{org_id}")
def unlink(org_id: int, ctx: Ctx = Depends(require_firm_admin)):
    o = _org(ctx, org_id)
    conn = conn_for(ctx.db, o.id)
    if conn:
        audit(ctx.db, ctx.user, "zoho.unlink", "org", o.id, client_id=o.client_id, org_id=o.id, before={"zoho_org_id": conn.zoho_org_id})
        ctx.db.delete(conn)
        ctx.db.flush()
    return _overview(ctx)


def _sign_out(ctx: Ctx, login: ZohoLogin) -> None:
    try:
        zc.revoke(login)
    except (zc.ZohoError, httpx.HTTPError, ValueError):
        pass  # the token is dropped here either way
    audit(ctx.db, ctx.user, "zoho.disconnect", "zoho_login", login.id, before={"label": _label(login)})
    ctx.db.delete(login)
    ctx.db.flush()


@router.delete("/admin/zoho/logins/{login_id}")
def sign_out(login_id: int, ctx: Ctx = Depends(require_firm_admin)):
    """Sign out of one Zoho account: its token is revoked and dropped. Links stay; signing in again restores them."""
    _sign_out(ctx, _login(ctx, login_id))
    return _overview(ctx)


@router.delete("/admin/zoho")
def disconnect(ctx: Ctx = Depends(require_firm_admin)):
    """Sign out of every Zoho account."""
    for lg in logins_for(ctx.db, ctx.user.firm_id):
        _sign_out(ctx, lg)
    return _overview(ctx)


# ---- per org --------------------------------------------------------------------------
class CallsIn(BaseModel):
    limit: int | None = None  # API calls a day on the company's Zoho plan; None = not set (each run stops at 1,500)


@router.put("/admin/zoho/orgs/{org_id}/calls")
def set_calls(org_id: int, body: CallsIn, ctx: Ctx = Depends(require_firm_admin)):
    o = _org(ctx, org_id)
    lim = body.limit or None
    if lim is not None and not 100 <= lim <= 1_000_000:
        raise HTTPException(400, "Enter the API calls a day on this company's Zoho plan, e.g. 2000, 5000, 10000 or 20000")
    before = usage.limit_of(o)
    cur = dict(o.zoho_calls or {})
    cur["limit"] = lim
    o.zoho_calls = cur
    audit(ctx.db, ctx.user, "zoho.calls_limit", "org", o.id, client_id=o.client_id, org_id=o.id,
          before={"limit": before}, after={"limit": lim})
    ctx.db.flush()
    return usage.status(o)


@router.get("/orgs/{org_id}/zoho")
def status(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "view", ("reco", "banking", "bills", "sales"))
    return _conn_out(ctx.db, o)


@router.post("/orgs/{org_id}/zoho/sync")
def sync_org(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """Chart of accounts, bank accounts and vendors from Zoho (read only)."""
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "prepare", ("banking", "bills", "sales"))
    try:
        z = client_for(ctx.db, o.id)
        out = sync.sync_all(ctx.db, o, z, conn_for(ctx.db, o.id))
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    from app.bills import service as bills_service

    from app.sales import service as sales_service

    out["bills_refreshed"] = {"bills": bills_service.refresh_org(ctx.db, o.id, with_zoho=True)}
    out["sales_refreshed"] = {"invoices": sales_service.refresh_org(ctx.db, o.id)}
    audit(ctx.db, ctx.user, "zoho.sync", "org", o.id, client_id=o.client_id, org_id=o.id,
          after={k: {kk: vv for kk, vv in v.items() if kk != "list"} for k, v in out.items()})
    return out


@router.get("/orgs/{org_id}/zoho/bank-accounts")
def bank_accounts(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """Live list with uncategorized counts, for starting a banking session."""
    o = _org(ctx, org_id)
    require(ctx, o.client_id, "banking", "view")
    try:
        rows = client_for(ctx.db, o.id).get_all("/bankaccounts", "bankaccounts")
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    deps = {d.external_account_id: d for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == o.id)) if d.external_account_id}
    return [{"zoho_account_id": str(r.get("account_id")), "name": r.get("account_name"), "account_type": r.get("account_type"),
             "uncategorized": r.get("uncategorized_transactions"), "balance": r.get("balance"),
             "bank_account_id": deps[str(r.get("account_id"))].id if str(r.get("account_id")) in deps else None}
            for r in rows if r.get("is_active", True)]


# ---- banking straight from Zoho --------------------------------------------------------
class ZohoSessionIn(BaseModel):
    org_id: int
    bank_account_id: int | None = None  # empty: every bank account of the company at once
    name: str | None = None


@router.post("/clients/{client_id}/bank-sessions/zoho")
def create_zoho_session(client_id: int, body: ZohoSessionIn, ctx: Ctx = Depends(current_ctx)):
    from app.api.banking import _session_out

    require(ctx, client_id, "banking", "prepare")
    o = ctx.db.get(Org, body.org_id)
    if not o or o.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    bank = None
    if body.bank_account_id:
        bank = ctx.db.get(DepositAccount, body.bank_account_id)
        if not bank or bank.org_id != o.id or not bank.is_active or not bank.external_account_id:
            raise HTTPException(400, "Pick a bank account that came from Zoho (Sync from Zoho first)")
    elif not ctx.db.scalar(select(DepositAccount.id).where(DepositAccount.org_id == o.id, DepositAccount.is_active,
                                                           DepositAccount.external_account_id.is_not(None)).limit(1)):
        raise HTTPException(400, "No bank accounts from Zoho yet: run Sync from Zoho in Admin first")
    try:
        client_for(ctx.db, o.id)
    except zc.ZohoError as e:
        raise HTTPException(400, str(e)) from e
    rs = ctx.db.scalar(select(RuleSet).where(RuleSet.key == "bank_vs_open_items", RuleSet.firm_id.is_(None)))
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="bank_run", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    label = bank.name if bank else "All bank accounts"
    s = BankSession(firm_id=ctx.user.firm_id, client_id=client_id, org_id=o.id, created_by=ctx.user.id, rules=dict(rs.config) if rs else {},
                    status="running", job_id=job.id, source="zoho", bank_account_id=bank.id if bank else None, bank_account=label,
                    name=body.name or f"{label} · from Zoho {datetime.now():%d %b %Y}")
    ctx.db.add(s)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "bank.create", "bank_session", s.id, client_id=client_id, org_id=o.id, after={"source": "zoho", "bank_account": label})
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    ctx.db.refresh(s)
    return _session_out(s, ctx)


def _bank_session(ctx: Ctx, sid: int, action: str) -> BankSession:
    s = ctx.db.get(BankSession, sid)
    if not s:
        raise HTTPException(404, "Banking session not found")
    require(ctx, s.client_id, "banking", action)
    return s


@router.get("/bank-sessions/{sid}/zoho-preview")
def bank_preview(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _bank_session(ctx, sid, "view")
    items = zp.bank_plan(ctx.db, s)
    return {"source": s.source, "items": [i.out() for i in items],
            "ready": sum(1 for i in items if not i.problem and not i.done), "posted": sum(1 for i in items if i.done)}


class PostIn(BaseModel):
    refs: list[str]


@router.post("/bank-sessions/{sid}/zoho-post")
def bank_post(sid: int, body: PostIn, ctx: Ctx = Depends(current_ctx)):
    """Post the chosen matches and lines to Zoho. Ask for one first; then the rest."""
    s = _bank_session(ctx, sid, "post")
    if not body.refs:
        raise HTTPException(400, "Choose what to post")
    try:
        z = client_for(ctx.db, s.org_id)
    except zc.ZohoError as e:
        raise HTTPException(400, str(e)) from e
    want = set(body.refs)
    items = [i for i in zp.bank_plan(ctx.db, s) if i.ref in want]

    def mark(it, zoho_id):
        if it.entity_type == "bank_match":
            m = ctx.db.get(BankMatch, it.entity_id)
            m.status = "posted"
            for lid in m.line_ids:
                ctx.db.get(BankLine, lid).status = "posted"
        else:
            ctx.db.get(BankLine, it.entity_id).status = "posted"

    results = zp.execute(ctx.db, z, items, user=ctx.user, client_id=s.client_id, org_id=s.org_id, firm_id=s.firm_id,
                         platform=ctx.is_platform_admin, on_posted=mark)
    from app.banking import service

    service.refresh_stats(ctx.db, s)
    return {"results": results, "posted": sum(1 for r in results if r["result"] == "posted"),
            "failed": sum(1 for r in results if r["result"] in ("failed", "unknown"))}


# ---- bills ------------------------------------------------------------------------------
def _batch(ctx: Ctx, bid: int, action: str) -> BillBatch:
    b = ctx.db.get(BillBatch, bid)
    if not b:
        raise HTTPException(404, "Bill batch not found")
    require(ctx, b.client_id, "bills", action)
    return b


def _bills(ctx: Ctx, b: BillBatch) -> list[Bill]:
    return list(ctx.db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status.in_(("approved", "posted"))).order_by(Bill.id)))


@router.get("/bill-batches/{bid}/zoho-preview")
def bills_preview(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "view")
    bills = _bills(ctx, b)
    taxes = None
    try:
        if any(x.status == "approved" for x in bills):
            taxes = zp.tax_ids(client_for(ctx.db, b.org_id))
    except (zc.ZohoError, httpx.HTTPError) as e:
        return {"items": [], "ready": 0, "posted": 0, "error": str(_zerr(e).detail)}
    items = zp.bill_plan(ctx.db, bills, taxes)
    return {"items": [i.out() for i in items], "ready": sum(1 for i in items if not i.problem and not i.done),
            "posted": sum(1 for i in items if i.done)}


@router.post("/bill-batches/{bid}/zoho-post")
def bills_post(bid: int, body: PostIn, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "post")
    if not body.refs:
        raise HTTPException(400, "Choose what to post")
    try:
        z = client_for(ctx.db, b.org_id)
        taxes = zp.tax_ids(z)
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    want = set(body.refs)
    items = [i for i in zp.bill_plan(ctx.db, _bills(ctx, b), taxes) if i.ref in want]

    def mark(it, zoho_id):
        ctx.db.get(Bill, it.entity_id).status = "posted"

    results = zp.execute(ctx.db, z, items, user=ctx.user, client_id=b.client_id, org_id=b.org_id, firm_id=b.firm_id,
                         platform=ctx.is_platform_admin, on_posted=mark)
    from app.bills import service

    service.stats(ctx.db, b)
    return {"results": results, "posted": sum(1 for r in results if r["result"] == "posted"),
            "failed": sum(1 for r in results if r["result"] in ("failed", "unknown"))}


# ---- vendors missing from Zoho -------------------------------------------------------------
@router.get("/bill-batches/{bid}/missing-vendors")
def missing_vendors(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "view")
    from app.zoho import vendors as zv

    org = ctx.db.get(Org, b.org_id)
    if org is not None and org.provider == "tally":
        from app.tally import service as ts

        c = ts.connector_for(ctx.db, org) if org.tally_company else None
        return {"vendors": zv.missing(ctx.db, b), "provider": "tally", "linked": c is not None,
                "writes": (c.status or {}).get("writes") if c else None, "company": org.tally_company}
    return {"vendors": zv.missing(ctx.db, b), "provider": "zoho", "linked": conn_for(ctx.db, b.org_id) is not None,
            "own": unconnected(ctx.db, org)}


class VendorAsk(BaseModel):
    gstin: str | None = None
    name: str
    bill_ids: list[int] = []


class VendorsIn(BaseModel):
    vendors: list[VendorAsk]


@router.post("/bill-batches/{bid}/create-vendors")
def create_vendors(bid: int, body: VendorsIn, ctx: Ctx = Depends(current_ctx)):
    """Create the given vendors in Zoho (after re-reading Zoho's list), add them to the app and pick them on the batch's bills.
    A client without Zoho or Tally has its list here only, so nothing is posted."""
    b = _batch(ctx, bid, "view")
    org = ctx.db.get(Org, b.org_id)
    own = unconnected(ctx.db, org)
    b = _batch(ctx, bid, "prepare" if own else "post")
    if b.status != "ready":
        raise HTTPException(409, f"Batch is {b.status}")
    if not body.vendors or len(body.vendors) > 200:
        raise HTTPException(400, "Choose the vendors to create (at most 200 at a time)")
    from app.bills import service

    if own:
        results = add_vendors(ctx.db, b, [v.model_dump() for v in body.vendors])
        audit(ctx.db, ctx.user, "vendors.add", "bill_batch", b.id, client_id=b.client_id, org_id=b.org_id, after={"results": results})
        service.refresh(ctx.db, b)
        service.mark_duplicates(ctx.db, b)
        service.stats(ctx.db, b)
        return {"results": results, "created": sum(1 for r in results if r["result"] == "created"),
                "found": sum(1 for r in results if r["result"] == "found")}
    from app.zoho import vendors as zv

    if org is not None and org.provider == "tally":
        from app.tally import service as ts

        c = ts.connector_for(ctx.db, org) if org.tally_company else None
        if not c:
            raise HTTPException(409, "This company isn't linked to a Tally company with a connector yet (Connect › Tally).")
        if (c.status or {}).get("writes") is False and ts.holder(ctx.db, org) is c:
            raise HTTPException(409, ts.REFUSED_HELP + " Or create the ledger in Tally yourself and press Sync from Tally.")
        results = ts.create_vendors(ctx.db, org, c, b, [v.model_dump() for v in body.vendors], ctx.user.id)
        service.stats(ctx.db, b)
        return {"results": results, "created": 0, "queued": sum(1 for r in results if r["result"] == "queued"),
                "found": sum(1 for r in results if r["result"] == "found")}
    conn = conn_for(ctx.db, b.org_id)
    login = login_of(ctx.db, conn) if conn else None
    if login and "create vendors and customers" in missing_scopes(login):
        raise HTTPException(409, "Your Zoho sign-in doesn't allow creating vendors yet. A firm admin needs to sign in again once: "
                                 "Connect › Zoho › Sign in again, then Accept. The org links stay as they are.")
    try:
        z = client_for(ctx.db, b.org_id)
        results = zv.create(ctx.db, z, b, [v.model_dump() for v in body.vendors], user=ctx.user, platform=ctx.is_platform_admin)
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    service.refresh(ctx.db, b)
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return {"results": results, "created": sum(1 for r in results if r["result"] == "created"),
            "found": sum(1 for r in results if r["result"] == "found")}


@router.post("/bill-batches/{bid}/refresh-vendors")
def refresh_vendors(bid: int, ctx: Ctx = Depends(current_ctx)):
    """Read Zoho's vendor list again (read only) and pick new vendors on the batch's bills that have none."""
    b = _batch(ctx, bid, "prepare")
    from app.bills import service

    org = ctx.db.get(Org, b.org_id)
    if org is not None and org.provider == "tally":  # Tally answers later: its suppliers are picked on the bills when the read comes back
        from app.tally import service as ts

        c = ts.connector_for(ctx.db, org) if org.tally_company else None
        if not c:
            raise HTTPException(409, "This company isn't linked to a Tally company with a connector yet (Connect › Tally).")
        ts.start_sync(ctx.db, org, c, ctx.user.id)
        return {"sync": {"tally": True}, "picked": 0}

    try:
        z = client_for(ctx.db, b.org_id)
        res = sync.sync_vendors(ctx.db, ctx.db.get(Org, b.org_id), z)
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    before = {x.id for x in ctx.db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft", Bill.vendor_id.is_not(None)))}
    service.refresh(ctx.db, b)
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    after = {x.id for x in ctx.db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft", Bill.vendor_id.is_not(None)))}
    return {"sync": res, "picked": len(after - before)}


# ---- the write log ------------------------------------------------------------------------
@router.get("/orgs/{org_id}/zoho/posts")
def posts(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "view", ("banking", "bills", "sales"))
    return [{"id": p.id, "entity_type": p.entity_type, "entity_id": p.entity_id, "action": p.action, "status": p.status,
             "zoho_id": p.zoho_id, "error": p.error, "created_at": p.created_at.isoformat()}
            for p in ctx.db.scalars(select(ZohoPost).where(ZohoPost.org_id == o.id).order_by(ZohoPost.id.desc()).limit(300))]


class ResolveIn(BaseModel):
    posted_in_zoho: bool
    zoho_id: str | None = None


@router.post("/zoho-posts/{pid}/resolve")
def resolve(pid: int, body: ResolveIn, ctx: Ctx = Depends(require_firm_admin)):
    """For a post Zoho never answered: after checking Zoho, mark it posted (it's there) or failed (it isn't; may retry)."""
    p = ctx.db.get(ZohoPost, pid)
    if not p or p.status != "posting":
        raise HTTPException(404, "No unanswered post with that id")
    p.status = "posted" if body.posted_in_zoho else "failed"
    p.zoho_id = body.zoho_id or p.zoho_id
    if body.posted_in_zoho:
        if p.entity_type == "bill":
            ctx.db.get(Bill, p.entity_id).status = "posted"
        elif p.entity_type == "sales_invoice":
            from app.models import SalesInvoice

            ctx.db.get(SalesInvoice, p.entity_id).status = "posted"
        elif p.entity_type == "bank_line":
            ctx.db.get(BankLine, p.entity_id).status = "posted"
        elif p.entity_type == "bank_match":
            m = ctx.db.get(BankMatch, p.entity_id)
            m.status = "posted"
            for lid in m.line_ids:
                ctx.db.get(BankLine, lid).status = "posted"
    audit(ctx.db, ctx.user, "zoho.post_resolve", p.entity_type, p.entity_id, client_id=p.client_id, org_id=p.org_id,
          after={"post": p.id, "status": p.status, "zoho_id": p.zoho_id})
    return {"ok": True}
