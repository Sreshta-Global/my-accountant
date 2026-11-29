"""Zoho Books: the firm's API client, connecting an org, syncing masters, and posting approved work."""

from __future__ import annotations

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
from app.models import (BankLine, BankMatch, BankSession, Bill, BillBatch, DepositAccount, Job, Org, RuleSet, User, ZohoApp,
                        ZohoConnection, ZohoPost)
from app.zoho import client as zc
from app.zoho import post as zp
from app.zoho import sync
from app.zoho.connection import app_for, client_for, conn_for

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


def _conn_out(conn: ZohoConnection | None) -> dict:
    if not conn:
        return {"status": "not_connected"}
    return {"status": conn.status, "zoho_org_id": conn.zoho_org_id, "zoho_org_name": conn.zoho_org_name,
            "choices": conn.choices or [], "api_domain": conn.api_domain, "last_sync": conn.last_sync, "last_error": conn.last_error,
            "connected_at": conn.connected_at.isoformat()}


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


# ---- connecting an org -----------------------------------------------------------------
@router.get("/orgs/{org_id}/zoho")
def status(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "view", ("reco", "banking", "bills"))
    return _conn_out(conn_for(ctx.db, o.id))


@router.post("/orgs/{org_id}/zoho/connect")
def connect(org_id: int, ctx: Ctx = Depends(require_firm_admin)):
    o = _org(ctx, org_id)
    a = app_for(ctx.db, o.firm_id)
    if not a:
        raise HTTPException(400, "Save the firm's Zoho API client first (Client ID and Secret)")
    s = get_settings()
    state = jwt.encode({"purpose": "zoho_state", "org": o.id, "firm": o.firm_id, "sub": str(ctx.user.id), "n": secrets.token_hex(8),
                        "exp": datetime.now(timezone.utc) + timedelta(minutes=15)}, s.jwt_secret, s.jwt_algorithm)
    return {"url": zc.auth_url(a, state)}


def _back(**q) -> RedirectResponse:
    return RedirectResponse(f"{get_settings().frontend_url.rstrip('/')}/admin?{urlencode({'tab': 'zoho', **q})}", status_code=303)


@router.get("/zoho/callback")
def callback(request: Request):
    """Zoho sends the browser here after sign-in. The signed state says which org and user started it."""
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
        user, org = db.get(User, int(st["sub"])), db.get(Org, st["org"])
        a = app_for(db, st["firm"])
        if not user or not org or not a or user.firm_id != org.firm_id or user.role not in ("firm_admin", "platform_admin"):
            return _back(zoho="error", msg="Not allowed")
        try:
            tok = zc.exchange_code(a, qp.get("code", ""), qp.get("accounts-server"))
            conn = conn_for(db, org.id) or ZohoConnection(firm_id=org.firm_id, org_id=org.id, connected_by=user.id,
                                                           api_domain="", accounts_domain="", refresh_token_enc="")
            conn.api_domain, conn.accounts_domain = tok["api_domain"], tok["accounts_domain"]
            conn.refresh_token_enc, conn.access_token_enc = encrypt(tok["refresh_token"]), encrypt(tok["access_token"])
            conn.access_expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(tok.get("expires_in", 3600)))
            conn.connected_by, conn.connected_at, conn.last_error = user.id, datetime.now(timezone.utc), None
            if conn.id is None:
                db.add(conn)
            orgs = zc.ZohoClient(conn, a).organizations()
            conn.choices = [{"organization_id": str(x.get("organization_id")), "name": x.get("name"), "gst_no": x.get("gst_no")} for x in orgs]
            pick = next((c for c in conn.choices if c["organization_id"] == (org.external_org_id or "")), None)
            if not pick and len(conn.choices) == 1:
                pick = conn.choices[0]
            if pick:
                conn.zoho_org_id, conn.zoho_org_name, conn.status = pick["organization_id"], pick["name"], "connected"
                org.external_org_id = pick["organization_id"]
            else:
                conn.zoho_org_id, conn.status = None, "pick_org"
            audit(db, user, "zoho.connect", "org", org.id, client_id=org.client_id, org_id=org.id,
                  after={"zoho_org_id": conn.zoho_org_id, "choices": len(conn.choices), "api_domain": conn.api_domain})
        except (zc.ZohoError, httpx.HTTPError) as e:
            db.rollback()  # keep no half-made connection
            return _back(zoho="error", msg=str(_zerr(e).detail))
    return _back(zoho="connected" if pick else "pick", org=str(st["org"]))


