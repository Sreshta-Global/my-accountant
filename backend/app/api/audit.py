"""Audit: checks run on an org's Zoho books (GST first), exceptions on screen with a reviewed tick and remark, and Excel."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import delete, select

from app.audit import excel
from app.audit.gst import CHECKS, fy_of
from app.audit.itc_rules import BUILTIN, rules_for
from app.core.audit import audit
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, require
from app.jobs.runner import enqueue
from app.models import AuditFinding, AuditRun, AuditSetting, Client, ItcRule, Job, Org, User
from app.zoho.connection import conn_for

router = APIRouter(prefix="/api", tags=["audit"])
MOD = "compliance"  # shown as Audit; the permission keeps its stored name
AREAS = ("gst",)
LUT_RE = re.compile(r"^AD\d{2}[0-9A-Z]{11}$")  # 15 characters: AD, state code, MMYY, number, check


def _d(v):
    return v.isoformat() if v else None


def _run(ctx: Ctx, rid: int, action: str = "view") -> AuditRun:
    r = ctx.db.get(AuditRun, rid)
    if not r:
        raise HTTPException(404, "Audit run not found")
    require(ctx, r.client_id, MOD, action)
    return r


def _run_out(ctx: Ctx, r: AuditRun) -> dict:
    job = ctx.db.get(Job, r.job_id) if r.job_id else None
    org = ctx.db.get(Org, r.org_id)
    return {"id": r.id, "client_id": r.client_id, "org_id": r.org_id, "org_name": org.name if org else None, "area": r.area,
            "period_from": _d(r.period_from), "period_to": _d(r.period_to), "as_of": _d(r.as_of), "status": r.status,
            "stats": r.stats or {}, "created_at": r.created_at.isoformat(),
            "job": {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message} if job else None}


def _finding_out(f: AuditFinding, users: dict[int, str]) -> dict:
    return {"id": f.id, "check": f.check, "level": f.level, "doc_kind": f.doc_kind, "zoho_id": f.zoho_id, "doc_no": f.doc_no,
            "doc_date": _d(f.doc_date), "party": f.party, "amount": str(f.amount or 0), "tax": str(f.tax or 0), "data": f.data,
            "reviewed": f.reviewed, "remark": f.remark, "reviewed_by": users.get(f.reviewed_by) if f.reviewed_by else None,
            "reviewed_at": f.reviewed_at.isoformat() if f.reviewed_at else None}


def _users(ctx: Ctx, findings) -> dict[int, str]:
    ids = {f.reviewed_by for f in findings if f.reviewed_by}
    return {u.id: u.name for u in ctx.db.scalars(select(User).where(User.id.in_(ids or {0})))}


# ---- runs ----------------------------------------------------------------------------------
class RunIn(BaseModel):
    org_id: int
    area: str = "gst"
    period_from: date
    period_to: date


@router.get("/clients/{client_id}/audit-runs")
def list_runs(client_id: int, area: str = "gst", ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    q = select(AuditRun).where(AuditRun.client_id == client_id, AuditRun.area == area).order_by(AuditRun.id.desc())
    return [_run_out(ctx, r) for r in ctx.db.scalars(q)]


@router.post("/clients/{client_id}/audit-runs")
def start_run(client_id: int, body: RunIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    if body.area not in AREAS:
        raise HTTPException(400, "Only the GST checks are ready so far")
    if body.period_to < body.period_from:
        raise HTTPException(400, "The period ends before it starts")
    if (body.period_to - body.period_from).days > 400:
        raise HTTPException(400, "Pick a period of one financial year or less")
    if not conn_for(ctx.db, org.id):
        raise HTTPException(400, "Link this org to Zoho first (Admin › Zoho Books); the checks read its Zoho books")
    busy = ctx.db.scalar(select(AuditRun).where(AuditRun.org_id == org.id, AuditRun.status == "running"))
    if busy:
        raise HTTPException(409, "A check is already running for this org; wait for it to finish")
    today = date.today()
    as_of = min(body.period_to, today)
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="audit_run", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    r = AuditRun(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, area=body.area, period_from=body.period_from,
                 period_to=body.period_to, as_of=as_of, status="running", job_id=job.id, created_by=ctx.user.id, stats={})
    ctx.db.add(r)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "audit.run", "audit_run", r.id, client_id=client_id, org_id=org.id,
          after={"area": body.area, "from": body.period_from, "to": body.period_to, "as_of": as_of})
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    ctx.db.refresh(r)
    return _run_out(ctx, r)


@router.get("/audit-runs/{rid}")
def get_run(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _run(ctx, rid)
    fs = list(ctx.db.scalars(select(AuditFinding).where(AuditFinding.run_id == r.id).order_by(AuditFinding.id)))
    users = _users(ctx, fs)
    client = ctx.db.get(Client, r.client_id)
    return {**_run_out(ctx, r), "client_name": client.name if client else None,
            "checks": [{"code": c, "title": t, "about": a, "columns": [{"key": k, "label": lb, "type": ty} for k, lb, ty in cols],
                        "count": sum(1 for f in fs if f.check == c)} for c, t, a, cols in CHECKS],
            "findings": [_finding_out(f, users) for f in fs]}


class FindingIn(BaseModel):
    reviewed: bool | None = None
    remark: str | None = None


@router.put("/audit-findings/{fid}")
def review_finding(fid: int, body: FindingIn, ctx: Ctx = Depends(current_ctx)):
    f = ctx.db.get(AuditFinding, fid)
    if not f:
        raise HTTPException(404, "Exception not found")
    r = _run(ctx, f.run_id, "prepare")
    if body.reviewed is not None:
        f.reviewed = body.reviewed
    if body.remark is not None:
        f.remark = body.remark.strip()[:2000] or None
    f.reviewed_by, f.reviewed_at = ctx.user.id, datetime.now(timezone.utc)
    ctx.db.flush()
    return _finding_out(f, {ctx.user.id: ctx.user.name})


@router.get("/audit-runs/{rid}/excel")
def run_excel(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _run(ctx, rid)
    if r.status not in ("ready", "partial"):
        raise HTTPException(409, f"The run is {r.status}")
    fs = list(ctx.db.scalars(select(AuditFinding).where(AuditFinding.run_id == r.id).order_by(AuditFinding.id)))
    client, org = ctx.db.get(Client, r.client_id), ctx.db.get(Org, r.org_id)
    data = excel.workbook(r, client.name if client else "", org.name if org else "", fs, _users(ctx, fs))
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"GST_audit_{client.name if client else ''}_{r.period_from:%b%Y}_{r.period_to:%b%Y}").strip("_")
    audit(ctx.db, ctx.user, "audit.excel", "audit_run", r.id, client_id=r.client_id, org_id=r.org_id)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'})


@router.delete("/audit-runs/{rid}")
def delete_run(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _run(ctx, rid, "prepare")
    if r.status == "running":
        raise HTTPException(409, "The run is still going")
    ctx.db.execute(delete(AuditFinding).where(AuditFinding.run_id == r.id))
    audit(ctx.db, ctx.user, "audit.delete", "audit_run", r.id, client_id=r.client_id, org_id=r.org_id,
          before={"from": r.period_from, "to": r.period_to, "stats": (r.stats or {}).get("checks")})
    ctx.db.delete(r)
    return {"deleted": rid}


# ---- per org settings: LUT numbers ---------------------------------------------------------
class LutIn(BaseModel):
    fy: str
    lut: str
    filed_on: date | None = None


class SettingsIn(BaseModel):
    luts: list[LutIn] = []
    lut_on_template: bool = False


def _org(ctx: Ctx, org_id: int, action: str) -> Org:
    o = ctx.db.get(Org, org_id)
    if not o:
        raise HTTPException(404, "Org not found")
    require(ctx, o.client_id, MOD, action)
    return o


@router.get("/orgs/{org_id}/audit-settings")
def get_settings(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id, "view")
    s = ctx.db.scalar(select(AuditSetting).where(AuditSetting.org_id == o.id))
    return {"org_id": o.id, "luts": (s.luts if s else None) or [], "lut_on_template": bool(s and s.lut_on_template),
            "current_fy": fy_of(date.today().isoformat())}


@router.put("/orgs/{org_id}/audit-settings")
def put_settings(org_id: int, body: SettingsIn, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id, "prepare")
    luts, seen = [], set()
    for x in body.luts:
        fy, lut = x.fy.strip(), re.sub(r"\s", "", x.lut).upper()
        if not re.fullmatch(r"\d{4}-\d{2}", fy) or int(fy[5:]) != (int(fy[:4]) + 1) % 100:
            raise HTTPException(400, f"Financial year {fy!r} should look like 2026-27")
        if not LUT_RE.match(lut):
            raise HTTPException(400, f"{lut or 'The LUT'} doesn't look like an LUT ARN (15 characters starting AD and the state code)")
        if fy in seen:
            raise HTTPException(400, f"FY {fy} is listed twice")
        seen.add(fy)
        luts.append({"fy": fy, "lut": lut, "filed_on": _d(x.filed_on)})
    s = ctx.db.scalar(select(AuditSetting).where(AuditSetting.org_id == o.id))
    before = {"luts": s.luts, "lut_on_template": s.lut_on_template} if s else None
    if not s:
        s = AuditSetting(firm_id=o.firm_id, org_id=o.id)
        ctx.db.add(s)
    s.luts, s.lut_on_template, s.updated_by = sorted(luts, key=lambda x: x["fy"]), body.lut_on_template, ctx.user.id
    audit(ctx.db, ctx.user, "audit.settings", "org", o.id, client_id=o.client_id, org_id=o.id, before=before,
          after={"luts": s.luts, "lut_on_template": s.lut_on_template})
    ctx.db.flush()
    return get_settings(org_id, ctx)


# ---- firm's blocked/restricted credit rules -------------------------------------------------
def _rules_out(ctx: Ctx) -> list[dict]:
    return [{"code": r.code, "match": r.match, "pattern": r.pattern, "category": r.category, "level": r.level, "section": r.section,
             "note": r.note, "builtin": r.builtin, "is_active": r.is_active, "id": r.id} for r in rules_for(ctx.db, ctx.user.firm_id)]


@router.get("/audit/itc-rules")
def get_rules(ctx: Ctx = Depends(current_ctx)):
    if not ctx.user.firm_id:
        raise HTTPException(400, "Rules belong to a firm")
    return _rules_out(ctx)


class OwnRule(BaseModel):
    id: int | None = None
    match: str
    pattern: str
    category: str
    level: str = "blocked"
    section: str = ""
    note: str = ""
    is_active: bool = True


class RulesIn(BaseModel):
    off: list[str] = []  # built-in codes switched off
    own: list[OwnRule] = []


@router.put("/audit/itc-rules")
def put_rules(body: RulesIn, ctx: Ctx = Depends(current_ctx)):
    if not ctx.is_firm_admin or not ctx.user.firm_id:
        raise HTTPException(403, "Only a firm admin changes the credit rules")
    codes = {r.code for r in BUILTIN}
    if set(body.off) - codes:
        raise HTTPException(400, "Unknown built-in rule")
    for o in body.own:
        if o.match not in ("hsn", "account") or o.level not in ("blocked", "restricted"):
            raise HTTPException(400, "A rule matches an HSN/SAC or an account, and is blocked or restricted")
        if not o.pattern.strip() or not o.category.strip():
            raise HTTPException(400, "A rule needs what to look for and a category")
        if o.match == "hsn" and not re.fullmatch(r"[\d,\s]+", o.pattern):
            raise HTTPException(400, "HSN/SAC rules take codes, separated by commas")
    before = _rules_out(ctx)
    fid = ctx.user.firm_id
    rows = list(ctx.db.scalars(select(ItcRule).where(ItcRule.firm_id == fid)))
    for r in rows:
        if r.builtin:
            ctx.db.delete(r)
    for code in sorted(set(body.off)):
        ctx.db.add(ItcRule(firm_id=fid, builtin=code, is_active=False, created_by=ctx.user.id))
    own = {r.id: r for r in rows if not r.builtin}
    keep = set()
    for o in body.own:
        r = own.get(o.id) if o.id else None
        if r is None:
            r = ItcRule(firm_id=fid, created_by=ctx.user.id)
            ctx.db.add(r)
        r.match, r.pattern, r.category = o.match, o.pattern.strip()[:120], o.category.strip()[:120]
        r.level, r.section, r.note, r.is_active = o.level, o.section.strip()[:40], o.note.strip() or None, o.is_active
        if o.id:
            keep.add(o.id)
    for i, r in own.items():
        if i not in keep:
            ctx.db.delete(r)
    ctx.db.flush()
    after = _rules_out(ctx)
    audit(ctx.db, ctx.user, "audit.itc_rules", "firm", fid, before={"off": [r["code"] for r in before if not r["is_active"]]},
          after={"off": sorted(body.off), "own": [r for r in after if not r["builtin"]]})
    return after


# ---- GST returns vs books ----------------------------------------------------------------------
RETURN_EXT = {".json", ".xlsx", ".xlsm", ".pdf"}
MAX_RETURNS = 120


def _file_out(f) -> dict:
    t = (f.data or {}).get("tables") or {}
    return {"id": f.id, "kind": f.kind, "period": f.period, "fy": f.fy, "gstin": f.gstin, "source": f.source, "filename": f.filename,
            "warnings": f.warnings or [], "tables": sorted(t), "docs": len((f.data or {}).get("docs") or []),
            "created_at": f.created_at.isoformat()}


def _expand_returns(name: str, data: bytes) -> list[tuple[str, bytes]]:
    import io
    import zipfile
    from pathlib import Path

    if Path(name).suffix.lower() != ".zip":
        return [(name, data)]
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            n = Path(info.filename).name
            if not info.is_dir() and not n.startswith(".") and "__MACOSX" not in info.filename and Path(n).suffix.lower() in RETURN_EXT:
                out.append((n, z.read(info)))
    return out


@router.post("/clients/{client_id}/gst-returns")
async def upload_returns(client_id: int, org_id: int = Form(...), files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """A folder (or files, or a zip) of GSTR-1, GSTR-3B, GSTR-2A and GSTR-2B returns, any months: each is read and kept."""
    from pathlib import Path

    from app.audit.recon import fy_of_period
    from app.audit.returns import read_return
    from app.core.config import get_settings as app_settings
    from app.core.storage import scan_for_viruses, storage
    from app.ingest.parser import ProfileError
    from app.models import ReturnFile, Upload

    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    client = ctx.db.get(Client, client_id)
    limit = app_settings().max_upload_mb * 1024 * 1024
    items: list[tuple[str, bytes]] = []
    skipped: list[dict] = []
    for f in files:
        data = await f.read()
        name = Path(f.filename or "file").name
        if len(data) > limit:
            skipped.append({"filename": name, "reason": f"larger than {app_settings().max_upload_mb} MB"})
            continue
        if Path(name).suffix.lower() not in RETURN_EXT | {".zip"} or name.startswith("."):
            skipped.append({"filename": name, "reason": "not a JSON, Excel or PDF"})
            continue
        items.extend(_expand_returns(name, data))
    if len(items) > MAX_RETURNS:
        raise HTTPException(400, f"At most {MAX_RETURNS} returns at a time")
    added = []
    for name, data in items:
        key, sha = storage.save(ctx.user.firm_id or 0, name, data)
        try:
            r = read_return(storage.path(key))
        except ProfileError as e:
            skipped.append({"filename": name, "reason": str(e)})
            continue
        except Exception:  # noqa: BLE001 - a damaged or renamed file
            skipped.append({"filename": name, "reason": "couldn't be read; download it again from the GST portal"})
            continue
        warn = list(r["warnings"])
        if client and client.gstin and r["gstin"] and r["gstin"] != client.gstin:
            warn.append(f"GSTIN {r['gstin']} is not {client.name}'s ({client.gstin})")
        u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=name, storage_key=key, sha256=sha, size=len(data),
                   scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
        ctx.db.add(u)
        ctx.db.flush()
        rf = ReturnFile(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, kind=r["kind"], period=r["period"],
                        fy=fy_of_period(r["period"]) if r["period"] else None, gstin=r["gstin"], source=r["source"], filename=name[:255],
                        upload_id=u.id, data={"tables": r["tables"], "docs": r["docs"], **({"with_1a": True} if r.get("with_1a") else {})}, warnings=warn, uploaded_by=ctx.user.id)
        ctx.db.add(rf)
        ctx.db.flush()
        added.append(rf)
    audit(ctx.db, ctx.user, "audit.returns_upload", "org", org.id, client_id=client_id, org_id=org.id,
          after={"added": [{"file": f.filename, "kind": f.kind, "period": f.period} for f in added], "skipped": skipped})
    return {"added": [_file_out(f) for f in added], "skipped": skipped}


@router.get("/orgs/{org_id}/gst-returns")
def list_returns(org_id: int, ctx: Ctx = Depends(current_ctx)):
    from app.models import ReturnFile

    o = _org(ctx, org_id, "view")
    fs = list(ctx.db.scalars(select(ReturnFile).where(ReturnFile.org_id == o.id).order_by(ReturnFile.period, ReturnFile.kind, ReturnFile.id)))
    latest = {}
    for f in fs:
        latest[(f.kind, f.period)] = f.id
    return [{**_file_out(f), "replaced": latest.get((f.kind, f.period)) != f.id} for f in fs]


@router.post("/orgs/{org_id}/gst-returns/reread")
def reread_returns(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """Read every stored return of the org again, with the current readers (after a reader fix). The files are not uploaded again."""
    from app.audit.recon import fy_of_period
    from app.audit.returns import read_return
    from app.core.storage import storage
    from app.ingest.parser import ProfileError
    from app.models import ReturnFile, Upload

    org = ctx.db.get(Org, org_id)
    if not org:
        raise HTTPException(404, "Org not found")
    require(ctx, org.client_id, MOD, "prepare")
    client = ctx.db.get(Client, org.client_id)
    changed, failed = [], []
    for rf in ctx.db.scalars(select(ReturnFile).where(ReturnFile.org_id == org.id).order_by(ReturnFile.id)):
        u = ctx.db.get(Upload, rf.upload_id) if rf.upload_id else None
        if u is None:
            continue
        try:
            r = read_return(storage.path(u.storage_key))
        except ProfileError as e:
            failed.append({"filename": rf.filename, "reason": str(e)})
            continue
        except Exception:  # noqa: BLE001
            failed.append({"filename": rf.filename, "reason": "couldn't be read"})
            continue
        warn = list(r["warnings"])
        if client and client.gstin and r["gstin"] and r["gstin"] != client.gstin:
            warn.append(f"GSTIN {r['gstin']} is not {client.name}'s ({client.gstin})")
        data = {"tables": r["tables"], "docs": r["docs"], **({"with_1a": True} if r.get("with_1a") else {})}
        before = (rf.kind, rf.period, rf.data)
        rf.kind, rf.period, rf.gstin, rf.source, rf.data, rf.warnings = r["kind"], r["period"], r["gstin"], r["source"], data, warn
        rf.fy = fy_of_period(r["period"]) if r["period"] else None
        if before != (rf.kind, rf.period, rf.data):
            changed.append(rf.filename)
    audit(ctx.db, ctx.user, "audit.returns_reread", "org", org.id, client_id=org.client_id, org_id=org.id,
          after={"changed": changed, "failed": failed})
    return {"changed": changed, "failed": failed}


@router.delete("/gst-returns/{fid}")
def delete_return(fid: int, ctx: Ctx = Depends(current_ctx)):
    from app.models import ReturnFile

    f = ctx.db.get(ReturnFile, fid)
    if not f:
        raise HTTPException(404, "Return not found")
    require(ctx, f.client_id, MOD, "prepare")
    audit(ctx.db, ctx.user, "audit.returns_delete", "return_file", f.id, client_id=f.client_id, org_id=f.org_id,
          before={"file": f.filename, "kind": f.kind, "period": f.period})
    ctx.db.delete(f)
    return {"deleted": fid}


class RecoIn(BaseModel):
    org_id: int
    fy: str


def _reco(ctx: Ctx, rid: int, action: str = "view"):
    from app.models import ReturnReco

    r = ctx.db.get(ReturnReco, rid)
    if not r:
        raise HTTPException(404, "Reconciliation not found")
    require(ctx, r.client_id, MOD, action)
    return r


def _reco_out(ctx: Ctx, r, full: bool = False) -> dict:
    from app.audit.recon import annual_rows

    job = ctx.db.get(Job, r.job_id) if r.job_id else None
    org = ctx.db.get(Org, r.org_id)
    out = {"id": r.id, "client_id": r.client_id, "org_id": r.org_id, "org_name": org.name if org else None, "fy": r.fy, "status": r.status,
           "stats": r.stats or {}, "created_at": r.created_at.isoformat(),
           "job": {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message} if job else None}
    if full and r.result:
        out["result"] = {**r.result, "annual_rows": annual_rows(r.result.get("annual") or {}, r.overrides)}
    return out


@router.get("/clients/{client_id}/gst-recos")
def list_recos(client_id: int, ctx: Ctx = Depends(current_ctx)):
    from app.models import ReturnReco

    require(ctx, client_id, MOD, "view")
    return [_reco_out(ctx, r) for r in ctx.db.scalars(select(ReturnReco).where(ReturnReco.client_id == client_id).order_by(ReturnReco.id.desc()))]


@router.post("/clients/{client_id}/gst-recos")
def start_reco(client_id: int, body: RecoIn, ctx: Ctx = Depends(current_ctx)):
    from app.models import ReturnReco

    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    if not re.fullmatch(r"\d{4}-\d{2}", body.fy) or int(body.fy[5:]) != (int(body.fy[:4]) + 1) % 100:
        raise HTTPException(400, "Financial year should look like 2025-26")
    from app.models import ReturnFile

    have = sorted({f for f in ctx.db.scalars(select(ReturnFile.fy).where(ReturnFile.org_id == org.id, ReturnFile.fy.is_not(None)).distinct())})
    if body.fy not in have:
        raise HTTPException(400, f"No GST returns are uploaded for FY {body.fy}. "
                            + (f"The returns on file are for FY {', '.join(have)}: pick that year." if have else "Upload the returns first."))
    if not conn_for(ctx.db, org.id):
        raise HTTPException(400, "Link this org to Zoho first (Admin › Zoho Books); the books are read from Zoho")
    if ctx.db.scalar(select(ReturnReco).where(ReturnReco.org_id == org.id, ReturnReco.status == "running")) or \
            ctx.db.scalar(select(AuditRun).where(AuditRun.org_id == org.id, AuditRun.status == "running")):
        raise HTTPException(409, "Something is already reading this org's books; wait for it to finish")
    prev = ctx.db.scalar(select(ReturnReco).where(ReturnReco.org_id == org.id, ReturnReco.fy == body.fy).order_by(ReturnReco.id.desc()))
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="returns_reco", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    r = ReturnReco(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, fy=body.fy, status="running", job_id=job.id,
                   created_by=ctx.user.id, overrides=(prev.overrides if prev else None), stats={})
    ctx.db.add(r)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "audit.returns_reco", "return_reco", r.id, client_id=client_id, org_id=org.id, after={"fy": body.fy})
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    ctx.db.refresh(r)
    return _reco_out(ctx, r)


@router.get("/gst-recos/{rid}")
def get_reco(rid: int, ctx: Ctx = Depends(current_ctx)):
    return _reco_out(ctx, _reco(ctx, rid), full=True)


class LineIn(BaseModel):
    cgst: float | None = None
    sgst: float | None = None
    igst: float | None = None
    note: str = ""


class OverridesIn(BaseModel):
    lines: dict[str, LineIn | None]  # line number -> values, or null to go back to the worked-out figure


@router.put("/gst-recos/{rid}/annual")
def put_annual(rid: int, body: OverridesIn, ctx: Ctx = Depends(current_ctx)):
    from app.audit.recon import LINES

    r = _reco(ctx, rid, "prepare")
    editable = {no for no, _, op in LINES if op != "="}
    ov = dict(r.overrides or {})
    for no, v in body.lines.items():
        if no not in editable:
            raise HTTPException(400, f"Line {no} can't be changed")
        if v is None:
            ov.pop(no, None)
        else:
            if not v.note.strip():
                raise HTTPException(400, f"Say why line {no} is changed")
            ov[no] = {"cgst": v.cgst, "sgst": v.sgst, "igst": v.igst, "note": v.note.strip()[:500],
                      "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}
    audit(ctx.db, ctx.user, "audit.itc_statement", "return_reco", r.id, client_id=r.client_id, org_id=r.org_id,
          before=r.overrides, after=ov)
    r.overrides = ov
    ctx.db.flush()
    return _reco_out(ctx, r, full=True)


@router.get("/gst-recos/{rid}/excel")
def reco_excel(rid: int, ctx: Ctx = Depends(current_ctx)):
    from app.audit import recon_excel

    r = _reco(ctx, rid)
    if r.status not in ("ready", "partial") or not r.result:
        raise HTTPException(409, f"The reconciliation is {r.status}")
    client, org = ctx.db.get(Client, r.client_id), ctx.db.get(Org, r.org_id)
    data = recon_excel.workbook(r, client.name if client else "", org.name if org else "", client.gstin if client else "")
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"GST_returns_vs_books_{client.name if client else ''}_FY{r.fy}").strip("_")
    audit(ctx.db, ctx.user, "audit.returns_excel", "return_reco", r.id, client_id=r.client_id, org_id=r.org_id)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'})


@router.delete("/gst-recos/{rid}")
def delete_reco(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _reco(ctx, rid, "prepare")
    if r.status == "running":
        raise HTTPException(409, "It is still running")
    audit(ctx.db, ctx.user, "audit.returns_reco_delete", "return_reco", r.id, client_id=r.client_id, org_id=r.org_id, before={"fy": r.fy})
    ctx.db.delete(r)
    return {"deleted": rid}
