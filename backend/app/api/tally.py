"""Tally connector: firm admins create connector keys and map companies; staff Sync from Tally;
the connector program (on the office PC beside Tally) polls the /api/tally-agent endpoints with its key."""

import hashlib
import hmac
import io
import secrets
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import get_db, set_tenant
from app.core.deps import Ctx, current_ctx, require, require_any, require_firm_admin
from app.models import Bill, BillBatch, LedgerAccount, Org, TallyConnector, TallyJob, ZohoPost
from app.tally import service

router = APIRouter(tags=["tally"])
AGENT_DIR = Path(__file__).resolve().parents[2] / "tally_connector"


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _conn_out(c: TallyConnector, db: Session | None = None) -> dict:
    out = {"id": c.id, "name": c.name, "key_prefix": c.key_prefix, "created_at": c.created_at, "last_seen_at": c.last_seen_at,
           "online": service.online(c), "status": c.status or {}, "companies": c.companies or [], "companies_at": c.companies_at,
           "companies_job": None, "copies": len((c.status or {}).get("copies") or {})}
    if db is not None:  # the latest "list companies" request, so a failure doesn't look like "0 companies open"
        j = db.scalar(select(TallyJob).where(TallyJob.connector_id == c.id, TallyJob.kind == "companies").order_by(TallyJob.id.desc()).limit(1))
        if j:
            out["companies_job"] = {"status": j.status, "error": j.error, "at": j.finished_at or j.created_at}
    return out


def _pc(c: TallyConnector) -> str:
    host = (c.status or {}).get("host")
    return f"{c.name} ({host})" if host and host.lower() not in c.name.lower() else c.name


def _open_on(db: Session, o: Org) -> str | None:
    hs = service.holders(db, o) if o.tally_company else []
    return ", ".join(_pc(h) for h in hs) or None


def _post_ok(db: Session, o: Org) -> bool:
    """Some PC with the company open allows posting."""
    return any((h.status or {}).get("writes") for h in (service.holders(db, o) if o.tally_company else []))


def _org_out(db: Session, o: Org) -> dict:
    jobs = list(db.scalars(select(TallyJob).where(TallyJob.org_id == o.id).order_by(TallyJob.id.desc()).limit(2)))
    return {"org_id": o.id, "org_name": o.name, "client_id": o.client_id, "tally_company": o.tally_company, "last_sync": o.tally_sync,
            "pending": any(j.status in ("queued", "running") for j in jobs), "open_on": _open_on(db, o), "post_ok": _post_ok(db, o),
            "waiting": service.waiting(db, o.id)}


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
            names[x["name"]].setdefault("open_on", [])
            if service.online(c):
                names[x["name"]]["open_on"].append(_pc(c))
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
        if j.org_id and j.status == "queued":
            continue  # a company's work waits for another connector that has the company open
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
    h = service.holder(ctx.db, o)
    return {**_org_out(ctx.db, o), "connector": c.name if c else None, "connector_online": bool(c and service.online(c)),
            "tally_ok": bool(c and (c.status or {}).get("tally_ok")),
            "company_open": bool(h), "open_on": _open_on(ctx.db, o), "post_ok": _post_ok(ctx.db, o),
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


# ---- posting bills into Tally ------------------------------------------------------------
def _bill_batch(ctx: Ctx, bid: int, action: str) -> tuple[BillBatch, Org]:
    b = ctx.db.get(BillBatch, bid)
    if not b or b.firm_id != ctx.user.firm_id:
        raise HTTPException(404, "Bill batch not found")
    require(ctx, b.client_id, "bills", action)
    o = ctx.db.get(Org, b.org_id)
    if not o or o.provider != "tally":
        raise HTTPException(409, "This company's books are not kept in Tally.")
    return b, o


def _batch_bills(ctx: Ctx, b: BillBatch, ids: list[int] | None = None) -> list[Bill]:
    q = select(Bill).where(Bill.batch_id == b.id, Bill.status.in_(("approved", "posted")))
    if ids is not None:
        q = q.where(Bill.id.in_(ids))
    return list(ctx.db.scalars(q.order_by(Bill.id)))


def _post_jobs(db: Session, org_id: int, bill_ids: list[int], kind: str = "post_bill", key: str = "bill_id") -> dict[int, dict]:
    """The latest posting job of each bill (or sales document) that is still waiting for the connector."""
    out = {}
    for j in db.scalars(select(TallyJob).where(TallyJob.org_id == org_id, TallyJob.kind == kind,
                                               TallyJob.status.in_(("queued", "running"))).order_by(TallyJob.id)):
        bid = (j.summary or {}).get(key)
        if bid in bill_ids:
            out[bid] = {"status": j.status, "at": j.created_at}
    return out


@router.get("/api/orgs/{org_id}/tally/settings")
def tally_settings(org_id: int, ctx: Ctx = Depends(current_ctx)):
    from app.tally import post as tp

    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "view", ("bills", "sales"))
    names = [a.name for a in ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == o.id, LedgerAccount.is_active)
                                            .order_by(LedgerAccount.name))]
    return {**tp.settings(ctx.db, o), "ledger_names": names, "roles": list(tp.ROLES)}


