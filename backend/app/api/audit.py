"""Audit: checks run on an org's Zoho books (GST first), exceptions on screen with a reviewed tick and remark, and Excel."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import delete, func, select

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
AREAS = ("gst", "income_tax")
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


def _finding_out(f: AuditFinding, users: dict[int, str], rules: list | None = None) -> dict:
    from app.audit import treat

    extra = {}
    if f.check in treat.CHECKS:
        t, rule = treat.treat_of(f.data or {}, f.check, rules or [])
        fy = _finding_fy(f)
        extra = {"treat": t, "treat_rule": rule, "effective": treat.effective(f.check, float(f.tax or 0), t, fy) if fy else None}
    return {**extra, "id": f.id, "check": f.check, "level": f.level, "doc_kind": f.doc_kind, "zoho_id": f.zoho_id, "doc_no": f.doc_no,
            "doc_date": _d(f.doc_date), "party": f.party, "amount": str(f.amount or 0), "tax": str(f.tax or 0), "data": f.data,
            "reviewed": f.reviewed, "remark": f.remark, "reviewed_by": users.get(f.reviewed_by) if f.reviewed_by else None,
            "reviewed_at": f.reviewed_at.isoformat() if f.reviewed_at else None}


def _finding_fy(f: AuditFinding) -> str:
    from app.audit.gst import fy_of

    if f.check == "rule37":
        return (f.data or {}).get("falls_in") or (fy_of((f.data or {}).get("day180")) if (f.data or {}).get("day180") else "")
    return fy_of(f.doc_date.isoformat()) if f.doc_date else ""


def _treat_locked(ctx: Ctx, run: AuditRun, fys: set[str]) -> None:
    from app.audit import annual_lock, regs
    from app.audit.gst import run_reg

    org = ctx.db.get(Org, run.org_id)
    g = run_reg(ctx.db, run)
    if g == regs.ALL or not org:
        return
    reg = regs.key(ctx.db, org, g)
    for fy in sorted(x for x in fys if x):
        if annual_lock.locked(ctx.db, org.id, fy, reg):
            raise HTTPException(409, f"The annual working for FY {fy} is locked: a firm admin must unlock it first")


def _tds_open(ctx: Ctx, r: AuditRun) -> None:
    """A TDS run the year was finalised on can't be changed."""
    from app.audit import tds_setup

    if r.area != "income_tax":
        return
    lk = tds_setup.lock_of(ctx.db.get(Org, r.org_id), fy_of(r.period_from.isoformat()))
    if lk and lk["run_id"] == r.id:
        raise HTTPException(409, "The year's TDS check is finalised on this run: a firm admin must unlock it first")


def _users(ctx: Ctx, findings) -> dict[int, str]:
    ids = {f.reviewed_by for f in findings if f.reviewed_by}
    return {u.id: u.name for u in ctx.db.scalars(select(User).where(User.id.in_(ids or {0})))}


# ---- runs ----------------------------------------------------------------------------------
class RunIn(BaseModel):
    org_id: int
    area: str = "gst"
    period_from: date
    period_to: date
    source: str | None = None  # zoho | upload; left out: Zoho when the org is linked to it, else the uploaded books files
    gstin: str = ""  # the registration; "" = the main GSTIN, "*" = all of them


def _source(ctx: Ctx, org: Org, asked: str | None) -> str:
    """Where a run reads the books: Zoho through the API, or the books files uploaded under Audit › GST."""
    from app.models import BooksFile

    has_files = bool(ctx.db.scalar(select(BooksFile.id).where(BooksFile.org_id == org.id).limit(1)))
    linked = bool(conn_for(ctx.db, org.id))
    src = asked or ("zoho" if linked else "upload")
    if src not in ("zoho", "upload"):
        raise HTTPException(400, "Read the books from zoho or upload")
    if src == "zoho" and not linked:
        raise HTTPException(400, "This org isn't linked to Zoho. Upload its books files (Audit › GST › Books files), or link it in "
                            "Connect › Zoho")
    if src == "upload" and not has_files:
        raise HTTPException(400, "No books files are uploaded for this org yet. Upload Zoho's exports under Audit › GST › Books files")
    return src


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
        raise HTTPException(400, "Only the GST and Income Tax checks are ready so far")
    if body.period_to < body.period_from:
        raise HTTPException(400, "The period ends before it starts")
    if (body.period_to - body.period_from).days > 400:
        raise HTTPException(400, "Pick a period of one financial year or less")
    if body.area == "income_tax":
        from app.api.tds import ready_to_run

        src, g = ready_to_run(ctx, org, body.period_from, body.period_to), ""
    else:
        src = _source(ctx, org, body.source)
        g, _ = _reg(ctx, org, body.gstin, allow_all=True)
    busy = ctx.db.scalar(select(AuditRun).where(AuditRun.org_id == org.id, AuditRun.status == "running"))
    if busy:
        raise HTTPException(409, "A check is already running for this org; wait for it to finish")
    today = date.today()
    as_of = min(body.period_to, today)
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="audit_run", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    r = AuditRun(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, area=body.area, period_from=body.period_from,
                 period_to=body.period_to, as_of=as_of, status="running", job_id=job.id, created_by=ctx.user.id, stats={"source": src, "gstin": g})
    ctx.db.add(r)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "audit.run", "audit_run", r.id, client_id=client_id, org_id=org.id,
          after={"area": body.area, "from": body.period_from, "to": body.period_to, "as_of": as_of, "source": src, "gstin": g})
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
    from app.audit import treat

    rules = treat.rules(ctx.db.get(Org, r.org_id))
    extra = {}
    if r.area == "income_tax":
        from app.audit import tds, tds_setup

        lk = tds_setup.lock_of(ctx.db.get(Org, r.org_id), fy_of(r.period_from.isoformat()))
        extra = {"lock": lk if lk and lk["run_id"] == r.id else None, "locked_run": lk["run_id"] if lk else None}
    checks = tds.CHECKS if extra else CHECKS
    return {**_run_out(ctx, r), **extra, "client_name": client.name if client else None,
            "checks": [{"code": c, "title": t, "about": a, "columns": [{"key": k, "label": lb, "type": ty} for k, lb, ty in cols],
                        "count": sum(1 for f in fs if f.check == c)} for c, t, a, cols in checks],
            "findings": [_finding_out(f, users, rules) for f in fs], "treat_statuses": treat.STATUSES}


class FindingIn(BaseModel):
    reviewed: bool | None = None
    remark: str | None = None


class TreatIn(BaseModel):
    status: str | None = None  # None: back to the default (disallow / reverse)
    amount: float | None = None
    reason: str = ""
    month: str | None = None


