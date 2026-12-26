"""Banking sessions: statement lines matched to open invoices and bills, the rest mapped to ledgers, then Zoho sheets."""

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from app.banking import service
from app.banking.suggest import CATEGORIES
from app.core.audit import audit
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, require
from app.core.storage import storage
from app.export import zoho_banking as zx
from app.jobs.runner import enqueue
from app.models import (BankExport, BankLine, BankMatch, BankOpenItem, BankRule, BankSession, DepositAccount, Firm, Job,
                        LedgerAccount, Org, RuleSet, SourceProfile, Upload)

router = APIRouter(prefix="/api", tags=["banking"])
MOD = "banking"


# ---- helpers -----------------------------------------------------------------------
def _session(ctx: Ctx, sid: int, action: str = "view") -> BankSession:
    s = ctx.db.get(BankSession, sid)
    if not s:
        raise HTTPException(404, "Banking session not found")
    require(ctx, s.client_id, MOD, action)
    return s


def _edit_lock(ctx: Ctx, s: BankSession) -> None:
    if s.status != "ready":
        raise HTTPException(409, f"Session is {s.status}")
    if service.lock_is_held_by_other(s, ctx.user.id):
        raise HTTPException(423, "Another user is working on this session; you can view it")
    s.locked_by, s.locked_at = ctx.user.id, datetime.now(timezone.utc)


def _d(v):
    return v.isoformat() if v else None


def _line_out(l: BankLine) -> dict:
    return {"id": l.id, "row_no": l.row_no, "date": _d(l.date), "amount": str(l.amount), "direction": l.direction,
            "narration": l.narration, "reference": l.reference, "channel": l.channel, "party": l.party, "party_ref": l.party_ref,
            "category": l.category, "account_id": l.account_id, "contact": l.contact, "notes": l.notes,
            "suggestion": l.suggestion, "status": l.status, "exported": bool(l.export_id),
            "zoho_id": l.external_id, "bank_account_id": l.bank_account_id}


def _item_out(i: BankOpenItem) -> dict:
    return {"id": i.id, "kind": i.kind, "date": _d(i.date), "number": i.number, "party": i.party, "amount": str(i.amount),
            "total": str(i.total) if i.total is not None else None}


def _match_out(m: BankMatch, lines: dict, items: dict) -> dict:
    return {"id": m.id, "kind": m.kind, "pass": m.pass_name, "score": m.score, "confidence": m.confidence, "reason": m.reason,
            "difference": str(m.difference), "status": m.status, "note": m.note, "exported": bool(m.export_id),
            "lines": [_line_out(lines[i]) for i in m.line_ids if i in lines], "items": [_item_out(items[i]) for i in m.item_ids if i in items]}


def _session_out(s: BankSession, ctx: Ctx) -> dict:
    job = ctx.db.get(Job, s.job_id) if s.job_id else None
    ids = [x for x in (s.statement_upload_id, s.invoices_upload_id, s.bills_upload_id) if x]
    up = {u.id: u.filename for u in ctx.db.scalars(select(Upload).where(Upload.id.in_(ids)))}
    org = ctx.db.get(Org, s.org_id)
    return {"id": s.id, "name": s.name, "client_id": s.client_id, "org_id": s.org_id, "org_name": org.name if org else None,
            "bank_account": s.bank_account, "bank_account_id": s.bank_account_id, "status": s.status, "stats": s.stats or {},
            "files": {"statement": up.get(s.statement_upload_id), "invoices": up.get(s.invoices_upload_id), "bills": up.get(s.bills_upload_id)},
            "locked_by": s.locked_by, "created_at": s.created_at.isoformat(), "source": s.source,
            "job": {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message} if job else None}


# ---- sessions ------------------------------------------------------------------------
class SessionIn(BaseModel):
    name: str
    org_id: int
    bank_account_id: int
    statement_upload_id: int
    statement_profile_id: int
    invoices_upload_id: int | None = None
    invoices_profile_id: int | None = None
    bills_upload_id: int | None = None
    bills_profile_id: int | None = None


