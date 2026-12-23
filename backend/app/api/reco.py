"""Reco sessions: create and run, review (accept / reject / re-pair / split / note), export."""

import re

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
import httpx

from app.export import zoho_payments
from app.zoho import post as zp
from app.zoho.client import ZohoError
from app.jobs.runner import enqueue
from app.models import ZohoPost, DepositAccount, ExportBatch, Firm, Job, Match, MatchItem, Org, Record, RecoSession, RecoStatement, RuleSet, SourceProfile, Upload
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
        "target_note": r.target_note, "payment_ref": r.payment_ref, "statement_id": r.statement_id, "invoice_key": r.invoice_key,
        "invoice_total": (r.raw or {}).get("_invoice_total"), "sheet": (r.raw or {}).get("Sheet"),
    }


def _match_out(m: Match) -> dict:
    return {
        "id": m.id, "kind": m.kind, "pass": m.pass_name, "score": m.score, "confidence": m.confidence, "reason": m.reason,
        "difference": str(m.difference), "status": m.status, "note": m.note, "exported": bool(m.export_batch_id or m.posted_at),
        "posted": bool(m.posted_at), "deposit_to": m.deposit_to,
        "decided_at": m.decided_at.isoformat() if m.decided_at else None,
        "left": [_rec_out(i.record) for i in m.items if i.side == "L"],
        "right": [_rec_out(i.record) for i in m.items if i.side == "R"],
    }


def _stmt_out(st: RecoStatement, files: dict[int, str]) -> dict:
    return {"id": st.id, "upload_id": st.upload_id, "file": files.get(st.upload_id), "profile_id": st.profile_id, "modes": st.modes,
            "deposit_account_id": st.deposit_account_id, "deposit_to": st.deposit_to}


def _lock(ctx: Ctx, s: RecoSession) -> dict:
    from app.api.reco_files import lock_state

    return lock_state(ctx, s)


def _session_out(s: RecoSession, ctx: Ctx) -> dict:
    job = ctx.db.get(Job, s.job_id) if s.job_id else None
    stmts = service.statements(ctx.db, s)
    ids = [x for x in (s.left_upload_id, s.right_upload_id, s.zoho_upload_id) if x] + [st.upload_id for st in stmts]
    up = {u.id: u.filename for u in ctx.db.scalars(select(Upload).where(Upload.id.in_(ids)))}
    org = ctx.db.get(Org, s.org_id)
    return {
        "id": s.id, "name": s.name, "client_id": s.client_id, "org_id": s.org_id, "org_name": org.name if org else None,
        "status": s.status, "stats": s.stats or {}, "deposit_to": s.deposit_to, "deposit_account_id": s.deposit_account_id,
        "input_type": s.input_type, "left_modes": service.covered_modes(ctx.db, s), "recordable_modes": service.recordable_modes(s),
        "statements": [_stmt_out(st, up) for st in stmts],
        "files": {"left": up.get(s.left_upload_id), "right": ", ".join(filter(None, (up.get(st.upload_id) for st in stmts))) or up.get(s.right_upload_id),
                  "zoho": up.get(s.zoho_upload_id)},
        "labels": {"left": (s.rules_snapshot or {}).get("left_label", "Left"), "right": (s.rules_snapshot or {}).get("right_label", "Right")},
        "locked_by": s.locked_by, "created_at": s.created_at.isoformat(), "files_lock": _lock(ctx, s),
        "job": {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message} if job else None,
    }


# ---- sessions ------------------------------------------------------------------
class StatementIn(BaseModel):
    upload_id: int
    profile_id: int
    modes: list[str] | None = None  # payment modes this statement settles (UPI, Card...); None = every mode
    deposit_account_id: int


class SessionIn(BaseModel):
    name: str
    org_id: int
    left_upload_id: int
    left_profile_id: int
    # Money received: one or more statements, each with its modes and Deposit To. The single right file
    # (right_upload_id / right_profile_id / deposit_account_id / left_modes) is still accepted.
    statements: list[StatementIn] | None = None
    right_upload_id: int | None = None
    right_profile_id: int | None = None
    zoho_upload_id: int | None = None
    zoho_profile_id: int | None = None
    ruleset_id: int
    input_type: str = "A"
    deposit_account_id: int | None = None
    left_modes: list[str] | None = None


