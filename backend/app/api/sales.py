"""Sales: invoices from a folder of files or a GSTR-1, mapped to customer and income account, approved, posted to Zoho."""

from __future__ import annotations

import io
import mimetypes
import re
import zipfile
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.bills.extract import GST_RATES, money, to_dec
from app.bills.reader import SUPPORTED, WORD
from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, require
from app.core.storage import scan_for_viruses, storage
from app.export.zoho_bills import STATES
from app.ingest.parser import ProfileError
from app.jobs.runner import enqueue
from app.models import Customer, Job, LedgerAccount, Org, SalesBatch, SalesInvoice, Upload
from app.own_books import add_customers, unconnected
from app.sales import gstr1, service
from app.zoho import client as zc
from app.zoho import post as zp
from app.zoho.connection import client_for, conn_for, login_of

router = APIRouter(prefix="/api", tags=["sales"])
MOD = "sales"
MAX_FILES = 500
FILES = SUPPORTED | WORD | {".doc"}  # .doc is listed with a note to save it as .docx


# ---- helpers -----------------------------------------------------------------------------
def _batch(ctx: Ctx, bid: int, action: str = "view") -> SalesBatch:
    b = ctx.db.get(SalesBatch, bid)
    if not b:
        raise HTTPException(404, "Sales batch not found")
    require(ctx, b.client_id, MOD, action)
    if action in ("prepare", "approve") and locked(b):
        lk = b.stats["locked"]
        raise HTTPException(409, f"This batch was locked by {lk.get('by') or 'someone'} on {(lk.get('at') or '')[:10]}: "
                                 "unlock it first to change anything")
    return b


def locked(b: SalesBatch) -> bool:
    """Finalised by hand: nothing in it changes or is deleted until it is unlocked. Posting still works."""
    return bool((b.stats or {}).get("locked"))


def _posted_ids(ctx: Ctx, b: SalesBatch) -> list[int]:
    """Documents of the batch that are in Zoho (or being posted), so the batch can't be deleted."""
    from app.models import ZohoPost

    ids = [i for i in ctx.db.scalars(select(SalesInvoice.id).where(SalesInvoice.batch_id == b.id))]
    if not ids:
        return []
    posted = {i for i in ctx.db.scalars(select(SalesInvoice.id).where(SalesInvoice.batch_id == b.id, SalesInvoice.status == "posted"))}
    posted |= set(ctx.db.scalars(select(ZohoPost.entity_id).where(ZohoPost.entity_type == "sales_invoice", ZohoPost.entity_id.in_(ids),
                                                                  ZohoPost.status.in_(("posting", "posted")))))
    return sorted(posted)


def _inv(ctx: Ctx, inv_id: int, action: str) -> tuple[SalesInvoice, SalesBatch]:
    inv = ctx.db.get(SalesInvoice, inv_id)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    b = _batch(ctx, inv.batch_id, action)
    if b.status != "ready":
        raise HTTPException(409, f"Batch is {b.status}")
    return inv, b


def _d(v):
    return v.isoformat() if v else None


def _inv_out(ctx: Ctx, inv: SalesInvoice) -> dict:
    taxable, tax = service.computed(inv)
    return {"id": inv.id, "filename": inv.filename, "read_method": inv.read_method, "read_quality": inv.read_quality, "kind": inv.kind,
            "warnings": inv.warnings or [], "extracted": inv.extracted or {}, "customer_name": inv.customer_name,
            "customer_gstin": inv.customer_gstin, "customer_id": inv.customer_id, "account_id": inv.account_id,
            "invoice_no": inv.invoice_no, "invoice_date": _d(inv.invoice_date), "due_date": _d(inv.due_date),
            "place_of_supply": inv.place_of_supply, "inter_state": inv.inter_state, "lines": inv.lines or [],
            "cess": str(inv.cess or 0), "adjustment": str(inv.adjustment or 0),
            "total": str(inv.total) if inv.total is not None else None, "computed": {"taxable": money(taxable), "tax": money(tax)},
            "notes": inv.notes, "suggestion": inv.suggestion or {}, "duplicate_of": inv.duplicate_of, "duplicate_ok": inv.duplicate_ok,
            "status": inv.status, "source": inv.source, "has_file": bool(inv.upload_id),
            "doc_type": inv.doc_type or "invoice", "ref_invoice_no": inv.ref_invoice_no, "order_id": inv.order_id,
            "marketplace": inv.marketplace,
            "problems": service.problems(ctx.db, inv) if inv.status == "draft" else []}