class PickIn(BaseModel):
    zoho_org_id: str


@router.post("/orgs/{org_id}/zoho/organization")
def pick_org(org_id: int, body: PickIn, ctx: Ctx = Depends(require_firm_admin)):
    o = _org(ctx, org_id)
    conn = conn_for(ctx.db, o.id)
    if not conn:
        raise HTTPException(400, "Connect first")
    c = next((c for c in conn.choices or [] if c["organization_id"] == body.zoho_org_id), None)
    if not c:
        raise HTTPException(400, "That organization is not available to this Zoho sign-in")
    other = ctx.db.scalar(select(ZohoConnection).where(ZohoConnection.zoho_org_id == c["organization_id"], ZohoConnection.org_id != o.id))
    if other:
        raise HTTPException(409, "That Zoho organization is already linked to another org in this firm")
    conn.zoho_org_id, conn.zoho_org_name, conn.status, conn.last_error = c["organization_id"], c["name"], "connected", None
    o.external_org_id = c["organization_id"]
    audit(ctx.db, ctx.user, "zoho.pick_org", "org", o.id, client_id=o.client_id, org_id=o.id, after=c)
    return _conn_out(conn)


@router.delete("/orgs/{org_id}/zoho")
def disconnect(org_id: int, ctx: Ctx = Depends(require_firm_admin)):
    o = _org(ctx, org_id)
    conn = conn_for(ctx.db, o.id)
    if conn:
        try:
            zc.revoke(conn)
        except (zc.ZohoError, httpx.HTTPError, ValueError):
            pass  # the token is dropped here either way
        audit(ctx.db, ctx.user, "zoho.disconnect", "org", o.id, client_id=o.client_id, org_id=o.id, before={"zoho_org_id": conn.zoho_org_id})
        ctx.db.delete(conn)
    return {"ok": True}


@router.post("/orgs/{org_id}/zoho/sync")
def sync_org(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """Chart of accounts, bank accounts and vendors from Zoho (read only)."""
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "prepare", ("banking", "bills"))
    try:
        z = client_for(ctx.db, o.id)
        out = sync.sync_all(ctx.db, o, z, conn_for(ctx.db, o.id))
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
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
    bank_account_id: int
    name: str | None = None


@router.post("/clients/{client_id}/bank-sessions/zoho")
def create_zoho_session(client_id: int, body: ZohoSessionIn, ctx: Ctx = Depends(current_ctx)):
    from app.api.banking import _session_out

    require(ctx, client_id, "banking", "prepare")
    o = ctx.db.get(Org, body.org_id)
    if not o or o.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    bank = ctx.db.get(DepositAccount, body.bank_account_id)
    if not bank or bank.org_id != o.id or not bank.is_active or not bank.external_account_id:
        raise HTTPException(400, "Pick a bank account that came from Zoho (Sync from Zoho first)")
    try:
        client_for(ctx.db, o.id)
    except zc.ZohoError as e:
        raise HTTPException(400, str(e)) from e
    rs = ctx.db.scalar(select(RuleSet).where(RuleSet.key == "bank_vs_open_items", RuleSet.firm_id.is_(None)))
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="bank_run", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    s = BankSession(firm_id=ctx.user.firm_id, client_id=client_id, org_id=o.id, created_by=ctx.user.id, rules=dict(rs.config) if rs else {},
                    status="running", job_id=job.id, source="zoho", bank_account_id=bank.id, bank_account=bank.name,
                    name=body.name or f"{bank.name} · from Zoho {datetime.now():%d %b %Y}")
    ctx.db.add(s)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "bank.create", "bank_session", s.id, client_id=client_id, org_id=o.id, after={"source": "zoho", "bank_account": bank.name})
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


# ---- the write log ------------------------------------------------------------------------
@router.get("/orgs/{org_id}/zoho/posts")
def posts(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "view", ("banking", "bills"))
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
