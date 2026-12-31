"""Bills: a folder of purchase bills read, mapped to vendor and account, approved, then Zoho sheets and files."""

from __future__ import annotations

import io
import mimetypes
import zipfile
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from app.bills import gstr2b, service
from app.bills.extract import GST_RATES, money, to_dec
from app.bills.reader import SUPPORTED
from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, has_permission, require
from app.core.storage import scan_for_viruses, storage
from app.export import zoho_bills as zb
from app.ingest.parser import ProfileError
from app.ingest.vendors import parse_vendors
from app.jobs.runner import enqueue
from app.models import Bill, BillBatch, BillExport, Client, DepositAccount, Job, LedgerAccount, Org, TdsTax, Upload, Vendor

router = APIRouter(prefix="/api", tags=["bills"])
MOD = "bills"
MAX_FILES = 500


# ---- helpers -----------------------------------------------------------------------
def _org(ctx: Ctx, org_id: int, action: str) -> Org:
    o = ctx.db.get(Org, org_id)
    if not o:
        raise HTTPException(404, "Org not found")
    require(ctx, o.client_id, MOD, action)
    return o


def _batch(ctx: Ctx, bid: int, action: str = "view") -> BillBatch:
    b = ctx.db.get(BillBatch, bid)
    if not b:
        raise HTTPException(404, "Bill batch not found")
    require(ctx, b.client_id, MOD, action)
    return b


def _bill(ctx: Ctx, bill_id: int, action: str) -> tuple[Bill, BillBatch]:
    bill = ctx.db.get(Bill, bill_id)
    if not bill:
        raise HTTPException(404, "Bill not found")
    b = _batch(ctx, bill.batch_id, action)
    if b.status != "ready":
        raise HTTPException(409, f"Batch is {b.status}")
    return bill, b


def _d(v):
    return v.isoformat() if v else None


def _company_out(ctx: Ctx, bill: Bill) -> dict | None:
    """The company check, with the companies this person may move the bill to (the one with that GSTIN first)."""
    cc = service.company_check(bill)
    if not cc:
        return None
    orgs = []
    for o in ctx.db.scalars(select(Org).where(Org.id != bill.org_id).order_by(Org.name)):
        if not has_permission(ctx, o.client_id, MOD, "prepare"):
            continue
        c = ctx.db.get(Client, o.client_id)
        orgs.append({"org_id": o.id, "name": o.name, "client_name": c.name if c else None, "match": o.client_id == cc.get("client_id")})
    orgs.sort(key=lambda x: not x["match"])
    return {**cc, "move_to": orgs}


def _tds_out(bill: Bill, t: TdsTax | None) -> dict | None:
    if not t:
        return None
    amt = service.tds_amount(bill, t)
    return {"id": t.id, "name": t.name, "rate": format(Decimal(t.rate).normalize(), "f"), "amount": money(amt),
            "payable": money((bill.total or Decimal(0)) - amt)}


def _bill_out(ctx: Ctx, bill: Bill) -> dict:
    taxable, tax = service.computed(bill)
    return {"id": bill.id, "filename": bill.filename, "read_method": bill.read_method, "read_quality": bill.read_quality,
            "warnings": (bill.warnings or []) + ([bill.extracted["company_note"]] if (bill.extracted or {}).get("company_note") else []),
            "extracted": bill.extracted or {}, "gst_cost": service.gst_cost(ctx.db, bill), "supplier_name": bill.supplier_name,
            "vendor_gstin": bill.vendor_gstin, "vendor_id": bill.vendor_id, "account_id": bill.account_id,
            "paid_through_id": bill.paid_through_id, "bill_no": bill.bill_no, "bill_date": _d(bill.bill_date), "due_date": _d(bill.due_date),
            "inter_state": bill.inter_state, "lines": bill.lines or [], "cess": str(bill.cess or 0), "adjustment": str(bill.adjustment or 0),
            "total": str(bill.total) if bill.total is not None else None, "computed": {"taxable": money(taxable), "tax": money(tax)},
            "notes": bill.notes, "suggestion": bill.suggestion or {}, "duplicate_of": bill.duplicate_of, "duplicate_ok": bill.duplicate_ok,
            "reference_no": bill.reference_no, "discount": str(bill.discount or 0),
            "discount_percent": format(Decimal(bill.discount_percent).normalize(), "f") if bill.discount_percent else None,
            "discount_before_tax": bill.discount_before_tax is not False, "location_id": bill.location_id,
            "amounts": {k: money(v) for k, v in service.amounts(bill).items()},
            "tds_tax_id": bill.tds_tax_id, "tds": _tds_out(bill, ctx.db.get(TdsTax, bill.tds_tax_id) if bill.tds_tax_id else None),
            "company_check": _company_out(ctx, bill) if bill.status == "draft" else None,
            "status": bill.status, "source": bill.source, "reverse_charge": service.reverse_charge(bill), "target": service.target(bill), "problems": service.problems(ctx.db, bill) if bill.status == "draft" else [],
            "exported": bool(bill.export_id), "files_exported": bool(bill.files_export_id)}


