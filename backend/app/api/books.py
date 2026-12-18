"""Audit › GST › Books files: Zoho module exports (or registers) uploaded in place of reading Zoho through the API.

Upload is check + confirm, as for GST returns: the files are read and the user sees what each holds, which period it stands for,
what it replaces and what it can't show, then keeps the ones ticked.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from app.api.audit import MOD, _org
from app.audit import registers as reg
from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, require
from app.ingest.parser import ProfileError
from app.models import BooksFile, Org, Upload

router = APIRouter(prefix="/api", tags=["audit"])
EXT = {".xlsx", ".xlsm", ".csv"}
MAX_FILES = 60


def _out(f: BooksFile) -> dict:
    d = f.data or {}
    return {"id": f.id, "kind": f.kind, "label": reg.LABEL.get(f.kind, f.kind), "filename": f.filename,
            "date_from": f.date_from.isoformat() if f.date_from else None, "date_to": f.date_to.isoformat() if f.date_to else None,
            "count": f.count, "lines": bool(d.get("lines")), "gaps": [reg.GAP_NOTES[g] for g in d.get("gaps") or [] if g in reg.GAP_NOTES],
            "skipped": d.get("skipped") or {}, "warnings": f.warnings or [], "created_at": f.created_at.isoformat()}


def _read(key: str, name: str) -> dict:
    from app.core.storage import storage

    return reg.read_register(storage.path(key), name)


def _keep(ctx: Ctx, client_id: int, org: Org, u: Upload, r: dict) -> BooksFile:
    items = r.get("docs") if r["kind"] in reg.DOC_KINDS else r.get("payments")
    data = {k: r.get(k) for k in ("docs", "payments", "columns", "gaps", "skipped", "lines", "period_from", "period_to") if r.get(k) is not None}
    f = BooksFile(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, kind=r["kind"], filename=u.filename[:255], upload_id=u.id,
                  date_from=date.fromisoformat(r["date_from"]) if r.get("date_from") else None,
                  date_to=date.fromisoformat(r["date_to"]) if r.get("date_to") else None,
                  count=len(items or []), data=data, warnings=r.get("warnings") or [], uploaded_by=ctx.user.id)
    ctx.db.add(f)
    ctx.db.flush()
    return f


def _client_org(ctx: Ctx, client_id: int, org_id: int) -> Org:
    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    return org


@router.post("/clients/{client_id}/books-files/check")
async def check_files(client_id: int, org_id: int = Form(...), files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """Read the files sent and say what each holds, without keeping them: the user confirms (books-files/confirm)."""
    from app.core.config import get_settings as app_settings
    from app.core.storage import scan_for_viruses, storage

    org = _client_org(ctx, client_id, org_id)
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"At most {MAX_FILES} files at a time")
    limit = app_settings().max_upload_mb * 1024 * 1024
    on_file = list(ctx.db.scalars(select(BooksFile).where(BooksFile.org_id == org.id).order_by(BooksFile.id)))
    shas = set(ctx.db.scalars(select(Upload.sha256).where(Upload.id.in_([f.upload_id for f in on_file if f.upload_id] or [0]))))
    items, skipped = [], []
    for up in files:
        data = await up.read()
        name = Path(up.filename or "file").name
        if len(data) > limit:
            skipped.append({"filename": name, "reason": f"larger than {app_settings().max_upload_mb} MB"})
            continue
        if Path(name).suffix.lower() not in EXT or name.startswith("."):
            skipped.append({"filename": name, "reason": "not an Excel (.xlsx) or CSV file. In Zoho, pick XLSX as the export format"})
            continue
        key, sha = storage.save(ctx.user.firm_id or 0, name, data)
        try:
            r = _read(key, name)
        except ProfileError as e:
            skipped.append({"filename": name, "reason": str(e)})
            continue
        except Exception:  # noqa: BLE001 - a damaged or renamed file
            skipped.append({"filename": name, "reason": "couldn't be read; export it from Zoho again"})
            continue
        u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=name, storage_key=key, sha256=sha, size=len(data),
                   scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
        ctx.db.add(u)
        ctx.db.flush()
        n = len(r.get("docs") or r.get("payments") or [])
        issues = [{"level": "warn", "text": w} for w in r.get("warnings") or []]
        if not n:
            issues.append({"level": "warn", "text": "Nothing in it to use (no dated rows)."})
        for g in r.get("gaps") or []:
            if g != "payments" and g in reg.GAP_NOTES:
                issues.append({"level": "info", "text": reg.GAP_NOTES[g]})
        if r.get("date_from"):
            old = [f for f in on_file if f.kind == r["kind"] and f.date_from and f.date_to
                   and f.date_from.isoformat() <= r["date_to"] and f.date_to.isoformat() >= r["date_from"]]
            for f in old:
                issues.append({"level": "warn", "text": f"Replaces what {f.filename} (uploaded {f.created_at:%d-%b-%Y}) had for "
                                                        f"{max(f.date_from.isoformat(), r['date_from'])} to {min(f.date_to.isoformat(), r['date_to'])}."})
        for q in items:
            if q["kind"] == r["kind"] and q["date_from"] and r.get("date_from") and q["date_from"] <= r["date_to"] and q["date_to"] >= r["date_from"]:
                issues.append({"level": "warn", "text": f"Overlaps {q['filename']} in this upload; the one lower in the list wins where they overlap."})
        if sha in shas:
            issues.append({"level": "info", "text": "Already on file: the same file was uploaded before."})
        items.append({"upload_id": u.id, "filename": name, "kind": r["kind"], "label": r["label"], "count": n, "lines": bool(r.get("lines")),
                      "date_from": r.get("date_from"), "date_to": r.get("date_to"), "issues": issues,
                      "take": bool(n) and not any(i["text"].startswith("Already on file") for i in issues)})
    return {"items": items, "skipped": skipped}


class ConfirmIn(BaseModel):
    org_id: int
    upload_ids: list[int]


@router.post("/clients/{client_id}/books-files/confirm")
def confirm_files(client_id: int, body: ConfirmIn, ctx: Ctx = Depends(current_ctx)):
    """Keep the files the user ticked, in the order given (where two overlap, the later one wins)."""
    org = _client_org(ctx, client_id, body.org_id)
    added, skipped = [], []
    for uid in body.upload_ids:
        u = ctx.db.get(Upload, uid)
        if not u or u.client_id != client_id:
            raise HTTPException(400, "That upload is not this client's")
        if ctx.db.scalar(select(BooksFile.id).where(BooksFile.upload_id == u.id)):
            skipped.append({"filename": u.filename, "reason": "already kept"})
            continue
        try:
            r = _read(u.storage_key, u.filename)
        except Exception:  # noqa: BLE001
            skipped.append({"filename": u.filename, "reason": "couldn't be read"})
            continue
        added.append(_keep(ctx, client_id, org, u, r))
    audit(ctx.db, ctx.user, "audit.books_upload", "org", org.id, client_id=client_id, org_id=org.id,
          after={"added": [{"file": f.filename, "kind": f.kind, "from": f.date_from, "to": f.date_to, "count": f.count} for f in added],
                 "skipped": skipped})
    return {"added": [_out(f) for f in added], "skipped": skipped}


@router.get("/orgs/{org_id}/books-files")
def list_files(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """The org's books files, and for each kind the periods they cover together."""
    o = _org(ctx, org_id, "view")
    fs = list(ctx.db.scalars(select(BooksFile).where(BooksFile.org_id == o.id).order_by(BooksFile.id)))
    plain = [{"kind": f.kind, "date_from": f.date_from.isoformat() if f.date_from else None,
              "date_to": f.date_to.isoformat() if f.date_to else None} for f in fs]
    from app.zoho.connection import conn_for

    return {"files": [_out(f) for f in fs], "zoho_linked": bool(conn_for(ctx.db, o.id)),
            "covered": {k: [{"from": a, "to": b} for a, b in reg.covered(plain, k)] for k in reg.KINDS}}