@router.put("/audit-findings/{fid}/treat")
def treat_finding(fid: int, body: TreatIn, ctx: Ctx = Depends(current_ctx)):
    from app.audit import treat

    f = ctx.db.get(AuditFinding, fid)
    if not f or f.check not in treat.CHECKS:
        raise HTTPException(404, "Exception not found")
    r = _run(ctx, f.run_id, "prepare")
    _treat_locked(ctx, r, {_finding_fy(f)})
    data = dict(f.data or {})
    before = data.get("treat")
    if body.status is None:
        data.pop("treat", None)
    else:
        try:
            data["treat"] = {**treat.check_treat(f.check, body.status, body.amount, body.reason, body.month, float(f.tax or 0)),
                             **treat.stamp(ctx.user.name)}
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    f.data = data
    audit(ctx.db, ctx.user, "audit.finding_treat", "audit_run", r.id, client_id=r.client_id, org_id=r.org_id,
          before={"finding": f.id, "treat": before}, after={"finding": f.id, "treat": data.get("treat")})
    ctx.db.flush()
    return _finding_out(f, _users(ctx, [f]), treat.rules(ctx.db.get(Org, r.org_id)))


class TreatBulkIn(TreatIn):
    check: str
    match: str  # account | vendor | hsn
    value: str
    remember: bool = False  # keep as a company rule for later runs


@router.post("/audit-runs/{rid}/treat")
def treat_bulk(rid: int, body: TreatBulkIn, ctx: Ctx = Depends(current_ctx)):
    """Treat every line of a check with the same ledger, vendor or HSN/SAC; optionally remember it for the company's later runs."""
    from app.audit import treat

    r = _run(ctx, rid, "prepare")
    if body.check not in treat.CHECKS or body.match not in treat.MATCH or not body.value.strip():
        raise HTTPException(400, "Pick a check, what to match (ledger, vendor or HSN/SAC) and its value")
    fs = [f for f in ctx.db.scalars(select(AuditFinding).where(AuditFinding.run_id == r.id, AuditFinding.check == body.check))
          if treat.matches(f.data or {}, body.match, body.value.strip())]
    _treat_locked(ctx, r, {_finding_fy(f) for f in fs})
    if body.status == "partly":
        raise HTTPException(400, "A part amount is set line by line")
    try:
        t = None if body.status is None else treat.check_treat(body.check, body.status, None, body.reason, body.month)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    org = ctx.db.get(Org, r.org_id)
    for f in fs:
        data = dict(f.data or {})
        if t is None:
            data.pop("treat", None)
        else:
            data["treat"] = {**t, **treat.stamp(ctx.user.name), "bulk": f"{body.match}: {body.value.strip()}"}
        f.data = data
    rule = None
    if body.remember and t is not None:
        rule = treat.add_rule(ctx.db, org, {"check": body.check, "match": body.match, "value": body.value.strip(), **t,
                                            **treat.stamp(ctx.user.name)})
    audit(ctx.db, ctx.user, "audit.finding_treat_bulk", "audit_run", r.id, client_id=r.client_id, org_id=r.org_id,
          after={"check": body.check, "match": body.match, "value": body.value, "treat": t, "lines": len(fs), "rule": rule})
    ctx.db.flush()
    return {"lines": len(fs), "rule": rule}


@router.get("/orgs/{org_id}/check-rules")
def get_check_rules(org_id: int, ctx: Ctx = Depends(current_ctx)):
    from app.audit import treat

    org = _org(ctx, org_id, "view")
    return {"rules": treat.rules(org), "statuses": treat.STATUSES}


@router.delete("/orgs/{org_id}/check-rules/{rule_id}")
def drop_check_rule(org_id: int, rule_id: str, ctx: Ctx = Depends(current_ctx)):
    from app.audit import treat

    org = _org(ctx, org_id, "prepare")
    gone = treat.drop_rule(ctx.db, org, rule_id)
    if gone is None:
        raise HTTPException(404, "Rule not found")
    audit(ctx.db, ctx.user, "audit.check_rule_drop", "org", org.id, client_id=org.client_id, org_id=org.id, before=gone)
    ctx.db.flush()
    return {"rules": treat.rules(org), "statuses": treat.STATUSES}


@router.put("/audit-findings/{fid}")
def review_finding(fid: int, body: FindingIn, ctx: Ctx = Depends(current_ctx)):
    f = ctx.db.get(AuditFinding, fid)
    if not f:
        raise HTTPException(404, "Exception not found")
    r = _run(ctx, f.run_id, "prepare")
    _tds_open(ctx, r)
    if body.reviewed is not None:
        f.reviewed = body.reviewed
    if body.remark is not None:
        f.remark = body.remark.strip()[:2000] or None
    f.reviewed_by, f.reviewed_at = ctx.user.id, datetime.now(timezone.utc)
    ctx.db.flush()
    from app.audit import treat

    return _finding_out(f, {ctx.user.id: ctx.user.name}, treat.rules(ctx.db.get(Org, r.org_id)))


@router.get("/audit-runs/{rid}/excel")
def run_excel(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _run(ctx, rid)
    if r.status not in ("ready", "partial"):
        raise HTTPException(409, f"The run is {r.status}")
    fs = list(ctx.db.scalars(select(AuditFinding).where(AuditFinding.run_id == r.id).order_by(AuditFinding.id)))
    client, org = ctx.db.get(Client, r.client_id), ctx.db.get(Org, r.org_id)
    if r.area == "income_tax":
        from app.audit import tds_excel, tds_setup

        fy = fy_of(r.period_from.isoformat())
        lk = tds_setup.lock_of(org, fy)
        lk = lk if lk and lk["run_id"] == r.id else None
        data = tds_excel.workbook(ctx.db, r, client.name if client else "", org, fs, _users(ctx, fs), lk)
        kind = f"TDS_check_{'FINAL' if lk else 'DRAFT'}"
    else:
        data = excel.workbook(r, client.name if client else "", org.name if org else "", fs, _users(ctx, fs))
        kind = "GST_audit"
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"{kind}_{client.name if client else ''}_{r.period_from:%b%Y}_{r.period_to:%b%Y}").strip("_")
    audit(ctx.db, ctx.user, "audit.excel", "audit_run", r.id, client_id=r.client_id, org_id=r.org_id)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'})


