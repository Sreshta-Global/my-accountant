"""Uploads, source profiles (column mapping) and rule sets."""

import io
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import or_, select

from app.core.audit import audit
from app.core.config import get_settings
from app.core.deps import Ctx, current_ctx, require, require_any
from app.core.storage import scan_for_viruses, storage
from app.ingest.parser import FIELDS, ProfileError, list_columns, parse_file
from app.models import RuleSet, SourceProfile, Upload

router = APIRouter(prefix="/api", tags=["files"])
ALLOWED = {".xlsx", ".xlsm", ".csv", ".txt"}
PROFILE_KINDS = ("ledger", "statement", "zoho_invoices", "bank", "zoho_bills")


def _upload_out(u: Upload) -> dict:
    return {"id": u.id, "filename": u.filename, "size": u.size, "created_at": u.created_at.isoformat(), "scan_status": u.scan_status}


@router.post("/clients/{client_id}/uploads")
async def upload(client_id: int, files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """Accepts several files at once, and .zip archives (each spreadsheet inside becomes an upload)."""
    require_any(ctx, client_id, "prepare")
    limit = get_settings().max_upload_mb * 1024 * 1024
    out = []
    for f in files:
        data = await f.read()
        if len(data) > limit:
            raise HTTPException(413, f"{f.filename} is larger than {get_settings().max_upload_mb} MB")
        items: list[tuple[str, bytes]] = []
        if Path(f.filename or "").suffix.lower() == ".zip":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    name = Path(info.filename).name
                    if not info.is_dir() and Path(name).suffix.lower() in ALLOWED and not name.startswith("."):
                        items.append((name, z.read(info)))
        else:
            items.append((Path(f.filename or "file").name, data))
        for name, blob in items:
            if Path(name).suffix.lower() not in ALLOWED:
                raise HTTPException(400, f"{name}: only .xlsx and .csv files are accepted")
            key, sha = storage.save(ctx.user.firm_id or 0, name, blob)
            u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=name, storage_key=key, sha256=sha,
                       size=len(blob), scan_status=scan_for_viruses(blob), uploaded_by=ctx.user.id)
            ctx.db.add(u)
            ctx.db.flush()
            audit(ctx.db, ctx.user, "upload.create", "upload", u.id, client_id=client_id, after={"filename": name, "sha256": sha, "size": len(blob)})
            out.append(_upload_out(u))
    return out


@router.get("/clients/{client_id}/uploads")
def list_uploads(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require_any(ctx, client_id, "view")
    us = ctx.db.scalars(select(Upload).where(Upload.client_id == client_id).order_by(Upload.id.desc()).limit(100))
    return [_upload_out(u) for u in us]


@router.get("/uploads/{upload_id}/columns")
def upload_columns(upload_id: int, sheet: str | None = None, ctx: Ctx = Depends(current_ctx)):
    """For the profile builder: detected header row and a preview of the first rows."""
    u = ctx.db.get(Upload, upload_id)
    if not u:
        raise HTTPException(404, "Upload not found")
    require_any(ctx, u.client_id, "view")
    try:
        idx, header, preview = list_columns(storage.path(u.storage_key), sheet)
    except (ProfileError, KeyError) as e:
        raise HTTPException(400, str(e)) from e
    return {"header_row": idx + 1, "columns": header, "preview": [[_cell(c) for c in r] for r in preview], "fields": FIELDS}


def _cell(c):
    return c.isoformat() if hasattr(c, "isoformat") else c


# ---- source profiles --------------------------------------------------------
def _visible_profiles(ctx: Ctx, client_id: int | None):
    """Built-ins, the firm's own firm-wide profiles, and (if given) that client's own."""
    q = select(SourceProfile).where(or_(SourceProfile.firm_id.is_(None), SourceProfile.firm_id == ctx.user.firm_id))
    if client_id is not None:
        require_any(ctx, client_id, "view")
        return q.where(or_(SourceProfile.client_id.is_(None), SourceProfile.client_id == client_id))
    return q.where(SourceProfile.client_id.is_(None))


@router.get("/profiles")
def list_profiles(client_id: int | None = None, ctx: Ctx = Depends(current_ctx)):
    return [
        {"id": p.id, "key": p.key, "name": p.name, "kind": p.kind, "config": p.config, "builtin": p.firm_id is None, "client_id": p.client_id}
        for p in ctx.db.scalars(_visible_profiles(ctx, client_id).order_by(SourceProfile.client_id.nulls_last(), SourceProfile.id))
    ]


class ProfileIn(BaseModel):
    name: str
    kind: str
    config: dict
    client_id: int | None = None


@router.post("/profiles")
def create_profile(body: ProfileIn, ctx: Ctx = Depends(current_ctx)):
    if body.kind not in PROFILE_KINDS:
        raise HTTPException(400, "kind must be one of " + ", ".join(PROFILE_KINDS))
    if body.client_id:
        require_any(ctx, body.client_id, "prepare")
    elif not ctx.is_firm_admin:
        raise HTTPException(403, "Only firm admins can create firm-wide profiles")
    p = SourceProfile(firm_id=ctx.user.firm_id, client_id=body.client_id, key=body.name.lower().replace(" ", "_")[:80],
                      name=body.name, kind=body.kind, config=body.config)
    ctx.db.add(p)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "profile.create", "source_profile", p.id, client_id=body.client_id, after=body.model_dump())
    return {"id": p.id}


