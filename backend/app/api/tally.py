"""Tally connector: firm admins create connector keys and map companies; staff Sync from Tally;
the connector program (on the office PC beside Tally) polls the /api/tally-agent endpoints with its key."""

import hashlib
import hmac
import io
import secrets
import zipfile
from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import get_db, set_tenant
from app.core.deps import Ctx, current_ctx, require_any, require_firm_admin
from app.models import Org, TallyConnector, TallyJob
from app.tally import service

router = APIRouter(tags=["tally"])
AGENT_DIR = Path(__file__).resolve().parents[2] / "tally_connector"


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _conn_out(c: TallyConnector, db: Session | None = None) -> dict:
    out = {"id": c.id, "name": c.name, "key_prefix": c.key_prefix, "created_at": c.created_at, "last_seen_at": c.last_seen_at,
           "online": service.online(c), "status": c.status or {}, "companies": c.companies or [], "companies_at": c.companies_at,
           "companies_job": None}
    if db is not None:  # the latest "list companies" request, so a failure doesn't look like "0 companies open"
        j = db.scalar(select(TallyJob).where(TallyJob.connector_id == c.id, TallyJob.kind == "companies").order_by(TallyJob.id.desc()).limit(1))
        if j:
            out["companies_job"] = {"status": j.status, "error": j.error, "at": j.finished_at or j.created_at}
    return out


def _org_out(db: Session, o: Org) -> dict:
    jobs = list(db.scalars(select(TallyJob).where(TallyJob.org_id == o.id).order_by(TallyJob.id.desc()).limit(2)))
    return {"org_id": o.id, "org_name": o.name, "client_id": o.client_id, "tally_company": o.tally_company, "last_sync": o.tally_sync,
            "pending": any(j.status in ("queued", "running") for j in jobs)}


# ---- firm admin: connectors and company mapping ---------------------------------------
@router.get("/api/admin/tally")
def overview(ctx: Ctx = Depends(require_firm_admin)):
    fid = ctx.user.firm_id
    cs = service.connectors(ctx.db, fid)
    orgs = ctx.db.scalars(select(Org).where(Org.firm_id == fid, Org.provider == "tally").order_by(Org.name))
    names: dict[str, dict] = {}
    for c in cs:
        for x in c.companies or []:
            names.setdefault(x["name"], {**x, "connector": c.name})
    return {"connectors": [_conn_out(c, ctx.db) for c in cs], "companies": sorted(names.values(), key=lambda x: x["name"].lower()),
            "orgs": [_org_out(ctx.db, o) for o in orgs], "public_url": get_settings().public_api_url}


class ConnectorIn(BaseModel):
    name: str = "Office server"


@router.post("/api/admin/tally/connectors")
def create_connector(body: ConnectorIn, ctx: Ctx = Depends(require_firm_admin)):
    key = "mak_" + secrets.token_urlsafe(32)
    c = TallyConnector(firm_id=ctx.user.firm_id, name=(body.name or "Office server").strip()[:120], key_prefix=key[:12], key_hash=_hash(key))
    ctx.db.add(c)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "tally.connector.create", "tally_connector", c.id, after={"name": c.name, "key_prefix": c.key_prefix})
    return {**_conn_out(c), "key": key}  # the only time the key is shown


@router.delete("/api/admin/tally/connectors/{cid}")
def revoke_connector(cid: int, ctx: Ctx = Depends(require_firm_admin)):
    c = ctx.db.get(TallyConnector, cid)
    if not c or c.firm_id != ctx.user.firm_id:
        raise HTTPException(404, "Connector not found")
    c.revoked_at = service.now()
    for j in service.pending(ctx.db, c.id):
        j.status, j.error, j.finished_at = "failed", "Connector key withdrawn.", service.now()
    audit(ctx.db, ctx.user, "tally.connector.revoke", "tally_connector", c.id, before={"name": c.name})
    return {"ok": True}


@router.post("/api/admin/tally/companies/refresh")
def refresh_companies(ctx: Ctx = Depends(require_firm_admin)):
    for c in service.connectors(ctx.db, ctx.user.firm_id):
        service.ask_companies(ctx.db, c)
    return overview(ctx)


