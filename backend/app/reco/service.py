"""Reco session workflow: load files into records, enrich from Zoho, run the engine."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.storage import storage
from app.ingest.parser import ParsedRow, parse_amount, parse_file
from app.models import DepositAccount, Match, MatchItem, Record, RecoSession, RecoStatement, RuleSet, SourceProfile, Upload
from app.reco.engine import Engine, Rec, merge_rules, name_similarity

PAID_STATUSES = {"paid", "void", "closed", "draft"}


def _parse_upload(db: Session, upload_id: int, profile_id: int) -> list[ParsedRow]:
    up = db.get(Upload, upload_id)
    prof = db.get(SourceProfile, profile_id)
    if up is None or prof is None:
        raise ValueError("Upload or profile not found")
    return parse_file(storage.path(up.storage_key), prof.config)


def statements(db: Session, s: RecoSession) -> list[RecoStatement]:
    return list(db.scalars(select(RecoStatement).where(RecoStatement.session_id == s.id).order_by(RecoStatement.position, RecoStatement.id)))


def invoice_key(r: ParsedRow) -> str:
    """Legs of one billing row belong to one invoice: its number, else its place in the file."""
    ref = (r.reference or "").strip()
    if ref:
        return ref[:200]
    sheet = (r.raw or {}).get("Sheet")
    return f"{sheet} row {r.row_no}"[:200] if sheet else f"row {r.row_no}"


def load_records(db: Session, s: RecoSession, progress=lambda p, m: None) -> dict:
    """Parse the invoice file and every statement into records (replacing any earlier load) and apply Zoho enrichment."""
    db.execute(delete(Match).where(Match.session_id == s.id))
    db.execute(delete(Record).where(Record.session_id == s.id))
    progress(10, "Reading files")
    left = _parse_upload(db, s.left_upload_id, s.left_profile_id)
    stmts = statements(db, s)
    rights = [(st, _parse_upload(db, st.upload_id, st.profile_id)) for st in stmts]
    zoho = _parse_upload(db, s.zoho_upload_id, s.zoho_profile_id) if s.zoho_upload_id and s.zoho_profile_id else None
    rules = merge_rules(s.rules_snapshot)
    n_right = sum(len(r) for _, r in rights)
    progress(30, f"Read {len(left)} {rules['left_label'].lower()}s and {n_right} {rules['right_label'].lower()}s")

    def mk(side: str, r: ParsedRow, st: RecoStatement | None = None) -> Record:
        return Record(
            firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, side=side, row_no=r.row_no,
            date=r.date, amount=r.amount, reference=r.reference, description=r.description,
            counterparty=r.counterparty, mode=r.mode, payment_ref=r.payment_ref,
            raw={**r.raw, **({"_invoice_total": str(r.invoice_total)} if r.invoice_total is not None else {})},
            statement_id=st.id if st else None, invoice_key=invoice_key(r) if side == "L" else None,
        )

    lrecs = [mk("L", r) for r in left]
    rrecs = [mk("R", r, st) for st, rows in rights for r in rows]
    zstats = enrich_from_zoho(lrecs, zoho, rules) if zoho is not None else {"zoho_loaded": False}
    if zoho is None:
        # Type B (the left file is itself the Zoho open-invoice list), or type A without a Zoho export.
        for r in lrecs:
            r.target_reference = r.reference
            r.target_customer = r.counterparty
            if s.input_type == "B":
                r.target_balance = r.amount
    db.add_all(lrecs + rrecs)
    db.flush()
    per = {str(st.id): len(rows) for st, rows in rights}
    return {"left_rows": len(lrecs), "right_rows": len(rrecs), "statements": per,
            "invoices": len({r.invoice_key for r in lrecs}), **zstats}


def fingerprint(r) -> tuple:
    """What a line is, independent of where it sits in its file (row numbers move when a file is corrected)."""
    side = getattr(r, "side", None)
    return (side, r.statement_id if side == "R" else None, r.date, Decimal(r.amount).quantize(Decimal("0.01")),
            (r.reference or "").strip().upper(), (r.payment_ref or "").strip().upper(), (r.mode or "").strip().lower(),
            (r.counterparty or "").strip().upper(), r.invoice_key if side == "L" else None)


def kept_matches(db: Session, s: RecoSession, available: dict[tuple, int] | None = None) -> tuple[list[Match], list[Match]]:
    """Accepted matches whose every line is still in the files (kept), and the rest (dropped)."""
    ms = list(db.scalars(select(Match).where(Match.session_id == s.id, Match.status == "accepted").order_by(Match.id)))
    left = dict(available) if available is not None else None
    keep, drop = [], []
    for m in ms:
        fps = [fingerprint(i.record) for i in m.items]
        need: dict[tuple, int] = defaultdict(int)
        for f in fps:
            need[f] += 1
        if left is not None and any(left.get(f, 0) < n for f, n in need.items()):
            drop.append(m)
            continue
        if left is not None:
            for f, n in need.items():
                left[f] -= n
        keep.append(m)
    return keep, drop


def reload_keeping_accepted(db: Session, s: RecoSession, progress=lambda p, m: None) -> dict:
    """Read the files again (after one was replaced, added or removed) and keep every accepted match
    whose lines are still there, with its decision, note, Deposit To and export stamp."""
    snap = []
    for m in db.scalars(select(Match).where(Match.session_id == s.id, Match.status == "accepted").order_by(Match.id)):
        snap.append(({c: getattr(m, c) for c in ("kind", "pass_name", "score", "confidence", "reason", "difference", "status", "note",
                                                  "decided_by", "decided_at", "export_batch_id", "deposit_account_id", "deposit_to", "posted_at")},
                     [(i.side, fingerprint(i.record)) for i in m.items]))
    load = load_records(db, s, progress)
    pool: dict[tuple, list[int]] = defaultdict(list)
    for r in db.scalars(select(Record).where(Record.session_id == s.id).order_by(Record.id)):
        pool[fingerprint(r)].append(r.id)
    kept = dropped = 0
    for attrs, items in snap:
        if any(len(pool.get(f, [])) < sum(1 for _, g in items if g == f) for _, f in items):
            dropped += 1
            continue
        m = Match(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, **attrs)
        m.items = [MatchItem(firm_id=s.firm_id, record_id=pool[f].pop(0), side=side) for side, f in items]
        db.add(m)
        kept += 1
    db.flush()
    return {**load, "kept_accepted": kept, "dropped_accepted": dropped}


def enrich_from_zoho(lrecs: list[Record], zoho: list[ParsedRow], rules: dict) -> dict:
    """Point each invoice leg at the Zoho invoice it should be applied to.

    * Invoice found and open: target = that invoice, with its balance.
    * Invoice found but already paid/void: the leg is excluded (avoids double recording).
    * Invoice number not in Zoho: look for an open Zoho invoice for the same customer
      and amount within a few days (Zoho sometimes re-numbers POS invoices).
    """
    zr = rules.get("zoho") or {}
    window = int(zr.get("renumber_window_days", 7))
    min_name = int(zr.get("renumber_min_name_score", 80))
    by_ref = {_key(z.reference): z for z in zoho if z.reference}
    open_inv = [z for z in zoho if (z.status or "").lower() not in PAID_STATUSES and (z.balance is None or z.balance > 0)]
    used_renumber: set[str] = set()
    st = defaultdict(int)
    st["zoho_loaded"] = True
    st["zoho_invoices"] = len(zoho)

    for r in lrecs:
        z = by_ref.get(_key(r.reference))
        if z is not None:
            status = (z.status or "").lower()
            if status in PAID_STATUSES or (z.balance is not None and z.balance <= 0):
                r.excluded_reason = f"Already {status or 'settled'} in Zoho (balance {z.balance or 0})"
                st["excluded_paid"] += 1
            r.target_reference = z.reference
            r.target_customer = z.counterparty
            r.target_balance = z.balance
            continue
        # Whole-invoice total, when the profile maps one (a leg may be only part of the invoice).
        inv_total = parse_amount((r.raw or {}).get("_invoice_total")) or r.amount
        best, best_score = None, 0
        for c in open_inv:
            if c.reference in used_renumber or c.amount != inv_total or not (c.date and r.date):
                continue
            if abs((c.date - r.date).days) > window:
                continue
            sim = name_similarity(r.counterparty, c.counterparty) or 0
            if sim >= min_name and sim > best_score:
                best, best_score = c, sim
        if best is not None:
            used_renumber.add(best.reference)
            r.target_reference = best.reference
            r.target_customer = best.counterparty
            r.target_balance = best.balance
            r.target_note = f"Billing shows {r.reference}; Zoho has it as {best.reference} (same customer and amount)"
            st["renumbered"] += 1
        else:
            r.target_note = "Invoice not found in the Zoho export"
            st["not_in_zoho"] += 1
    return dict(st)


def _key(ref: str | None) -> str:
    return "".join(ch for ch in (ref or "").upper() if ch.isalnum())


def _modes_match(mode: str | None, modes: list[str] | None) -> bool:
    return not modes or (mode or "").lower() in {m.lower() for m in modes}


def _series_ok(db: Session, st: RecoStatement, cache: dict) -> callable:
    """The statement's Deposit To account may settle only one invoice series (an optional regex on the account)."""
    if st.deposit_account_id not in cache:
        dep = db.get(DepositAccount, st.deposit_account_id) if st.deposit_account_id else None
        rx = None
        if dep and (dep.invoice_ref_regex or "").strip():
            try:
                rx = re.compile(dep.invoice_ref_regex.strip(), re.I)
            except re.error:
                rx = None
        cache[st.deposit_account_id] = rx
    rx = cache[st.deposit_account_id]
    return (lambda r: True) if rx is None else (lambda r: bool(rx.search(r.target_reference or r.reference or "")))