def _batch_out(ctx: Ctx, b: SalesBatch) -> dict:
    job = ctx.db.get(Job, b.job_id) if b.job_id else None
    org = ctx.db.get(Org, b.org_id)
    return {"id": b.id, "name": b.name, "client_id": b.client_id, "org_id": b.org_id, "org_name": org.name if org else None,
            "provider": org.provider if org else None,
            "status": b.status, "source": b.source, "stats": b.stats or {}, "created_at": b.created_at.isoformat(),
            "locked": (b.stats or {}).get("locked"),
            "job": {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message} if job else None}


def _customer_out(c: Customer) -> dict:
    return {"id": c.id, "name": c.name, "company_name": c.company_name, "gstin": c.gstin, "gst_treatment": c.gst_treatment,
            "is_active": c.is_active}


def _zerr(e: Exception) -> HTTPException:
    from app.api.zoho import _zerr as zerr

    return zerr(e)


@router.get("/orgs/{org_id}/customers")
def list_customers(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = ctx.db.get(Org, org_id)
    if not o:
        raise HTTPException(404, "Org not found")
    require(ctx, o.client_id, MOD, "view")
    return [_customer_out(c) for c in ctx.db.scalars(select(Customer).where(Customer.org_id == o.id).order_by(Customer.name))]


# ---- batches ------------------------------------------------------------------------------
def _expand(name: str, data: bytes) -> list[tuple[str, bytes]]:
    if Path(name).suffix.lower() != ".zip":
        return [(name, data)]
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            n = Path(info.filename).name
            if not info.is_dir() and not n.startswith(".") and "__MACOSX" not in info.filename and Path(n).suffix.lower() in FILES:
                out.append((n, z.read(info)))
    return out


def _new_job(ctx: Ctx, client_id: int) -> Job:
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="sales_read", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    return job


def _start(ctx: Ctx, b: SalesBatch, job: Job) -> dict:
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    ctx.db.refresh(b)
    return _batch_out(ctx, b)


async def _create_gstr1(ctx: Ctx, client_id: int, org: Org, name: str, files: list[UploadFile], limit: int):
    if len(files) != 1:
        raise HTTPException(400, "Upload one GSTR-1 file at a time")
    f = files[0]
    data = await f.read()
    fname = Path(f.filename or "gstr1.json").name
    if len(data) > limit:
        raise HTTPException(413, f"{fname} is larger than {get_settings().max_upload_mb} MB")
    if Path(fname).suffix.lower() not in (".xlsx", ".xlsm", ".json"):
        raise HTTPException(400, "Upload the GSTR-1 as downloaded from the GST portal (JSON or Excel), or the offline tool's Excel")
    key, sha = storage.save(ctx.user.firm_id or 0, fname, data)
    try:
        g = gstr1.parse_gstr1(storage.path(key))
    except ProfileError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001 - a damaged or renamed file
        raise HTTPException(400, "This file could not be read as a GSTR-1. Download it again from the GST portal.") from e
    u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=fname, storage_key=key, sha256=sha, size=len(data),
               scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
    ctx.db.add(u)
    job = _new_job(ctx, client_id)
    label = f"{g.period[:2]}/{g.period[2:]}" if g.period and len(g.period) == 6 else (g.period or date.today().strftime("%d %b %Y"))
    b = SalesBatch(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, name=name.strip() or f"GSTR-1 {label}",
                   status="running", source="gstr1", source_upload_id=u.id, job_id=job.id, created_by=ctx.user.id, stats={"file": fname})
    ctx.db.add(b)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "sales.create", "sales_batch", b.id, client_id=client_id, org_id=org.id,
          after={"name": b.name, "source": "gstr1", "file": fname, "sha256": sha, "invoices": len(g.invoices),
                 "b2cs": len(g.summaries), "notes": len(g.notes), "exports": len(g.exports)})
    return _start(ctx, b, job)