@router.post("/clients/{client_id}/reco-sessions")
def create_session(client_id: int, body: SessionIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, "reco", "prepare")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    stmts = list(body.statements or [])
    if not stmts:
        if not (body.right_upload_id and body.right_profile_id and body.deposit_account_id):
            raise HTTPException(400, "Add at least one payment statement")
        if body.left_modes is not None and not body.left_modes:
            raise HTTPException(400, "Pick at least one payment mode")
        stmts = [StatementIn(upload_id=body.right_upload_id, profile_id=body.right_profile_id, modes=body.left_modes,
                             deposit_account_id=body.deposit_account_id)]
    for uid in [body.left_upload_id, body.zoho_upload_id] + [x.upload_id for x in stmts]:
        if uid is None:
            continue
        u = ctx.db.get(Upload, uid)
        if not u or u.client_id != client_id:
            raise HTTPException(400, "Upload does not belong to this client")
    for pid in [body.left_profile_id, body.zoho_profile_id] + [x.profile_id for x in stmts]:
        if pid is not None and ctx.db.get(SourceProfile, pid) is None:
            raise HTTPException(400, "Unknown profile")
    rs = ctx.db.get(RuleSet, body.ruleset_id)
    if rs is None or (rs.client_id and rs.client_id != client_id):
        raise HTTPException(400, "Unknown rule set")
    if body.input_type not in ("A", "B"):
        raise HTTPException(400, "input_type must be A (billing sheet) or B (open invoices with reference)")
    if body.input_type == "B" and body.zoho_upload_id:
        raise HTTPException(400, "Type B already uses the Zoho open-invoice file; do not add a second Zoho file")
    deps = []
    for x in stmts:
        dep = ctx.db.get(DepositAccount, x.deposit_account_id)
        if dep is None or dep.org_id != org.id or not dep.is_active:
            raise HTTPException(400, "Pick each statement's Deposit To account from this org's list (Admin > Deposit accounts)")
        if body.input_type == "A" and x.modes is not None and not x.modes:
            raise HTTPException(400, "Pick at least one payment mode for each statement")
        deps.append(dep)
    rules = dict(rs.config)
    if body.input_type == "A" and len(stmts) == 1 and stmts[0].modes:
        rules["left_modes"] = stmts[0].modes  # shown on older screens
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="reco_run", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    s = RecoSession(firm_id=ctx.user.firm_id, client_id=client_id, created_by=ctx.user.id, rules_snapshot=rules,
                    status="running", job_id=job.id, name=body.name, org_id=org.id, input_type=body.input_type,
                    left_upload_id=body.left_upload_id, left_profile_id=body.left_profile_id,
                    right_upload_id=stmts[0].upload_id, right_profile_id=stmts[0].profile_id,
                    zoho_upload_id=body.zoho_upload_id, zoho_profile_id=body.zoho_profile_id, ruleset_id=rs.id,
                    deposit_account_id=deps[0].id, deposit_to=deps[0].name)
    ctx.db.add(s)
    ctx.db.flush()
    for k, (x, dep) in enumerate(zip(stmts, deps)):
        ctx.db.add(RecoStatement(firm_id=s.firm_id, client_id=client_id, session_id=s.id, position=k, upload_id=x.upload_id,
                                 profile_id=x.profile_id, modes=(x.modes or rs.config.get("left_modes")) if body.input_type == "A" else None,
                                 deposit_account_id=dep.id, deposit_to=dep.name))
    ctx.db.flush()
    audit(ctx.db, ctx.user, "reco.create", "reco_session", s.id, client_id=client_id, org_id=org.id,
          after={**body.model_dump(exclude={"statements"}), "statements": [{**x.model_dump(), "deposit_to": d.name} for x, d in zip(stmts, deps)],
                 "rules": rules})
    ctx.db.commit()  # the job runs in another transaction and must see these rows
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)  # the new transaction needs its scope again
    enqueue(job.id, ctx.user.firm_id)
    return _session_out(s, ctx)