class MapIn(BaseModel):
    company: str | None = None


@router.put("/api/admin/orgs/{org_id}/tally-company")
def map_company(org_id: int, body: MapIn, ctx: Ctx = Depends(require_firm_admin)):
    o = ctx.db.get(Org, org_id)
    if not o or o.firm_id != ctx.user.firm_id:
        raise HTTPException(404, "Org not found")
    if o.provider != "tally":
        raise HTTPException(409, "Set this company as Tally first (Connect › Not connected).")
    name = (body.company or "").strip() or None
    if name:
        other = ctx.db.scalar(select(Org).where(Org.firm_id == o.firm_id, Org.tally_company == name, Org.id != o.id))
        if other:
            raise HTTPException(409, f"That Tally company is already mapped to {other.name}.")
    before = o.tally_company
    o.tally_company = name
    audit(ctx.db, ctx.user, "tally.map", "org", o.id, client_id=o.client_id, org_id=o.id, before={"company": before}, after={"company": name})
    return overview(ctx)


@router.get("/api/admin/tally/connector.zip")
def download_connector(ctx: Ctx = Depends(require_firm_admin)):
    """The connector program: PowerShell scripts, nothing to install beyond what Windows already has."""
    server = get_settings().public_api_url.rstrip("/")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(AGENT_DIR.iterdir()):
            if f.is_file():
                text = f.read_text(encoding="utf-8").replace("__SERVER_URL__", server)
                # Windows PowerShell 5.1 reads BOM-less scripts as the local code page: write them with a BOM
                data = ("\ufeff" + text).encode("utf-8") if f.suffix == ".ps1" else text.replace("\n", "\r\n").encode("utf-8")
                z.writestr(f"MyAccountantTallyConnector/{f.name}", data)
    audit(ctx.db, ctx.user, "tally.connector.download", "firm", ctx.user.firm_id)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="MyAccountantTallyConnector.zip"'})


# ---- staff: status and Sync from Tally ----------------------------------------------------
def _org(ctx: Ctx, org_id: int) -> Org:
    o = ctx.db.get(Org, org_id)
    if not o or o.firm_id != ctx.user.firm_id:
        raise HTTPException(404, "Org not found")
    return o


@router.get("/api/orgs/{org_id}/tally")
def tally_status(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "view", ("reco", "banking", "bills", "sales", "compliance"))
    c = service.connector_for(ctx.db, o)
    return {**_org_out(ctx.db, o), "connector": c.name if c else None, "connector_online": bool(c and service.online(c)),
            "tally_ok": bool(c and (c.status or {}).get("tally_ok")),
            "company_open": bool(c and o.tally_company and any(x.get("name") == o.tally_company for x in (c.companies or []))),
            "vouchers": _vouchers_out(ctx.db, o.id)}


def _vouchers_out(db: Session, org_id: int) -> list[dict]:
    """The latest "Read vouchers" request of the org: one row a month."""
    last = db.scalar(select(TallyJob).where(TallyJob.org_id == org_id, TallyJob.kind == "vouchers").order_by(TallyJob.id.desc()).limit(1))
    if not last:
        return []
    batch = db.scalars(select(TallyJob).where(TallyJob.org_id == org_id, TallyJob.kind == "vouchers",
                                              TallyJob.created_at >= last.created_at - timedelta(seconds=30)).order_by(TallyJob.id))
    return [{"id": j.id, "from": (j.summary or {}).get("from"), "to": (j.summary or {}).get("to"), "status": j.status, "error": j.error,
             "vouchers": (j.summary or {}).get("vouchers"), "kept": (j.summary or {}).get("kept"),
             "unclassified": (j.summary or {}).get("unclassified"), "by_type": (j.summary or {}).get("by_type"),
             "not_taken": (j.summary or {}).get("not_taken"), "at": j.finished_at} for j in batch]


class VouchersIn(BaseModel):
    date_from: date
    date_to: date


