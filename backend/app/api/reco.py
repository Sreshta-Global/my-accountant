"""Reco sessions: create and run, review (accept / reject / re-pair / split / note), export."""

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.audit import audit
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, require, require_any
from app.core.storage import storage
from app.export import zoho_payments
from app.jobs.runner import enqueue
from app.models import DepositAccount, ExportBatch, Firm, Job, Match, MatchItem, Org, Record, RecoSession, RuleSet, SourceProfile, Upload
from app.reco import service

router = APIRouter(prefix="/api", tags=["reco"])


# ---- helpers ------------------------------------------------------------------
def _session(ctx: Ctx, sid: int, action: str = "view") -> RecoSession:
    s = ctx.db.get(RecoSession, sid)
    if not s:
        raise HTTPException(404, "Reco session not found")
    require(ctx, s.client_id, "reco", action)
    return s


def _edit_lock(ctx: Ctx, s: RecoSession) -> None:
    if s.status != "ready":
        raise HTTPException(409, f"Session is {s.status}")
    if service.lock_is_held_by_other(s, ctx.user.id):
        raise HTTPException(423, "Another user is editing this session; you can view it")
    s.locked_by, s.locked_at = ctx.user.id, datetime.now(timezone.utc)


def _rec_out(r: Record) -> dict:
    return {
        "id": r.id, "side": r.side, "row_no": r.row_no, "date": r.date.isoformat() if r.date else None,
        "amount": str(r.amount), "reference": r.reference, "counterparty": r.counterparty, "mode": r.mode,
        "description": r.description, "excluded_reason": r.excluded_reason, "target_reference": r.target_reference,
        "target_customer": r.target_customer, "target_balance": str(r.target_balance) if r.target_balance is not None else None,
        "target_note": r.target_note, "payment_ref": r.payment_ref,
    }


def _match_out(m: Match) -> dict:
    return {
        "id": m.id, "kind": m.kind, "pass": m.pass_name, "score": m.score, "confidence": m.confidence, "reason": m.reason,
        "difference": str(m.difference), "status": m.status, "note": m.note, "exported": bool(m.export_batch_id),
        "decided_at": m.decided_at.isoformat() if m.decided_at else None,
        "left": [_rec_out(i.record) for i in m.items if i.side == "L"],
        "right": [_rec_out(i.record) for i in m.items if i.side == "R"],
    }


def _session_out(s: RecoSession, ctx: Ctx) -> dict:
    job = ctx.db.get(Job, s.job_id) if s.job_id else None
    up = {u.id: u.filename for u in ctx.db.scalars(select(Upload).where(Upload.id.in_([x for x in (s.left_upload_id, s.right_upload_id, s.zoho_upload_id) if x])))}
    org = ctx.db.get(Org, s.org_id)
    return {
        "id": s.id, "name": s.name, "client_id": s.client_id, "org_id": s.org_id, "org_name": org.name if org else None,
        "status": s.status, "stats": s.stats or {}, "deposit_to": s.deposit_to, "deposit_account_id": s.deposit_account_id,
        "input_type": s.input_type, "left_modes": (s.rules_snapshot or {}).get("left_modes"),
        "files": {"left": up.get(s.left_upload_id), "right": up.get(s.right_upload_id), "zoho": up.get(s.zoho_upload_id)},
        "labels": {"left": (s.rules_snapshot or {}).get("left_label", "Left"), "right": (s.rules_snapshot or {}).get("right_label", "Right")},
        "locked_by": s.locked_by, "created_at": s.created_at.isoformat(),
        "job": {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message} if job else None,
    }


# ---- sessions ------------------------------------------------------------------
class SessionIn(BaseModel):
    name: str
    org_id: int
    left_upload_id: int
    left_profile_id: int
    right_upload_id: int
    right_profile_id: int
    zoho_upload_id: int | None = None
    zoho_profile_id: int | None = None
    ruleset_id: int
    input_type: str = "A"
    deposit_account_id: int
    # Type A: which payment modes settle through this statement (overrides the rule set).
    left_modes: list[str] | None = None