@router.post("/clients/{client_id}/bank-sessions")
def create_session(client_id: int, body: SessionIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    pairs = [(body.statement_upload_id, body.statement_profile_id, ("bank", "statement")),
             (body.invoices_upload_id, body.invoices_profile_id, ("ledger",)),
             (body.bills_upload_id, body.bills_profile_id, ("zoho_bills",))]
    for uid, pid, kinds in pairs:
        if bool(uid) != bool(pid):
            raise HTTPException(400, "Each file needs its layout")
        if uid:
            u, p = ctx.db.get(Upload, uid), ctx.db.get(SourceProfile, pid)
            if not u or u.client_id != client_id:
                raise HTTPException(400, "Upload does not belong to this client")
            if not p or p.kind not in kinds or (p.client_id and p.client_id != client_id):
                raise HTTPException(400, f"Layout {pid} cannot be used for this file")
    bank = ctx.db.get(DepositAccount, body.bank_account_id)
    if bank is None or bank.org_id != org.id or not bank.is_active:
        raise HTTPException(400, "Pick the bank account from this org's list (Connect › Zoho › Deposit To accounts)")
    rs = ctx.db.scalar(select(RuleSet).where(RuleSet.key == "bank_vs_open_items", RuleSet.firm_id.is_(None)))
    rules = dict(rs.config) if rs else {}
    job = Job(firm_id=ctx.user.firm_id, client_id=client_id, type="bank_run", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    s = BankSession(firm_id=ctx.user.firm_id, client_id=client_id, created_by=ctx.user.id, rules=rules, status="running",
                    job_id=job.id, bank_account=bank.name, **body.model_dump())
    ctx.db.add(s)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "bank.create", "bank_session", s.id, client_id=client_id, org_id=org.id,
          after={**body.model_dump(), "bank_account": bank.name})
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    return _session_out(s, ctx)


@router.get("/clients/{client_id}/bank-sessions")
def list_sessions(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    return [_session_out(s, ctx) for s in ctx.db.scalars(select(BankSession).where(BankSession.client_id == client_id).order_by(BankSession.id.desc()))]


@router.get("/bank-sessions/{sid}")
def get_session(sid: int, ctx: Ctx = Depends(current_ctx)):
    return _session_out(_session(ctx, sid), ctx)


@router.get("/bank-sessions/{sid}/review")
def review(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid)
    lines = {l.id: l for l in ctx.db.scalars(select(BankLine).where(BankLine.session_id == s.id).order_by(BankLine.date, BankLine.id))}
    items = {i.id: i for i in ctx.db.scalars(select(BankOpenItem).where(BankOpenItem.session_id == s.id).order_by(BankOpenItem.date, BankOpenItem.id))}
    matches = list(ctx.db.scalars(select(BankMatch).where(BankMatch.session_id == s.id).order_by(BankMatch.id)))
    live = [m for m in matches if m.status != "rejected"]
    in_match = {i for m in live for i in m.line_ids}
    used_items = {i for m in live for i in m.item_ids}
    accounts = ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == s.org_id).order_by(LedgerAccount.account_type, LedgerAccount.name))
    org = ctx.db.get(Org, s.org_id)
    from app.banking import history as zh

    banks = {d.id: d.name for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == s.org_id))}
    st = zh.settings(org)
    return {
        "session": _session_out(s, ctx),
        "banks": {str(k): v for k, v in banks.items()},
        "history": {"read_at": st.get("history_read_at"), "from": st.get("history_from"), "partial": st.get("history_partial"),
                    "note": st.get("history_note"), "months": zh.months(org)},
        "salary_account_ids": sorted(zh.salary_account_ids(ctx.db, org)),
        "matches": [_match_out(m, lines, items) for m in live],
        "lines": [_line_out(l) for l in lines.values() if l.id not in in_match],
        "open_items": [_item_out(i) for i in items.values() if i.id not in used_items],
        "accounts": [{"id": a.id, "name": a.name, "account_type": a.account_type, "is_active": a.is_active} for a in accounts],
        "categories": [{"key": k, **v} for k, v in CATEGORIES.items()],
    }


