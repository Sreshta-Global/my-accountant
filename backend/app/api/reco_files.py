"""Reco sessions: change the files after matching, delete a session, lock the files, and the Excel
workbook of matched / unmatched lines that can be filled in and uploaded back to pair lines."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import delete, exists, func, select

from app.api.reco import _edit_lock, _match_out, _session, _session_out, review, router
from app.core.audit import audit
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx
from app.jobs.runner import enqueue
from app.models import DepositAccount, ExportBatch, Job, Match, MatchItem, Record, RecoSession, RecoStatement, SourceProfile, Upload, User, ZohoPost
from app.reco import service, workbook


# ---- lock --------------------------------------------------------------------------
def lock_state(ctx: Ctx, s: RecoSession) -> dict:
    """Locked when anything of the session is in Zoho (posted directly), or when the user locked it
    (offered once the Zoho upload sheet has been downloaded, since it may already be imported)."""
    posted = bool(ctx.db.scalar(select(exists().where(Match.session_id == s.id, Match.posted_at.is_not(None))))) or bool(
        ctx.db.scalar(select(exists().where(ZohoPost.entity_type == "reco_match", ZohoPost.status.in_(("posting", "posted")),
                                            ZohoPost.entity_id.in_(select(Match.id).where(Match.session_id == s.id))))))
    exports = ctx.db.scalar(select(func.count()).select_from(ExportBatch).where(ExportBatch.session_id == s.id)) or 0
    by = ctx.db.get(User, s.files_locked_by) if s.files_locked_by else None
    reason = ("Payments from this reconciliation are in Zoho" if posted
              else f"Locked by {by.name if by else 'a user'}" if s.files_locked_at else None)
    return {"locked": posted or bool(s.files_locked_at), "posted": posted, "exports": exports, "reason": reason,
            "locked_at": s.files_locked_at.isoformat() if s.files_locked_at else None, "locked_by": by.name if by else None}


def _check_unlocked(ctx: Ctx, s: RecoSession) -> None:
    st = lock_state(ctx, s)
    if st["locked"]:
        raise HTTPException(423, f"{st['reason']}: its files can no longer be changed or deleted")
    if s.status == "running":
        raise HTTPException(409, "Matching is running; wait for it to finish")


@router.get("/reco-sessions/{sid}/files")
def files(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid)
    up = {u.id: u.filename for u in ctx.db.scalars(select(Upload).where(Upload.id.in_(
        [x for x in (s.left_upload_id, s.zoho_upload_id) if x] + [st.upload_id for st in service.statements(ctx.db, s)])))}
    return {
        "name": s.name, "input_type": s.input_type,
        "left": {"upload_id": s.left_upload_id, "profile_id": s.left_profile_id, "file": up.get(s.left_upload_id)},
        "zoho": {"upload_id": s.zoho_upload_id, "profile_id": s.zoho_profile_id, "file": up.get(s.zoho_upload_id)} if s.zoho_upload_id else None,
        "statements": [{"id": st.id, "upload_id": st.upload_id, "profile_id": st.profile_id, "file": up.get(st.upload_id), "modes": st.modes,
                        "deposit_account_id": st.deposit_account_id, "deposit_to": st.deposit_to} for st in service.statements(ctx.db, s)],
        "lock": lock_state(ctx, s),
    }


@router.post("/reco-sessions/{sid}/lock-files")
def lock_files(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid, "approve")
    if not s.files_locked_at:
        s.files_locked_at, s.files_locked_by = datetime.now(timezone.utc), ctx.user.id
        audit(ctx.db, ctx.user, "reco.lock_files", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id)
    return lock_state(ctx, s)


@router.post("/reco-sessions/{sid}/unlock-files")
def unlock_files(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Only a firm admin, and never once payments are in Zoho."""
    s = _session(ctx, sid, "approve")
    if not ctx.is_firm_admin:
        raise HTTPException(403, "Only a firm admin can unlock the files")
    st = lock_state(ctx, s)
    if st["posted"]:
        raise HTTPException(423, "Payments from this reconciliation are in Zoho; its files stay locked")
    if s.files_locked_at:
        audit(ctx.db, ctx.user, "reco.unlock_files", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id,
              before={"locked_at": s.files_locked_at.isoformat(), "locked_by": s.files_locked_by})
        s.files_locked_at = s.files_locked_by = None
    return lock_state(ctx, s)


# ---- change files ---------------------------------------------------------------------
class StatementEdit(BaseModel):
    id: int | None = None  # an existing statement; None adds one
    upload_id: int
    profile_id: int
    modes: list[str] | None = None
    deposit_account_id: int


class FilesIn(BaseModel):
    name: str | None = None
    left_upload_id: int
    left_profile_id: int
    zoho_upload_id: int | None = None
    zoho_profile_id: int | None = None
    statements: list[StatementEdit]


