"""Marketplace (ECO) sales reports: check the files, say what unknown rows mean, map a changed layout, then read a batch."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from fastapi import Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from app.api.sales import MOD, _new_job, _start, router
from app.core.audit import audit
from app.core.config import get_settings
from app.core.deps import Ctx, current_ctx, require
from app.core.storage import scan_for_viruses, storage
from app.ingest.parser import _hkey, read_sheets
from app.models import Org, SalesBatch, SourceProfile, Upload
from app.sales import marketplace as mp

REPORTS = (".csv", ".xlsx", ".xlsm", ".txt")


def _upload(ctx: Ctx, client_id: int, upload_id: int) -> Upload:
    u = ctx.db.get(Upload, upload_id)
    if not u or u.client_id != client_id:
        raise HTTPException(404, "File not found")
    return u


@router.get("/clients/{client_id}/eco-settings")
def get_settings_(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    return {**mp.settings(ctx.db, client_id), "choices": mp.B2C_CHOICES, "fields": {k: v[0] for k, v in mp.FIELDS.items()},
            "builtin": [{"key": b["key"], "eco": b["eco"], "name": b["name"]} for b in mp.BUILTIN]}


class SettingsIn(BaseModel):
    b2c: str


@router.put("/clients/{client_id}/eco-settings")
def put_settings(client_id: int, body: SettingsIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    if body.b2c not in mp.B2C_CHOICES:
        raise HTTPException(400, "Pick one of the B2C customer choices")
    before = mp.settings(ctx.db, client_id)
    out = mp.save_settings(ctx.db, ctx.user.firm_id, client_id, b2c=body.b2c)
    audit(ctx.db, ctx.user, "eco.settings", "client", client_id, client_id=client_id, before=before, after=out)
    return out


@router.post("/clients/{client_id}/eco-files")
async def check_files(client_id: int, files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """Save the reports and say, per file, which layout reads it and what it would give. Nothing is booked yet."""
    require(ctx, client_id, MOD, "prepare")
    limit = get_settings().max_upload_mb * 1024 * 1024
    out = []
    for f in files:
        data = await f.read()
        fname = Path(f.filename or "report.csv").name
        if fname.startswith("."):
            continue
        if Path(fname).suffix.lower() not in REPORTS:
            out.append({"filename": fname, "fits": False, "message": "Upload the marketplace's report as CSV or Excel (.xlsx)"})
            continue
        if len(data) > limit:
            raise HTTPException(413, f"{fname} is larger than {get_settings().max_upload_mb} MB")
        key, sha = storage.save(ctx.user.firm_id or 0, fname, data)
        u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=fname, storage_key=key, sha256=sha, size=len(data),
                   scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
        ctx.db.add(u)
        ctx.db.flush()
        try:
            res = mp.check_file(ctx.db, client_id, storage.path(key))
        except Exception:  # noqa: BLE001 - a damaged file
            res = {"fits": False, "message": "This file could not be read. Download the report again from the marketplace."}
        out.append({"upload_id": u.id, "filename": fname, **res})
    return out


@router.post("/clients/{client_id}/eco-files/{upload_id}/check")
def recheck(client_id: int, upload_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    u = _upload(ctx, client_id, upload_id)
    return {"upload_id": u.id, "filename": u.filename, **mp.check_file(ctx.db, client_id, storage.path(u.storage_key))}


@router.get("/clients/{client_id}/eco-files/{upload_id}/columns")
def columns(client_id: int, upload_id: int, ctx: Ctx = Depends(current_ctx)):
    """Each sheet's header row (the row with most filled cells among the first 30) and a few rows under it."""
    require(ctx, client_id, MOD, "prepare")
    u = _upload(ctx, client_id, upload_id)
    sheets = []
    for name, rows in read_sheets(storage.path(u.storage_key)):
        if not rows:
            continue
        hi = max(range(min(30, len(rows))), key=lambda i: sum(1 for c in rows[i] if c not in (None, "")))
        head = [str(c).strip() if c not in (None, "") else "" for c in rows[hi]]
        if sum(1 for c in head if c) < 3:
            continue
        body = rows[hi + 1:]
        sample = [[("" if c is None else str(c))[:40] for c in r] for r in body[:5]]
        values: dict[str, list[str]] = {}  # a column with few distinct words: what an event / document type column holds
        for j, col in enumerate(head):
            seen: list[str] = []
            for r in body[:5000]:
                v = str(r[j]).strip() if j < len(r) and r[j] not in (None, "") else ""
                if v and v not in seen:
                    seen.append(v)
                    if len(seen) > 12:
                        break
            if col and 0 < len(seen) <= 12 and not all(re.fullmatch(r"-?[\d.,]+", v) for v in seen):
                values[col] = seen
        sheets.append({"sheet": name, "header_row": hi + 1, "columns": head, "sample": sample, "rows": len(body), "values": values})
    return {"filename": u.filename, "sheets": sheets}