@router.post("/clients/{client_id}/sales-batches")
async def create_batch(client_id: int, org_id: int = Form(...), name: str = Form(""), source: str = Form("files"),
                       files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """A folder (or several files, or a zip) of sales invoices: PDF, Word, photos, Excel/CSV, one invoice per file.
    With source=gstr1: one GSTR-1 file (portal JSON or Excel); each B2B / B2CL invoice in it becomes an invoice."""
    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    limit = get_settings().max_upload_mb * 1024 * 1024
    if source == "gstr1":
        return await _create_gstr1(ctx, client_id, org, name, files, limit)
    if source != "files":
        raise HTTPException(400, "Unknown source")
    items: list[tuple[str, bytes]] = []
    ignored: list[str] = []
    for f in files:
        data = await f.read()
        fname = Path(f.filename or "file").name
        if len(data) > limit:
            raise HTTPException(413, f"{fname} is larger than {get_settings().max_upload_mb} MB")
        if Path(fname).suffix.lower() not in FILES | {".zip"} or fname.startswith("."):
            ignored.append(fname)
            continue
        items.extend(_expand(fname, data))
    if not items:
        raise HTTPException(400, "No invoices found. Accepted: PDF, Word (.docx), JPG, PNG, TIFF, WEBP, XLSX, CSV, or a zip of them")
    if len(items) > MAX_FILES:
        raise HTTPException(400, f"At most {MAX_FILES} invoices in one batch")
    return start_batch(ctx, client_id, org, name, items, ignored)


def start_batch(ctx: Ctx, client_id: int, org: Org, name: str, items: Iterable[tuple[str, bytes]], ignored: list[str]) -> dict:
    """A batch of invoice files, saved and then read in the background. The files may come one at a time."""
    job = _new_job(ctx, client_id)
    b = SalesBatch(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, name=name.strip() or f"Sales {date.today():%d %b %Y}",
                   status="running", job_id=job.id, created_by=ctx.user.id, stats={"ignored": ignored})
    ctx.db.add(b)
    ctx.db.flush()
    names = []
    for fname, blob in items:
        names.append(fname)
        key, sha = storage.save(ctx.user.firm_id or 0, fname, blob)
        u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=fname, storage_key=key, sha256=sha, size=len(blob),
                   scan_status=scan_for_viruses(blob), uploaded_by=ctx.user.id)
        ctx.db.add(u)
        ctx.db.flush()
        ctx.db.add(SalesInvoice(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, batch_id=b.id, upload_id=u.id, filename=fname,
                                file_sha256=sha, lines=[]))
    audit(ctx.db, ctx.user, "sales.create", "sales_batch", b.id, client_id=client_id, org_id=org.id,
          after={"name": b.name, "files": names, "ignored": ignored})
    return _start(ctx, b, job)


@router.get("/clients/{client_id}/sales-batches")
def list_batches(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    return [_batch_out(ctx, b) for b in ctx.db.scalars(select(SalesBatch).where(SalesBatch.client_id == client_id).order_by(SalesBatch.id.desc()))]


@router.get("/sales-batches/{bid}")
def get_batch(bid: int, ctx: Ctx = Depends(current_ctx)):
    return _batch_out(ctx, _batch(ctx, bid))


@router.get("/sales-batches/{bid}/review")
def review(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid)
    service.refresh(ctx.db, b)  # the customer list may have arrived after the invoices were read
    invs = ctx.db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id).order_by(SalesInvoice.id)).all()
    accounts = ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == b.org_id).order_by(LedgerAccount.account_type, LedgerAccount.name))
    customers = ctx.db.scalars(select(Customer).where(Customer.org_id == b.org_id).order_by(Customer.name))
    return {"batch": _batch_out(ctx, b), "invoices": [_inv_out(ctx, x) for x in invs],
            "customers": [_customer_out(c) for c in customers],
            "accounts": [{"id": a.id, "name": a.name, "account_type": a.account_type, "is_active": a.is_active,
                          "income": (a.account_type or "").lower() in service.INCOME_TYPES} for a in accounts],
            "states": [{"code": k, "name": v} for k, v in sorted(STATES.items())],
            "rates": [format(r.normalize(), "f") for r in GST_RATES]}


@router.get("/sales-batches/{bid}/excel")
def batch_excel(bid: int, ctx: Ctx = Depends(current_ctx)):
    """The batch as Excel: a summary, then invoices, credit notes (and debit notes), each with its status."""
    from app.export import sales_batch

    b = _batch(ctx, bid)
    name = re.sub(r"[^A-Za-z0-9 ._-]+", "", b.name or f"Sales batch {b.id}").strip() or f"Sales batch {b.id}"
    return Response(sales_batch.build(ctx.db, b), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})


@router.get("/sales-batches/{bid}/file-check")
def batch_file_check(bid: int, lines: bool = False, ctx: Ctx = Depends(current_ctx)):
    """Step 1: the uploaded file alone (no Zoho): per month and seller GSTIN, invoices and credit notes with taxable value,
    CGST / SGST / IGST, cess, discount, shipping, value and TCS / TDS; by GST rate, HSN and ship-to state; the report's
    own figures beside what will be posted; the warnings from the file and the settings."""
    from app.sales.file_check import file_check

    b = _batch(ctx, bid)
    if b.source != "eco":
        raise HTTPException(400, "The file check is for marketplace reports")
    out = file_check(ctx.db, b)
    if not lines:
        out["lines"] = len(out["lines"])
    return out