def run_engine(db: Session, s: RecoSession, progress=lambda p, m: None) -> dict:
    """(Re)propose matches for every record not already in an accepted match.

    Each statement is matched on its own, against the invoice legs of its payment modes only
    (the UPI statement against the UPI column), so a leg is never offered to a statement of another mode.
    """
    db.execute(delete(Match).where(Match.session_id == s.id, Match.status == "proposed"))
    db.execute(delete(Match).where(Match.session_id == s.id, Match.status == "rejected", Match.kind.notin_(("manual", "recorded"))))
    db.flush()
    taken = set(
        db.scalars(
            select(MatchItem.record_id).join(Match).where(Match.session_id == s.id, Match.status == "accepted")
        )
    )
    recs = list(db.scalars(select(Record).where(Record.session_id == s.id)))
    rules = {k: v for k, v in (s.rules_snapshot or {}).items() if k != "left_modes"}
    stmts = statements(db, s)
    free_left = [r for r in recs if r.side == "L" and r.id not in taken and not r.excluded_reason]
    cache: dict = {}
    n = 0
    for k, st in enumerate(stmts, start=1):
        ok = _series_ok(db, st, cache)
        lefts = [_rec(r) for r in free_left if _modes_match(r.mode, st.modes) and ok(r)]
        rights = [_rec(r) for r in recs if r.side == "R" and r.statement_id == st.id and r.id not in taken]
        progress(40 + int(50 * k / max(len(stmts), 1)), f"Matching {len(lefts)} against {len(rights)} ({', '.join(st.modes or ['all modes'])})")
        result = Engine(rules).run(lefts, rights)
        for m in result.matches:
            match = Match(
                firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind=m.kind, pass_name=m.pass_name,
                score=m.score, confidence=m.confidence, reason=m.reason, difference=m.difference, status="proposed",
            )
            match.items = [MatchItem(firm_id=s.firm_id, record_id=i, side="L") for i in m.left_ids] + [
                MatchItem(firm_id=s.firm_id, record_id=i, side="R") for i in m.right_ids
            ]
            db.add(match)
            taken.update(m.left_ids)
            n += 1
        free_left = [r for r in free_left if r.id not in taken]
    db.flush()
    progress(95, "Saving results")
    return refresh_stats(db, s)


