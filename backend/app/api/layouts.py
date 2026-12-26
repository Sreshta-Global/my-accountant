"""Reconciliation upload templates and saved column mappings (a client's own file layouts)."""

from collections import defaultdict
from decimal import Decimal

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.api.files import router
from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, require_any
from app.core.storage import storage
from app.ingest.parser import ProfileError, parse_file
from app.ingest.templates import FIELD_LABELS, KIND_OF, MAP_FIELDS, MODES, TEMPLATES, MappingError, build_template, mapping_config
from app.models import BankSession, DepositAccount, RecoSession, RecoStatement, SourceProfile, Upload

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/reco-templates/{kind}")
def download_template(kind: str, ctx: Ctx = Depends(current_ctx)):
    if kind not in TEMPLATES:
        raise HTTPException(404, "Unknown template")
    name = {"billing": "Billing sheet template.xlsx", "statement": "Payment statement template.xlsx",
            "razorpay": "Razorpay payments template.xlsx"}[kind]
    return Response(build_template(kind), media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/layout-fields")
def layout_fields(ctx: Ctx = Depends(current_ctx)):
    """What the Map columns screen asks for, per kind."""
    return {"modes": MODES,
            "kinds": {k: [{"field": f, "label": FIELD_LABELS[k][f], "required": req} for f, req in fs] for k, fs in MAP_FIELDS.items()}}


class MappingIn(BaseModel):
    upload_id: int
    kind: str  # billing | statement
    columns: dict[str, str | None]
    mode_columns: dict[str, str] | None = None
    skip: dict | None = None


class LayoutIn(MappingIn):
    name: str
    profile_id: int | None = None  # update this layout of the client instead of adding one


def _upload(ctx: Ctx, client_id: int, upload_id: int) -> Upload:
    u = ctx.db.get(Upload, upload_id)
    if not u or u.client_id != client_id:
        raise HTTPException(404, "Upload not found")
    return u


def _try(ctx: Ctx, client_id: int, body: MappingIn) -> tuple[dict, list]:
    u = _upload(ctx, client_id, body.upload_id)
    try:
        cfg = mapping_config(body.kind, body.columns, body.mode_columns, body.skip)
        rows = parse_file(storage.path(u.storage_key), cfg)
    except (MappingError, ProfileError) as e:
        raise HTTPException(400, str(e)) from e
    return cfg, rows


@router.post("/clients/{client_id}/layouts/preview")
def preview_layout(client_id: int, body: MappingIn, ctx: Ctx = Depends(current_ctx)):
    """What the mapping reads from the file: line count, total, total per mode and the first lines."""
    require_any(ctx, client_id, "prepare")
    _cfg, rows = _try(ctx, client_id, body)
    by_mode: dict[str, Decimal] = defaultdict(Decimal)
    for r in rows:
        by_mode[r.mode or ""] += r.amount
    invoices = len({r.reference for r in rows if r.reference}) if body.kind == "billing" else None
    return {
        "count": len(rows), "invoices": invoices, "total": str(sum((r.amount for r in rows), Decimal(0))),
        "by_mode": {k: str(v) for k, v in by_mode.items() if k},
        "sample": [{"row": r.row_no, "date": r.date.isoformat() if r.date else None, "amount": str(r.amount), "mode": r.mode,
                    "reference": r.reference, "counterparty": r.counterparty,
                    "invoice_total": str(r.invoice_total) if r.invoice_total is not None else None} for r in rows[:12]],
    }


@router.post("/clients/{client_id}/layouts")
def save_layout(client_id: int, body: LayoutIn, ctx: Ctx = Depends(current_ctx)):
    """Saved under this client only, so other clients and the built-in layouts are not affected."""
    require_any(ctx, client_id, "prepare")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Give the layout a name")
    cfg, rows = _try(ctx, client_id, body)
    if not rows:
        raise HTTPException(400, "The mapping reads no lines from this file")
    kind = KIND_OF[body.kind]
    if body.profile_id:
        p = ctx.db.get(SourceProfile, body.profile_id)
        if not p or p.client_id != client_id or p.firm_id is None:
            raise HTTPException(404, "Layout not found")
        before = {"name": p.name, "kind": p.kind, "config": p.config}
        p.name, p.kind, p.config = name, kind, cfg
        audit(ctx.db, ctx.user, "profile.update", "source_profile", p.id, client_id=client_id, before=before, after={"name": name, "kind": kind, "config": cfg})
    else:
        p = SourceProfile(firm_id=ctx.user.firm_id, client_id=client_id, key=("mapped_" + name.lower().replace(" ", "_"))[:80],
                          name=name, kind=kind, config=cfg)
        ctx.db.add(p)
        ctx.db.flush()
        audit(ctx.db, ctx.user, "profile.create", "source_profile", p.id, client_id=client_id, after={"name": name, "kind": kind, "config": cfg})
    return {"id": p.id, "count": len(rows)}


def _uses(ctx: Ctx, pid: int) -> int:
    n = 0
    for col in (RecoSession.left_profile_id, RecoSession.right_profile_id, RecoSession.zoho_profile_id):
        n += ctx.db.scalar(select(func.count()).select_from(RecoSession).where(col == pid)) or 0
    n += ctx.db.scalar(select(func.count()).select_from(RecoStatement).where(RecoStatement.profile_id == pid)) or 0
    n += ctx.db.scalar(select(func.count()).select_from(BankSession).where(or_(
        BankSession.statement_profile_id == pid, BankSession.invoices_profile_id == pid, BankSession.bills_profile_id == pid))) or 0
    return n


@router.delete("/profiles/{profile_id}")
def delete_profile(profile_id: int, ctx: Ctx = Depends(current_ctx)):
    """Only a layout no reconciliation or banking run has used; a used one can be renamed or changed instead."""
    p = ctx.db.get(SourceProfile, profile_id)
    if not p or p.firm_id is None:
        raise HTTPException(404 if not p else 400, "Built-in layouts cannot be deleted")
    if p.client_id:
        require_any(ctx, p.client_id, "prepare")
    elif not ctx.is_firm_admin:
        raise HTTPException(403, "Only firm admins can delete firm-wide layouts")
    n = _uses(ctx, p.id)
    if n:
        raise HTTPException(400, f"Used by {n} reconciliation or banking run(s), so it is kept. Rename it or change its columns instead.")
    ctx.db.query(DepositAccount).filter(DepositAccount.default_profile_id == p.id).update({DepositAccount.default_profile_id: None})
    audit(ctx.db, ctx.user, "profile.delete", "source_profile", p.id, client_id=p.client_id, before={"name": p.name, "kind": p.kind, "config": p.config})
    ctx.db.delete(p)
    try:
        with ctx.db.begin_nested():
            ctx.db.flush()
    except IntegrityError as e:
        raise HTTPException(400, "This layout is in use elsewhere, so it is kept. Rename it or change its columns instead.") from e
    return {"ok": True}