@router.get("/sales-batches/{bid}/dry-run")
def batch_dry_run(bid: int, ctx: Ctx = Depends(current_ctx)):
    """Per month and seller GSTIN: what would go to Zoho, beside the report's totals, with the warnings."""
    from app.sales.eco_service import dry_run

    b = _batch(ctx, bid)
    if b.source != "eco":
        raise HTTPException(400, "The dry run is for marketplace reports")
    return dry_run(ctx.db, b)


@router.get("/sales-invoices/{inv_id}/file")
def invoice_file(inv_id: int, ctx: Ctx = Depends(current_ctx)):
    inv = ctx.db.get(SalesInvoice, inv_id)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    _batch(ctx, inv.batch_id)
    up = ctx.db.get(Upload, inv.upload_id) if inv.upload_id else None
    if not up:
        raise HTTPException(404, "This invoice came from GSTR-1, so there is no file")
    media = mimetypes.guess_type(up.filename)[0] or "application/octet-stream"
    return Response(storage.path(up.storage_key).read_bytes(), media_type=media,
                    headers={"Content-Disposition": f'inline; filename="{Path(up.filename).name}"', "X-Content-Type-Options": "nosniff"})


# ---- editing ------------------------------------------------------------------------------
class LineIn(BaseModel):
    taxable: str
    rate: str | None = None
    description: str | None = Field(None, max_length=300)  # these three only on an invoice made from a proposal
    hsn: str | None = Field(None, max_length=8, pattern=r"^[0-9]*$")
    key: str | None = Field(None, max_length=80)


class InvoiceIn(BaseModel):
    customer_id: int | None = None
    account_id: int | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    place_of_supply: str | None = None
    inter_state: bool = False
    lines: list[LineIn] = []
    cess: str = "0"
    adjustment: str = "0"
    total: str | None = None
    notes: str | None = None
    duplicate_ok: bool = False


def _amount(s: str | None, what: str) -> Decimal | None:
    if s in (None, ""):
        return None
    v = to_dec(s)
    if v is None:
        raise HTTPException(400, f"{what} is not a number")
    return v


@router.put("/sales-invoices/{inv_id}")
def update_invoice(inv_id: int, body: InvoiceIn, ctx: Ctx = Depends(current_ctx)):
    inv, b = _inv(ctx, inv_id, "prepare")
    if inv.status != "draft":
        raise HTTPException(409, "Only draft invoices can be changed; reopen it first")
    if body.customer_id is not None:
        c = ctx.db.get(Customer, body.customer_id)
        if not c or c.org_id != b.org_id:
            raise HTTPException(400, "Pick the customer from this org's customer list")
    if body.account_id is not None:
        a = ctx.db.get(LedgerAccount, body.account_id)
        if not a or a.org_id != b.org_id:
            raise HTTPException(400, "Pick the account from this org's Chart of Accounts")
    if body.place_of_supply and body.place_of_supply not in STATES:
        raise HTTPException(400, "Pick the place of supply from the list")
    before = _inv_out(ctx, inv)
    inv.customer_id, inv.account_id = body.customer_id, body.account_id
    inv.invoice_no = (body.invoice_no or "").strip()[:60] or None
    inv.invoice_date, inv.due_date, inv.inter_state = body.invoice_date, body.due_date, body.inter_state
    inv.place_of_supply = body.place_of_supply or None
    inv.lines = [{"taxable": money(_amount(l.taxable, "Taxable value") or Decimal(0)), "rate": l.rate, **({k: getattr(l, k) for k in ("description", "hsn", "key") if getattr(l, k)} if inv.source == "proposal" else {})} for l in body.lines]
    inv.cess = _amount(body.cess, "Cess") or Decimal(0)
    inv.adjustment = _amount(body.adjustment, "Round off") or Decimal(0)
    inv.total = _amount(body.total, "Total")
    inv.notes, inv.duplicate_ok = body.notes, body.duplicate_ok
    inv.edited = True
    if inv.customer_id and inv.account_id is None:
        service.suggest_all(ctx.db, b, only=[inv])
    service.mark_duplicates(ctx.db, b)
    out = _inv_out(ctx, inv)
    audit(ctx.db, ctx.user, "sales_invoice.update", "sales_invoice", inv.id, client_id=b.client_id, org_id=b.org_id,
          before={k: before[k] for k in InvoiceIn.model_fields if k in before}, after={k: out[k] for k in InvoiceIn.model_fields if k in out})
    service.stats(ctx.db, b)
    return out