@router.post("/clients/{client_id}/reco-sessions")
def create_session(client_id: int, body: SessionIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, "reco", "prepare")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    for uid in filter(None, (body.left_upload_id, body.right_upload_id, body.zoho_upload_id)):
        u = ctx.db.get(Upload, uid)
        if not u or u.client_id != client_id:
            raise HTTPException(400, "Upload does not belong to this client")
    for pid in filter(None, (body.left_profile_id, body.right_profile_id, body.zoho_profile_id)):
        if ctx.db.get(SourceProfile, pid) is None:
            raise HTTPException(400, "Unknown profile")
    rs = ctx.db.get(RuleSet, body.ruleset_id)
    if rs is None or (rs.client_id and rs.client_id != client_id):
        raise HTTPException(400, "Unknown rule set")
    if body.input_type not in ("A", "B"):
        raise HTTPException(400, "input_type must be A (billing sheet) or B (open invoices with reference)")
    if body.input_type == "B" and body.zoho_upload_id:
        raise HTTPException(400, "Type B already uses the Zoho open-invoice file; do not add a second Zoho file")
    dep = ctx.db.get(DepositAccount, body.deposit_account_id)
    if dep is None or dep.org_id != org.id or not dep.is_active:
        raise HTTPException(400, "Pick the Deposit To account from this org's list (Admin > Deposit accounts)")
    rules = dict(rs.config)
    if body.left_modes is not None:
        if not body.left_modes:
            raise HTTPException(400, "Pick at least one payment mode")
        rules["left_modes"] = body.left_modes
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="reco_run", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    data = body.model_dump(exclude={"left_modes"})
    s = RecoSession(firm_id=ctx.user.firm_id, client_id=client_id, created_by=ctx.user.id, rules_snapshot=rules,
                    status="running", job_id=job.id, deposit_to=dep.name, **data)
    ctx.db.add(s)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "reco.create", "reco_session", s.id, client_id=client_id, org_id=org.id,
          after={**body.model_dump(), "deposit_to": dep.name, "rules": rules})
    ctx.db.commit()  # the job runs in another transaction and must see these rows
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)  # the new transaction needs its scope again
    enqueue(job.id, ctx.user.firm_id)
    return _session_out(s, ctx)


@router.get("/clients/{client_id}/reco-sessions")
def list_sessions(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, "reco", "view")
    ss = ctx.db.scalars(select(RecoSession).where(RecoSession.client_id == client_id).order_by(RecoSession.id.desc()))
    return [_session_out(s, ctx) for s in ss]


@router.get("/reco-sessions/{sid}")
def get_session(sid: int, ctx: Ctx = Depends(current_ctx)):
    return _session_out(_session(ctx, sid), ctx)