@router.post("/bank-sessions/{sid}/unlock")
def unlock(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid)
    if s.locked_by == ctx.user.id or ctx.is_firm_admin:
        s.locked_by = s.locked_at = None
    return {"ok": True}


# ---- matches -------------------------------------------------------------------------
def _match(ctx: Ctx, mid: int, action: str) -> tuple[BankMatch, BankSession]:
    m = ctx.db.get(BankMatch, mid)
    if not m:
        raise HTTPException(404, "Match not found")
    s = _session(ctx, m.session_id, action)
    _edit_lock(ctx, s)
    if m.export_id or m.status == "posted":
        raise HTTPException(409, "Already sent to Zoho; it can no longer change")
    return m, s


def _decide(ctx: Ctx, m: BankMatch, s: BankSession, status: str, note: str | None = None) -> None:
    before = {"status": m.status, "note": m.note}
    m.status = status
    if note is not None:
        m.note = note
    m.decided_by, m.decided_at = ctx.user.id, datetime.now(timezone.utc)
    audit(ctx.db, ctx.user, f"bank_match.{status}", "bank_match", m.id, client_id=s.client_id, org_id=s.org_id, before=before,
          after={"status": status, "note": m.note, "reason": m.reason, "lines": m.line_ids, "items": m.item_ids})


class NoteIn(BaseModel):
    note: str | None = None


@router.post("/bank-matches/{mid}/accept")
def accept(mid: int, body: NoteIn | None = None, ctx: Ctx = Depends(current_ctx)):
    m, s = _match(ctx, mid, "approve")
    _decide(ctx, m, s, "accepted", body.note if body else None)
    service.refresh_stats(ctx.db, s)
    return {"ok": True}


@router.post("/bank-matches/{mid}/reject")
def reject(mid: int, body: NoteIn | None = None, ctx: Ctx = Depends(current_ctx)):
    """The lines go back to mapping, with fresh suggestions."""
    m, s = _match(ctx, mid, "prepare")
    if m.status == "accepted":
        require(ctx, s.client_id, MOD, "approve")
    _decide(ctx, m, s, "rejected", body.note if body else None)
    ctx.db.flush()
    service.suggest_all(ctx.db, s, only_ids=set(m.line_ids))
    service.refresh_stats(ctx.db, s)
    return {"ok": True}


class BulkIn(BaseModel):
    min_score: int = 90
    ids: list[int] | None = None


@router.post("/bank-sessions/{sid}/bulk-accept")
def bulk_accept(sid: int, body: BulkIn, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid, "approve")
    _edit_lock(ctx, s)
    q = select(BankMatch).where(BankMatch.session_id == s.id, BankMatch.status == "proposed")
    q = q.where(BankMatch.id.in_(body.ids)) if body.ids else q.where(BankMatch.score >= max(body.min_score, 1))
    n = 0
    for m in ctx.db.scalars(q):
        _decide(ctx, m, s, "accepted")
        n += 1
    service.refresh_stats(ctx.db, s)
    return {"accepted": n}


class ManualIn(BaseModel):
    line_ids: list[int]
    item_ids: list[int]
    note: str | None = None