_UPI_HINT = re.compile(r"\bUPI|PHONEPE|PAYTM|GPAY|BHIM|VPA|@[A-Z]{2,}", re.I)
_CARD_HINT = re.compile(r"\bCARD|VISA|MASTER|RUPAY|AMEX|[X*]{4,}\d{4}|POS\b|TERMINAL|MID\b|TID\b", re.I)


def _guess_modes(filename: str, rows) -> list[str]:
    """UPI, Card or both, from the file name and the text of the lines (a guess the user confirms)."""
    name = filename.lower()
    if "upi" in name and "card" not in name:
        return ["UPI"]
    if "card" in name and "upi" not in name:
        return ["Card"]
    upi = card = 0
    for r in rows[:300]:
        text = " ".join(str(v) for v in (r.raw or {}).values())
        upi += bool(_UPI_HINT.search(text))
        card += bool(_CARD_HINT.search(text))
    n = max(len(rows[:300]), 1)
    out = [m for m, c in (("UPI", upi), ("Card", card)) if c >= 0.2 * n]
    return out or []


_MODE_WORDS = {"upi": ("upi", "phonepe", "paytm", "gpay", "bhim"), "card": ("card", "pos", "edc", "swipe", "pine", "razorpay")}


def _guess_deposit(ctx: Ctx, client_id: int, profile_id: int, modes: list[str]) -> int | None:
    """The Deposit To set as default for this layout. When several accounts (or one meant for another mode) share
    the layout, the one whose name fits the statement's mode; no guess rather than a wrong one."""
    accs = list(ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id.in_(select(Org.id).where(Org.client_id == client_id)),
                                                            DepositAccount.default_profile_id == profile_id, DepositAccount.is_active)))
    if not accs:
        return None
    if len(modes) != 1:
        return accs[0].id if len(accs) == 1 else None
    want = _MODE_WORDS.get(modes[0].lower(), (modes[0].lower(),))
    other = [w for k, ws in _MODE_WORDS.items() if k != modes[0].lower() for w in ws]
    fit = [a for a in accs if any(w in a.name.lower() for w in want)]
    if len(fit) == 1:
        return fit[0].id
    neutral = [a for a in accs if not any(w in a.name.lower() for w in other)]
    return neutral[0].id if len(neutral) == 1 and not fit else None


@router.post("/clients/{client_id}/uploads/{upload_id}/detect")
def detect(client_id: int, upload_id: int, ctx: Ctx = Depends(current_ctx)):
    """Which saved layouts read this file, best first, and what it most likely is: the billing sheet, a payment
    statement (with its likely modes) or the Zoho invoice export. The user confirms or changes each guess."""
    from app.api.files import _visible_profiles
    from app.core.storage import storage as st
    from app.ingest.parser import ProfileError, parse_file

    require(ctx, client_id, "reco", "prepare")
    u = ctx.db.get(Upload, upload_id)
    if not u or u.client_id != client_id:
        raise HTTPException(404, "Upload not found")
    path = st.path(u.storage_key)
    fits = []
    for p in ctx.db.scalars(_visible_profiles(ctx, client_id)):
        if p.kind not in ("ledger", "statement", "zoho_invoices"):
            continue
        try:
            rows = parse_file(path, p.config)
        except (ProfileError, ValueError, KeyError, OSError):
            continue
        except Exception:  # an odd file must not stop the others being read
            continue
        if not rows:
            continue
        cfg = p.config or {}
        # A layout the user mapped from this client's own files comes first. Then how specific the layout is: a
        # billing sheet reads several mode columns, a statement one amount.
        cols = cfg.get("columns") or {}
        specific = len(cols) + 2 * len(cfg.get("amount_columns") or {}) * (len({r.mode for r in rows}) > 1)
        fits.append({"profile_id": p.id, "name": p.name, "kind": p.kind, "client_specific": bool(p.client_id), "rows": len(rows),
                     "total": str(sum((r.amount for r in rows), Decimal(0))), "_rows": rows, "_score": (len(rows) > 0, "mapping" in cfg, specific, bool(p.client_id), len(rows))})
    fits.sort(key=lambda f: f["_score"], reverse=True)
    best = fits[0] if fits else None
    role = {"ledger": "billing", "statement": "statement", "zoho_invoices": "zoho"}.get(best["kind"]) if best else None
    modes = _guess_modes(u.filename, best["_rows"]) if best and role == "statement" else []
    dep = None
    if best and role == "statement":
        dep = _guess_deposit(ctx, client_id, best["profile_id"], modes)
    return {"upload_id": u.id, "filename": u.filename, "role": role, "modes": modes, "deposit_account_id": dep,
            "fits": [{k: v for k, v in f.items() if not k.startswith("_")} for f in fits]}