def _batch_out(ctx: Ctx, b: BillBatch) -> dict:
    job = ctx.db.get(Job, b.job_id) if b.job_id else None
    org = ctx.db.get(Org, b.org_id)
    return {"id": b.id, "name": b.name, "client_id": b.client_id, "org_id": b.org_id, "org_name": org.name if org else None,
            "provider": org.provider if org else None, "status": b.status, "source": b.source, "stats": b.stats or {}, "created_at": b.created_at.isoformat(),
            "job": {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message} if job else None}


def _vendor_out(v: Vendor) -> dict:
    return {"id": v.id, "name": v.name, "company_name": v.company_name, "gstin": v.gstin, "is_active": v.is_active}


# ---- vendor list ------------------------------------------------------------------
@router.post("/orgs/{org_id}/vendors/import")
async def import_vendors(org_id: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    """Zoho's Vendors export. Vendors missing from a newer export are marked inactive, never deleted."""
    o = _org(ctx, org_id, "prepare")
    data = await file.read()
    name = Path(file.filename or "vendors.csv").name
    if Path(name).suffix.lower() not in (".xlsx", ".xlsm", ".csv"):
        raise HTTPException(400, "Upload Zoho's Vendors export as .xlsx or .csv")
    key, sha = storage.save(ctx.user.firm_id or 0, name, data)
    up = Upload(firm_id=ctx.user.firm_id, client_id=o.client_id, filename=name, storage_key=key, sha256=sha, size=len(data),
                scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
    ctx.db.add(up)
    try:
        rows = parse_vendors(storage.path(key))
    except ProfileError as e:
        raise HTTPException(400, str(e)) from e
    if not rows:
        raise HTTPException(400, "No vendors found in the file")
    have = {v.name: v for v in ctx.db.scalars(select(Vendor).where(Vendor.org_id == o.id))}
    added = updated = 0
    for r in rows:
        v = have.get(r.name)
        if v is None:
            v = Vendor(firm_id=o.firm_id, org_id=o.id, name=r.name)
            ctx.db.add(v)
            added += 1
        else:
            updated += 1
        v.company_name, v.gstin, v.pan, v.gst_treatment, v.place = r.company_name, r.gstin, r.pan, r.gst_treatment, r.place
        v.external_contact_id, v.is_active = r.external_contact_id, r.active
    names = {r.name for r in rows}
    gone = [v for n, v in have.items() if n not in names and v.is_active]
    for v in gone:
        v.is_active = False
    ctx.db.flush()
    service.refresh_org(ctx.db, o.id)
    audit(ctx.db, ctx.user, "vendors.import", "org", o.id, client_id=o.client_id, org_id=o.id,
          after={"file": name, "sha256": sha, "added": added, "updated": updated, "deactivated": len(gone)})
    return {"added": added, "updated": updated, "deactivated": len(gone), "with_gstin": sum(1 for r in rows if r.gstin)}


@router.get("/orgs/{org_id}/vendors")
def list_vendors(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id, "view")
    return [_vendor_out(v) for v in ctx.db.scalars(select(Vendor).where(Vendor.org_id == o.id).order_by(Vendor.name))]


# ---- batches ----------------------------------------------------------------------
def _expand(name: str, data: bytes) -> list[tuple[str, bytes]]:
    if Path(name).suffix.lower() != ".zip":
        return [(name, data)]
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            n = Path(info.filename).name
            if not info.is_dir() and not n.startswith(".") and "__MACOSX" not in info.filename and Path(n).suffix.lower() in SUPPORTED:
                out.append((n, z.read(info)))
    return out


async def _create_2b(ctx: Ctx, client_id: int, org: Org, name: str, files: list[UploadFile], limit: int):
    if len(files) != 1:
        raise HTTPException(400, "Upload one GSTR-2B file at a time")
    f = files[0]
    data = await f.read()
    fname = Path(f.filename or "gstr2b.xlsx").name
    if len(data) > limit:
        raise HTTPException(413, f"{fname} is larger than {get_settings().max_upload_mb} MB")
    if Path(fname).suffix.lower() not in (".xlsx", ".xlsm", ".json"):
        raise HTTPException(400, "Upload the GSTR-2B as downloaded from the GST portal: the Excel (.xlsx) or the JSON")
    key, sha = storage.save(ctx.user.firm_id or 0, fname, data)
    client = ctx.db.get(Client, client_id)
    own = gstr2b.own_gstin(storage.path(key))
    mine = service.own_gstins(ctx.db, client_id)
    if client.gst_unregistered and not mine:
        raise HTTPException(400, f"{client.name} is set as not registered under GST, so it has no GSTR-2B. Upload the bills themselves")
    if own and not mine:
        raise HTTPException(400, f"{client.name} has no GSTIN entered yet. This GSTR-2B is for GSTIN {own}: enter the company's GSTIN "
                                 "at the top of the Bills page first, so a 2B of another company can't be taken for this one")
    if own and own not in mine:
        who = service.other_companies(ctx.db, client_id).get(own)
        raise HTTPException(400, f"This GSTR-2B is for GSTIN {own}{f' ({who[1]})' if who else ''}, not {client.name} ({sorted(mine)[0]}). "
                                 "Upload it under the company it belongs to")
    try:
        docs = gstr2b.parse_gstr2b(storage.path(key))
    except ProfileError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001 - a damaged or renamed file
        raise HTTPException(400, "This file could not be read as a GSTR-2B. Download it again from the GST portal.") from e
    if not docs:
        raise HTTPException(400, "No supplier invoices found in this GSTR-2B (B2B and B2B-CDNR are empty)")
    u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=fname, storage_key=key, sha256=sha, size=len(data),
               scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
    ctx.db.add(u)
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="bill_read", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    b = BillBatch(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, name=name.strip() or f"GSTR-2B {date.today():%d %b %Y}",
                  status="running", source="gstr2b", source_upload_id=u.id, job_id=job.id, created_by=ctx.user.id, stats={"file": fname})
    ctx.db.add(b)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "bills.create", "bill_batch", b.id, client_id=client_id, org_id=org.id,
          after={"name": b.name, "source": "gstr2b", "file": fname, "sha256": sha, "documents": len(docs)})
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    ctx.db.refresh(b)
    return _batch_out(ctx, b)


@router.post("/clients/{client_id}/bill-batches")
async def create_batch(client_id: int, org_id: int = Form(...), name: str = Form(""), source: str = Form("files"),
                       files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """A folder (or several files, or a zip) of bills: PDF, photos, Excel/CSV. Each file is one bill.
    With source=gstr2b: one GSTR-2B file (portal Excel or JSON); each supplier invoice in it becomes a bill."""
    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    limit = get_settings().max_upload_mb * 1024 * 1024
    if source == "gstr2b":
        return await _create_2b(ctx, client_id, org, name, files, limit)
    if source != "files":
        raise HTTPException(400, "Unknown source")
    items: list[tuple[str, bytes]] = []
    ignored: list[str] = []
    for f in files:
        data = await f.read()
        fname = Path(f.filename or "file").name
        if len(data) > limit:
            raise HTTPException(413, f"{fname} is larger than {get_settings().max_upload_mb} MB")
        if Path(fname).suffix.lower() not in SUPPORTED | {".zip"} or fname.startswith("."):
            ignored.append(fname)
            continue
        items.extend(_expand(fname, data))
    if not items:
        raise HTTPException(400, "No bills found. Accepted: PDF, JPG, PNG, TIFF, WEBP, XLSX, CSV, or a zip of them")
    if len(items) > MAX_FILES:
        raise HTTPException(400, f"At most {MAX_FILES} bills in one batch")
    return start_batch(ctx, client_id, org, name, items, ignored)


def start_batch(ctx: Ctx, client_id: int, org: Org, name: str, items: Iterable[tuple[str, bytes]], ignored: list[str]) -> dict:
    """A batch of bill files, saved and then read in the background. The files may come one at a time."""
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="bill_read", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    b = BillBatch(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, name=name.strip() or f"Bills {date.today():%d %b %Y}",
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
        ctx.db.add(Bill(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, batch_id=b.id, upload_id=u.id, filename=fname,
                        file_sha256=sha, lines=[]))
    audit(ctx.db, ctx.user, "bills.create", "bill_batch", b.id, client_id=client_id, org_id=org.id,
          after={"name": b.name, "files": names, "ignored": ignored})
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    ctx.db.refresh(b)
    return _batch_out(ctx, b)


@router.get("/clients/{client_id}/bill-batches")
def list_batches(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    return [_batch_out(ctx, b) for b in ctx.db.scalars(select(BillBatch).where(BillBatch.client_id == client_id).order_by(BillBatch.id.desc()))]


@router.get("/bill-batches/{bid}")
def get_batch(bid: int, ctx: Ctx = Depends(current_ctx)):
    return _batch_out(ctx, _batch(ctx, bid))


@router.get("/bill-batches/{bid}/review")
def review(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid)
    service.refresh(ctx.db, b)  # the vendor list or history may have arrived after the bills were read
    bills = ctx.db.scalars(select(Bill).where(Bill.batch_id == b.id).order_by(Bill.id)).all()
    accounts = ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == b.org_id).order_by(LedgerAccount.account_type, LedgerAccount.name))
    paid = ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == b.org_id).order_by(DepositAccount.name))
    vendors = ctx.db.scalars(select(Vendor).where(Vendor.org_id == b.org_id).order_by(Vendor.name))
    tds = ctx.db.scalars(select(TdsTax).where(TdsTax.org_id == b.org_id).order_by(TdsTax.name))
    return {"batch": _batch_out(ctx, b), "bills": [_bill_out(ctx, x) for x in bills],
            "tds_taxes": [{"id": t.id, "name": t.name, "rate": format(Decimal(t.rate).normalize(), "f"), "section": t.section,
                           "is_active": t.is_active} for t in tds],
            "vendors": [_vendor_out(v) for v in vendors],
            "accounts": [{"id": a.id, "name": a.name, "account_type": a.account_type, "is_active": a.is_active} for a in accounts],
            "paid_through": [{"id": d.id, "name": d.name, "account_type": d.account_type, "is_active": d.is_active} for d in paid],
            "rates": [format(r.normalize(), "f") for r in GST_RATES],
            "locations": [{"id": str(x["location_id"]), "name": x.get("name") or x.get("location_name") or str(x["location_id"]),
                           "gstin": x.get("gstin")} for x in (ctx.db.get(Org, b.org_id).locations or []) if x.get("location_id")]}