def _rec(r: Record) -> Rec:
    return Rec(r.id, r.date, r.amount, r.counterparty, r.reference, r.description, r.mode, r.payment_ref)


def covered_modes(db: Session, s: RecoSession) -> list[str] | None:
    """Modes some statement of the session settles; None when a statement takes every mode."""
    out: list[str] = []
    for st in statements(db, s):
        if not st.modes:
            return None
        out.extend(m for m in st.modes if m not in out)
    return out


def recordable_modes(s: RecoSession) -> list[str]:
    """Modes recorded straight from the billing sheet, with no statement to match (cash)."""
    return list((s.rules_snapshot or {}).get("recordable_modes") or ["Cash"])


def refresh_stats(db: Session, s: RecoSession) -> dict:
    recs = list(db.scalars(select(Record).where(Record.session_id == s.id)))
    matches = list(db.scalars(select(Match).where(Match.session_id == s.id)))
    in_live = set()
    for m in matches:
        if m.status != "rejected":
            in_live.update(i.record_id for i in m.items)
    modes = covered_modes(db, s)
    rec_modes = {m.lower() for m in recordable_modes(s)}

    def eligible_left(r):
        return r.side == "L" and not r.excluded_reason and _modes_match(r.mode, modes)

    inv_keys = {r.invoice_key for r in recs if r.side == "L"}
    open_inv = {r.invoice_key for r in recs if r.side == "L" and not r.excluded_reason and r.id not in in_live
                and (eligible_left(r) or (r.mode or "").lower() in rec_modes)}
    stats = {
        "invoices": len(inv_keys),
        "invoices_open": len(open_inv),
        "left_total": sum(1 for r in recs if r.side == "L"),
        "right_total": sum(1 for r in recs if r.side == "R"),
        "left_excluded": sum(1 for r in recs if r.side == "L" and r.excluded_reason),
        "left_other_modes": sum(1 for r in recs if r.side == "L" and not r.excluded_reason and not eligible_left(r)),
        "left_unmatched": sum(1 for r in recs if eligible_left(r) and r.id not in in_live),
        "to_record": sum(1 for r in recs if r.side == "L" and not r.excluded_reason and r.id not in in_live
                         and not eligible_left(r) and (r.mode or "").lower() in rec_modes),
        "right_unmatched": sum(1 for r in recs if r.side == "R" and r.id not in in_live),
        "right_unmatched_amount": str(sum((r.amount for r in recs if r.side == "R" and r.id not in in_live), Decimal(0))),
        "proposed": {"high": 0, "medium": 0, "low": 0},
        "accepted": 0,
        "rejected": 0,
        "exported": 0,
        "recorded": 0,
        "accepted_amount": "0",
    }
    acc_amt = Decimal(0)
    for m in matches:
        if m.status == "proposed":
            stats["proposed"][m.confidence] += 1
        elif m.status == "accepted":
            stats["accepted"] += 1
            side = "L" if m.kind == "recorded" else "R"
            acc_amt += sum((i.record.amount for i in m.items if i.side == side), Decimal(0))
            if m.kind == "recorded":
                stats["recorded"] += 1
            if m.export_batch_id or m.posted_at:
                stats["exported"] += 1
        else:
            stats["rejected"] += 1
    stats["accepted_amount"] = str(acc_amt)
    s.stats = {**(s.stats or {}), **stats}
    return s.stats


def lock_is_held_by_other(s: RecoSession, user_id: int, minutes: int = 30) -> bool:
    if not s.locked_by or s.locked_by == user_id or not s.locked_at:
        return False
    return (datetime.now(timezone.utc) - s.locked_at).total_seconds() < minutes * 60