@router.get("/clients/{client_id}/reco-sessions")
def list_sessions(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, "reco", "view")
    ss = ctx.db.scalars(select(RecoSession).where(RecoSession.client_id == client_id).order_by(RecoSession.id.desc()))
    return [_session_out(s, ctx) for s in ss]


@router.get("/reco-sessions/{sid}")
def get_session(sid: int, ctx: Ctx = Depends(current_ctx)):
    return _session_out(_session(ctx, sid), ctx)


def _invoices(recs: list[Record], status_of: dict[int, tuple[str, int]], covered: list[str] | None, recordable: set[str]) -> list[dict]:
    """One row per invoice: its total, and each payment mode's amount with where it stands."""
    by: dict[str, list[Record]] = {}
    for r in recs:
        if r.side == "L":
            by.setdefault(r.invoice_key or f"row {r.row_no}", []).append(r)
    cov = {m.lower() for m in covered} if covered else None
    out = []
    for key, legs in by.items():
        first = legs[0]
        total = (first.raw or {}).get("_invoice_total")
        modes = []
        for l in legs:
            st, mid = status_of.get(l.id, ("", 0))
            if l.excluded_reason:
                st = "skipped"
            elif not st:
                lm = (l.mode or "").lower()
                st = "unmatched" if cov is None or lm in cov else "to_record" if lm in recordable else "no_statement"
            modes.append({"id": l.id, "mode": l.mode, "amount": str(l.amount), "date": l.date.isoformat() if l.date else None,
                          "status": st, "match_id": mid or None, "note": l.excluded_reason or l.target_note})
        done = all(m["status"] in ("accepted", "recorded", "no_statement", "skipped") for m in modes)
        out.append({"key": key, "reference": first.reference, "target_reference": first.target_reference,
                    "customer": first.target_customer or first.counterparty, "date": first.date.isoformat() if first.date else None,
                    "sheet": (first.raw or {}).get("Sheet"), "total": total,
                    "legs_total": str(sum((l.amount for l in legs), Decimal(0))), "modes": modes, "done": done})
    return out