@router.post("/bank-sessions/{sid}/manual-match")
def manual_match(sid: int, body: ManualIn, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid, "approve")
    _edit_lock(ctx, s)
    if not body.line_ids or not body.item_ids:
        raise HTTPException(400, "Pick at least one bank line and one invoice or bill")
    lines = {l.id: l for l in ctx.db.scalars(select(BankLine).where(BankLine.id.in_(body.line_ids), BankLine.session_id == s.id))}
    items = {i.id: i for i in ctx.db.scalars(select(BankOpenItem).where(BankOpenItem.id.in_(body.item_ids), BankOpenItem.session_id == s.id))}
    if len(lines) != len(set(body.line_ids)) or len(items) != len(set(body.item_ids)):
        raise HTTPException(400, "Lines or documents are not from this session")
    kinds = {i.kind for i in items.values()}
    dirs = {l.direction for l in lines.values()}
    if len(kinds) > 1 or dirs != ({"CR"} if kinds == {"INV"} else {"DR"}):
        raise HTTPException(400, "Credits pair with invoices and debits with bills")
    if any(l.status != "open" for l in lines.values()):
        raise HTTPException(409, "Some lines are already approved, skipped or exported; reopen them first")
    live = [m for m in ctx.db.scalars(select(BankMatch).where(BankMatch.session_id == s.id, BankMatch.status != "rejected"))]
    if {i for m in live for i in m.line_ids} & set(lines) or {i for m in live for i in m.item_ids} & set(items):
        raise HTTPException(409, "Some of these are already in a match; reject that match first")
    diff = sum((abs(l.amount) for l in lines.values()), Decimal(0)) - sum((i.amount for i in items.values()), Decimal(0))
    m = BankMatch(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind=kinds.pop(), pass_name="manual", score=100,
                  confidence="high", reason=f"Paired by {ctx.user.name}", difference=diff, line_ids=sorted(lines), item_ids=sorted(items),
                  status="accepted", note=body.note, decided_by=ctx.user.id, decided_at=datetime.now(timezone.utc))
    ctx.db.add(m)
    ctx.db.flush()
    for l in lines.values():
        l.category = l.account_id = None
    audit(ctx.db, ctx.user, "bank_match.manual", "bank_match", m.id, client_id=s.client_id, org_id=s.org_id,
          after={**body.model_dump(), "difference": diff})
    service.refresh_stats(ctx.db, s)
    return {"id": m.id}


# ---- line mapping --------------------------------------------------------------------
def _line(ctx: Ctx, lid: int, action: str) -> tuple[BankLine, BankSession]:
    l = ctx.db.get(BankLine, lid)
    if not l:
        raise HTTPException(404, "Line not found")
    s = _session(ctx, l.session_id, action)
    _edit_lock(ctx, s)
    if l.export_id or l.status == "posted":
        raise HTTPException(409, "Already sent to Zoho; it can no longer change")
    if l.id in service.matched_line_ids(ctx.db, s.id):
        raise HTTPException(409, "This line is in a match; reject the match to map it instead")
    return l, s


def _check_mapping(ctx: Ctx, s: BankSession, l: BankLine, category: str | None, account_id: int | None) -> None:
    if category is None:
        return
    c = CATEGORIES.get(category)
    if not c:
        raise HTTPException(400, "Unknown category")
    if c["dir"] not in ("ANY", l.direction):
        raise HTTPException(400, f"{c['label']} is for {'money in' if c['dir'] == 'CR' else 'money out'}")
    if account_id is not None:
        a = ctx.db.get(LedgerAccount, account_id)
        if a is None or a.org_id != s.org_id or not a.is_active:
            raise HTTPException(400, "Pick an active account from this org's chart of accounts")


class LineIn(BaseModel):
    category: str | None = None
    account_id: int | None = None
    contact: str | None = None
    notes: str | None = None
    remember: str | None = None  # pattern: save a rule "narration contains <pattern>"