@router.get("/bills/{bill_id}/file")
def bill_file(bill_id: int, ctx: Ctx = Depends(current_ctx)):
    bill = ctx.db.get(Bill, bill_id)
    if not bill:
        raise HTTPException(404, "Bill not found")
    _batch(ctx, bill.batch_id)
    up = ctx.db.get(Upload, bill.upload_id) if bill.upload_id else None
    if not up:
        raise HTTPException(404, "This bill came from GSTR-2B, so there is no file")
    media = mimetypes.guess_type(up.filename)[0] or "application/octet-stream"
    return Response(storage.path(up.storage_key).read_bytes(), media_type=media,
                    headers={"Content-Disposition": f'inline; filename="{Path(up.filename).name}"', "X-Content-Type-Options": "nosniff"})


# ---- the company's own GSTIN ------------------------------------------------------------
@router.get("/orgs/{org_id}/company-gstin")
def company_gstin(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """The company's GSTIN, and where else one was seen (Zoho's organization, GST returns uploaded here) to offer when it is blank."""
    o = _org(ctx, org_id, "view")
    c = ctx.db.get(Client, o.client_id)
    hints: list[dict] = []
    if not (c.gstin or "").strip() and o.external_org_id:
        from app.zoho import history

        z = history.zoho_for(ctx.db, o.id)
        if z is not None:
            try:  # read only
                for x in z.get("/organizations").get("organizations") or []:
                    if str(x.get("organization_id")) == str(o.external_org_id) and x.get("gst_no"):
                        hints.append({"gstin": str(x["gst_no"]).strip().upper(), "source": "Zoho Books organization profile"})
            except Exception:  # noqa: BLE001 - only a hint
                pass
    if not (c.gstin or "").strip():
        from app.models import ReturnFile

        seen = {r for r in ctx.db.scalars(select(ReturnFile.gstin).where(ReturnFile.org_id == o.id)) if r}
        for g in sorted(seen):
            if g not in {h["gstin"] for h in hints}:
                hints.append({"gstin": g, "source": "GST returns uploaded for this company (check they are its own)"})
    taken = service.other_companies(ctx.db, c.id)
    for h in hints:
        if h["gstin"] in taken:
            h["warning"] = f"{taken[h['gstin']][1]} already has this GSTIN"
    return {"client_id": c.id, "name": c.name, "gstin": c.gstin or None, "unregistered": bool(c.gst_unregistered and not c.gstin),
            "hints": hints, "can_edit": ctx.is_firm_admin}


class GstinIn(BaseModel):
    gstin: str | None = None
    unregistered: bool = False  # not registered under GST: bills are checked by the company's name, and GST is part of the cost


@router.put("/clients/{client_id}/gstin")
def set_company_gstin(client_id: int, body: GstinIn, ctx: Ctx = Depends(current_ctx)):
    """Enter the company's GSTIN (firm admin). Every bill under review is then checked again."""
    from app.bills.extract import gstin_ok

    if not ctx.is_firm_admin:
        raise HTTPException(403, "Only a firm admin can enter the company's GSTIN")
    c = ctx.db.get(Client, client_id)
    if not c:
        raise HTTPException(404, "Client not found")
    g = (body.gstin or "").strip().upper()
    if body.unregistered and not g:
        before = {"gstin": c.gstin, "gst_unregistered": c.gst_unregistered}
        c.gstin, c.gst_unregistered = None, True
        ctx.db.flush()
        n = service.recheck_companies(ctx.db)
        audit(ctx.db, ctx.user, "client.update", "client", c.id, client_id=c.id, before=before,
              after={"gstin": None, "gst_unregistered": True, "bills_rechecked": n})
        return {"client_id": c.id, "gstin": None, "unregistered": True, "rechecked": n}
    if not gstin_ok(g):
        raise HTTPException(400, f"{g or 'That'} is not a valid GSTIN (15 characters, with the check digit)")
    other = service.other_companies(ctx.db, c.id).get(g)
    if other:
        raise HTTPException(400, f"{other[1]} already has GSTIN {g}")
    before = c.gstin
    c.gstin, c.gst_unregistered = g, False
    ctx.db.flush()
    n = service.recheck_companies(ctx.db)
    audit(ctx.db, ctx.user, "client.update", "client", c.id, client_id=c.id, before={"gstin": before}, after={"gstin": g, "bills_rechecked": n})
    return {"client_id": c.id, "gstin": g, "rechecked": n}


# ---- editing --------------------------------------------------------------------------
class LineIn(BaseModel):
    taxable: str
    rate: str | None = None
    description: str | None = None
    hsn: str | None = None
    qty: str | None = None
    unit_rate: str | None = None
    account_id: int | None = None  # none: the bill's account
    discount: str | None = None  # the line's discount in rupees
    itc: str | None = None  # eligible | ineligible_section17 | ineligible_others


ITC = ("eligible", "ineligible_section17", "ineligible_others")


class BillIn(BaseModel):
    vendor_id: int | None = None
    account_id: int | None = None
    paid_through_id: int | None = None
    bill_no: str | None = None
    bill_date: date | None = None
    due_date: date | None = None
    inter_state: bool = False
    lines: list[LineIn] = []
    cess: str = "0"
    adjustment: str = "0"
    total: str | None = None
    notes: str | None = None
    duplicate_ok: bool = False
    tds_tax_id: int | None = None
    reference_no: str | None = None
    discount: str = "0"  # the bill's discount in rupees, or its % when discount_percent is given
    discount_percent: str | None = None
    discount_before_tax: bool = True
    reverse_charge: bool | None = None
    location_id: str | None = None


def _amount(s: str | None, what: str) -> Decimal | None:
    if s in (None, ""):
        return None
    v = to_dec(s)
    if v is None:
        raise HTTPException(400, f"{what} is not a number")
    return v


def _line(l: LineIn) -> dict:
    out = {"taxable": money(_amount(l.taxable, "Taxable value") or Decimal(0)), "rate": l.rate}
    desc = (l.description or "").strip()[:300]
    if desc:
        out["description"] = desc
    if (l.hsn or "").strip():
        out["hsn"] = l.hsn.strip()[:10]
    q, u = _amount(l.qty, "Quantity"), _amount(l.unit_rate, "Rate")
    if q:
        out["qty"] = format(q.normalize(), "f")
    if u:
        out["unit_rate"] = money(u)
    if l.account_id:
        out["account_id"] = l.account_id
    d = _amount(l.discount, "Line discount")
    if d:
        if d < 0 or d >= Decimal(out["taxable"]):
            raise HTTPException(400, "A line's discount must be more than zero and less than its amount")
        out["discount"] = money(d)
    if l.itc and l.itc != "eligible":
        if l.itc not in ITC:
            raise HTTPException(400, "ITC must be eligible, ineligible under section 17(5), or ineligible for other reasons")
        out["itc"] = l.itc
    return out


@router.put("/bills/{bill_id}")
def update_bill(bill_id: int, body: BillIn, ctx: Ctx = Depends(current_ctx)):
    bill, b = _bill(ctx, bill_id, "prepare")
    if bill.status != "draft":
        raise HTTPException(409, "Only draft bills can be changed; reopen it first")
    if body.vendor_id is not None:
        v = ctx.db.get(Vendor, body.vendor_id)
        if not v or v.org_id != b.org_id:
            raise HTTPException(400, "Pick the vendor from this org's vendor list")
    if body.account_id is not None:
        a = ctx.db.get(LedgerAccount, body.account_id)
        if not a or a.org_id != b.org_id:
            raise HTTPException(400, "Pick the account from this org's Chart of Accounts")
    if body.paid_through_id is not None:
        d = ctx.db.get(DepositAccount, body.paid_through_id)
        if not d or d.org_id != b.org_id:
            raise HTTPException(400, "Pick Paid Through from this org's account list")
    for l in body.lines:
        if l.account_id is not None:
            a = ctx.db.get(LedgerAccount, l.account_id)
            if not a or a.org_id != b.org_id:
                raise HTTPException(400, "Pick each line's account from this org's Chart of Accounts")
    if body.tds_tax_id is not None:
        t = ctx.db.get(TdsTax, body.tds_tax_id)
        if not t or t.org_id != b.org_id:
            raise HTTPException(400, "Pick the TDS from this org's Zoho TDS list")
    before = _bill_out(ctx, bill)
    bill.vendor_id, bill.account_id = body.vendor_id, body.account_id
    bill.paid_through_id = None if body.vendor_id else body.paid_through_id
    bill.bill_no = (body.bill_no or "").strip()[:60] or None
    bill.bill_date, bill.due_date, bill.inter_state = body.bill_date, body.due_date, body.inter_state
    bill.lines = [_line(l) for l in body.lines]
    bill.tds_tax_id = body.tds_tax_id if body.vendor_id else None
    bill.cess = _amount(body.cess, "Cess") or Decimal(0)
    bill.adjustment = _amount(body.adjustment, "Round off") or Decimal(0)
    bill.total = _amount(body.total, "Total")
    bill.notes, bill.duplicate_ok = body.notes, body.duplicate_ok
    bill.reference_no = (body.reference_no or "").strip()[:100] or None
    pct = _amount(body.discount_percent, "Discount %")
    if pct is not None and not (0 <= pct < 100):
        raise HTTPException(400, "Discount % must be between 0 and 100")
    bill.discount_percent = pct or None
    bill.discount = Decimal(0) if pct else (_amount(body.discount, "Discount") or Decimal(0))
    if bill.discount < 0:
        raise HTTPException(400, "Type the discount as a positive amount")
    bill.discount_before_tax = body.discount_before_tax
    if bill.discount_percent:  # keep the rupee amount too, for lists and sheets
        sub = service.amounts(bill)["sub_total"]
        bill.discount = service.bill_discount(bill, sub)
        bill.discount_percent = pct
    rc_now = service.reverse_charge(bill)
    if body.reverse_charge is not None and body.reverse_charge != rc_now:
        bill.reverse_charge_set = body.reverse_charge
    locs = {str(x.get("location_id")) for x in (ctx.db.get(Org, b.org_id).locations or []) if x.get("location_id")}
    if body.location_id and body.location_id not in locs:
        raise HTTPException(400, "Pick the branch from this company's Zoho locations (Sync from Zoho)")
    bill.location_id = body.location_id or None
    bill.edited = True
    if bill.vendor_id and bill.account_id is None:  # suggest the head from the vendor's earlier Zoho bills
        from app.zoho import history

        history.fill_for_bills(ctx.db, b.org_id, [bill])
    service.suggest_all(ctx.db, b, only=[bill])  # reasons for the lines as they are now; a saved bill's picks stay
    service.mark_duplicates(ctx.db, b)
    out = _bill_out(ctx, bill)
    audit(ctx.db, ctx.user, "bill.update", "bill", bill.id, client_id=b.client_id, org_id=b.org_id,
          before={k: before[k] for k in BillIn.model_fields if k in before}, after={k: out[k] for k in BillIn.model_fields if k in out})
    service.stats(ctx.db, b)
    return out


def _approve(ctx: Ctx, b: BillBatch, bill: Bill) -> None:
    bill.status, bill.approved_by, bill.approved_at = "approved", ctx.user.id, service.now()
    service.learn(ctx.db, bill)
    audit(ctx.db, ctx.user, "bill.approve", "bill", bill.id, client_id=b.client_id, org_id=b.org_id,
          after={"target": service.target(bill), "vendor_id": bill.vendor_id, "account_id": bill.account_id,
                 "paid_through_id": bill.paid_through_id, "bill_no": bill.bill_no, "total": bill.total})


@router.post("/bills/{bill_id}/approve")
def approve(bill_id: int, ctx: Ctx = Depends(current_ctx)):
    bill, b = _bill(ctx, bill_id, "approve")
    if bill.status != "draft":
        raise HTTPException(409, f"Bill is {bill.status}")
    probs = service.problems(ctx.db, bill)
    if probs:
        raise HTTPException(400, "; ".join(probs))
    _approve(ctx, b, bill)
    # what was learned may help the other drafts from the same supplier
    service.suggest_all(ctx.db, b)
    service.stats(ctx.db, b)
    return _bill_out(ctx, bill)


class MoveIn(BaseModel):
    org_id: int


@router.post("/bills/{bill_id}/move")
def move(bill_id: int, body: MoveIn, ctx: Ctx = Depends(current_ctx)):
    """Move a draft bill made out to another company into that company's org (needs bills:prepare on both)."""
    bill, b = _bill(ctx, bill_id, "prepare")
    if bill.status != "draft":
        raise HTTPException(409, "Only a bill under review can be moved")
    if bill.source == "gstr2b":
        raise HTTPException(409, "A GSTR-2B invoice belongs to the company whose 2B it is")
    o = ctx.db.get(Org, body.org_id)
    if not o or o.id == b.org_id:
        raise HTTPException(400, "Pick another company to move the bill to")
    require(ctx, o.client_id, MOD, "prepare")
    before = {"org_id": b.org_id, "batch_id": b.id}
    dest = service.move_bill(ctx.db, bill, b, o, ctx.user.id)
    audit(ctx.db, ctx.user, "bill.move", "bill", bill.id, client_id=b.client_id, org_id=b.org_id, before=before,
          after={"org_id": o.id, "client_id": o.client_id, "batch_id": dest.id})
    return {"bill": _bill_out(ctx, bill), "batch": _batch_out(ctx, dest)}


@router.post("/bills/{bill_id}/keep-here")
def keep_here(bill_id: int, ctx: Ctx = Depends(current_ctx)):
    """Confirm a bill made out to another GSTIN belongs to this company after all."""
    bill, b = _bill(ctx, bill_id, "prepare")
    cc = (bill.extracted or {}).get("company_check")
    if bill.status != "draft" or not cc:
        raise HTTPException(409, "Nothing to confirm on this bill")
    bill.extracted = {**bill.extracted, "company_check": {**cc, "kept": True}}
    audit(ctx.db, ctx.user, "bill.keep_here", "bill", bill.id, client_id=b.client_id, org_id=b.org_id,
          after={"buyer_gstin": cc.get("buyer_gstin")})
    service.stats(ctx.db, b)
    return _bill_out(ctx, bill)


class NoteIn(BaseModel):
    note: str | None = None


@router.post("/bills/{bill_id}/skip")
def skip(bill_id: int, body: NoteIn | None = None, ctx: Ctx = Depends(current_ctx)):
    bill, b = _bill(ctx, bill_id, "prepare")
    if bill.status == "posted":
        raise HTTPException(409, "Already sent to Zoho; it can no longer change")
    if bill.status not in ("draft", "approved") or bill.export_id:
        raise HTTPException(409, f"Bill is {bill.status}")
    before = bill.status
    bill.status = "skipped"
    if body and body.note:
        bill.notes = body.note
    audit(ctx.db, ctx.user, "bill.skip", "bill", bill.id, client_id=b.client_id, org_id=b.org_id, before={"status": before},
          after={"status": "skipped", "note": bill.notes})
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return _bill_out(ctx, bill)


@router.post("/bills/{bill_id}/reopen")
def reopen(bill_id: int, ctx: Ctx = Depends(current_ctx)):
    bill, b = _bill(ctx, bill_id, "approve")
    if bill.status == "posted":
        raise HTTPException(409, "Already sent to Zoho; it can no longer change")
    if bill.export_id:
        raise HTTPException(409, "Already exported to a Zoho sheet; it can no longer change")
    before = bill.status
    bill.status, bill.approved_by, bill.approved_at = "draft", None, None
    audit(ctx.db, ctx.user, "bill.reopen", "bill", bill.id, client_id=b.client_id, org_id=b.org_id, before={"status": before},
          after={"status": "draft"})
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return _bill_out(ctx, bill)


class BulkIn(BaseModel):
    ids: list[int] = []


DELETABLE = ("draft", "skipped")


def _delete_bill(ctx: Ctx, b: BillBatch, bill: Bill) -> None:
    """A bill still under review (or skipped) and its file. Approved, exported or posted bills stay."""
    for other in ctx.db.scalars(select(Bill).where(Bill.org_id == bill.org_id, Bill.duplicate_of == bill.id)):
        other.duplicate_of = None
    up = ctx.db.get(Upload, bill.upload_id) if bill.upload_id else None
    audit(ctx.db, ctx.user, "bill.delete", "bill", bill.id, client_id=b.client_id, org_id=b.org_id,
          before={"filename": bill.filename, "status": bill.status, "bill_no": bill.bill_no, "total": bill.total,
                  "sha256": up.sha256 if up else None})
    ctx.db.delete(bill)
    ctx.db.flush()
    if up and not ctx.db.scalar(select(Bill.id).where(Bill.upload_id == up.id).limit(1)):
        try:
            storage.path(up.storage_key).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        ctx.db.delete(up)


@router.delete("/bills/{bill_id}")
def delete_bill(bill_id: int, ctx: Ctx = Depends(current_ctx)):
    bill, b = _bill(ctx, bill_id, "prepare")
    if bill.status not in DELETABLE:
        raise HTTPException(409, f"Only bills under review or skipped can be deleted; this one is {bill.status}. Send it back to review first.")
    _delete_bill(ctx, b, bill)
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return {"ok": True}


@router.post("/bill-batches/{bid}/delete")
def delete_bills(bid: int, body: BulkIn, ctx: Ctx = Depends(current_ctx)):
    """Delete the given bills of this batch that are under review or skipped (all such bills if none are given)."""
    b = _batch(ctx, bid, "prepare")
    q = select(Bill).where(Bill.batch_id == b.id, Bill.status.in_(DELETABLE))
    if body.ids:
        q = q.where(Bill.id.in_(body.ids))
    bills = ctx.db.scalars(q).all()
    for bill in bills:
        _delete_bill(ctx, b, bill)
    service.mark_duplicates(ctx.db, b)
    service.stats(ctx.db, b)
    return {"deleted": len(bills)}


@router.delete("/bill-batches/{bid}")
def delete_batch(bid: int, ctx: Ctx = Depends(current_ctx)):
    """The whole batch with its bills and their files, unless a bill in it is already in Zoho (posted): then it is kept."""
    b = _batch(ctx, bid, "prepare")
    if b.status == "running":
        raise HTTPException(409, "The batch is still being read; wait for it to finish")
    bills = ctx.db.scalars(select(Bill).where(Bill.batch_id == b.id)).all()
    posted = [x for x in bills if x.status == "posted"]
    if posted:
        raise HTTPException(409, f"{len(posted)} bill{'s are' if len(posted) > 1 else ' is'} already posted to Zoho, so this batch is kept. "
                                 "Delete the other bills one by one if needed.")
    audit(ctx.db, ctx.user, "bill_batch.delete", "bill_batch", b.id, client_id=b.client_id, org_id=b.org_id,
          before={"name": b.name, "source": b.source, "bills": len(bills),
                  "stats": {k: v for k, v in (b.stats or {}).items() if k in ("bills", "approved", "exported", "total")}})
    for bill in bills:
        _delete_bill(ctx, b, bill)
    ctx.db.delete(b)
    ctx.db.flush()
    return {"ok": True, "deleted": len(bills)}


@router.post("/bill-batches/{bid}/approve-ready")
def approve_ready(bid: int, body: BulkIn, ctx: Ctx = Depends(current_ctx)):
    """Approve the given drafts (or every draft) that have no problems left."""
    b = _batch(ctx, bid, "approve")
    q = select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft").order_by(Bill.id)
    if body.ids:
        q = q.where(Bill.id.in_(body.ids))
    n = left = 0
    for bill in ctx.db.scalars(q).all():
        if service.problems(ctx.db, bill):
            left += 1
            continue
        _approve(ctx, b, bill)
        n += 1
    service.suggest_all(ctx.db, b)
    service.stats(ctx.db, b)
    return {"approved": n, "need_fixing": left}


# ---- export -------------------------------------------------------------------------------
KINDS = ("bills", "expenses", "files")


def _ready(ctx: Ctx, b: BillBatch, kind: str) -> list[Bill]:
    q = select(Bill).where(Bill.batch_id == b.id).order_by(Bill.bill_date, Bill.id)
    if kind == "files":
        return [x for x in ctx.db.scalars(q.where(Bill.status.in_(("approved", "exported")), Bill.files_export_id.is_(None), Bill.upload_id.is_not(None)))]
    return [x for x in ctx.db.scalars(q.where(Bill.status == "approved", Bill.export_id.is_(None)))
            if service.target(x) == ("bill" if kind == "bills" else "expense")]


def _rows(ctx: Ctx, b: BillBatch, kind: str, bills: list[Bill]) -> list[dict]:
    accounts = {a.id: a for a in ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == b.org_id))}
    if kind == "bills":
        vendors = {v.id: v for v in ctx.db.scalars(select(Vendor).where(Vendor.org_id == b.org_id))}
        tds = {t.id: t for t in ctx.db.scalars(select(TdsTax).where(TdsTax.org_id == b.org_id))}
        locs = {str(x["location_id"]): x.get("name") or "" for x in (ctx.db.get(Org, b.org_id).locations or []) if x.get("location_id")}
        return zb.bill_rows(bills, vendors, accounts, tds=tds, gst_cost=bool(bills) and service.gst_cost(ctx.db, bills[0]), locations=locs)
    paid = {d.id: d for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == b.org_id))}
    return zb.expense_rows(bills, accounts, paid, gst_cost=bool(bills) and service.gst_cost(ctx.db, bills[0]))