def _approve(ctx: Ctx, b: SalesBatch, inv: SalesInvoice) -> None:
    inv.status, inv.approved_by, inv.approved_at = "approved", ctx.user.id, service.now()
    service.learn(ctx.db, inv)
    audit(ctx.db, ctx.user, "sales_invoice.approve", "sales_invoice", inv.id, client_id=b.client_id, org_id=b.org_id,
          after={"customer_id": inv.customer_id, "account_id": inv.account_id, "invoice_no": inv.invoice_no, "total": inv.total})


@router.post("/sales-invoices/{inv_id}/approve")
def approve(inv_id: int, ctx: Ctx = Depends(current_ctx)):
    inv, b = _inv(ctx, inv_id, "approve")
    if inv.status != "draft":
        raise HTTPException(409, f"Invoice is {inv.status}")
    probs = service.problems(ctx.db, inv)
    if probs:
        raise HTTPException(400, "; ".join(probs))
    _approve(ctx, b, inv)
    service.suggest_all(ctx.db, b)
    service.stats(ctx.db, b)
    return _inv_out(ctx, inv)


class NoteIn(BaseModel):
    note: str | None = None


@router.post("/sales-invoices/{inv_id}/skip")
def skip(inv_id: int, body: NoteIn | None = None, ctx: Ctx = Depends(current_ctx)):
    inv, b = _inv(ctx, inv_id, "prepare")
    if inv.status not in ("draft", "approved"):
        raise HTTPException(409, "Already sent to Zoho; it can no longer change" if inv.status == "posted" else f"Invoice is {inv.status}")
    before = inv.status
    inv.status = "skipped"
    if body and body.note:
        inv.notes = body.note
    audit(ctx.db, ctx.user, "sales_invoice.skip", "sales_invoice", inv.id, client_id=b.client_id, org_id=b.org_id,
          before={"status": before}, after={"status": "skipped", "note": inv.notes})
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return _inv_out(ctx, inv)


@router.post("/sales-invoices/{inv_id}/reopen")
def reopen(inv_id: int, ctx: Ctx = Depends(current_ctx)):
    inv, b = _inv(ctx, inv_id, "approve")
    if inv.status == "posted":
        raise HTTPException(409, "Already sent to Zoho; it can no longer change")
    before = inv.status
    inv.status, inv.approved_by, inv.approved_at = "draft", None, None
    audit(ctx.db, ctx.user, "sales_invoice.reopen", "sales_invoice", inv.id, client_id=b.client_id, org_id=b.org_id,
          before={"status": before}, after={"status": "draft"})
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return _inv_out(ctx, inv)


class BulkIn(BaseModel):
    ids: list[int] = []


DELETABLE = ("draft", "skipped")


def _delete_inv(ctx: Ctx, b: SalesBatch, inv: SalesInvoice) -> None:
    for other in ctx.db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == inv.org_id, SalesInvoice.duplicate_of == inv.id)):
        other.duplicate_of = None
    up = ctx.db.get(Upload, inv.upload_id) if inv.upload_id else None
    audit(ctx.db, ctx.user, "sales_invoice.delete", "sales_invoice", inv.id, client_id=b.client_id, org_id=b.org_id,
          before={"filename": inv.filename, "status": inv.status, "invoice_no": inv.invoice_no, "total": inv.total,
                  "sha256": up.sha256 if up else None})
    ctx.db.delete(inv)
    ctx.db.flush()
    if up and not ctx.db.scalar(select(SalesInvoice.id).where(SalesInvoice.upload_id == up.id).limit(1)):
        try:
            storage.path(up.storage_key).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        ctx.db.delete(up)


@router.delete("/sales-invoices/{inv_id}")
def delete_invoice(inv_id: int, ctx: Ctx = Depends(current_ctx)):
    inv, b = _inv(ctx, inv_id, "prepare")
    if inv.status not in DELETABLE:
        raise HTTPException(409, f"Only invoices under review or skipped can be deleted; this one is {inv.status}. Send it back to review first.")
    _delete_inv(ctx, b, inv)
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return {"ok": True}


@router.post("/sales-batches/{bid}/delete")
def delete_invoices(bid: int, body: BulkIn, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "prepare")
    q = select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status.in_(DELETABLE))
    if body.ids:
        q = q.where(SalesInvoice.id.in_(body.ids))
    invs = ctx.db.scalars(q).all()
    for inv in invs:
        _delete_inv(ctx, b, inv)
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return {"deleted": len(invs)}