@router.get("/reco-sessions/{sid}/review")
def review(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Everything the review screen needs in one call."""
    s = _session(ctx, sid)
    matches = list(ctx.db.scalars(
        select(Match).where(Match.session_id == s.id).options(selectinload(Match.items).selectinload(MatchItem.record))
        .order_by(Match.id)
    ))
    live = {i.record_id for m in matches if m.status != "rejected" for i in m.items}
    recs = list(ctx.db.scalars(select(Record).where(Record.session_id == s.id).order_by(Record.date, Record.id)))
    modes = {m.lower() for m in ((s.rules_snapshot or {}).get("left_modes") or [])}
    unmatched_l, unmatched_r, excluded = [], [], []
    for r in recs:
        if r.side == "L":
            if r.excluded_reason:
                excluded.append(_rec_out(r))
            elif r.id not in live and (not modes or (r.mode or "").lower() in modes):
                unmatched_l.append(_rec_out(r))
        elif r.id not in live:
            unmatched_r.append(_rec_out(r))
    return {
        "session": _session_out(s, ctx),
        "matches": [_match_out(m) for m in matches if m.status != "rejected"],
        "rejected": [_match_out(m) for m in matches if m.status == "rejected"],
        "unmatched_left": unmatched_l,
        "unmatched_right": unmatched_r,
        "excluded_left": excluded,
    }


@router.post("/reco-sessions/{sid}/rerun")
def rerun(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Re-propose matches for everything not yet accepted (accepted matches are kept)."""
    s = _session(ctx, sid, "prepare")
    _edit_lock(ctx, s)
    stats = service.run_engine(ctx.db, s)
    audit(ctx.db, ctx.user, "reco.rerun", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id, after=stats)
    return _session_out(s, ctx)


@router.post("/reco-sessions/{sid}/unlock")
def unlock(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid, "view")
    if s.locked_by == ctx.user.id or ctx.is_firm_admin:
        s.locked_by = s.locked_at = None
    return {"ok": True}


# ---- decisions -------------------------------------------------------------------
def _match(ctx: Ctx, mid: int, action: str) -> tuple[Match, RecoSession]:
    m = ctx.db.get(Match, mid)
    if not m:
        raise HTTPException(404, "Match not found")
    s = _session(ctx, m.session_id, action)
    _edit_lock(ctx, s)
    if m.export_batch_id:
        raise HTTPException(409, "Already exported to a Zoho sheet; it can no longer change")
    return m, s


def _decide(ctx: Ctx, m: Match, s: RecoSession, status: str, note: str | None = None) -> None:
    before = {"status": m.status, "note": m.note}
    m.status = status
    if note is not None:
        m.note = note
    m.decided_by, m.decided_at = ctx.user.id, datetime.now(timezone.utc)
    audit(ctx.db, ctx.user, f"match.{status}", "match", m.id, client_id=s.client_id, org_id=s.org_id, before=before,
          after={"status": status, "note": m.note, "score": m.score, "reason": m.reason,
                 "records": [i.record_id for i in m.items]})


class NoteIn(BaseModel):
    note: str | None = None


@router.post("/matches/{mid}/accept")
def accept(mid: int, body: NoteIn | None = None, ctx: Ctx = Depends(current_ctx)):
    m, s = _match(ctx, mid, "approve")
    _decide(ctx, m, s, "accepted", body.note if body else None)
    service.refresh_stats(ctx.db, s)
    return _match_out(m)


@router.post("/matches/{mid}/reject")
def reject(mid: int, body: NoteIn | None = None, ctx: Ctx = Depends(current_ctx)):
    """Reject a proposal (or undo an acceptance). Its records go back to unmatched."""
    m, s = _match(ctx, mid, "prepare")
    if m.status == "accepted":
        require(ctx, s.client_id, "reco", "approve")
    _decide(ctx, m, s, "rejected", body.note if body else None)
    service.refresh_stats(ctx.db, s)
    return _match_out(m)


@router.post("/matches/{mid}/reopen")
def reopen(mid: int, ctx: Ctx = Depends(current_ctx)):
    m, s = _match(ctx, mid, "approve")
    taken = {
        i.record_id for x in ctx.db.scalars(select(Match).where(Match.session_id == s.id, Match.status != "rejected", Match.id != m.id))
        for i in x.items
    }
    if any(i.record_id in taken for i in m.items):
        raise HTTPException(409, "Some of these lines are now in another match")
    _decide(ctx, m, s, "proposed")
    service.refresh_stats(ctx.db, s)
    return _match_out(m)


@router.post("/matches/{mid}/note")
def note(mid: int, body: NoteIn, ctx: Ctx = Depends(current_ctx)):
    m, s = _match(ctx, mid, "prepare")
    before = m.note
    m.note = body.note
    audit(ctx.db, ctx.user, "match.note", "match", m.id, client_id=s.client_id, before={"note": before}, after={"note": m.note})
    return _match_out(m)


class BulkIn(BaseModel):
    min_score: int = 90
    match_ids: list[int] | None = None


@router.post("/reco-sessions/{sid}/bulk-accept")
def bulk_accept(sid: int, body: BulkIn, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid, "approve")
    _edit_lock(ctx, s)
    q = select(Match).where(Match.session_id == s.id, Match.status == "proposed")
    if body.match_ids:
        q = q.where(Match.id.in_(body.match_ids))
    else:
        q = q.where(Match.score >= max(body.min_score, 1))
    n = 0
    for m in ctx.db.scalars(q):
        _decide(ctx, m, s, "accepted")
        n += 1
    audit(ctx.db, ctx.user, "reco.bulk_accept", "reco_session", s.id, client_id=s.client_id, after={"accepted": n, **body.model_dump()})
    service.refresh_stats(ctx.db, s)
    return {"accepted": n}


class ManualIn(BaseModel):
    left_ids: list[int]
    right_ids: list[int]
    note: str | None = None
    accept: bool = True


@router.post("/reco-sessions/{sid}/manual-match")
def manual_match(sid: int, body: ManualIn, ctx: Ctx = Depends(current_ctx)):
    """Pair lines by hand: re-pair, split (1 leg, many receipts) or combine (many legs, 1 receipt)."""
    s = _session(ctx, sid, "approve" if body.accept else "prepare")
    _edit_lock(ctx, s)
    if not body.left_ids or not body.right_ids:
        raise HTTPException(400, "Pick at least one line on each side")
    recs = {r.id: r for r in ctx.db.scalars(select(Record).where(Record.id.in_(body.left_ids + body.right_ids), Record.session_id == s.id))}
    if any(i not in recs or recs[i].side != "L" for i in body.left_ids) or any(i not in recs or recs[i].side != "R" for i in body.right_ids):
        raise HTTPException(400, "Lines are not from this session or are on the wrong side")
    taken = {i.record_id for m in ctx.db.scalars(select(Match).where(Match.session_id == s.id, Match.status != "rejected")) for i in m.items}
    if taken & set(recs):
        raise HTTPException(409, "Some of these lines are already in a match; reject that match first")
    lsum = sum((recs[i].amount for i in body.left_ids), Decimal(0))
    rsum = sum((recs[i].amount for i in body.right_ids), Decimal(0))
    kind = "manual"
    m = Match(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind=kind, pass_name="manual", score=100, confidence="high",
              reason=f"Paired by {ctx.user.name}: {len(body.left_ids)} to {len(body.right_ids)}", difference=rsum - lsum,
              status="accepted" if body.accept else "proposed", note=body.note,
              decided_by=ctx.user.id if body.accept else None, decided_at=datetime.now(timezone.utc) if body.accept else None)
    m.items = [MatchItem(firm_id=s.firm_id, record_id=i, side="L") for i in body.left_ids] + [
        MatchItem(firm_id=s.firm_id, record_id=i, side="R") for i in body.right_ids]
    ctx.db.add(m)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "match.manual", "match", m.id, client_id=s.client_id, org_id=s.org_id,
          after={**body.model_dump(), "difference": rsum - lsum})
    service.refresh_stats(ctx.db, s)
    return _match_out(m)