@router.put("/bank-lines/{lid}")
def map_line(lid: int, body: LineIn, ctx: Ctx = Depends(current_ctx)):
    l, s = _line(ctx, lid, "prepare")
    if l.status != "open":
        raise HTTPException(409, f"Line is {l.status}; reopen it to change the mapping")
    _check_mapping(ctx, s, l, body.category, body.account_id)
    before = _line_out(l)
    l.category, l.account_id = body.category, body.account_id
    l.contact, l.notes = (body.contact or "").strip() or None, body.notes
    out = {"line": None, "rule": None, "resuggested": 0}
    if body.remember and body.remember.strip():
        if not body.category or (not body.account_id and body.category != "journal"):
            raise HTTPException(400, "Pick the type and the account before saving a rule")
        pat = body.remember.strip()
        if pat.upper() not in (l.narration or "").upper():
            raise HTTPException(400, "The rule text must appear in this line's narration")
        r = next((x for x in ctx.db.scalars(select(BankRule).where(BankRule.client_id == s.client_id, BankRule.org_id == s.org_id,
                                                                    BankRule.direction == l.direction))
                  if x.pattern.strip().upper() == pat.upper()), None)
        if r:  # same text again: the rule is updated, not duplicated
            before_rule = {"category": r.category, "account_id": r.account_id, "contact": r.contact, "is_active": r.is_active}
            r.category, r.account_id, r.contact, r.is_active = body.category, body.account_id, l.contact, True
            audit(ctx.db, ctx.user, "bank_rule.update", "bank_rule", r.id, client_id=s.client_id, org_id=s.org_id, before=before_rule,
                  after={"category": r.category, "account_id": r.account_id, "contact": r.contact, "from_line": l.id})
        else:
            r = BankRule(firm_id=s.firm_id, client_id=s.client_id, org_id=s.org_id, pattern=pat[:200], direction=l.direction,
                         category=body.category, account_id=body.account_id, contact=l.contact, created_by=ctx.user.id)
            ctx.db.add(r)
            ctx.db.flush()
            audit(ctx.db, ctx.user, "bank_rule.create", "bank_rule", r.id, client_id=s.client_id, org_id=s.org_id,
                  after={"pattern": r.pattern, "direction": r.direction, "category": r.category, "account_id": r.account_id, "from_line": l.id})
        out["rule"] = r.id
        # Apply to the other open, untouched lines of this session straight away.
        others = {x.id for x in ctx.db.scalars(select(BankLine).where(BankLine.session_id == s.id, BankLine.status == "open", BankLine.id != l.id))
                  if pat.upper() in (x.narration or "").upper() and x.direction == l.direction}
        for x in ctx.db.scalars(select(BankLine).where(BankLine.id.in_(others))):
            x.category = None  # let the rule take over
        out["resuggested"] = service.suggest_all(ctx.db, s, only_ids=others) if others else 0
    audit(ctx.db, ctx.user, "bank_line.map", "bank_line", l.id, client_id=s.client_id, org_id=s.org_id, before=before, after=_line_out(l))
    service.refresh_stats(ctx.db, s)
    out["line"] = _line_out(l)
    return out


def _approve(ctx: Ctx, s: BankSession, l: BankLine) -> None:
    if not l.category or not CATEGORIES.get(l.category):
        raise HTTPException(400, f"Line {l.row_no}: pick what this is first")
    if not l.account_id:
        raise HTTPException(400, f"Line {l.row_no}: pick the account first")
    _check_mapping(ctx, s, l, l.category, l.account_id)
    l.status, l.decided_by, l.decided_at = "approved", ctx.user.id, datetime.now(timezone.utc)
    rid = (l.suggestion or {}).get("rule_id")
    if rid and (l.suggestion or {}).get("category") == l.category and (l.suggestion or {}).get("account_id") == l.account_id:
        r = ctx.db.get(BankRule, rid)
        if r:
            r.hits += 1
    audit(ctx.db, ctx.user, "bank_line.approve", "bank_line", l.id, client_id=s.client_id, org_id=s.org_id, after=_line_out(l))


@router.post("/bank-lines/{lid}/approve")
def approve_line(lid: int, ctx: Ctx = Depends(current_ctx)):
    l, s = _line(ctx, lid, "approve")
    if l.status != "open":
        raise HTTPException(409, f"Line is {l.status}")
    _approve(ctx, s, l)
    service.refresh_stats(ctx.db, s)
    return _line_out(l)


@router.post("/bank-lines/{lid}/skip")
def skip_line(lid: int, body: NoteIn | None = None, ctx: Ctx = Depends(current_ctx)):
    """Leave a line out (for example already recorded in Zoho)."""
    l, s = _line(ctx, lid, "prepare")
    before = l.status
    l.status, l.decided_by, l.decided_at = "skipped", ctx.user.id, datetime.now(timezone.utc)
    if body and body.note:
        l.notes = body.note
    audit(ctx.db, ctx.user, "bank_line.skip", "bank_line", l.id, client_id=s.client_id, org_id=s.org_id, before={"status": before}, after=_line_out(l))
    service.refresh_stats(ctx.db, s)
    return _line_out(l)