@router.post("/sales-batches/{bid}/approve-ready")
def approve_ready(bid: int, body: BulkIn, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "approve")
    q = select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status == "draft").order_by(SalesInvoice.id)
    if body.ids:
        q = q.where(SalesInvoice.id.in_(body.ids))
    n = left = 0
    for inv in ctx.db.scalars(q).all():
        if service.problems(ctx.db, inv):
            left += 1
            continue
        _approve(ctx, b, inv)
        n += 1
    service.suggest_all(ctx.db, b)
    service.stats(ctx.db, b)
    return {"approved": n, "need_fixing": left}


# ---- Zoho -------------------------------------------------------------------------------------
def _postable(ctx: Ctx, b: SalesBatch) -> list[SalesInvoice]:
    return list(ctx.db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status.in_(("approved", "posted")))
                               .order_by(SalesInvoice.invoice_date, SalesInvoice.id)))


def _scope_check(ctx: Ctx, org_id: int, label: str, what: str) -> None:
    from app.api.zoho import missing_scopes

    conn = conn_for(ctx.db, org_id)
    login = login_of(ctx.db, conn) if conn else None
    if login and label in missing_scopes(login):
        raise HTTPException(409, f"Your Zoho sign-in doesn't allow {what} yet. A firm admin needs to sign in again once: "
                                 "Connect › Zoho › Sign in again, then Accept. The org links stay as they are.")


@router.get("/sales-batches/{bid}/zoho-preview")
def zoho_preview(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "view")
    invs = _postable(ctx, b)
    taxes = ops = zitems = None
    try:
        if any(x.status == "approved" for x in invs):
            z = client_for(ctx.db, b.org_id)
            taxes = zp.tax_ids(z)
            if b.source == "eco":
                ops, zitems = zp.merchants(z), zp.zoho_items(z)
                zp.original_states(ctx.db, z, invs)
    except (zc.ZohoError, httpx.HTTPError) as e:
        return {"items": [], "ready": 0, "posted": 0, "error": str(_zerr(e).detail)}
    items = zp.invoice_plan(ctx.db, invs, taxes, ops, zitems)
    stops = _stop_run(ctx, b, items)
    return {"items": [i.out() for i in items], "ready": sum(1 for i in items if not i.problem and not i.done), "stopped": stops,
            "posted": sum(1 for i in items if i.done), "drafts": len(_drafts(ctx, b))}


def _drafts(ctx: Ctx, b: SalesBatch) -> list:
    """This batch's documents posted to Zoho and not yet marked sent / open there."""
    from app.models import ZohoPost

    ids = [i.id for i in ctx.db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id))]
    if not ids:
        return []
    rows = ctx.db.scalars(select(ZohoPost).where(ZohoPost.entity_type == "sales_invoice", ZohoPost.entity_id.in_(ids),
                                                 ZohoPost.status == "posted")).all()
    opened = {p.entity_id for p in rows if p.action == "open"}
    return [p for p in rows if p.action in ("invoice", "creditnote") and p.entity_id not in opened]


def _stop_run(ctx: Ctx, b: SalesBatch, items: list) -> list[str]:
    """A marketplace batch with an unmapped warehouse or unknown state is stopped as a whole: every entry not yet in
    Zoho shows why."""
    if b.source != "eco":
        return []
    from app.sales.eco_service import run_stoppers

    stops = run_stoppers(ctx.db, b)
    for i in items:
        if stops and not i.done:
            i.problem = "The whole upload is stopped: " + stops[0]
    return stops


class PostIn(BaseModel):
    refs: list[str]