def _apply_files(ctx: Ctx, s: RecoSession, body: FilesIn) -> dict:
    """Put the new file set on the session (not committed) and work out which accepted matches survive."""
    if not body.statements:
        raise HTTPException(400, "Keep at least one payment statement")
    for uid in [body.left_upload_id, body.zoho_upload_id] + [x.upload_id for x in body.statements]:
        if uid is not None:
            u = ctx.db.get(Upload, uid)
            if not u or u.client_id != s.client_id:
                raise HTTPException(400, "Upload does not belong to this client")
    for pid in [body.left_profile_id, body.zoho_profile_id] + [x.profile_id for x in body.statements]:
        if pid is not None and ctx.db.get(SourceProfile, pid) is None:
            raise HTTPException(400, "Unknown profile")
    if bool(body.zoho_upload_id) != bool(body.zoho_profile_id):
        raise HTTPException(400, "Choose the layout of the Zoho invoice export")
    if s.input_type == "B" and body.zoho_upload_id:
        raise HTTPException(400, "Type B already uses the Zoho open-invoice file; do not add a second Zoho file")
    current = {st.id: st for st in service.statements(ctx.db, s)}
    deps = []
    for x in body.statements:
        if x.id is not None and x.id not in current:
            raise HTTPException(400, "Statement not in this reconciliation")
        dep = ctx.db.get(DepositAccount, x.deposit_account_id)
        if dep is None or dep.org_id != s.org_id or not dep.is_active:
            raise HTTPException(400, "Pick each statement's Deposit To account from this org's list")
        if s.input_type == "A" and x.modes is not None and not x.modes:
            raise HTTPException(400, "Pick at least one payment mode for each statement")
        deps.append(dep)

    before = {"left_upload_id": s.left_upload_id, "zoho_upload_id": s.zoho_upload_id,
              "statements": [{"id": st.id, "upload_id": st.upload_id, "modes": st.modes, "deposit_to": st.deposit_to} for st in current.values()]}
    if body.name and body.name.strip():
        s.name = body.name.strip()[:200]
    s.left_upload_id, s.left_profile_id = body.left_upload_id, body.left_profile_id
    s.zoho_upload_id, s.zoho_profile_id = body.zoho_upload_id, body.zoho_profile_id
    keep_ids = {x.id for x in body.statements if x.id is not None}
    removed = [st for sid_, st in current.items() if sid_ not in keep_ids]
    for k, (x, dep) in enumerate(zip(body.statements, deps)):
        modes = (x.modes or (s.rules_snapshot or {}).get("left_modes")) if s.input_type == "A" else None
        if x.id is None:
            ctx.db.add(RecoStatement(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, position=k, upload_id=x.upload_id,
                                     profile_id=x.profile_id, modes=modes, deposit_account_id=dep.id, deposit_to=dep.name))
        else:
            st = current[x.id]
            st.position, st.upload_id, st.profile_id, st.modes = k, x.upload_id, x.profile_id, modes
            st.deposit_account_id, st.deposit_to = dep.id, dep.name
    for st in removed:
        st.position = 10_000  # parked until it is deleted below
    ctx.db.flush()
    first = service.statements(ctx.db, s)[0]
    s.right_upload_id, s.right_profile_id = first.upload_id, first.profile_id
    s.deposit_account_id, s.deposit_to = first.deposit_account_id, first.deposit_to

    # Which accepted matches still find all their lines in the files as they are now.
    removed_ids = {st.id for st in removed}
    for st in removed:
        ctx.db.delete(st)  # not flushed yet: statements() below must not see it
    try:
        avail = _fingerprints_without(ctx, s, removed_ids)
    except Exception as e:  # noqa: BLE001 - a file the layout cannot read
        raise HTTPException(400, f"A file could not be read with its layout: {e}") from e
    keep, drop = service.kept_matches(ctx.db, s, avail)
    return {"before": before, "kept": keep, "dropped": drop, "removed": removed}


def _fingerprints_without(ctx: Ctx, s: RecoSession, removed_ids: set[int]) -> dict:
    from collections import defaultdict

    from app.reco.service import _parse_upload, fingerprint, invoice_key

    out: dict = defaultdict(int)

    class _R:
        def __init__(self, side, r, st_id):
            self.side, self.statement_id, self.date, self.amount = side, st_id, r.date, r.amount
            self.reference, self.payment_ref, self.mode, self.counterparty = r.reference, r.payment_ref, r.mode, r.counterparty
            self.invoice_key = invoice_key(r) if side == "L" else None

    for r in _parse_upload(ctx.db, s.left_upload_id, s.left_profile_id):
        out[fingerprint(_R("L", r, None))] += 1
    with ctx.db.no_autoflush:
        stmts = [st for st in ctx.db.scalars(select(RecoStatement).where(RecoStatement.session_id == s.id)) if st.id not in removed_ids]
    for st in stmts:
        for r in _parse_upload(ctx.db, st.upload_id, st.profile_id):
            out[fingerprint(_R("R", r, st.id))] += 1
    return out


def _summary(res: dict) -> dict:
    drop = res["dropped"]
    return {"kept": len(res["kept"]), "dropped": len(drop),
            "dropped_exported": [m.id for m in drop if m.export_batch_id],
            "dropped_lines": [{"match_id": m.id, "lines": [f"{i.record.reference or ''} {i.record.amount}".strip() for i in m.items]} for m in drop[:20]]}