class TallySettingsIn(BaseModel):
    purchase_type: str | None = None
    payment_type: str | None = None
    sales_type: str | None = None
    credit_type: str | None = None
    receipt_type: str | None = None
    contra_type: str | None = None
    journal_type: str | None = None
    ledgers: dict[str, str | None] | None = None


@router.put("/api/orgs/{org_id}/tally/settings")
def save_tally_settings(org_id: int, body: TallySettingsIn, ctx: Ctx = Depends(current_ctx)):
    from app.tally import post as tp

    o = _org(ctx, org_id)
    require_any(ctx, o.client_id, "post", ("bills", "sales"))
    names = set(ctx.db.scalars(select(LedgerAccount.name).where(LedgerAccount.org_id == o.id, LedgerAccount.is_active)))
    for r, n in (body.ledgers or {}).items():
        if r not in tp.ROLES or (n and n not in names):
            raise HTTPException(422, f"Pick the {r} ledger from the chart read from Tally.")
    before = dict(o.tally_settings or {})
    tp.save_settings(o, body.model_dump(exclude_none=True))
    audit(ctx.db, ctx.user, "tally.settings", "org", o.id, client_id=o.client_id, org_id=o.id, before=before, after=o.tally_settings)
    return tally_settings(org_id, ctx)


@router.get("/api/bill-batches/{bid}/tally-preview")
def tally_preview(bid: int, ctx: Ctx = Depends(current_ctx)):
    from app.tally import post as tp

    b, o = _bill_batch(ctx, bid, "view")
    bills = _batch_bills(ctx, b)
    plans = tp.plan(ctx.db, o, bills)
    waiting = _post_jobs(ctx.db, o.id, [x.id for x in bills])
    c = service.connector_for(ctx.db, o)
    st = (c.status or {}) if c else {}
    return {"company": o.tally_company, "connector": c.name if c else None, "online": bool(c and service.online(c)),
            "tally_ok": bool(st.get("tally_ok")), "writes": st.get("writes"), "connector_version": st.get("version"),
            "copies": len(st.get("copies") or {}),
            "company_open": bool(service.holder(ctx.db, o)), "open_on": _open_on(ctx.db, o), "post_ok": _post_ok(ctx.db, o), "queued": service.waiting(ctx.db, o.id),
            "items": [{**p.out(), "waiting": waiting.get(p.bill_id)} for p in plans],
            "ready": sum(1 for p in plans if not p.problem and not p.done), "posted": sum(1 for p in plans if p.done),
            "settings": tp.settings(ctx.db, o)}


class TallyPostIn(BaseModel):
    bill_ids: list[int]
    company: str  # typed back from the preview: the Tally company the person saw and confirmed


@router.post("/api/bill-batches/{bid}/tally-post")
def tally_post(bid: int, body: TallyPostIn, ctx: Ctx = Depends(current_ctx)):
    b, o = _bill_batch(ctx, bid, "post")
    if not body.bill_ids:
        raise HTTPException(400, "Choose what to post")
    if body.company != o.tally_company:
        raise HTTPException(409, "The Tally company has changed since the preview. Open the preview again.")
    c = service.connector_for(ctx.db, o)
    if not c:
        raise HTTPException(409, "No Tally connector is set up yet. A firm admin adds one under Connect › Tally.")
    if (c.status or {}).get("writes") is False and service.holder(ctx.db, o) is c:
        raise HTTPException(409, service.REFUSED_HELP)
    results = service.start_bill_posts(ctx.db, o, c, _batch_bills(ctx, b, body.bill_ids), ctx.user.id)
    audit(ctx.db, ctx.user, "tally.post_bills", "bill_batch", b.id, client_id=b.client_id, org_id=o.id,
          after={"company": o.tally_company, "results": results})
    return {"results": results, "queued": sum(1 for r in results if r["result"] == "queued")}