@router.put("/profiles/{profile_id}")
def update_profile(profile_id: int, body: ProfileIn, ctx: Ctx = Depends(current_ctx)):
    p = ctx.db.get(SourceProfile, profile_id)
    if not p or p.firm_id is None:
        raise HTTPException(404 if not p else 400, "Built-in profiles cannot be edited; save a copy instead")
    if p.client_id:
        require_any(ctx, p.client_id, "prepare")
    elif not ctx.is_firm_admin:
        raise HTTPException(403, "Only firm admins can edit firm-wide profiles")
    before = {"name": p.name, "kind": p.kind, "config": p.config}
    p.name, p.kind, p.config = body.name, body.kind, body.config
    audit(ctx.db, ctx.user, "profile.update", "source_profile", p.id, client_id=p.client_id, before=before, after=body.model_dump())
    return {"ok": True}


class TestParseIn(BaseModel):
    upload_id: int
    config: dict


@router.post("/profiles/test")
def test_profile(body: TestParseIn, ctx: Ctx = Depends(current_ctx)):
    u = ctx.db.get(Upload, body.upload_id)
    if not u:
        raise HTTPException(404, "Upload not found")
    require_any(ctx, u.client_id, "view")
    try:
        rows = parse_file(storage.path(u.storage_key), body.config)
    except (ProfileError, KeyError) as e:
        raise HTTPException(400, str(e)) from e
    return {
        "count": len(rows),
        "total": str(sum((r.amount for r in rows), 0)),
        "sample": [
            {"row": r.row_no, "date": r.date.isoformat() if r.date else None, "amount": str(r.amount), "reference": r.reference,
             "counterparty": r.counterparty, "mode": r.mode, "balance": str(r.balance) if r.balance is not None else None, "status": r.status}
            for r in rows[:15]
        ],
    }


# ---- rule sets ---------------------------------------------------------------
@router.get("/rulesets")
def list_rulesets(client_id: int | None = None, ctx: Ctx = Depends(current_ctx)):
    q = select(RuleSet).where(or_(RuleSet.firm_id.is_(None), RuleSet.firm_id == ctx.user.firm_id))
    if client_id is not None:
        require_any(ctx, client_id, "view")
        q = q.where(or_(RuleSet.client_id.is_(None), RuleSet.client_id == client_id))
    else:
        q = q.where(RuleSet.client_id.is_(None))
    q = q.order_by(RuleSet.client_id.nulls_last(), RuleSet.id)
    return [{"id": r.id, "key": r.key, "name": r.name, "config": r.config, "builtin": r.firm_id is None, "client_id": r.client_id}
            for r in ctx.db.scalars(q)]


class RuleSetIn(BaseModel):
    name: str
    config: dict
    client_id: int | None = None


@router.post("/rulesets")
def create_ruleset(body: RuleSetIn, ctx: Ctx = Depends(current_ctx)):
    if body.client_id:
        require_any(ctx, body.client_id, "prepare")
    elif not ctx.is_firm_admin:
        raise HTTPException(403, "Only firm admins can create firm-wide rule sets")
    r = RuleSet(firm_id=ctx.user.firm_id, client_id=body.client_id, key=body.name.lower().replace(" ", "_")[:80], name=body.name, config=body.config)
    ctx.db.add(r)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "ruleset.create", "rule_set", r.id, client_id=body.client_id, after=body.model_dump())
    return {"id": r.id}
from app.api import layouts  # noqa: E402,F401  (registers its routes on this router)