# ---- export ----------------------------------------------------------------------
def _exportable(ctx: Ctx, s: RecoSession) -> list[Match]:
    return list(ctx.db.scalars(
        select(Match).where(Match.session_id == s.id, Match.status == "accepted", Match.export_batch_id.is_(None))
        .options(selectinload(Match.items).selectinload(MatchItem.record)).order_by(Match.id)
    ))


@router.get("/reco-sessions/{sid}/export-preview")
def export_preview(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid, "view")
    rows, problems = zoho_payments.build_rows(s, _exportable(ctx, s), (s.rules_snapshot or {}).get("export"))
    return {
        "deposit_to": s.deposit_to if s.deposit_account_id else None,
        "columns": zoho_payments.DEFAULT_COLUMNS,
        "rows": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows],
        "problems": [{"match_id": p.match_id, "message": p.message} for p in problems],
        "total": sum(r["Amount Applied to Invoice"] for r in rows),
    }


def _require_deposit(ctx: Ctx, s: RecoSession) -> DepositAccount:
    dep = ctx.db.get(DepositAccount, s.deposit_account_id) if s.deposit_account_id else None
    if dep is None or not dep.is_active or dep.org_id != s.org_id:
        raise HTTPException(400, "Set the Deposit To account for this reconciliation before exporting")
    s.deposit_to = dep.name
    return dep


class DepositIn(BaseModel):
    deposit_account_id: int