class TabIn(BaseModel):
    sheet: str | None = None
    name: str
    columns: dict[str, list[str]]
    events: dict[str, str] = {}  # event word -> sale | return | ignore
    all_are: str = "sale"  # when the tab has no event column


class LayoutIn(BaseModel):
    name: str
    eco: str
    tabs: list[TabIn]
    upload_id: int | None = None
    profile_id: int | None = None
    base_key: str | None = None  # a built-in layout this one was copied from


def _config(body: LayoutIn) -> dict:
    eco = body.eco.strip()
    if not eco:
        raise HTTPException(400, "Name the marketplace (e.g. Amazon, Meesho)")
    tabs = []
    for t in body.tabs:
        cols = {f: [c for c in v if c] for f, v in t.columns.items() if f in mp.FIELDS and any(v)}
        if not cols.get("taxable") and not cols.get("total"):
            raise HTTPException(400, f"{t.name}: pick the taxable value column (or the invoice amount column)")
        if "event" in cols and not t.events:
            raise HTTPException(400, f"{t.name}: say which values of {cols['event'][0]} are sales, returns, or not to be booked")
        if not cols.get("doc_no") and not cols.get("cn_no"):
            raise HTTPException(400, f"{t.name}: pick the invoice number column (or the credit note number column)")
        if any(e not in mp.EVENTS for e in t.events.values()) or t.all_are not in ("sale", "return"):
            raise HTTPException(400, "Each row type is a sale, a return or not booked")
        events = {ev: [w for w, e in t.events.items() if e == ev] for ev in mp.EVENTS}
        required = [f for f in ("doc_no", "cn_no", "event", "taxable", "total") if f in cols][:3]
        tab = {"name": t.name, "sheet": t.sheet, "required": required, "columns": cols, "events": events,
               "return_no": "cn_no" if cols.get("cn_no") else "doc_no",
               "original": "doc_no" if cols.get("cn_no") and cols.get("doc_no") else ("item_id" if cols.get("item_id") else "order_id")}
        if "event" not in cols:
            tab["event"] = t.all_are
        tabs.append(tab)
    if not tabs:
        raise HTTPException(400, "Map at least one sheet")
    return {"eco": eco, "tabs": tabs}