@router.post("/sales-batches/{bid}/zoho-post")
def zoho_post(bid: int, body: PostIn, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "post")
    if not body.refs:
        raise HTTPException(400, "Choose what to post")
    _scope_check(ctx, b.org_id, "create sales invoices", "creating invoices")
    try:
        z = client_for(ctx.db, b.org_id)
        taxes = zp.tax_ids(z)
        ops = zitems = None
        if b.source == "eco":
            ops, zitems = zp.merchants(z), zp.zoho_items(z)
            zp.original_states(ctx.db, z, _postable(ctx, b))
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    want = set(body.refs)
    items = [i for i in zp.invoice_plan(ctx.db, _postable(ctx, b), taxes, ops, zitems) if i.ref in want]
    if stops := _stop_run(ctx, b, items):
        raise HTTPException(409, "Nothing was posted. " + " ".join(stops))
    if b.source == "eco":
        zp.credit_notes_in_zoho(z, items)
    if any(i.action == "creditnote" for i in items):
        _scope_check(ctx, b.org_id, "create credit notes", "creating credit notes")

    def mark(it, zoho_id):
        ctx.db.get(SalesInvoice, it.entity_id).status = "posted"

    results = zp.execute(ctx.db, z, items, user=ctx.user, client_id=b.client_id, org_id=b.org_id, firm_id=b.firm_id,
                         platform=ctx.is_platform_admin, on_posted=mark)
    if b.source == "proposal":
        zp.take_numbers(ctx.db, items)
    # Zoho keeps what the API makes as a draft: mark the ones just posted sent (invoices) / open (credit notes)
    now = {i.entity_id for i in items}
    opened = zp.mark_open(ctx.db, z, [p for p in _drafts(ctx, b) if p.entity_id in now], user=ctx.user, client_id=b.client_id,
                          org_id=b.org_id, firm_id=b.firm_id, platform=ctx.is_platform_admin)
    service.stats(ctx.db, b)
    return {"results": results, "posted": sum(1 for r in results if r["result"] == "posted"),
            "failed": sum(1 for r in results if r["result"] in ("failed", "unknown")),
            "sent": sum(1 for r in opened if r["result"] == "sent"), "not_sent": [r for r in opened if r["result"] != "sent"]}


@router.post("/sales-batches/{bid}/zoho-recheck")
def zoho_recheck(bid: int, ctx: Ctx = Depends(current_ctx)):
    """Check a marketplace batch against Zoho again, without uploading the file again."""
    b = _batch(ctx, bid, "prepare")
    if b.source != "eco":
        raise HTTPException(400, "Checking again is for marketplace batches")
    from app.sales import eco_service

    try:
        out = eco_service.recheck(ctx.db, b, ctx.user)
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    audit(ctx.db, ctx.user, "sales.zoho_recheck", "sales_batch", b.id, client_id=b.client_id, org_id=b.org_id,
          after={k: b.stats.get(k) for k in ("in_zoho", "number_clash", "credit_notes_in_zoho", "original_paid", "released", "released_elsewhere")})
    return {"stats": b.stats, "released": out.get("released", 0), "released_elsewhere": out.get("released_elsewhere", 0)}


@router.post("/sales-batches/{bid}/zoho-mark-sent")
def zoho_mark_sent(bid: int, ctx: Ctx = Depends(current_ctx)):
    """Mark this batch's documents that are still drafts in Zoho as sent (invoices) / open (credit notes)."""
    b = _batch(ctx, bid, "post")
    _scope_check(ctx, b.org_id, "create sales invoices", "marking invoices sent")
    try:
        z = client_for(ctx.db, b.org_id)
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    opened = zp.mark_open(ctx.db, z, _drafts(ctx, b), user=ctx.user, client_id=b.client_id, org_id=b.org_id, firm_id=b.firm_id,
                          platform=ctx.is_platform_admin)
    return {"sent": sum(1 for r in opened if r["result"] == "sent"), "failed": [r for r in opened if r["result"] != "sent"]}


@router.get("/sales-batches/{bid}/missing-customers")
def missing_customers(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "view")
    from app.zoho import customers as zcu

    o = ctx.db.get(Org, b.org_id)
    if o is not None and o.provider == "tally":
        from app.tally import service as ts

        c = ts.connector_for(ctx.db, o)
        st = (c.status or {}) if c else {}
        return {"customers": zcu.missing(ctx.db, b), "provider": "tally", "linked": bool(c and o.tally_company),
                "writes": bool(st.get("writes")), "company": o.tally_company}
    return {"customers": zcu.missing(ctx.db, b), "provider": "zoho", "linked": conn_for(ctx.db, b.org_id) is not None,
            "own": unconnected(ctx.db, o)}


class CustomerAsk(BaseModel):
    gstin: str | None = None
    name: str
    invoice_ids: list[int] = []


class CustomersIn(BaseModel):
    customers: list[CustomerAsk]