@router.post("/bank-lines/{lid}/reopen")
def reopen_line(lid: int, ctx: Ctx = Depends(current_ctx)):
    l, s = _line(ctx, lid, "approve")
    before = l.status
    l.status = "open"
    audit(ctx.db, ctx.user, "bank_line.reopen", "bank_line", l.id, client_id=s.client_id, org_id=s.org_id, before={"status": before}, after=_line_out(l))
    service.refresh_stats(ctx.db, s)
    return _line_out(l)


@router.post("/bank-sessions/{sid}/bulk-approve")
def bulk_approve(sid: int, body: BulkIn, ctx: Ctx = Depends(current_ctx)):
    """Approve the given open lines, or every open line whose mapping came from a suggestion scoring min_score or more."""
    s = _session(ctx, sid, "approve")
    _edit_lock(ctx, s)
    in_match = service.matched_line_ids(ctx.db, s.id)
    q = select(BankLine).where(BankLine.session_id == s.id, BankLine.status == "open")
    if body.ids:
        q = q.where(BankLine.id.in_(body.ids))
    n, skipped = 0, 0
    for l in ctx.db.scalars(q):
        if l.id in in_match:
            continue
        sg = l.suggestion or {}
        if not body.ids and not (sg.get("score", 0) >= body.min_score and sg.get("category") == l.category and sg.get("account_id") == l.account_id):
            continue
        if not l.category or not l.account_id:
            skipped += 1
            continue
        _approve(ctx, s, l)
        n += 1
    service.refresh_stats(ctx.db, s)
    return {"approved": n, "incomplete": skipped}


# ---- rules -----------------------------------------------------------------------------
@router.get("/clients/{client_id}/bank-rules")
def list_rules(client_id: int, org_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    acc = {a.id: a.name for a in ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org_id))}
    return [{"id": r.id, "pattern": r.pattern, "direction": r.direction, "category": r.category, "account_id": r.account_id,
             "account": acc.get(r.account_id), "contact": r.contact, "is_active": r.is_active, "hits": r.hits}
            for r in ctx.db.scalars(select(BankRule).where(BankRule.client_id == client_id, BankRule.org_id == org_id).order_by(BankRule.pattern))]


class RulePatch(BaseModel):
    is_active: bool


@router.patch("/bank-rules/{rid}")
def update_rule(rid: int, body: RulePatch, ctx: Ctx = Depends(current_ctx)):
    r = ctx.db.get(BankRule, rid)
    if not r:
        raise HTTPException(404, "Rule not found")
    require(ctx, r.client_id, MOD, "approve")
    before = r.is_active
    r.is_active = body.is_active
    audit(ctx.db, ctx.user, "bank_rule.update", "bank_rule", r.id, client_id=r.client_id, org_id=r.org_id,
          before={"is_active": before}, after={"is_active": r.is_active})
    return {"ok": True}


# ---- export ------------------------------------------------------------------------------
KINDS = ("customer_payments", "vendor_payments", "expenses", "journals")


def _build(ctx: Ctx, s: BankSession, kind: str):
    lines = {l.id: l for l in ctx.db.scalars(select(BankLine).where(BankLine.session_id == s.id))}
    names = {d.id: d.name for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == s.org_id))}
    for l in lines.values():  # each line's own bank, in a session over every bank account
        l.bank_name = names.get(l.bank_account_id) if l.bank_account_id else None
    if kind in ("customer_payments", "vendor_payments"):
        mk = "INV" if kind == "customer_payments" else "BILL"
        matches = list(ctx.db.scalars(select(BankMatch).where(BankMatch.session_id == s.id, BankMatch.kind == mk,
                                                               BankMatch.status == "accepted", BankMatch.export_id.is_(None)).order_by(BankMatch.id)))
        items = {i.id: i for i in ctx.db.scalars(select(BankOpenItem).where(BankOpenItem.session_id == s.id))}
        rows, problems = zx.payment_rows(mk, s, matches, lines, items)
        return rows, problems, matches, []
    in_match = service.matched_line_ids(ctx.db, s.id)
    todo = [l for l in lines.values() if l.status == "approved" and not l.export_id and l.id not in in_match and zx.sheet_for(l) == kind]
    todo.sort(key=lambda l: (l.date or datetime.min.date(), l.id))
    accounts = {a.id: a for a in ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == s.org_id))}
    rows, problems = (zx.expense_rows if kind == "expenses" else zx.journal_rows)(s, todo, accounts)
    return rows, problems, [], todo