@router.post("/clients/{client_id}/eco-layouts/preview")
def preview(client_id: int, body: LayoutIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    if not body.upload_id:
        raise HTTPException(400, "Pick the file to try the layout on")
    u = _upload(ctx, client_id, body.upload_id)
    cfg = _config(body)
    r = mp.read_with(storage.path(u.storage_key), {**cfg, "name": body.name, "key": "preview"})
    s = mp.summary(r)
    docs = mp.documents(r, cfg["eco"])
    return {**s, "invoices": sum(1 for d in docs if d.doc_type == "invoice"), "credit_notes": sum(1 for d in docs if d.doc_type == "credit_note"),
            "sample": [{"type": d.doc_type, "number": d.number, "date": d.date.isoformat() if d.date else None, "state": d.state,
                        "taxable": str(sum(d.by_rate.values())), "tax": str(d.tax), "total": str(d.total),
                        "rates": [str(k) if k is not None else None for k in d.by_rate], "original": d.original} for d in docs[:8]]}


@router.post("/clients/{client_id}/eco-layouts")
def save_layout(client_id: int, body: LayoutIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    cfg = _config(body)
    name = body.name.strip()[:200] or f"{cfg['eco']} report"
    if body.profile_id:
        p = ctx.db.get(SourceProfile, body.profile_id)
        if not p or p.client_id != client_id or p.kind != mp.LAYOUT_KIND:
            raise HTTPException(404, "Layout not found")
        before = {"name": p.name, "config": p.config}
    else:
        key = f"eco_{_hkey(name)[:60]}"
        p = ctx.db.scalar(select(SourceProfile).where(SourceProfile.client_id == client_id, SourceProfile.kind == mp.LAYOUT_KIND,
                                                      SourceProfile.key == key))
        before = {"name": p.name, "config": p.config} if p else None
        if p is None:
            p = SourceProfile(firm_id=ctx.user.firm_id, client_id=client_id, key=key, name=name, kind=mp.LAYOUT_KIND, config={})
            ctx.db.add(p)
    p.name, p.config = name, {**cfg, "base": body.base_key}
    ctx.db.flush()
    audit(ctx.db, ctx.user, "eco.layout_save", "source_profile", p.id, client_id=client_id, before=before, after={"name": p.name, "config": p.config})
    return {"profile_id": p.id, "key": p.key, "name": p.name}


class EventsIn(BaseModel):
    layout_key: str
    words: dict[str, str]  # unknown word -> sale | return | ignore


@router.post("/clients/{client_id}/eco-layouts/events")
def set_events(client_id: int, body: EventsIn, ctx: Ctx = Depends(current_ctx)):
    """Say what an unknown row type means (e.g. Flipkart's 'Return Cancellation'). A built-in layout gets a copy saved for this client."""
    require(ctx, client_id, MOD, "prepare")
    if any(v not in mp.EVENTS for v in body.words.values()) or not body.words:
        raise HTTPException(400, "Each row type is a sale, a return or not booked")
    own = next((p for p in mp.client_layouts(ctx.db, client_id) if p.key == body.layout_key), None)
    if own is None:
        base = next((b for b in mp.BUILTIN if b["key"] == body.layout_key), None)
        if base is None:
            raise HTTPException(404, "Layout not found")
        own = SourceProfile(firm_id=ctx.user.firm_id, client_id=client_id, key=f"{base['key']}_own", name=f"{base['name']} (your copy)",
                            kind=mp.LAYOUT_KIND, config={k: v for k, v in base.items() if k not in ("key", "name")} | {"base": base["key"]})
        ctx.db.add(own)
    before = own.config
    cfg = {**own.config, "tabs": [dict(t) for t in own.config.get("tabs", [])]}
    for t in cfg["tabs"]:
        if not (t.get("columns") or {}).get("event"):
            continue
        ev = {k: list(v) for k, v in (t.get("events") or {}).items()}
        for w, e in body.words.items():
            for lst in ev.values():
                if w in lst:
                    lst.remove(w)
            ev.setdefault(e, []).append(w)
        t["events"] = ev
    own.config = cfg
    ctx.db.flush()
    audit(ctx.db, ctx.user, "eco.layout_events", "source_profile", own.id, client_id=client_id, before=before, after=own.config)
    return {"profile_id": own.id, "key": own.key}


@router.get("/clients/{client_id}/eco-layouts")
def list_layouts(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    return [{"profile_id": p.id, "key": p.key, "name": p.name, "eco": p.config.get("eco"), "config": p.config}
            for p in mp.client_layouts(ctx.db, client_id)] + [
        {"profile_id": None, "key": b["key"], "name": b["name"], "eco": b["eco"], "builtin": True, "config": b} for b in mp.BUILTIN]


class EcoBatchIn(BaseModel):
    org_id: int
    name: str = ""
    upload_ids: list[int]
    b2c: str | None = None


@router.post("/clients/{client_id}/sales-batches/eco")
def create_eco_batch(client_id: int, body: EcoBatchIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    if not body.upload_ids:
        raise HTTPException(400, "Add the marketplace reports first")
    ups = [_upload(ctx, client_id, i) for i in dict.fromkeys(body.upload_ids)]
    not_read = [u.filename for u in ups if not mp.check_file(ctx.db, client_id, storage.path(u.storage_key)).get("fits")]
    if not_read:
        raise HTTPException(400, "No layout reads " + ", ".join(not_read) + " yet. Map its columns first, or leave it out.")
    if body.b2c:
        if body.b2c not in mp.B2C_CHOICES:
            raise HTTPException(400, "Pick one of the B2C customer choices")
        if body.b2c != mp.settings(ctx.db, client_id)["b2c"]:
            mp.save_settings(ctx.db, ctx.user.firm_id, client_id, b2c=body.b2c)
    choice = mp.settings(ctx.db, client_id)["b2c"]
    job = _new_job(ctx, client_id)
    b = SalesBatch(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, name=body.name.strip() or f"Marketplace sales {date.today():%d %b %Y}",
                   status="running", source="eco", job_id=job.id, created_by=ctx.user.id,
                   stats={"files": [{"upload_id": u.id, "filename": u.filename} for u in ups], "b2c": choice})
    ctx.db.add(b)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "sales.create", "sales_batch", b.id, client_id=client_id, org_id=org.id,
          after={"name": b.name, "source": "eco", "files": [u.filename for u in ups], "sha256": [u.sha256 for u in ups], "b2c": choice})
    return _start(ctx, b, job)