@router.post("/sales-batches/{bid}/create-customers")
def create_customers(bid: int, body: CustomersIn, ctx: Ctx = Depends(current_ctx)):
    """Create the given customers in Zoho (after re-reading Zoho's list), add them to the app and pick them on the batch's invoices.
    A client without Zoho or Tally has its list here only, so nothing is posted."""
    b = _batch(ctx, bid, "view")
    o = ctx.db.get(Org, b.org_id)
    own = unconnected(ctx.db, o)
    b = _batch(ctx, bid, "prepare" if own else "post")
    if b.status != "ready":
        raise HTTPException(409, f"Batch is {b.status}")
    if not body.customers or len(body.customers) > 200:
        raise HTTPException(400, "Choose the customers to create (at most 200 at a time)")
    if own:
        results = add_customers(ctx.db, b, [x.model_dump() for x in body.customers])
        audit(ctx.db, ctx.user, "customers.add", "sales_batch", b.id, client_id=b.client_id, org_id=b.org_id, after={"results": results})
        service.refresh(ctx.db, b)
        service.mark_duplicates(ctx.db, b)
        service.stats(ctx.db, b)
        return {"results": results, "created": sum(1 for r in results if r["result"] == "created"),
                "found": sum(1 for r in results if r["result"] == "found")}
    from app.zoho import customers as zcu

    if o is not None and o.provider == "tally":
        from app.tally import service as ts

        c = ts.connector_for(ctx.db, o)
        if not c or not o.tally_company:
            raise HTTPException(409, "This company is not mapped to a Tally company with a connector yet (Connect › Tally).")
        if (c.status or {}).get("writes") is False and ts.holder(ctx.db, o) is c:
            raise HTTPException(409, ts.REFUSED_HELP)
        results = ts.create_customers(ctx.db, o, c, b, [x.model_dump() for x in body.customers], ctx.user.id)
        audit(ctx.db, ctx.user, "tally.create_customers", "sales_batch", b.id, client_id=b.client_id, org_id=b.org_id,
              after={"results": results})
        service.refresh(ctx.db, b)
        service.mark_duplicates(ctx.db, b)
        service.stats(ctx.db, b)
        return {"results": results, "created": 0, "queued": sum(1 for r in results if r["result"] == "queued"),
                "found": sum(1 for r in results if r["result"] == "found")}

    _scope_check(ctx, b.org_id, "create vendors and customers", "creating customers")
    try:
        z = client_for(ctx.db, b.org_id)
        results = zcu.create(ctx.db, z, b, [c.model_dump() for c in body.customers], user=ctx.user, platform=ctx.is_platform_admin)
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    service.refresh(ctx.db, b)
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return {"results": results, "created": sum(1 for r in results if r["result"] == "created"),
            "found": sum(1 for r in results if r["result"] == "found")}


# ---- locking and deleting a whole batch ------------------------------------------------------------
@router.post("/sales-batches/{bid}/lock")
def lock_batch(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "view")
    require(ctx, b.client_id, MOD, "approve")
    if b.status != "ready":
        raise HTTPException(409, f"Batch is {b.status}")
    if not locked(b):
        b.stats = {**(b.stats or {}), "locked": {"by": ctx.user.email, "user_id": ctx.user.id, "at": service.now().isoformat()}}
        audit(ctx.db, ctx.user, "sales_batch.lock", "sales_batch", b.id, client_id=b.client_id, org_id=b.org_id, after={"locked": True})
    return _batch_out(ctx, b)


@router.post("/sales-batches/{bid}/unlock")
def unlock_batch(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid, "view")
    require(ctx, b.client_id, MOD, "approve")
    if locked(b):
        before = (b.stats or {}).get("locked")
        b.stats = {k: v for k, v in (b.stats or {}).items() if k != "locked"}
        audit(ctx.db, ctx.user, "sales_batch.unlock", "sales_batch", b.id, client_id=b.client_id, org_id=b.org_id,
              before={"locked": before}, after={"locked": False})
    return _batch_out(ctx, b)


@router.delete("/sales-batches/{bid}")
def delete_batch(bid: int, ctx: Ctx = Depends(current_ctx)):
    """The whole batch, unless it is locked or anything in it is in Zoho (or Tally, later): those are kept."""
    b = _batch(ctx, bid, "prepare")  # refuses a locked batch
    if b.status == "running":
        raise HTTPException(409, "The batch is still being read; wait for it to finish")
    posted = _posted_ids(ctx, b)
    if posted:
        raise HTTPException(409, f"{len(posted)} document{'s are' if len(posted) > 1 else ' is'} already in Zoho, so this batch is "
                                 "kept. Delete the rest one by one if needed.")
    invs = ctx.db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id)).all()
    audit(ctx.db, ctx.user, "sales_batch.delete", "sales_batch", b.id, client_id=b.client_id, org_id=b.org_id,
          before={"name": b.name, "source": b.source, "documents": len(invs), "stats": {k: v for k, v in (b.stats or {}).items()
                                                                                         if k in ("invoices", "total", "files", "marketplace")}})
    for inv in invs:
        _delete_inv(ctx, b, inv)
    ctx.db.delete(b)
    ctx.db.flush()
    return {"ok": True, "deleted": len(invs)}