@router.post("/reco-sessions/{sid}/files/check")
def check_files(sid: int, body: FilesIn, ctx: Ctx = Depends(current_ctx)):
    """What saving these files would do to the accepted matches. Nothing is saved."""
    s = _session(ctx, sid, "prepare")
    _check_unlocked(ctx, s)
    sp = ctx.db.begin_nested()
    try:
        out = _summary(_apply_files(ctx, s, body))
    finally:
        sp.rollback()
    return out


@router.put("/reco-sessions/{sid}/files")
def save_files(sid: int, body: FilesIn, ctx: Ctx = Depends(current_ctx)):
    """Replace, add or remove files (or change a statement's modes and Deposit To) and match again.
    Accepted matches whose lines are still in the files stay accepted; the rest go back to unmatched."""
    s = _session(ctx, sid, "prepare")
    _check_unlocked(ctx, s)
    if s.status == "ready":
        _edit_lock(ctx, s)
    res = _apply_files(ctx, s, body)
    out = _summary(res)
    if out["dropped_exported"]:
        raise HTTPException(409, f"{len(out['dropped_exported'])} matches already on a downloaded Zoho sheet would lose their lines "
                                 f"(matches {', '.join(map(str, out['dropped_exported'][:10]))}). Keep those lines in the files, or lock the files instead.")
    # Lines of removed statements go now, with any match that used them (none of them exported, checked above).
    gone = [st.id for st in res["removed"]]
    if gone:
        rids = select(Record.id).where(Record.statement_id.in_(gone))
        ctx.db.execute(delete(Match).where(Match.id.in_(select(MatchItem.match_id).where(MatchItem.record_id.in_(rids)))))
        ctx.db.execute(delete(Record).where(Record.statement_id.in_(gone)))
    ctx.db.flush()
    job = Job(firm_id=ctx.user.firm_id, client_id=s.client_id, type="reco_run", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    s.job_id, s.status = job.id, "running"
    audit(ctx.db, ctx.user, "reco.files", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id, before=res["before"],
          after={**body.model_dump(), "kept_accepted": out["kept"], "dropped_accepted": out["dropped"]})
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    return {**_session_out(s, ctx), "kept": out["kept"], "dropped": out["dropped"]}


@router.delete("/reco-sessions/{sid}")
def delete_session(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Delete a reconciliation and its matches. The uploaded files stay in the client's uploads."""
    s = _session(ctx, sid, "approve")
    _check_unlocked(ctx, s)
    st = lock_state(ctx, s)
    audit(ctx.db, ctx.user, "reco.delete", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id,
          before={"name": s.name, "stats": s.stats, "exports": st["exports"]})
    ctx.db.delete(s)
    return {"deleted": sid}


# ---- workbook ---------------------------------------------------------------------------
@router.get("/reco-sessions/{sid}/workbook")
def download_workbook(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid)
    data = workbook.build(review(sid, ctx))
    audit(ctx.db, ctx.user, "reco.workbook", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="reconciliation_{sid}.xlsx"'})


@router.post("/reco-sessions/{sid}/unmatched-upload")
async def upload_unmatched(sid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    """Read the filled-in workbook: each "Match to" becomes a proposed pair, shown for the user to accept."""
    s = _session(ctx, sid, "prepare")
    data = await file.read()
    try:
        rows = workbook.read_filled(data, s.id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return workbook.pairs(ctx.db, s, rows)


class PairIn(BaseModel):
    left_ids: list[int]
    right_ids: list[int]


class ApplyIn(BaseModel):
    pairs: list[PairIn]
    note: str | None = None


@router.post("/reco-sessions/{sid}/unmatched-apply")
def apply_unmatched(sid: int, body: ApplyIn, ctx: Ctx = Depends(current_ctx)):
    """Accept the pairs from the uploaded sheet, like manual matches. A proposal holding one of their lines is replaced."""
    from app.api.reco import ManualIn, manual_match

    s = _session(ctx, sid, "approve")
    _edit_lock(ctx, s)
    made, failed = [], []
    for p in body.pairs:
        ids = p.left_ids + p.right_ids
        sp = ctx.db.begin_nested()
        try:
            props = select(MatchItem.match_id).join(Match).where(Match.session_id == s.id, Match.status == "proposed", MatchItem.record_id.in_(ids))
            ctx.db.execute(delete(Match).where(Match.id.in_(props)))
            ctx.db.flush()
            m = manual_match(sid, ManualIn(left_ids=p.left_ids, right_ids=p.right_ids, accept=True,
                                           note=body.note or "From the uploaded unmatched sheet"), ctx)
            sp.commit()
            made.append(m["id"])
        except HTTPException as e:
            sp.rollback()
            failed.append({"left_ids": p.left_ids, "right_ids": p.right_ids, "message": e.detail})
    service.refresh_stats(ctx.db, s)
    return {"accepted": len(made), "failed": failed}