@router.put("/reco-sessions/{sid}/deposit-account")
def set_deposit(sid: int, body: DepositIn, ctx: Ctx = Depends(current_ctx)):
    """Change Deposit To. Rows already exported keep the account they were exported with."""
    s = _session(ctx, sid, "approve")
    dep = ctx.db.get(DepositAccount, body.deposit_account_id)
    if dep is None or dep.org_id != s.org_id or not dep.is_active:
        raise HTTPException(400, "Pick the Deposit To account from this org's list")
    before = {"deposit_account_id": s.deposit_account_id, "deposit_to": s.deposit_to}
    s.deposit_account_id, s.deposit_to = dep.id, dep.name
    audit(ctx.db, ctx.user, "reco.deposit_to", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id,
          before=before, after={"deposit_account_id": dep.id, "deposit_to": dep.name})
    return _session_out(s, ctx)


class ExportIn(BaseModel):
    format: str = "xlsx"


@router.post("/reco-sessions/{sid}/export")
def export(sid: int, body: ExportIn, ctx: Ctx = Depends(current_ctx)):
    """Create the Zoho Customer Payments import sheet from accepted, not-yet-exported matches.

    Exported matches are stamped with the batch, so a second export never repeats them.
    """
    s = _session(ctx, sid, "post")
    if body.format not in ("xlsx", "csv"):
        raise HTTPException(400, "format must be xlsx or csv")
    _require_deposit(ctx, s)
    matches = _exportable(ctx, s)
    rows, problems = zoho_payments.build_rows(s, matches, (s.rules_snapshot or {}).get("export"))
    if not rows:
        raise HTTPException(400, "Nothing to export: accept some matches first" + (f" ({len(problems)} need fixing)" if problems else ""))
    firm = ctx.db.get(Firm, s.firm_id)
    data = zoho_payments.to_xlsx(rows, brand=firm.name if firm else None) if body.format == "xlsx" else zoho_payments.to_csv(rows)
    key, sha = storage.save(s.firm_id, f"zoho_payments.{body.format}", data)
    total = Decimal(str(sum(r["Amount Applied to Invoice"] for r in rows)))
    b = ExportBatch(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, format=body.format, storage_key=key,
                    rows=len(rows), total=total, created_by=ctx.user.id)
    ctx.db.add(b)
    ctx.db.flush()
    exported = {r["_match_id"] for r in rows}
    for m in matches:
        if m.id in exported:
            m.export_batch_id = b.id
    audit(ctx.db, ctx.user, "reco.export", "export_batch", b.id, client_id=s.client_id, org_id=s.org_id,
          after={"rows": len(rows), "total": total, "matches": sorted(exported), "sha256": sha,
                 "skipped": [{"match_id": p.match_id, "message": p.message} for p in problems]})
    service.refresh_stats(ctx.db, s)
    return {"id": b.id, "rows": len(rows), "total": str(total), "skipped": [{"match_id": p.match_id, "message": p.message} for p in problems]}


@router.get("/reco-sessions/{sid}/exports")
def list_exports(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid, "view")
    bs = ctx.db.scalars(select(ExportBatch).where(ExportBatch.session_id == s.id).order_by(ExportBatch.id.desc()))
    return [{"id": b.id, "format": b.format, "rows": b.rows, "total": str(b.total), "created_at": b.created_at.isoformat()} for b in bs]


@router.get("/exports/{bid}/download")
def download(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = ctx.db.get(ExportBatch, bid)
    if not b:
        raise HTTPException(404, "Export not found")
    s = _session(ctx, b.session_id, "view")
    audit(ctx.db, ctx.user, "reco.export_download", "export_batch", b.id, client_id=s.client_id)
    media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if b.format == "xlsx" else "text/csv"
    name = f"zoho_customer_payments_{s.id}_{b.id}.{b.format}"
    return Response(storage.path(b.storage_key).read_bytes(), media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/jobs/{jid}")
def job_status(jid: int, ctx: Ctx = Depends(current_ctx)):
    j = ctx.db.get(Job, jid)
    if not j:
        raise HTTPException(404, "Job not found")
    if j.client_id:
        require_any(ctx, j.client_id, "view")
    return {"id": j.id, "type": j.type, "status": j.status, "progress": j.progress, "message": j.message}