def _check_bank(ctx: Ctx, s: BankSession) -> None:
    if not s.bank_account_id:  # every bank account: each line names its own
        return
    bank = ctx.db.get(DepositAccount, s.bank_account_id)
    if bank is None or not bank.is_active or bank.org_id != s.org_id:
        raise HTTPException(400, "The bank account of this session is no longer active; check Connect › Zoho › Deposit To accounts")
    s.bank_account = bank.name


@router.get("/bank-sessions/{sid}/export-preview")
def export_preview(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid)
    out = {}
    for k in KINDS:
        rows, problems, _, _ = _build(ctx, s, k)
        out[k] = {"title": zx.TITLES[k], "columns": zx.COLUMNS[k], "rows": [{c: v for c, v in r.items() if not c.startswith("_")} for r in rows],
                  "count": len({r["_ref"] for r in rows}), "total": str(zx.total(k, rows)),
                  "problems": [{"ref": p.ref, "message": p.message} for p in problems]}
    return {"bank_account": s.bank_account, "sheets": out}


class ExportIn(BaseModel):
    kind: str
    format: str = "xlsx"


@router.post("/bank-sessions/{sid}/export")
def export(sid: int, body: ExportIn, ctx: Ctx = Depends(current_ctx)):
    """One Zoho import sheet from approved, not-yet-exported lines. Exported lines are stamped and frozen."""
    s = _session(ctx, sid, "post")
    if body.kind not in KINDS or body.format not in ("xlsx", "csv"):
        raise HTTPException(400, "Unknown sheet or format")
    if s.source == "zoho" and ((s.stats or {}).get("load") or {}).get("directions") != 2:
        raise HTTPException(409, "This session was loaded before a fix and has deposits and withdrawals swapped; start a new session from Zoho")
    _check_bank(ctx, s)
    rows, problems, matches, lines = _build(ctx, s, body.kind)
    if not rows:
        raise HTTPException(400, "Nothing to export in this sheet yet" + (f" ({len(problems)} need fixing)" if problems else ""))
    firm = ctx.db.get(Firm, s.firm_id)
    data = zx.to_xlsx(body.kind, rows, brand=firm.name if firm else None) if body.format == "xlsx" else zx.to_csv(body.kind, rows)
    key, sha = storage.save(s.firm_id, f"zoho_{body.kind}.{body.format}", data)
    total = zx.total(body.kind, rows)
    b = BankExport(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind=body.kind, format=body.format, storage_key=key,
                   rows=len(rows), total=total, created_by=ctx.user.id)
    ctx.db.add(b)
    ctx.db.flush()
    done = {r["_ref"] for r in rows}
    for m in matches:
        if f"match:{m.id}" in done:
            m.export_id = b.id
            for lid in m.line_ids:
                ln = ctx.db.get(BankLine, lid)
                ln.export_id, ln.status = b.id, "exported"
    for l in lines:
        if f"line:{l.id}" in done:
            l.export_id, l.status = b.id, "exported"
    audit(ctx.db, ctx.user, "bank.export", "bank_export", b.id, client_id=s.client_id, org_id=s.org_id,
          after={"kind": body.kind, "rows": len(rows), "total": total, "refs": sorted(done), "sha256": sha,
                 "skipped": [{"ref": p.ref, "message": p.message} for p in problems]})
    service.refresh_stats(ctx.db, s)
    return {"id": b.id, "rows": len(rows), "total": str(total), "skipped": [{"ref": p.ref, "message": p.message} for p in problems]}