@router.delete("/audit-runs/{rid}")
def delete_run(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _run(ctx, rid, "prepare")
    if r.status == "running":
        raise HTTPException(409, "The run is still going")
    _tds_open(ctx, r)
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


# ---- the books' ITC ledgers for GSTR-3B vs Books --------------------------------------------
class ItcLedgersIn(BaseModel):
    gstin: str = ""
    cgst: list[str] = []
    sgst: list[str] = []
    igst: list[str] = []
    cess: list[str] = []
    setoff: list[str] = []


@router.get("/orgs/{org_id}/itc-ledgers")
def get_itc_ledgers(org_id: int, gstin: str = "", ctx: Ctx = Depends(current_ctx)):
    """The ledgers that may be ITC ledgers (from the synced chart of accounts, the uploaded ITC ledger files and the last run's
    Zoho chart of accounts), the head each one goes to, and whether that is a saved mapping or the name match."""
    from app.audit import itc_ledgers as il
    from app.audit import regs
    from app.audit import registers as reg
    from app.models import BooksFile, LedgerAccount, ReturnReco

    o = _org(ctx, org_id, "view")
    key = regs.key(ctx.db, o, gstin)
    names = {n for n in ctx.db.scalars(select(LedgerAccount.name).where(LedgerAccount.org_id == o.id)) if il.taxish(n)}
    for f in ctx.db.scalars(select(BooksFile).where(BooksFile.org_id == o.id, BooksFile.kind == reg.LEDGER)):
        names |= set((f.data or {}).get("ledgers") or [])
    last = ctx.db.scalar(select(ReturnReco).where(ReturnReco.org_id == o.id).order_by(ReturnReco.id.desc()))
    names |= set(((last.result or {}).get("itc_ledgers") or {}).get("seen") or []) if last else set()
    m = il.get_map(o, key)
    for h in il.HEADS:
        names |= set((m or {}).get(h) or [])
    for n in (m or {}).get(il.SETOFF) or []:
        names.add(n)
    fn, so, so_auto = il.head_fn(m), il.setoff_fn(m), il.setoff_fn(None)
    rows = [{"name": n, "head": fn(n) or (il.SETOFF if so(n) else None), "auto": reg.itc_head(n) or (il.SETOFF if so_auto(n) else None),
             "looks_itc": il.looks_itc(n) and not so_auto(n)} for n in sorted(names, key=str.lower)]
    return {"gstin": key, "mapped": m is not None, "ledgers": rows}


@router.put("/orgs/{org_id}/itc-ledgers")
def put_itc_ledgers(org_id: int, body: ItcLedgersIn, ctx: Ctx = Depends(current_ctx)):
    """Save which ledgers are ITC ledgers, head by head, for a GSTIN; nothing ticked goes back to the name match."""
    from app.audit import itc_ledgers as il
    from app.audit import regs

    o = _org(ctx, org_id, "prepare")
    key = regs.key(ctx.db, o, body.gstin)
    hs = il.HEADS + (il.SETOFF,)
    new = {h: getattr(body, h) for h in hs}
    dup = {n for h in hs for n in new[h] if sum(n in new[x] for x in hs) > 1}
    if dup:
        raise HTTPException(400, f"A ledger can count under one head only: {', '.join(sorted(dup))}")
    before = il.get_map(o, key)
    il.set_map(ctx.db, o, key, new)
    audit(ctx.db, ctx.user, "audit.itc_ledgers", "org", o.id, client_id=o.client_id, org_id=o.id,
          before={"gstin": key, "map": before}, after={"gstin": key, "map": il.get_map(o, key)})
    ctx.db.flush()
    return get_itc_ledgers(org_id, body.gstin, ctx)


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


KIND_LABEL = {"GSTR1": "GSTR-1", "GSTR1A": "GSTR-1A", "GSTR3B": "GSTR-3B", "GSTR2A": "GSTR-2A", "GSTR2B": "GSTR-2B"}


def _rlabel(kind: str, period: str | None) -> str:
    from app.audit.recon import label

    return f"{KIND_LABEL.get(kind, kind)} {label(period) if period else '(month not known)'}"


def _read_stored(client, key: str, name: str, gstins: list[str] | None = None) -> tuple[dict, list[str]]:
    """gstins: the company's registrations (app.audit.regs); a return of any of them is its own."""
    from app.audit.returns import read_return
    from app.core.storage import storage

    r = read_return(storage.path(key), name)
    warn = list(r["warnings"])
    own = gstins or ([client.gstin] if client and client.gstin else [])
    if client and client.gstin and r["gstin"] and r["gstin"] not in own:
        warn.append(f"GSTIN {r['gstin']} is not {client.name}'s ({', '.join(own)}). If it is another registration of the company, add it "
                    "in Sales › Marketplaces › GST registrations (or run Sync from Zoho for a Zoho Location)")
    elif client and not client.gstin and r["gstin"]:
        warn.append(f"{client.name} has no GSTIN entered, so the app can't check this return is its own (it is for GSTIN {r['gstin']}). "
                    "Enter the GSTIN on the Bills page or in Admin")
    return r, warn


def _gstins(ctx: Ctx, org: Org) -> list[str]:
    from app.audit import regs

    return [r["gstin"] for r in regs.registrations(ctx.db, org)]


@router.get("/orgs/{org_id}/gst-registrations")
def gst_registrations(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """The company's GSTINs, main one first, for the GSTIN picker on Audit › GST."""
    from app.audit import regs

    o = _org(ctx, org_id, "view")
    return {"registrations": regs.registrations(ctx.db, o), "main": regs.main_gstin(ctx.db, o)}


def _return_data(r: dict) -> dict:
    return {"tables": r["tables"], "docs": r["docs"], **({"with_1a": True} if r.get("with_1a") else {}),
            **({"hsn": r["hsn"]} if r.get("hsn") else {})}


def _new_return(ctx: Ctx, client_id: int, org: Org, u, r: dict, warn: list[str]):
    from app.audit.recon import fy_of_period
    from app.models import ReturnFile

    rf = ReturnFile(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, kind=r["kind"], period=r["period"],
                    fy=fy_of_period(r["period"]) if r["period"] else None, gstin=r["gstin"], source=r["source"], filename=u.filename[:255],
                    upload_id=u.id, data=_return_data(r), warnings=warn, uploaded_by=ctx.user.id)
    ctx.db.add(rf)
    ctx.db.flush()
    return rf


async def _received(ctx: Ctx, client_id: int, org_id: int, files: list[UploadFile]):
    """The org, the client and the returns sent (zips expanded), each saved as an Upload and read; or why one was left out."""
    from pathlib import Path

    from app.core.config import get_settings as app_settings
    from app.core.storage import scan_for_viruses, storage
    from app.ingest.parser import ProfileError
    from app.models import Upload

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
    read = []
    for name, data in items:
        key, sha = storage.save(ctx.user.firm_id or 0, name, data)
        try:
            r, warn = _read_stored(client, key, name, _gstins(ctx, org))
        except ProfileError as e:
            skipped.append({"filename": name, "reason": str(e)})
            continue
        except Exception:  # noqa: BLE001 - a damaged or renamed file
            skipped.append({"filename": name, "reason": "couldn't be read; download it again from the GST portal"})
            continue
        u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=name, storage_key=key, sha256=sha, size=len(data),
                   scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
        ctx.db.add(u)
        ctx.db.flush()
        read.append((u, r, warn))
    return org, client, read, skipped


@router.post("/clients/{client_id}/gst-returns")
async def upload_returns(client_id: int, org_id: int = Form(...), files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """A folder (or files, or a zip) of GSTR-1, GSTR-3B, GSTR-2A and GSTR-2B returns, any months: each is read and kept at once.
    The screen uses check + confirm instead, so the user sees what was read first."""
    org, _, read, skipped = await _received(ctx, client_id, org_id, files)
    added = [_new_return(ctx, client_id, org, u, r, warn) for u, r, warn in read]
    audit(ctx.db, ctx.user, "audit.returns_upload", "org", org.id, client_id=client_id, org_id=org.id,
          after={"added": [{"file": f.filename, "kind": f.kind, "period": f.period} for f in added], "skipped": skipped})
    return {"added": [_file_out(f) for f in added], "skipped": skipped}


def _issues(ctx: Ctx, org: Org, props: list[dict]) -> None:
    """Points the user should see before the returns are kept: each prop gets issues [{level, text}] and take (ticked or not)."""
    from app.models import ReturnFile, Upload

    on_file = list(ctx.db.execute(select(ReturnFile, Upload.sha256).join(Upload, Upload.id == ReturnFile.upload_id, isouter=True)
                                  .where(ReturnFile.org_id == org.id).order_by(ReturnFile.id)))
    from app.audit import regs

    main = regs.main_gstin(ctx.db, org)
    several = len(regs.registrations(ctx.db, org)) > 1
    latest: dict = {}
    same: dict = {}
    for f, sha in on_file:
        latest[(f.kind, f.period, regs.clean(f.gstin) or main)] = f
        if sha:
            same.setdefault((sha, f.kind, f.period), f)
    for i, p in enumerate(props):
        iss, take = [], True
        g = regs.clean(p.get("gstin")) or main
        lab = _rlabel(p["kind"], p["period"])
        if several:
            p["label"] = f"{lab} · {g}"
        for w in p["warnings"]:
            iss.append({"level": "warn", "text": w})
        if not p["period"]:
            take = False
        if p["name_period"] and p["period"] and p["name_period"] != p["period"]:
            iss.append({"level": "warn", "text": f"The file name says {_rlabel(p['kind'], p['name_period']).split(' ', 1)[1]}, but the return "
                                                 f"inside is for {lab.split(' ', 1)[1]}. It will be kept as {lab}."})
        dup = same.get((p["sha"], p["kind"], p["period"]))
        twin = next((q for q in props[:i] if q["sha"] == p["sha"]), None)
        if dup is not None:
            iss.append({"level": "info", "text": f"Already on file: the same file as {dup.filename}."})
            take = False
        elif twin is not None:
            iss.append({"level": "info", "text": f"The same file as {twin['filename']} in this upload."})
            take = False
        else:
            old = latest.get((p["kind"], p["period"], g))
            if old is not None and p["period"]:
                iss.append({"level": "warn", "text": f"Replaces {old.filename}, the {lab} on file (uploaded {old.created_at:%d-%b-%Y})."})
            later = [q for q in props[i + 1:] if (q["kind"], q["period"], regs.clean(q.get("gstin")) or main) == (p["kind"], p["period"], g)
                     and q["sha"] != p["sha"]]
            if later and p["period"]:
                iss.append({"level": "warn", "text": f"{later[-1]['filename']} in this upload is also the {lab}; the one lower in the "
                                                     "list is used. Untick the one you don't want."})
        if p["kind"] == "GSTR1A" and p["period"]:
            cons = any(q.get("with_1a") and q["period"] == p["period"] and (regs.clean(q.get("gstin")) or main) == g for q in props) or \
                (latest.get(("GSTR1", p["period"], g)) is not None and (latest[("GSTR1", p["period"], g)].data or {}).get("with_1a"))
            iss.append({"level": "info", "text": (f"A GSTR-1A. The consolidated GSTR-1 + GSTR-1A summary for {lab.split(' ', 1)[1]} already "
                                                  "includes it, so it won't be added again.") if cons else
                        f"A GSTR-1A: it will be added to the GSTR-1 for {lab.split(' ', 1)[1]}."})
        if p.get("with_1a"):
            iss.append({"level": "info", "text": "The consolidated GSTR-1 + GSTR-1A summary: the month's GSTR-1A is already in it."})
        p["issues"], p["take"] = iss, take


@router.post("/clients/{client_id}/gst-returns/check")
async def check_returns(client_id: int, org_id: int = Form(...), files: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    """Read the returns sent and say what was found, without keeping them: the user confirms (gst-returns/confirm)."""
    org, _, read, skipped = await _received(ctx, client_id, org_id, files)
    props = [{"upload_id": u.id, "filename": u.filename, "sha": u.sha256, "kind": r["kind"], "period": r["period"], "gstin": r["gstin"],
              "name_period": r.get("name_period"), "source": r["source"], "with_1a": bool(r.get("with_1a")), "warnings": warn,
              "label": _rlabel(r["kind"], r["period"])} for u, r, warn in read]
    _issues(ctx, org, props)
    for p in props:
        p.pop("sha")
    return {"items": props, "skipped": skipped}


class ConfirmIn(BaseModel):
    org_id: int
    upload_ids: list[int]


@router.post("/clients/{client_id}/gst-returns/confirm")
def confirm_returns(client_id: int, body: ConfirmIn, ctx: Ctx = Depends(current_ctx)):
    """Keep the checked returns the user ticked, in the order given (for a month, the last one kept is used)."""
    from app.ingest.parser import ProfileError
    from app.models import ReturnFile, Upload

    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    client = ctx.db.get(Client, client_id)
    added, skipped = [], []
    for uid in body.upload_ids:
        u = ctx.db.get(Upload, uid)
        if not u or u.client_id != client_id:
            raise HTTPException(400, "That upload is not this client's")
        if ctx.db.scalar(select(ReturnFile.id).where(ReturnFile.upload_id == u.id)):
            skipped.append({"filename": u.filename, "reason": "already kept"})
            continue
        try:
            r, warn = _read_stored(client, u.storage_key, u.filename, _gstins(ctx, org))
        except (ProfileError, Exception):  # noqa: BLE001
            skipped.append({"filename": u.filename, "reason": "couldn't be read"})
            continue
        added.append(_new_return(ctx, client_id, org, u, r, warn))
    audit(ctx.db, ctx.user, "audit.returns_upload", "org", org.id, client_id=client_id, org_id=org.id,
          after={"added": [{"file": f.filename, "kind": f.kind, "period": f.period} for f in added], "skipped": skipped})
    return {"added": [_file_out(f) for f in added], "skipped": skipped}


@router.get("/orgs/{org_id}/gst-returns")
def list_returns(org_id: int, ctx: Ctx = Depends(current_ctx)):
    from app.models import ReturnFile

    o = _org(ctx, org_id, "view")
    from app.audit import regs

    main = regs.main_gstin(ctx.db, o)
    fs = list(ctx.db.scalars(select(ReturnFile).where(ReturnFile.org_id == o.id).order_by(ReturnFile.period, ReturnFile.kind, ReturnFile.id)))
    latest = {}
    for f in fs:
        latest[(f.kind, f.period, regs.clean(f.gstin) or main)] = f.id
    return [{**_file_out(f), "registration": regs.clean(f.gstin) or main,
             "replaced": latest.get((f.kind, f.period, regs.clean(f.gstin) or main)) != f.id} for f in fs]


def _nonzero(tables: dict | None) -> dict:
    out = {}
    for k, v in (tables or {}).items():
        if isinstance(v, dict):
            v = {h: round(float(x or 0), 2) for h, x in v.items() if isinstance(x, (int, float)) and abs(float(x or 0)) >= 0.005}
            if v:
                out[k] = v
    return out


SEC_LABEL = {"b2b": "B2B", "b2b_rcm": "B2B reverse charge", "b2cl": "B2CL", "b2cs": "B2CS", "exp": "exports", "sez": "SEZ", "nil": "nil",
             "exempt": "exempt", "nongst": "non-GST", "notes": "credit/debit notes"}


def _diff_text(old: dict, new: dict) -> str:
    """'B2CS 0.00 → 15,000.00; 3.1(b) 0.00 → 11,75,368.04': the taxable value (or the first head) of each table that changed."""
    parts = []
    for k in sorted(set(old) | set(new)):
        a, b = old.get(k, {}), new.get(k, {})
        if a == b:
            continue
        h = "taxable" if ("taxable" in a or "taxable" in b) else next(iter(b or a), "taxable")
        name = SEC_LABEL.get(k) or (f"3.1({k[-1]})" if re.fullmatch(r"3\.1[a-e]", k) else k)
        parts.append(f"{name} {a.get(h, 0):,.2f} → {b.get(h, 0):,.2f}")
    return "; ".join(parts[:6]) + ("; …" if len(parts) > 6 else "")


@router.post("/orgs/{org_id}/gst-returns/reread")
def reread_returns(org_id: int, apply: bool = True, ctx: Ctx = Depends(current_ctx)):
    """Read every stored return of the org again with the current readers (after a reader fix); the files are not uploaded again.
    apply=false only says what would change, for the user to confirm."""
    from app.audit.recon import fy_of_period
    from app.ingest.parser import ProfileError
    from app.models import ReturnFile, Upload

    org = ctx.db.get(Org, org_id)
    if not org:
        raise HTTPException(404, "Org not found")
    require(ctx, org.client_id, MOD, "prepare")
    client = ctx.db.get(Client, org.client_id)
    changed, failed, details, quiet = [], [], [], 0
    for rf in ctx.db.scalars(select(ReturnFile).where(ReturnFile.org_id == org.id).order_by(ReturnFile.id)):
        u = ctx.db.get(Upload, rf.upload_id) if rf.upload_id else None
        if u is None:
            continue
        try:
            r, warn = _read_stored(client, u.storage_key, rf.filename, _gstins(ctx, org))
        except ProfileError as e:
            failed.append({"filename": rf.filename, "reason": str(e)})
            continue
        except Exception:  # noqa: BLE001
            failed.append({"filename": rf.filename, "reason": "couldn't be read"})
            continue
        data = _return_data(r)
        if (rf.kind, rf.period, rf.gstin, rf.data, rf.warnings or []) == (r["kind"], r["period"], r["gstin"], data, warn):
            continue
        what = []
        if (rf.kind, rf.period) != (r["kind"], r["period"]):
            what.append(f"was {_rlabel(rf.kind, rf.period)}, now {_rlabel(r['kind'], r['period'])}")
        if _nonzero((rf.data or {}).get("tables")) != _nonzero(data["tables"]):
            what.append("amounts read differently: " + _diff_text(_nonzero((rf.data or {}).get("tables")), _nonzero(data["tables"])))
        if what or warn != (rf.warnings or []):  # else only empty tables were added: kept quietly
            changed.append(rf.filename)
            details.append({"id": rf.id, "filename": rf.filename, "label": _rlabel(r["kind"], r["period"]), "changes": what,
                            "warnings": warn})
        else:
            quiet += 1
        if apply:
            rf.kind, rf.period, rf.gstin, rf.source, rf.data, rf.warnings = r["kind"], r["period"], r["gstin"], r["source"], data, warn
            rf.fy = fy_of_period(r["period"]) if r["period"] else None
    if apply:
        audit(ctx.db, ctx.user, "audit.returns_reread", "org", org.id, client_id=org.client_id, org_id=org.id,
              after={"changed": changed, "failed": failed})
    return {"changed": changed, "failed": failed, "details": details, "quiet": quiet}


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
    source: str | None = None  # as for a run: zoho | upload
    gstin: str = ""  # the registration; "" = the main GSTIN, "*" = all of them added together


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
    from app.audit import regs
    from app.audit.recon import reg_of

    gst = reg_of(r) or (regs.main_gstin(ctx.db, org) if org else "")
    out = {"id": r.id, "client_id": r.client_id, "org_id": r.org_id, "org_name": org.name if org else None, "fy": r.fy, "status": r.status,
           "gstin": gst,
           "stats": r.stats or {}, "created_at": r.created_at.isoformat(),
           "job": {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message} if job else None}
    if full and r.result:
        from app.audit import itc_review

        annual = itc_review.annual_view(ctx.db, org, r.fy, gst, r.result.get("annual") or {}) if org else r.result.get("annual") or {}
        out["result"] = {**r.result, "annual_rows": annual_rows(annual, r.overrides)}
        if gst != regs.ALL and org:
            from app.audit import annual_lock

            lk = annual_lock.locked(ctx.db, r.org_id, r.fy, regs.key(ctx.db, org, gst))
            if lk is not None:
                snap = (lk.totals or {}).get("annual") or {}
                out["result"]["annual_rows"] = snap.get("rows") or out["result"]["annual_rows"]
                out["annual_locked"] = annual_lock.info(ctx.db, lk)
    return out


def _not_locked(ctx: Ctx, r) -> None:
    """Refuse a change to a run's annual ITC statement once its year is locked."""
    from app.audit import annual_lock, regs
    from app.audit.recon import reg_of

    org = ctx.db.get(Org, r.org_id)
    gst = reg_of(r) or (regs.main_gstin(ctx.db, org) if org else "")
    if gst != regs.ALL and org and annual_lock.locked(ctx.db, r.org_id, r.fy, regs.key(ctx.db, org, gst)):
        raise HTTPException(409, f"The annual working for FY {r.fy} is locked: a firm admin must unlock it first")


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
    src = _source(ctx, org, body.source)
    g, _ = _reg(ctx, org, body.gstin, allow_all=True)
    if ctx.db.scalar(select(ReturnReco).where(ReturnReco.org_id == org.id, ReturnReco.status == "running")) or \
            ctx.db.scalar(select(AuditRun).where(AuditRun.org_id == org.id, AuditRun.status == "running")):
        raise HTTPException(409, "Something is already reading this org's books; wait for it to finish")
    from app.audit.recon import recos_for

    prev = next(iter(recos_for(ctx.db, org.id, body.fy, g)), None)
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="returns_reco", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    r = ReturnReco(firm_id=ctx.user.firm_id, client_id=client_id, org_id=org.id, fy=body.fy, status="running", job_id=job.id,
                   created_by=ctx.user.id, overrides=(prev.overrides if prev else None), stats={"source": src, "gstin": g})
    ctx.db.add(r)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "audit.returns_reco", "return_reco", r.id, client_id=client_id, org_id=org.id,
          after={"fy": body.fy, "source": src, "gstin": g})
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
    _not_locked(ctx, r)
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
    from app.audit import itc_review

    from app.audit import regs
    from app.audit.recon import reg_of

    gst = reg_of(r) or (regs.main_gstin(ctx.db, org) if org else "")
    annual = itc_review.annual_view(ctx.db, org, r.fy, gst, (r.result or {}).get("annual") or {}) if org else (r.result or {}).get("annual")
    data = recon_excel.workbook(r, client.name if client else "", org.name if org else "", client.gstin if client else "", annual=annual)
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


# ---- ITC review: a status per 2A/2B and books document, approved per year -------------------------------------------
def _fy_ok(fy: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}", fy or "") or int(fy[5:]) != (int(fy[:4]) + 1) % 100:
        raise HTTPException(400, "Financial year should look like 2025-26")
    return fy


def _reg(ctx: Ctx, org: Org, gstin: str | None, allow_all: bool = False) -> tuple[str, str]:
    """(the GSTIN, how it is stored) for a registration asked for: the main GSTIN when none is given."""
    from app.audit import regs

    try:
        g = regs.pick(ctx.db, org, gstin, allow_all)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return g, ("*" if g == regs.ALL else regs.key(ctx.db, org, g))


def _review_out(ctx: Ctx, org: Org, fy: str, gstin: str = "") -> dict:
    from app.audit import itc_review as ir
    from app.audit.recon import recos_for

    g, reg = _reg(ctx, org, gstin)
    lines = ir.lines_of(ctx.db, org.id, fy, reg)
    ids = {ln.set_by for ln in lines if ln.set_by}
    appr = ir.approval(ctx.db, org.id, fy, reg=reg)
    py_appr = ir.approval(ctx.db, org.id, ir.prev_fy(fy), reg=reg)
    if appr:
        ids.add(appr.approved_by)
    users = {u.id: u.name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    py_count = len(ir.lines_of(ctx.db, org.id, ir.prev_fy(fy), reg))
    last = next(iter(recos_for(ctx.db, org.id, fy, g)), None)
    live = [ln for ln in lines if ln.seen]
    from app.models import ReturnFile

    inward = ctx.db.scalar(select(func.count()).select_from(ReturnFile).where(ReturnFile.org_id == org.id, ReturnFile.fy == fy,
                                                                               ReturnFile.kind.in_(("GSTR2A", "GSTR2B"))))
    return {"org_id": org.id, "fy": fy, "gstin": g, "inward_files": inward or 0, "statuses": ir.STATUSES, "groups": ir.GROUPS,
            "deadline": ir.deadline(fy).isoformat(),
            "lines": [ir.line_out(ln, users) for ln in lines], "totals": ir.totals(live),
            "approval": {"by": users.get(appr.approved_by), "at": appr.approved_at.isoformat(), "totals": appr.totals} if appr else None,
            "py": {"fy": ir.prev_fy(fy), "lines": py_count, "approved": bool(py_appr)},
            "reco": {"id": last.id, "status": last.status, "created_at": last.created_at.isoformat(),
                     "review": (last.stats or {}).get("itc_review")} if last else None,
            "can_unlock": ctx.is_firm_admin}


@router.get("/orgs/{org_id}/itc-review")
def get_review(org_id: int, fy: str, gstin: str = "", ctx: Ctx = Depends(current_ctx)):
    return _review_out(ctx, _org(ctx, org_id, "view"), _fy_ok(fy), gstin)


class ReviewLinesIn(BaseModel):
    fy: str
    ids: list[int]
    status: str | None = None  # None takes the line back to the suggestion
    note: str | None = None
    gstin: str = ""


@router.put("/orgs/{org_id}/itc-review/lines")
def put_review_lines(org_id: int, body: ReviewLinesIn, ctx: Ctx = Depends(current_ctx)):
    from app.audit import itc_review as ir
    from app.models import ItcLine

    org, fy = _org(ctx, org_id, "prepare"), _fy_ok(body.fy)
    g, reg = _reg(ctx, org, body.gstin)
    if ir.approval(ctx.db, org.id, fy, reg=reg):
        raise HTTPException(409, f"FY {fy} is approved; a firm admin must unlock it before statuses change")
    if body.status is not None and body.status not in ir.STATUSES:
        raise HTTPException(400, "Unknown status")
    lines = list(ctx.db.scalars(select(ItcLine).where(ItcLine.org_id == org.id, ItcLine.reg == reg, ItcLine.fy == fy, ItcLine.id.in_(body.ids))))
    if len(lines) != len(set(body.ids)):
        raise HTTPException(404, "Some lines were not found")
    before = {ln.id: [ln.status, ln.note] for ln in lines}
    ir.set_status(lines, body.status, body.note, ctx.user.id)
    audit(ctx.db, ctx.user, "audit.itc_review_status", "org", org.id, client_id=org.client_id, org_id=org.id,
          before=before, after={"fy": fy, "gstin": g, "ids": body.ids, "status": body.status, "note": body.note})
    ctx.db.flush()
    return _review_out(ctx, org, fy, g)


class FyIn(BaseModel):
    fy: str
    gstin: str = ""


@router.post("/orgs/{org_id}/itc-review/approve")
def approve_review(org_id: int, body: FyIn, ctx: Ctx = Depends(current_ctx)):
    from app.audit import itc_review as ir

    org, fy = _org(ctx, org_id, "approve"), _fy_ok(body.fy)
    g, reg = _reg(ctx, org, body.gstin)
    if ir.approval(ctx.db, org.id, fy, reg=reg):
        raise HTTPException(409, f"FY {fy} is already approved")
    if not ir.lines_of(ctx.db, org.id, fy, reg):
        raise HTTPException(400, f"There is nothing to approve for FY {fy}: run GST returns vs books for the year first")
    try:
        a = ir.approve(ctx.db, org.firm_id, org.client_id, org.id, fy, ctx.user.id, reg)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit(ctx.db, ctx.user, "audit.itc_review_approve", "org", org.id, client_id=org.client_id, org_id=org.id,
          after={"fy": fy, "gstin": g, "totals": a.totals})
    ctx.db.flush()
    return _review_out(ctx, org, fy, g)


@router.delete("/orgs/{org_id}/itc-review/approve")
def unlock_review(org_id: int, fy: str, gstin: str = "", ctx: Ctx = Depends(current_ctx)):
    from app.audit import itc_review as ir

    org, fy = _org(ctx, org_id, "view"), _fy_ok(fy)
    g, reg = _reg(ctx, org, gstin)
    if not ctx.is_firm_admin:
        raise HTTPException(403, "Only a firm admin can unlock an approved year")
    a = ir.approval(ctx.db, org.id, fy, reg=reg)
    if not a:
        raise HTTPException(404, f"FY {fy} is not approved")
    if ir.approval(ctx.db, org.id, fy, "annual", reg):
        raise HTTPException(409, f"The annual working for FY {fy} is locked: unlock it first")
    audit(ctx.db, ctx.user, "audit.itc_review_unlock", "org", org.id, client_id=org.client_id, org_id=org.id,
          before={"fy": fy, "gstin": g, "totals": a.totals})
    ctx.db.delete(a)
    ctx.db.flush()
    return _review_out(ctx, org, fy, g)


@router.get("/orgs/{org_id}/itc-review/excel")
def review_excel(org_id: int, fy: str, gstin: str = "", ctx: Ctx = Depends(current_ctx)):
    from app.audit import itc_review_excel

    org, fy = _org(ctx, org_id, "view"), _fy_ok(fy)
    client = ctx.db.get(Client, org.client_id)
    out = _review_out(ctx, org, fy, gstin)
    data = itc_review_excel.workbook(out, client.name if client else "", out["gstin"])
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"ITC_review_{client.name if client else ''}_{out['gstin']}_FY{fy}").strip("_")
    audit(ctx.db, ctx.user, "audit.itc_review_excel", "org", org.id, client_id=org.client_id, org_id=org.id, after={"fy": fy})
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'})


# ---- GSTR-1 approval, and GSTR-9 / GSTR-9C from the approved year ------------------------------------------------
@router.post("/orgs/{org_id}/gstr1-approval")
def approve_gstr1(org_id: int, body: FyIn, ctx: Ctx = Depends(current_ctx)):
    from app.audit import itc_review as ir
    from app.models import GstApproval, ReturnReco

    from app.audit.recon import recos_for

    org, fy = _org(ctx, org_id, "approve"), _fy_ok(body.fy)
    g, reg = _reg(ctx, org, body.gstin)
    if ir.approval(ctx.db, org.id, fy, "gstr1", reg):
        raise HTTPException(409, f"GSTR-1 for FY {fy} is already approved")
    rec = next(iter(recos_for(ctx.db, org.id, fy, g, ("ready",))), None)
    if not rec or not rec.result:
        raise HTTPException(400, f"Run GST returns vs books for FY {fy} first (a complete run)")
    tables = {t["code"]: t for t in rec.result.get("tables") or []}
    t = tables.get("r1_books")
    totals = {"reco_id": rec.id, **({m["key"]: t["total"][i] for i, m in enumerate(t["measures"])} if t else {})}
    a = GstApproval(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, reg=reg, fy=fy, area="gstr1", totals=totals,
                    approved_by=ctx.user.id)
    ctx.db.add(a)
    audit(ctx.db, ctx.user, "audit.gstr1_approve", "org", org.id, client_id=org.client_id, org_id=org.id,
          after={"fy": fy, "gstin": g, "totals": totals})
    ctx.db.flush()
    return _gstr9_out(ctx, org, fy, g)


@router.delete("/orgs/{org_id}/gstr1-approval")
def unlock_gstr1(org_id: int, fy: str, gstin: str = "", ctx: Ctx = Depends(current_ctx)):
    from app.audit import itc_review as ir

    org, fy = _org(ctx, org_id, "view"), _fy_ok(fy)
    g, reg = _reg(ctx, org, gstin)
    if not ctx.is_firm_admin:
        raise HTTPException(403, "Only a firm admin can unlock an approved year")
    a = ir.approval(ctx.db, org.id, fy, "gstr1", reg)
    if not a:
        raise HTTPException(404, f"GSTR-1 for FY {fy} is not approved")
    if ir.approval(ctx.db, org.id, fy, "annual", reg):
        raise HTTPException(409, f"The annual working for FY {fy} is locked: unlock it first")
    audit(ctx.db, ctx.user, "audit.gstr1_unlock", "org", org.id, client_id=org.client_id, org_id=org.id,
          before={"fy": fy, "gstin": g, "totals": a.totals})
    ctx.db.delete(a)
    ctx.db.flush()
    return _gstr9_out(ctx, org, fy, g)


def _annual_rec(ctx: Ctx, org: Org, fy: str, create: bool = False, reg: str = ""):
    from app.models import GstAnnual

    a = ctx.db.scalar(select(GstAnnual).where(GstAnnual.org_id == org.id, GstAnnual.reg == reg, GstAnnual.fy == fy))
    if a is None and create:
        a = GstAnnual(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, reg=reg, fy=fy, overrides={})
        ctx.db.add(a)
        ctx.db.flush()
    return a


def _gstr9_out(ctx: Ctx, org: Org, fy: str, gstin: str = "") -> dict:
    from app.audit import gstr9
    from app.audit import itc_review as ir

    g, reg = _reg(ctx, org, gstin)
    appr = {}
    for area in ("gstr1", "itc"):
        a = ir.approval(ctx.db, org.id, fy, area, reg)
        if a:
            u = ctx.db.get(User, a.approved_by)
            appr[area] = {"by": u.name if u else "", "at": a.approved_at.isoformat()}
    from app.audit import annual_lock
    from app.audit.recon import recos_for

    missing = gstr9.gate(ctx.db, org.id, fy, reg)
    out = {"org_id": org.id, "fy": fy, "gstin": g, "approvals": appr, "missing": missing, "can_unlock": ctx.is_firm_admin}
    lk = annual_lock.locked(ctx.db, org.id, fy, reg)
    if lk is not None:
        snap = lk.totals or {}
        out["locked"] = annual_lock.info(ctx.db, lk)
        out.update(snap.get("forms") or {})
        out["approvals"] = snap.get("approvals") or appr
        out["missing"] = []
        last = next(iter(recos_for(ctx.db, org.id, fy, g, ("ready", "partial"))), None)
        if last and last.id != out["locked"]["reco_id"]:
            out["newer_run"] = last.id
        return out
    if not missing:
        a = _annual_rec(ctx, org, fy, reg=reg)
        out.update(gstr9.prepare(ctx.db, org.id, fy, a.overrides if a else None, g))
    return out


@router.get("/orgs/{org_id}/gstr9")
def get_gstr9(org_id: int, fy: str, gstin: str = "", ctx: Ctx = Depends(current_ctx)):
    return _gstr9_out(ctx, _org(ctx, org_id, "view"), _fy_ok(fy), gstin)


class HeadsIn(BaseModel):
    taxable: float | None = None
    cgst: float | None = None
    sgst: float | None = None
    igst: float | None = None
    cess: float | None = None
    note: str = ""


class Gstr9In(BaseModel):
    fy: str
    form: str  # gstr9 | gstr9c
    lines: dict[str, HeadsIn | None]  # code -> figures, or null to go back to the worked-out figure
    gstin: str = ""


@router.put("/orgs/{org_id}/gstr9")
def put_gstr9(org_id: int, body: Gstr9In, ctx: Ctx = Depends(current_ctx)):
    from app.audit import gstr9

    org, fy = _org(ctx, org_id, "prepare"), _fy_ok(body.fy)
    g, reg = _reg(ctx, org, body.gstin)
    if gstr9.gate(ctx.db, org.id, fy, reg):
        raise HTTPException(409, "Approve GSTR-1 vs books and the ITC review first")
    from app.audit import annual_lock

    if annual_lock.locked(ctx.db, org.id, fy, reg):
        raise HTTPException(409, f"The annual working for FY {fy} is locked: a firm admin must unlock it first")
    spec = {"gstr9": gstr9.GSTR9, "gstr9c": gstr9.GSTR9C}.get(body.form)
    if spec is None:
        raise HTTPException(400, "Unknown form")
    editable = {c for c, _, op in spec if op in ("", "in")}
    a = _annual_rec(ctx, org, fy, create=True, reg=reg)
    ov = {k: dict(v) for k, v in (a.overrides or {}).items()}
    cur = dict(ov.get(body.form) or {})
    for code, v in body.lines.items():
        if code not in editable:
            raise HTTPException(400, f"{code} is worked out from other lines and can't be changed")
        if v is None:
            cur.pop(code, None)
            continue
        if not v.note.strip():
            raise HTTPException(400, f"Say where the figure for {code} comes from")
        cur[code] = {**{k: getattr(v, k) or 0.0 for k in gstr9.H}, "note": v.note.strip()[:500], "by": ctx.user.name,
                     "at": datetime.now(timezone.utc).isoformat()}
    before = a.overrides
    ov[body.form] = cur
    a.overrides, a.updated_by = ov, ctx.user.id
    audit(ctx.db, ctx.user, "audit.gstr9_lines", "org", org.id, client_id=org.client_id, org_id=org.id, before=before,
          after={**ov, "gstin": g})
    ctx.db.flush()
    return _gstr9_out(ctx, org, fy, g)


@router.get("/orgs/{org_id}/gstr9/excel")
def gstr9_excel(org_id: int, fy: str, gstin: str = "", ctx: Ctx = Depends(current_ctx)):
    from app.audit import gstr9_excel as gx

    org, fy = _org(ctx, org_id, "view"), _fy_ok(fy)
    out = _gstr9_out(ctx, org, fy, gstin)
    if out["missing"]:
        raise HTTPException(409, "; ".join(out["missing"]))
    client = ctx.db.get(Client, org.client_id)
    data = gx.workbook(out, client.name if client else "", out["gstin"])
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"GSTR-9_9C_{client.name if client else ''}_{out['gstin']}_FY{fy}").strip("_")
    audit(ctx.db, ctx.user, "audit.gstr9_excel", "org", org.id, client_id=org.client_id, org_id=org.id, after={"fy": fy})
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'})


# ---- the whole annual working: lock and one Excel ------------------------------------------------------------------
@router.post("/orgs/{org_id}/annual-working/lock")
def lock_annual(org_id: int, body: FyIn, ctx: Ctx = Depends(current_ctx)):
    from app.audit import annual_lock

    org, fy = _org(ctx, org_id, "approve"), _fy_ok(body.fy)
    g, reg = _reg(ctx, org, body.gstin)
    if annual_lock.locked(ctx.db, org.id, fy, reg):
        raise HTTPException(409, f"The annual working for FY {fy} is already locked")
    try:
        a = annual_lock.lock(ctx.db, org, fy, g, ctx.user.id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit(ctx.db, ctx.user, "audit.annual_lock", "org", org.id, client_id=org.client_id, org_id=org.id,
          after={"fy": fy, "gstin": g, "reco_id": (a.totals.get("reco") or {}).get("id")})
    ctx.db.flush()
    return _gstr9_out(ctx, org, fy, g)


class UnlockIn(BaseModel):
    fy: str
    gstin: str = ""
    reason: str


@router.post("/orgs/{org_id}/annual-working/unlock")
def unlock_annual(org_id: int, body: UnlockIn, ctx: Ctx = Depends(current_ctx)):
    from app.audit import annual_lock

    org, fy = _org(ctx, org_id, "view"), _fy_ok(body.fy)
    g, reg = _reg(ctx, org, body.gstin)
    if not ctx.is_firm_admin:
        raise HTTPException(403, "Only a firm admin can unlock a locked year")
    if not body.reason.strip():
        raise HTTPException(400, "Say why the working is unlocked")
    a = annual_lock.locked(ctx.db, org.id, fy, reg)
    if not a:
        raise HTTPException(404, f"The annual working for FY {fy} is not locked")
    audit(ctx.db, ctx.user, "audit.annual_unlock", "org", org.id, client_id=org.client_id, org_id=org.id,
          before={"fy": fy, "gstin": g, "locked": annual_lock.info(ctx.db, a)}, after={"reason": body.reason.strip()[:500]})
    ctx.db.delete(a)
    ctx.db.flush()
    return _gstr9_out(ctx, org, fy, g)


@router.get("/orgs/{org_id}/annual-working/excel")
def annual_excel(org_id: int, fy: str, gstin: str = "", ctx: Ctx = Depends(current_ctx)):
    from app.audit import annual_excel as ax
    from app.audit import annual_lock

    org, fy = _org(ctx, org_id, "view"), _fy_ok(fy)
    g, _ = _reg(ctx, org, gstin)
    w, lk = annual_lock.working(ctx.db, org, fy, g)
    if not w.get("reco"):
        raise HTTPException(409, f"Run GST returns vs books for FY {fy} first")
    client = ctx.db.get(Client, org.client_id)
    data = ax.workbook(w, lk, client.name if client else "")
    tag = "FINAL" if lk else "DRAFT"
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"Annual_GST_working_{client.name if client else ''}_{w['gstin']}_FY{fy}_{tag}").strip("_")
    audit(ctx.db, ctx.user, "audit.annual_excel", "org", org.id, client_id=org.client_id, org_id=org.id, after={"fy": fy, "final": bool(lk)})
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'})