class TallyBillsIn(BaseModel):
    bill_ids: list[int]


@router.get("/api/bill-batches/{bid}/tally-xml")
def tally_xml(bid: int, ids: str = "", ctx: Ctx = Depends(current_ctx)):
    """The import file for Tally (Gateway › Import › Transactions, or Import Data in Tally.ERP 9) with the chosen bills that are ready."""
    from app.tally import post as tp

    b, o = _bill_batch(ctx, bid, "prepare")
    try:
        bill_ids = [int(x) for x in ids.split(",") if x.strip()]
    except ValueError as e:
        raise HTTPException(422, "ids: bill ids separated by commas") from e
    bills = _batch_bills(ctx, b, bill_ids)
    plans = {p.bill_id: p for p in tp.plan(ctx.db, o, bills)}
    vs = [tp.voucher_xml(x, plans[x.id], tp.party_of(ctx.db, x)) for x in bills if not plans[x.id].problem and not plans[x.id].done]
    if not vs:
        raise HTTPException(409, "None of the chosen bills is ready for Tally.")
    audit(ctx.db, ctx.user, "tally.bills_xml", "bill_batch", b.id, client_id=b.client_id, org_id=o.id, after={"bills": len(vs)})
    name = f"tally-bills-{b.id}.xml"
    return Response(tp.import_xml(o.tally_company, vs).encode("utf-8"), media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/api/bill-batches/{bid}/tally-imported")
def tally_imported(bid: int, body: TallyBillsIn, ctx: Ctx = Depends(current_ctx)):
    """After importing the file into Tally by hand: mark those bills as in Tally, so they are never posted again."""
    from sqlalchemy.exc import IntegrityError

    from app.bills import service as bs
    from app.tally import post as tp

    b, o = _bill_batch(ctx, bid, "post")
    bills = _batch_bills(ctx, b, body.bill_ids)
    plans = {p.bill_id: p for p in tp.plan(ctx.db, o, bills)}
    done = 0
    for x in bills:
        p = plans[x.id]
        if p.problem or p.done:
            continue
        try:
            with ctx.db.begin_nested():
                ctx.db.add(ZohoPost(firm_id=x.firm_id, client_id=x.client_id, org_id=x.org_id, entity_type="bill", entity_id=x.id,
                                    action=tp.ACTION, status="posted", posted_by=ctx.user.id, zoho_id=tp.remote_id(x),
                                    request={"how": "file", "remote_id": tp.remote_id(x), "company": o.tally_company}))
                ctx.db.flush()
        except IntegrityError:
            continue
        x.status = "posted"
        done += 1
    bs.stats(ctx.db, b)
    audit(ctx.db, ctx.user, "tally.bills_imported", "bill_batch", b.id, client_id=b.client_id, org_id=o.id, after={"bills": done})
    return {"marked": done}


# ---- posting sales into Tally -----------------------------------------------------------
def _sales_batch(ctx: Ctx, bid: int, action: str):
    from app.models import SalesBatch

    b = ctx.db.get(SalesBatch, bid)
    if not b or b.firm_id != ctx.user.firm_id:
        raise HTTPException(404, "Sales batch not found")
    require(ctx, b.client_id, "sales", action)
    o = ctx.db.get(Org, b.org_id)
    if not o or o.provider != "tally":
        raise HTTPException(409, "This company's books are not kept in Tally.")
    return b, o


def _batch_sales(ctx: Ctx, b, ids: list[int] | None = None) -> list:
    from app.models import SalesInvoice

    q = select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status.in_(("approved", "posted")))
    if ids is not None:
        q = q.where(SalesInvoice.id.in_(ids))
    return list(ctx.db.scalars(q.order_by(SalesInvoice.invoice_date, SalesInvoice.id)))