@router.get("/bank-sessions/{sid}/exports")
def list_exports(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _session(ctx, sid)
    return [{"id": b.id, "kind": b.kind, "title": zx.TITLES[b.kind], "format": b.format, "rows": b.rows, "total": str(b.total),
             "created_at": b.created_at.isoformat()}
            for b in ctx.db.scalars(select(BankExport).where(BankExport.session_id == s.id).order_by(BankExport.id.desc()))]


@router.get("/bank-exports/{bid}/download")
def download(bid: int, ctx: Ctx = Depends(current_ctx)):
    b = ctx.db.get(BankExport, bid)
    if not b:
        raise HTTPException(404, "Export not found")
    s = _session(ctx, b.session_id)
    audit(ctx.db, ctx.user, "bank.export_download", "bank_export", b.id, client_id=s.client_id)
    media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if b.format == "xlsx" else "text/csv"
    return Response(storage.path(b.storage_key).read_bytes(), media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="zoho_{b.kind}_{s.id}_{b.id}.{b.format}"'})


# ---- banking settings: salary accounts and Zoho history --------------------------------
def _org_for(ctx: Ctx, org_id: int, action: str) -> Org:
    o = ctx.db.get(Org, org_id)
    if not o:
        raise HTTPException(404, "Org not found")
    require(ctx, o.client_id, MOD, action)
    return o


@router.get("/orgs/{org_id}/banking-settings")
def get_banking_settings(org_id: int, ctx: Ctx = Depends(current_ctx)):
    from app.banking import history as zh

    o = _org_for(ctx, org_id, "view")
    st = zh.settings(o)
    accounts = ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == o.id).order_by(LedgerAccount.account_type, LedgerAccount.name)).all()
    return {"salary_account_ids": sorted(zh.salary_account_ids(ctx.db, o, accounts)), "salary_chosen": st.get("salary_account_ids") is not None,
            "history_months": zh.months(o), "history_read_at": st.get("history_read_at"), "history_from": st.get("history_from"),
            "history_partial": bool(st.get("history_partial")), "history_note": st.get("history_note"),
            "accounts": [{"id": a.id, "name": a.name, "account_type": a.account_type, "is_active": a.is_active} for a in accounts]}


class BankingSettingsIn(BaseModel):
    salary_account_ids: list[int] | None = None  # None: back to accounts named like salary / wages / payroll
    history_months: int | None = None


@router.put("/orgs/{org_id}/banking-settings")
def put_banking_settings(org_id: int, body: BankingSettingsIn, ctx: Ctx = Depends(current_ctx)):
    o = _org_for(ctx, org_id, "approve")
    st = dict(o.banking_settings or {})
    before = {k: st.get(k) for k in ("salary_account_ids", "history_months")}
    if body.salary_account_ids is not None:
        ok = {a.id for a in ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == o.id))}
        if not set(body.salary_account_ids) <= ok:
            raise HTTPException(400, "Pick the salary accounts from this company's chart of accounts")
        st["salary_account_ids"] = sorted(set(body.salary_account_ids))
    else:
        st.pop("salary_account_ids", None)
    if body.history_months is not None:
        if not 1 <= body.history_months <= 36:
            raise HTTPException(400, "History can go back 1 to 36 months")
        st["history_months"] = body.history_months
    o.banking_settings = st
    audit(ctx.db, ctx.user, "bank.settings", "org", o.id, client_id=o.client_id, org_id=o.id, before=before,
          after={k: st.get(k) for k in ("salary_account_ids", "history_months")})
    # suggestions on open sessions follow the new salary accounts
    for s in ctx.db.scalars(select(BankSession).where(BankSession.org_id == o.id, BankSession.status == "ready")):
        service.suggest_all(ctx.db, s)
        service.refresh_stats(ctx.db, s)
    return get_banking_settings(org_id, ctx)


@router.post("/orgs/{org_id}/banking-history/read")
def read_history(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """Read again what Zoho booked before (the whole period), then redo the suggestions of open sessions."""
    o = _org_for(ctx, org_id, "prepare")
    job = Job(firm_id=ctx.user.firm_id, client_id=o.client_id, type="bank_history", created_by=ctx.user.id, message="Queued",
              result={"org_id": o.id})
    ctx.db.add(job)
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    enqueue(job.id, ctx.user.firm_id)
    return {"job_id": job.id}