@router.get("/reco-sessions/{sid}/review")
def review(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Everything the review screen needs in one call."""
    s = _session(ctx, sid)
    matches = list(ctx.db.scalars(
        select(Match).where(Match.session_id == s.id).options(selectinload(Match.items).selectinload(MatchItem.record))
        .order_by(Match.id)
    ))
    status_of: dict[int, tuple[str, int]] = {}
    for m in matches:
        if m.status == "rejected":
            continue
        st = "recorded" if m.kind == "recorded" else m.status
        for i in m.items:
            status_of[i.record_id] = (st, m.id)
    live = set(status_of)
    recs = list(ctx.db.scalars(select(Record).where(Record.session_id == s.id).order_by(Record.date, Record.id)))
    covered = service.covered_modes(ctx.db, s)
    cov = {m.lower() for m in covered} if covered else None
    recordable = {m.lower() for m in service.recordable_modes(s)}
    unmatched_l, unmatched_r, excluded, to_record = [], [], [], []
    for r in recs:
        if r.side == "L":
            lm = (r.mode or "").lower()
            if r.excluded_reason:
                excluded.append(_rec_out(r))
            elif r.id in live:
                continue
            elif cov is None or lm in cov:
                unmatched_l.append(_rec_out(r))
            elif lm in recordable:
                to_record.append(_rec_out(r))
        elif r.id not in live:
            unmatched_r.append(_rec_out(r))
    return {
        "session": _session_out(s, ctx),
        "matches": [_match_out(m) for m in matches if m.status != "rejected" and m.kind != "recorded"],
        "recorded": [_match_out(m) for m in matches if m.status != "rejected" and m.kind == "recorded"],
        "rejected": [_match_out(m) for m in matches if m.status == "rejected"],
        "unmatched_left": unmatched_l,
        "unmatched_right": unmatched_r,
        "excluded_left": excluded,
        "to_record": to_record,
        "invoices": _invoices(recs, status_of, covered, recordable),
    }


class RecordIn(BaseModel):
    record_ids: list[int]
    deposit_account_id: int
    note: str | None = None


@router.post("/reco-sessions/{sid}/record-receipts")
def record_receipts(sid: int, body: RecordIn, ctx: Ctx = Depends(current_ctx)):
    """Record receipts that have no statement line (cash), after the user confirmed them: one accepted
    match per invoice leg, to the Deposit To account the user chose. Nothing goes to Zoho until export or post."""
    s = _session(ctx, sid, "approve")
    _edit_lock(ctx, s)
    if not body.record_ids:
        raise HTTPException(400, "Tick the receipts to record")
    dep = ctx.db.get(DepositAccount, body.deposit_account_id)
    if dep is None or dep.org_id != s.org_id or not dep.is_active:
        raise HTTPException(400, "Pick the Deposit To account for these receipts from this org's list")
    recordable = {m.lower() for m in service.recordable_modes(s)}
    covered = service.covered_modes(ctx.db, s)
    cov = {m.lower() for m in covered} if covered else None
    recs = list(ctx.db.scalars(select(Record).where(Record.id.in_(body.record_ids), Record.session_id == s.id, Record.side == "L")))
    if len(recs) != len(set(body.record_ids)):
        raise HTTPException(400, "Some of these lines are not invoice legs of this session")
    for r in recs:
        lm = (r.mode or "").lower()
        if r.excluded_reason or lm not in recordable or (cov is not None and lm in cov):
            raise HTTPException(400, f"{r.reference or 'A leg'} ({r.mode}) is not a receipt to record here")
    taken = {i.record_id for m in ctx.db.scalars(select(Match).where(Match.session_id == s.id, Match.status != "rejected")) for i in m.items}
    if taken & {r.id for r in recs}:
        raise HTTPException(409, "Some of these receipts are already recorded or matched")
    now = datetime.now(timezone.utc)
    made = []
    for r in recs:
        m = Match(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind="recorded", pass_name="recorded", score=100,
                  confidence="high", reason=f"{r.mode} receipt from the billing sheet, recorded by {ctx.user.name}", difference=Decimal(0),
                  status="accepted", note=body.note, decided_by=ctx.user.id, decided_at=now, deposit_account_id=dep.id, deposit_to=dep.name)
        m.items = [MatchItem(firm_id=s.firm_id, record_id=r.id, side="L")]
        ctx.db.add(m)
        made.append(m)
    ctx.db.flush()
    total = sum((r.amount for r in recs), Decimal(0))
    audit(ctx.db, ctx.user, "reco.record_receipts", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id,
          after={"records": [r.id for r in recs], "matches": [m.id for m in made], "total": total, "deposit_to": dep.name})
    service.refresh_stats(ctx.db, s)
    return {"recorded": len(made), "total": str(total)}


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
    stmt_ids = {recs[i].statement_id for i in body.right_ids}
    if len(stmt_ids) > 1:
        raise HTTPException(400, "Pick receipts from one statement at a time")
    st = ctx.db.get(RecoStatement, next(iter(stmt_ids))) if stmt_ids and None not in stmt_ids else None
    if st and st.modes:
        allowed = {m.lower() for m in st.modes}
        wrong = [recs[i] for i in body.left_ids if (recs[i].mode or "").lower() not in allowed]
        if wrong:
            raise HTTPException(400, f"This statement settles {', '.join(st.modes)}; {wrong[0].reference or 'a leg'} is {wrong[0].mode}")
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
        select(Match).where(Match.session_id == s.id, Match.status == "accepted", Match.export_batch_id.is_(None), Match.posted_at.is_(None))
        .options(selectinload(Match.items).selectinload(MatchItem.record)).order_by(Match.id)
    ))


def _for_sheet(ctx: Ctx, s: RecoSession) -> list[Match]:
    """Accepted matches for the import sheet: none that has a payment already posted to Zoho directly."""
    ms = _exportable(ctx, s)
    started = set(ctx.db.scalars(select(ZohoPost.entity_id).where(ZohoPost.entity_type == "reco_match", ZohoPost.status.in_(("posting", "posted")),
                                                                  ZohoPost.entity_id.in_([m.id for m in ms] or [0]))))
    return [m for m in ms if m.id not in started]


def _deposits(ctx: Ctx, s: RecoSession) -> dict[int, tuple[int | None, str | None]]:
    """statement id -> its Deposit To (id, name), with the name refreshed from the account."""
    out = {}
    for st in service.statements(ctx.db, s):
        dep = ctx.db.get(DepositAccount, st.deposit_account_id) if st.deposit_account_id else None
        out[st.id] = (dep.id, dep.name) if dep and dep.is_active and dep.org_id == s.org_id else (None, None)
    return out


def _preview_rows(rows: list[dict]) -> list[dict]:
    return [{**{k: v for k, v in r.items() if not k.startswith("_")}, "Advance": r.get("_advance", 0)} for r in rows]


@router.get("/reco-sessions/{sid}/export-preview")
def export_preview(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid, "view")
    rows, problems = zoho_payments.build_rows(s, _for_sheet(ctx, s), (s.rules_snapshot or {}).get("export"), deposits=_deposits(ctx, s))
    return {
        "deposit_to": ", ".join(sorted({r["Deposit To"] for r in rows})) or None,
        "columns": zoho_payments.DEFAULT_COLUMNS,
        "rows": _preview_rows(rows),
        "problems": [{"match_id": p.match_id, "message": p.message} for p in problems],
        "total": sum(r["Amount Applied to Invoice"] for r in rows),
        "advance": sum(r.get("_advance", 0) for r in rows),
    }


class DepositIn(BaseModel):
    deposit_account_id: int


@router.put("/reco-sessions/{sid}/deposit-account")
def set_deposit(sid: int, body: DepositIn, ctx: Ctx = Depends(current_ctx)):
    """Change Deposit To of a one-statement session. Rows already exported keep the account they were exported with."""
    s = _session(ctx, sid, "approve")
    stmts = service.statements(ctx.db, s)
    if len(stmts) > 1:
        raise HTTPException(400, "This reconciliation has several statements; change each statement's Deposit To")
    return _set_stmt_deposit(ctx, s, stmts[0] if stmts else None, body.deposit_account_id)


@router.put("/reco-statements/{stid}/deposit-account")
def set_statement_deposit(stid: int, body: DepositIn, ctx: Ctx = Depends(current_ctx)):
    st = ctx.db.get(RecoStatement, stid)
    if not st:
        raise HTTPException(404, "Statement not found")
    s = _session(ctx, st.session_id, "approve")
    return _set_stmt_deposit(ctx, s, st, body.deposit_account_id)


def _set_stmt_deposit(ctx: Ctx, s: RecoSession, st: RecoStatement | None, dep_id: int) -> dict:
    dep = ctx.db.get(DepositAccount, dep_id)
    if dep is None or dep.org_id != s.org_id or not dep.is_active:
        raise HTTPException(400, "Pick the Deposit To account from this org's list")
    before = {"deposit_account_id": st.deposit_account_id if st else s.deposit_account_id, "deposit_to": st.deposit_to if st else s.deposit_to}
    if st:
        st.deposit_account_id, st.deposit_to = dep.id, dep.name
        if st.position == 0:
            s.deposit_account_id, s.deposit_to = dep.id, dep.name
    else:
        s.deposit_account_id, s.deposit_to = dep.id, dep.name
    audit(ctx.db, ctx.user, "reco.deposit_to", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id,
          before=before, after={"statement_id": st.id if st else None, "deposit_account_id": dep.id, "deposit_to": dep.name})
    return _session_out(s, ctx)


class ExportIn(BaseModel):
    format: str = "xlsx"


@router.post("/reco-sessions/{sid}/export")
def export(sid: int, body: ExportIn, ctx: Ctx = Depends(current_ctx)):
    """Create the Zoho Customer Payments import sheet from accepted, not-yet-exported (or posted) matches.

    Exported matches are stamped with the batch, so a second export never repeats them.
    """
    s = _session(ctx, sid, "post")
    if body.format not in ("xlsx", "csv"):
        raise HTTPException(400, "format must be xlsx or csv")
    matches = _for_sheet(ctx, s)
    rows, problems = zoho_payments.build_rows(s, matches, (s.rules_snapshot or {}).get("export"), deposits=_deposits(ctx, s))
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
    advance = Decimal(str(sum(r.get("_advance", 0) for r in rows)))
    audit(ctx.db, ctx.user, "reco.export", "export_batch", b.id, client_id=s.client_id, org_id=s.org_id,
          after={"rows": len(rows), "total": total, "advance": advance, "matches": sorted(exported), "sha256": sha,
                 "skipped": [{"match_id": p.match_id, "message": p.message} for p in problems]})
    service.refresh_stats(ctx.db, s)
    return {"id": b.id, "rows": len(rows), "total": str(total), "advance": str(advance),
            "skipped": [{"match_id": p.match_id, "message": p.message} for p in problems]}


# ---- post to Zoho directly ---------------------------------------------------------
def _zoho_or_none(ctx: Ctx, s: RecoSession):
    from app.zoho.connection import client_for

    try:
        return client_for(ctx.db, s.org_id), None
    except ZohoError as e:
        return None, str(e)


@router.get("/reco-sessions/{sid}/zoho-preview")
def zoho_preview(sid: int, ctx: Ctx = Depends(current_ctx)):
    """What a direct post would write: one customer payment per receipt, checked against Zoho's open invoices now."""
    s = _session(ctx, sid, "view")
    z, why = _zoho_or_none(ctx, s)
    try:
        items = zp.reco_plan(ctx.db, s, _exportable(ctx, s), _deposits(ctx, s), z)
    except (ZohoError, httpx.HTTPError) as e:
        return {"items": [], "ready": 0, "posted": 0, "error": f"Could not read the open invoices from Zoho: {e}"}
    return {"items": [i.out() for i in items], "ready": sum(1 for i in items if not i.problem and not i.done),
            "posted": sum(1 for i in items if i.done), "error": why,
            "advance": str(sum((Decimal(i.extra["advance"]) for i in items if i.extra and not i.problem and not i.done), Decimal(0)))}


class PostIn(BaseModel):
    refs: list[str]


@router.post("/reco-sessions/{sid}/zoho-post")
def zoho_post(sid: int, body: PostIn, ctx: Ctx = Depends(current_ctx)):
    """Post the chosen payments to Zoho Books. Matches posted here never go on an import sheet, and the reverse."""
    s = _session(ctx, sid, "post")
    if not body.refs:
        raise HTTPException(400, "Choose what to post")
    z, why = _zoho_or_none(ctx, s)
    if z is None:
        raise HTTPException(400, why)
    matches = _exportable(ctx, s)
    want = set(body.refs)
    try:
        items = [i for i in zp.reco_plan(ctx.db, s, matches, _deposits(ctx, s), z) if i.ref in want]
    except (ZohoError, httpx.HTTPError) as e:
        raise HTTPException(502, f"Could not read the open invoices from Zoho: {e}") from e
    sid_, firm_id, client_id, org_id = s.id, s.firm_id, s.client_id, s.org_id
    results = zp.execute(ctx.db, z, items, user=ctx.user, client_id=client_id, org_id=org_id, firm_id=firm_id,
                         platform=ctx.is_platform_admin, on_posted=lambda it, zid: None)
    # A match is posted once every payment of it is in Zoho.
    s = ctx.db.get(RecoSession, sid_)
    plan_all = zp.reco_plan(ctx.db, s, _exportable(ctx, s), _deposits(ctx, s), None)
    pending = {i.entity_id for i in plan_all if not i.done}
    now = datetime.now(timezone.utc)
    for m in _exportable(ctx, s):
        if m.id not in pending:
            m.posted_at = now
    service.refresh_stats(ctx.db, s)
    return {"results": results, "posted": sum(1 for r in results if r["result"] == "posted"),
            "failed": sum(1 for r in results if r["result"] in ("failed", "unknown"))}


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
    return {"id": j.id, "type": j.type, "status": j.status, "progress": j.progress, "message": j.message,
            # what a Zoho history read found (Banking); other jobs report through their own session
            **({"result": j.result} if j.type == "bank_history" and j.status == "done" else {})}

from app.api import reco_files  # noqa: E402,F401  (registers its routes on this router)