@router.delete("/books-files/{fid}")
def delete_file(fid: int, ctx: Ctx = Depends(current_ctx)):
    f = ctx.db.get(BooksFile, fid)
    if not f:
        raise HTTPException(404, "File not found")
    require(ctx, f.client_id, MOD, "prepare")
    audit(ctx.db, ctx.user, "audit.books_delete", "org", f.org_id, client_id=f.client_id, org_id=f.org_id,
          before={"file": f.filename, "kind": f.kind, "from": f.date_from, "to": f.date_to})
    ctx.db.delete(f)
    return {"ok": True}


@router.post("/orgs/{org_id}/books-files/read-again")
def read_again(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """Read every kept books file again from its stored upload (after a fix in reading), without uploading it again."""
    o = _org(ctx, org_id, "prepare")
    done, failed = 0, []
    for f in ctx.db.scalars(select(BooksFile).where(BooksFile.org_id == o.id).order_by(BooksFile.id)).all():
        u = ctx.db.get(Upload, f.upload_id) if f.upload_id else None
        if not u:
            failed.append({"filename": f.filename, "reason": "The uploaded file isn't kept: upload it again"})
            continue
        try:
            r = _read(u.storage_key, u.filename)
        except (reg.RegisterError, ProfileError, ValueError) as e:
            failed.append({"filename": f.filename, "reason": str(e)})
            continue
        items = r.get("docs") if r["kind"] in reg.DOC_KINDS else r.get("payments")
        f.kind = r["kind"]
        f.data = {k: r.get(k) for k in ("docs", "payments", "columns", "gaps", "skipped", "lines", "period_from", "period_to")
                  if r.get(k) is not None}
        f.date_from = date.fromisoformat(r["date_from"]) if r.get("date_from") else None
        f.date_to = date.fromisoformat(r["date_to"]) if r.get("date_to") else None
        f.count, f.warnings = len(items or []), r.get("warnings") or []
        done += 1
    audit(ctx.db, ctx.user, "books_files.read_again", "org", o.id, client_id=o.client_id, org_id=o.id,
          after={"read": done, "failed": len(failed)})
    return {"read": done, "failed": failed}