@router.get("/api/sales-batches/{bid}/tally-preview")
def sales_tally_preview(bid: int, ctx: Ctx = Depends(current_ctx)):
    from app.tally import post as tp
    from app.tally import sales_post as sp

    b, o = _sales_batch(ctx, bid, "view")
    invs = _batch_sales(ctx, b)
    plans = sp.plan(ctx.db, o, invs)
    waiting = _post_jobs(ctx.db, o.id, [x.id for x in invs], "post_sale", "sale_id")
    c = service.connector_for(ctx.db, o)
    st = (c.status or {}) if c else {}
    return {"company": o.tally_company, "connector": c.name if c else None, "online": bool(c and service.online(c)),
            "tally_ok": bool(st.get("tally_ok")), "writes": st.get("writes"), "connector_version": st.get("version"),
            "copies": len(st.get("copies") or {}),
            "company_open": bool(service.holder(ctx.db, o)), "open_on": _open_on(ctx.db, o), "post_ok": _post_ok(ctx.db, o), "queued": service.waiting(ctx.db, o.id),
            "items": [{**p.out(), "waiting": waiting.get(p.bill_id)} for p in plans],
            "ready": sum(1 for p in plans if not p.problem and not p.done), "posted": sum(1 for p in plans if p.done),
            "settings": tp.settings(ctx.db, o)}


class SalesTallyPostIn(BaseModel):
    ids: list[int]
    company: str


@router.post("/api/sales-batches/{bid}/tally-post")
def sales_tally_post(bid: int, body: SalesTallyPostIn, ctx: Ctx = Depends(current_ctx)):
    b, o = _sales_batch(ctx, bid, "post")
    if not body.ids:
        raise HTTPException(400, "Choose what to post")
    if body.company != o.tally_company:
        raise HTTPException(409, "The Tally company has changed since the preview. Open the preview again.")
    c = service.connector_for(ctx.db, o)
    if not c:
        raise HTTPException(409, "No Tally connector is set up yet. A firm admin adds one under Connect › Tally.")
    if (c.status or {}).get("writes") is False and service.holder(ctx.db, o) is c:
        raise HTTPException(409, service.REFUSED_HELP)
    results = service.start_sale_posts(ctx.db, o, c, _batch_sales(ctx, b, body.ids), ctx.user.id)
    audit(ctx.db, ctx.user, "tally.post_sales", "sales_batch", b.id, client_id=b.client_id, org_id=o.id,
          after={"company": o.tally_company, "results": results})
    return {"results": results, "queued": sum(1 for r in results if r["result"] == "queued")}