@router.post("/api/orgs/{org_id}/tally/vouchers")
def tally_vouchers(org_id: int, body: VouchersIn, ctx: Ctx = Depends(current_ctx)):
    """Read the company's vouchers from Tally for a period, into the books the GST audit reads (Audit › GST › Books files)."""
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "prepare", ("compliance", "banking", "bills", "sales"))
    if o.provider != "tally" or not o.tally_company:
        raise HTTPException(409, "This company is not mapped to a Tally company yet. A firm admin maps it under Connect › Tally.")
    if body.date_to < body.date_from or (body.date_to - body.date_from).days > 800:
        raise HTTPException(422, "Pick a period of up to two years, the end after the start.")
    c = service.connector_for(ctx.db, o)
    if not c:
        raise HTTPException(409, "No Tally connector is set up yet. A firm admin adds one under Connect › Tally.")
    jobs = service.start_vouchers(ctx.db, o, c, body.date_from, body.date_to, ctx.user.id)
    audit(ctx.db, ctx.user, "tally.vouchers", "org", o.id, client_id=o.client_id, org_id=o.id,
          after={"from": body.date_from, "to": body.date_to, "jobs": [j.id for j in jobs]})
    return tally_status(org_id, ctx)


@router.post("/api/orgs/{org_id}/tally/sync")
def tally_sync(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "prepare", ("banking", "bills", "sales"))
    if o.provider != "tally" or not o.tally_company:
        raise HTTPException(409, "This company is not mapped to a Tally company yet. A firm admin maps it under Connect › Tally.")
    c = service.connector_for(ctx.db, o)
    if not c:
        raise HTTPException(409, "No Tally connector is set up yet. A firm admin adds one under Connect › Tally.")
    jobs = service.start_sync(ctx.db, o, c, ctx.user.id)
    audit(ctx.db, ctx.user, "tally.sync", "org", o.id, client_id=o.client_id, org_id=o.id, after={"jobs": [j.id for j in jobs]})
    return tally_status(org_id, ctx)


# ---- the connector program ------------------------------------------------------------
def agent(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> tuple[Session, TallyConnector]:
    key = (authorization or "").removeprefix("Bearer ").strip()
    if not key.startswith("mak_"):
        raise HTTPException(401, "Connector key missing")
    set_tenant(db, None, True)  # find the key across firms, then work inside its firm only
    c = db.scalar(select(TallyConnector).where(TallyConnector.key_prefix == key[:12]))
    if not c or c.revoked_at or not hmac.compare_digest(c.key_hash, _hash(key)):
        raise HTTPException(401, "Connector key not valid (withdrawn or mistyped)")
    set_tenant(db, c.firm_id, False)
    return db, c


class HelloIn(BaseModel):
    version: str | None = None
    tally_url: str | None = None
    tally_ok: bool = False
    tally_error: str | None = None
    product: str | None = None
    host: str | None = None


@router.post("/api/tally-agent/hello")
def hello(body: HelloIn, request: Request, a=Depends(agent)):
    db, c = a
    c.last_seen_at = service.now()
    c.status = {**body.model_dump(), "ip": request.client.host if request.client else None}
    if body.tally_ok and (not c.companies_at or service.now() - c.companies_at > service.COMPANIES_EVERY):
        service.ask_companies(db, c)
    return {"poll_seconds": 5 if service.pending(db, c.id) else 15}


@router.post("/api/tally-agent/next")
def next_job(a=Depends(agent)):
    db, c = a
    c.last_seen_at = service.now()
    j = service.next_job(db, c)
    return {"job": {"id": j.id, "kind": j.kind, "xml": j.request_xml} if j else None}


class ResultIn(BaseModel):
    ok: bool
    body_b64: str | None = None
    error: str | None = None


@router.post("/api/tally-agent/jobs/{job_id}")
def job_result(job_id: int, body: ResultIn, a=Depends(agent)):
    db, c = a
    j = db.get(TallyJob, job_id)
    if not j or j.connector_id != c.id:
        raise HTTPException(404, "Job not found")
    if j.status != "running":
        return {"ok": True, "ignored": True}
    service.finish(db, j, body.ok, body.body_b64, body.error)
    return {"ok": True, "status": j.status}