@router.get("/bill-batches/{bid}/export-preview")
def export_preview(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid)
    out = {}
    for k in ("bills", "expenses"):
        bills = _ready(ctx, b, k)
        out[k] = {"title": zb.TITLES[k], "columns": zb.COLUMNS[k], "rows": _rows(ctx, b, k, bills), "count": len(bills),
                  "total": money(sum((x.total or Decimal(0)) for x in bills))}
    files = _ready(ctx, b, "files")
    out["files"] = {"title": zb.TITLES["files"], "count": len(files), "total": money(sum((x.total or Decimal(0)) for x in files)),
                    "rows": [], "columns": []}
    return {"sheets": out}


class ExportIn(BaseModel):
    kind: str
    format: str = "xlsx"


@router.post("/bill-batches/{bid}/export")
def export(bid: int, body: ExportIn, ctx: Ctx = Depends(current_ctx)):
    """A Zoho import sheet (bills or expenses) or the zip of files to attach. Exported bills are frozen."""
    b = _batch(ctx, bid, "post")
    if body.kind not in KINDS or (body.kind != "files" and body.format not in ("xlsx", "csv")):
        raise HTTPException(400, "Unknown sheet or format")
    bills = _ready(ctx, b, body.kind)
    if not bills:
        raise HTTPException(400, "Nothing to export here yet")
    total = sum((x.total or Decimal(0)) for x in bills)
    if body.kind == "files":
        vendors = {v.id: v.name for v in ctx.db.scalars(select(Vendor).where(Vendor.org_id == b.org_id))}
        paid = {d.id: d.name for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == b.org_id))}
        entries = []
        for x in bills:
            up = ctx.db.get(Upload, x.upload_id)
            kind = "Bill" if x.vendor_id else "Expense"
            entries.append((x, kind, vendors.get(x.vendor_id) if x.vendor_id else paid.get(x.paid_through_id, ""), up.storage_key))
        data = zb.files_zip(entries, lambda k: storage.path(k).read_bytes())
        fmt, rows = "zip", len(bills)
    else:
        r = _rows(ctx, b, body.kind, bills)
        data = zb.to_xlsx(body.kind, r) if body.format == "xlsx" else zb.to_csv(body.kind, r)
        fmt, rows = body.format, len(r)
    key, sha = storage.save(b.firm_id, f"zoho_{body.kind}.{fmt}", data)
    e = BillExport(firm_id=b.firm_id, client_id=b.client_id, batch_id=b.id, kind=body.kind, format=fmt, storage_key=key, rows=rows,
                   total=total, created_by=ctx.user.id)
    ctx.db.add(e)
    ctx.db.flush()
    for x in bills:
        if body.kind == "files":
            x.files_export_id = e.id
        else:
            x.export_id, x.status = e.id, "exported"
    audit(ctx.db, ctx.user, "bills.export", "bill_export", e.id, client_id=b.client_id, org_id=b.org_id,
          after={"kind": body.kind, "rows": rows, "total": total, "bills": [x.id for x in bills], "sha256": sha})
    service.stats(ctx.db, b)
    return {"id": e.id, "rows": rows, "count": len(bills), "total": money(total)}


@router.get("/bill-batches/{bid}/exports")
def list_exports(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = _batch(ctx, bid)
    return [{"id": e.id, "kind": e.kind, "title": zb.TITLES[e.kind], "format": e.format, "rows": e.rows, "total": str(e.total),
             "created_at": e.created_at.isoformat()}
            for e in ctx.db.scalars(select(BillExport).where(BillExport.batch_id == b.id).order_by(BillExport.id.desc()))]


@router.get("/bill-exports/{eid}/download")
def download(eid: int, ctx: Ctx = Depends(current_ctx)):
    e = ctx.db.get(BillExport, eid)
    if not e:
        raise HTTPException(404, "Export not found")
    b = _batch(ctx, e.batch_id)
    audit(ctx.db, ctx.user, "bills.export_download", "bill_export", e.id, client_id=b.client_id)
    media = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "csv": "text/csv", "zip": "application/zip"}[e.format]
    return Response(storage.path(e.storage_key).read_bytes(), media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="zoho_{e.kind}_{b.id}_{e.id}.{e.format}"'})