@router.get("/api/sales-batches/{bid}/tally-xml")
def sales_tally_xml(bid: int, ids: str = "", ctx: Ctx = Depends(current_ctx)):
    from app.tally import post as tp
    from app.tally import sales_post as sp

    b, o = _sales_batch(ctx, bid, "prepare")
    try:
        want = [int(x) for x in ids.split(",") if x.strip()]
    except ValueError as e:
        raise HTTPException(422, "ids: document ids separated by commas") from e
    invs = _batch_sales(ctx, b, want)
    plans = {p.bill_id: p for p in sp.plan(ctx.db, o, invs)}
    vs = [sp.voucher_xml(x, plans[x.id], sp.party_of(ctx.db, x)) for x in invs if not plans[x.id].problem and not plans[x.id].done]
    if not vs:
        raise HTTPException(409, "None of the chosen documents is ready for Tally.")
    audit(ctx.db, ctx.user, "tally.sales_xml", "sales_batch", b.id, client_id=b.client_id, org_id=o.id, after={"documents": len(vs)})
    return Response(tp.import_xml(o.tally_company, vs).encode("utf-8"), media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="tally-sales-{b.id}.xml"'})


class SalesIdsIn(BaseModel):
    ids: list[int]


@router.post("/api/sales-batches/{bid}/tally-imported")
def sales_tally_imported(bid: int, body: SalesIdsIn, ctx: Ctx = Depends(current_ctx)):
    from sqlalchemy.exc import IntegrityError

    from app.sales import service as ss
    from app.tally import post as tp
    from app.tally import sales_post as sp

    b, o = _sales_batch(ctx, bid, "post")
    invs = _batch_sales(ctx, b, body.ids)
    plans = {p.bill_id: p for p in sp.plan(ctx.db, o, invs)}
    done = 0
    for x in invs:
        p = plans[x.id]
        if p.problem or p.done:
            continue
        try:
            with ctx.db.begin_nested():
                ctx.db.add(ZohoPost(firm_id=x.firm_id, client_id=x.client_id, org_id=x.org_id, entity_type=sp.ENTITY, entity_id=x.id,
                                    action=tp.ACTION, status="posted", posted_by=ctx.user.id, zoho_id=sp.remote_id(x),
                                    request={"how": "file", "remote_id": sp.remote_id(x), "company": o.tally_company}))
                ctx.db.flush()
        except IntegrityError:
            continue
        x.status = "posted"
        done += 1
    ss.stats(ctx.db, b)
    audit(ctx.db, ctx.user, "tally.sales_imported", "sales_batch", b.id, client_id=b.client_id, org_id=o.id, after={"documents": done})
    return {"marked": done}


# ---- posting marketplace settlements into Tally ------------------------------------------
def _eco_settlement(ctx: Ctx, sid: int, action: str):
    from app.models import EcoSettlement

    st = ctx.db.get(EcoSettlement, sid)
    if not st or st.firm_id != ctx.user.firm_id:
        raise HTTPException(404, "Settlement not found")
    require(ctx, st.client_id, "sales", action)
    o = ctx.db.get(Org, st.org_id)
    if not o or o.provider != "tally":
        raise HTTPException(409, "This company's books are not kept in Tally.")
    return st, o


def _eco_items(ctx: Ctx, st) -> list:
    from app.models import EcoPayout
    from app.tally import eco_post as ep

    rows = list(ctx.db.scalars(select(EcoPayout).where(EcoPayout.settlement_id == st.id, EcoPayout.status.in_(("approved", "posted")))
                               .order_by(EcoPayout.date, EcoPayout.id)))
    return ep.plan(ctx.db, st, rows)


def _eco_waiting(db: Session, org_id: int) -> dict[str, dict]:
    out = {}
    for j in db.scalars(select(TallyJob).where(TallyJob.org_id == org_id, TallyJob.kind == "post_eco",
                                               TallyJob.status.in_(("queued", "running")))):
        out[(j.summary or {}).get("eco")] = {"status": j.status}
    return out


@router.get("/api/eco-settlements/{sid}/tally-preview")
def eco_tally_preview(sid: int, ctx: Ctx = Depends(current_ctx)):
    from app.tally import post as tp

    st, o = _eco_settlement(ctx, sid, "view")
    items = _eco_items(ctx, st)
    waiting = _eco_waiting(ctx.db, o.id)
    c = service.connector_for(ctx.db, o)
    cs = (c.status or {}) if c else {}
    return {"company": o.tally_company, "connector": c.name if c else None, "online": bool(c and service.online(c)),
            "tally_ok": bool(cs.get("tally_ok")), "writes": cs.get("writes"), "connector_version": cs.get("version"),
            "copies": len(cs.get("copies") or {}),
            "company_open": bool(service.holder(ctx.db, o)), "open_on": _open_on(ctx.db, o), "post_ok": _post_ok(ctx.db, o), "queued": service.waiting(ctx.db, o.id),
            "items": [{**i.out(), "waiting": waiting.get(i.id)} for i in items],
            "ready": sum(1 for i in items if not i.problem and not i.done and i.entries), "posted": sum(1 for i in items if i.done),
            "settings": tp.settings(ctx.db, o)}


class EcoTallyPostIn(BaseModel):
    ids: list[str]
    company: str


@router.post("/api/eco-settlements/{sid}/tally-post")
def eco_tally_post(sid: int, body: EcoTallyPostIn, ctx: Ctx = Depends(current_ctx)):
    st, o = _eco_settlement(ctx, sid, "post")
    if not body.ids:
        raise HTTPException(400, "Choose what to post")
    if body.company != o.tally_company:
        raise HTTPException(409, "The Tally company has changed since the preview. Open the preview again.")
    c = service.connector_for(ctx.db, o)
    if not c:
        raise HTTPException(409, "No Tally connector is set up yet. A firm admin adds one under Connect › Tally.")
    if (c.status or {}).get("writes") is False and service.holder(ctx.db, o) is c:
        raise HTTPException(409, service.REFUSED_HELP)
    want = set(body.ids)
    results = service.start_eco_posts(ctx.db, o, c, [i for i in _eco_items(ctx, st) if i.id in want], ctx.user.id)
    audit(ctx.db, ctx.user, "tally.post_settlement", "eco_settlement", st.id, client_id=st.client_id, org_id=o.id,
          after={"company": o.tally_company, "results": results})
    return {"results": results, "queued": sum(1 for r in results if r["result"] == "queued")}


@router.get("/api/eco-settlements/{sid}/tally-xml")
def eco_tally_xml(sid: int, ids: str = "", ctx: Ctx = Depends(current_ctx)):
    from app.tally import eco_post as ep
    from app.tally import post as tp

    st, o = _eco_settlement(ctx, sid, "prepare")
    want = {x for x in ids.split(",") if x.strip()}
    vs = [ep.voucher_xml(o.firm_id, i) for i in _eco_items(ctx, st) if i.id in want and not i.problem and not i.done and i.entries]
    if not vs:
        raise HTTPException(409, "None of the chosen entries is ready for Tally.")
    audit(ctx.db, ctx.user, "tally.settlement_xml", "eco_settlement", st.id, client_id=st.client_id, org_id=o.id, after={"vouchers": len(vs)})
    return Response(tp.import_xml(o.tally_company, vs).encode("utf-8"), media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="tally-settlement-{st.id}.xml"'})


class EcoIdsIn(BaseModel):
    ids: list[str]


@router.post("/api/eco-settlements/{sid}/tally-imported")
def eco_tally_imported(sid: int, body: EcoIdsIn, ctx: Ctx = Depends(current_ctx)):
    from sqlalchemy.exc import IntegrityError

    from app.models import EcoPayout

    st, o = _eco_settlement(ctx, sid, "post")
    want = set(body.ids)
    done = 0
    for it in _eco_items(ctx, st):
        if it.id not in want or it.problem or it.done or not it.entries:
            continue
        req = {"how": "file", "remote_id": it.remote_id(o.firm_id), "company": o.tally_company, "amount": str(it.amount)}
        if it.kind == "receipt":
            req["alloc"] = it.alloc
        elif it.kind == "billpay":
            req.update(it.alloc)
        try:
            with ctx.db.begin_nested():
                ctx.db.add(ZohoPost(firm_id=o.firm_id, client_id=o.client_id, org_id=o.id, entity_type=it.entity_type, entity_id=it.entity_id,
                                    action=it.log_action, status="posted", posted_by=ctx.user.id, zoho_id=it.remote_id(o.firm_id)[:60], request=req))
                ctx.db.flush()
        except IntegrityError:
            continue
        if it.kind == "receipt":
            p = ctx.db.get(EcoPayout, it.entity_id)
            if p is not None and p.status == "approved":
                p.status = "posted"
        done += 1
    audit(ctx.db, ctx.user, "tally.settlement_imported", "eco_settlement", st.id, client_id=st.client_id, org_id=o.id, after={"vouchers": done})
    return {"marked": done}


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
    writes: bool | None = None  # connector 1.2.0+: posting into Tally switched on at install
    pid: int | None = None  # connector 1.2.1+: its Windows process, to tell two copies apart


@router.post("/api/tally-agent/hello")
def hello(body: HelloIn, request: Request, a=Depends(agent)):
    db, c = a
    c.last_seen_at = service.now()
    now = service.now()
    # every copy heard from in the last two minutes: two at once means an old copy was left running beside the new one
    seen = {k: v for k, v in ((c.status or {}).get("copies") or {}).items()
            if v.get("at") and now - datetime.fromisoformat(v["at"]) < timedelta(minutes=2)}
    seen[f"{body.host or ''}:{body.pid or body.version or ''}"] = {"version": body.version, "writes": body.writes, "at": now.isoformat()}
    c.status = {**body.model_dump(), "ip": request.client.host if request.client else None, "copies": seen}
    if body.tally_ok and (not c.companies_at or service.now() - c.companies_at > service.COMPANIES_EVERY):
        service.ask_companies(db, c)
    return {"poll_seconds": 5 if service.pending(db, c.id) or (c.companies and service.take(db, c)) else 15}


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
