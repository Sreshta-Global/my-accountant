"""Banking session workflow: read the statement and open items, match with the reco engine, suggest mappings."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.banking.narration import party_key, read_narration
from app.banking.suggest import history_from, suggest
from app.core.storage import storage
from app.ingest.parser import parse_file
from app.models import BankLine, BankMatch, BankOpenItem, BankRule, BankSession, LedgerAccount, SourceProfile, Upload
from app.reco.engine import Engine, Rec

LOCK_MINUTES = 30


def _parse(db: Session, upload_id: int, profile_id: int):
    up, prof = db.get(Upload, upload_id), db.get(SourceProfile, profile_id)
    if up is None or prof is None:
        raise ValueError("Upload or layout not found")
    return parse_file(storage.path(up.storage_key), prof.config)


def load(db: Session, s: BankSession, progress=lambda p, m: None) -> dict:
    db.execute(delete(BankMatch).where(BankMatch.session_id == s.id))
    db.execute(delete(BankLine).where(BankLine.session_id == s.id))
    db.execute(delete(BankOpenItem).where(BankOpenItem.session_id == s.id))
    if s.source == "zoho":
        from app.zoho import connection, sync

        return sync.load_bank_session(db, s, connection.client_for(db, s.org_id), progress)
    progress(10, "Reading the statement")
    lines = []
    for r in _parse(db, s.statement_upload_id, s.statement_profile_id):
        n = read_narration(" ".join(filter(None, [r.description, r.counterparty])))
        lines.append(BankLine(
            firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, row_no=r.row_no, date=r.date, amount=r.amount,
            direction="CR" if r.amount > 0 else "DR", narration=r.description or r.counterparty, reference=r.reference,
            balance=r.balance, channel=n.channel, party=n.party, party_ref=n.party_ref or r.payment_ref,
        ))
    items = []
    for kind, up, prof in (("INV", s.invoices_upload_id, s.invoices_profile_id), ("BILL", s.bills_upload_id, s.bills_profile_id)):
        if up and prof:
            progress(25, f"Reading open {'invoices' if kind == 'INV' else 'bills'}")
            for r in _parse(db, up, prof):
                if r.amount > 0:
                    items.append(BankOpenItem(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind=kind, row_no=r.row_no,
                                              date=r.date, number=r.reference, party=r.counterparty, amount=r.amount, total=r.invoice_total))
    db.add_all(lines + items)
    db.flush()
    return {"lines": len(lines), "credits": sum(1 for l in lines if l.direction == "CR"), "debits": sum(1 for l in lines if l.direction == "DR"),
            "open_invoices": sum(1 for i in items if i.kind == "INV"), "open_bills": sum(1 for i in items if i.kind == "BILL")}


def match(db: Session, s: BankSession, progress=lambda p, m: None) -> dict:
    """Credits against open invoices and debits against open bills, with the Phase 1 engine."""
    lines = db.scalars(select(BankLine).where(BankLine.session_id == s.id)).all()
    items = db.scalars(select(BankOpenItem).where(BankOpenItem.session_id == s.id)).all()
    engine = Engine(s.rules)
    out = {}
    for kind, direction in (("INV", "CR"), ("BILL", "DR")):
        lefts = [Rec(i.id, i.date, i.amount, i.party, i.number) for i in items if i.kind == kind]
        rights = [Rec(l.id, l.date, abs(l.amount), l.party, l.reference or l.party_ref, l.narration)
                  for l in lines if l.direction == direction and l.status == "open"]
        if not lefts or not rights:
            out[kind] = 0
            continue
        progress(50 if kind == "INV" else 65, f"Matching {'credits to invoices' if kind == 'INV' else 'debits to bills'}")
        res = engine.run(lefts, rights)
        for m in res.matches:
            db.add(BankMatch(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind=kind, pass_name=m.pass_name,
                             score=m.score, confidence=m.confidence, reason=m.reason, difference=m.difference,
                             line_ids=m.right_ids, item_ids=m.left_ids))
        out[kind] = len(res.matches)
    # receipts short of an open invoice by the TDS the customer deducted
    db.flush()
    used_lines = matched_line_ids(db, s.id)
    used_items = {i for m in db.scalars(select(BankMatch).where(BankMatch.session_id == s.id, BankMatch.status != "rejected")) for i in m.item_ids}
    free_lines = [l for l in lines if l.direction == "CR" and l.status == "open" and l.id not in used_lines]
    free_items = [i for i in items if i.kind == "INV" and i.id not in used_items]
    tds = tds_matches(free_lines, free_items)
    for l, i, diff, why, named in tds:
        db.add(BankMatch(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind="INV", pass_name="tds", score=84 if named else 74,
                         confidence="medium", reason=why, difference=diff, line_ids=[l.id], item_ids=[i.id]))
    out["TDS"] = len(tds)
    db.flush()
    return out


TDS_RATES = (Decimal("0.01"), Decimal("0.02"), Decimal("0.05"), Decimal("0.10"))  # 194C, 194J/194C, 194H/194-I, 194J/194-I
GST_RATES = (Decimal(0), Decimal("0.05"), Decimal("0.12"), Decimal("0.18"), Decimal("0.28"))


def tds_share(diff: Decimal, total: Decimal) -> tuple[Decimal, Decimal] | None:
    """(TDS rate, GST rate) when diff is that TDS on the invoice's value before GST (or on its whole value), within ₹2."""
    if total <= 0 or diff <= 0:
        return None
    for r in TDS_RATES:
        for g in GST_RATES:
            if abs(total / (1 + g) * r - diff) <= Decimal(2):
                return r, g
    return None


def tds_matches(lines: list, items: list) -> list[tuple]:
    """Open receipts that pay an open invoice less TDS: [(line, invoice, TDS amount, reason, same party?)].
    Proposed only when exactly one invoice fits, or one of the fitting invoices is the same party as the receipt."""
    from rapidfuzz import fuzz

    out, taken = [], set()
    for l in sorted(lines, key=lambda x: (x.date or datetime.min.date(), x.id)):
        amt = abs(l.amount)
        fits = []
        for i in items:
            if i.id in taken or (l.date and i.date and i.date > l.date):
                continue
            hit = tds_share(i.amount - amt, i.total if i.total and i.total >= i.amount else i.amount)
            if hit:
                fits.append((i, hit))
        if not fits:
            continue
        named = [f for f in fits if l.party and f[0].party and fuzz.token_set_ratio(l.party.upper(), f[0].party.upper()) >= 80]
        if len(named) == 1:
            pick = named[0]
        elif len(fits) == 1:
            pick = fits[0]
        else:
            continue
        i, (r, g) = pick
        diff = i.amount - amt
        base = "its value before GST" if g else "its value"
        out.append((l, i, diff, f"Short by {diff} = {r * 100:.0f}% TDS on {base}: customer deducted TDS (recorded as tax deducted on the payment)",
                    pick in named))
        taken.add(i.id)
    return out


def suggest_all(db: Session, s: BankSession, only_ids: set[int] | None = None) -> int:
    """(Re)compute suggestions for open lines that no live match explains."""
    from app.banking import history as zh
    from app.models import Org

    lines = db.scalars(select(BankLine).where(BankLine.session_id == s.id, BankLine.status == "open")).all()
    in_match = matched_line_ids(db, s.id)
    rules = db.scalars(select(BankRule).where(BankRule.client_id == s.client_id, BankRule.org_id == s.org_id, BankRule.is_active)).all()
    accounts = db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == s.org_id)).all()
    past = db.scalars(
        select(BankLine).join(BankSession, BankSession.id == BankLine.session_id)
        .where(BankSession.org_id == s.org_id, BankLine.status.in_(("approved", "exported", "posted")), BankLine.category.is_not(None))
    ).all()
    history = history_from(past)
    org = db.get(Org, s.org_id)
    zindex = zh.load_index(db, s.org_id, accounts)
    salary_ids = zh.salary_account_ids(db, org, accounts)
    n = 0
    salaried: dict[tuple, list[BankLine]] = defaultdict(list)
    # pairs are looked for among every line of the session, so a deposit stays flagged after its withdrawal was posted
    every = db.scalars(select(BankLine).where(BankLine.session_id == s.id, BankLine.status != "skipped")).all()
    pairs = own_transfers([l for l in every if l.id not in in_match], db, s.org_id, accounts)
    for l in lines:
        if l.id in in_match or (only_ids is not None and l.id not in only_ids):
            continue
        if l.id in pairs:
            sg, fill = pairs[l.id]
            l.suggestion = sg.as_dict()
            if fill and not l.category:
                l.category, l.account_id = sg.category, sg.account_id
            n += 1
            continue
        sg = suggest(l, rules=rules, history=history, accounts=accounts, zindex=zindex if zindex.size else None, salary_ids=salary_ids)
        l.suggestion = sg.as_dict() if sg else None
        # Fill the mapping from the suggestion unless the user already chose something.
        if sg and not l.category:
            l.category, l.account_id, l.contact = sg.category, sg.account_id, sg.contact
        if sg and sg.salary and l.date:
            salaried[(sg.key or party_key(l.party) or l.narration, l.date.year, l.date.month)].append(l)
        n += 1
    # two salary payments to the same person in one month, both in this session: the later ones are flagged
    for group in salaried.values():
        for l in sorted(group, key=lambda x: (x.date, x.id))[1:]:
            sg = dict(l.suggestion)
            sg["flags"] = [*sg.get("flags", []), "Second salary payment to this person this month: advance or bonus?"]
            sg["score"] = min(sg["score"], 80)
            sg["confidence"] = "high" if sg["score"] >= 90 else "medium" if sg["score"] >= 70 else "low"
            l.suggestion = sg
    db.flush()
    return n


def own_transfers(lines: list, db: Session, org_id: int, accounts: list) -> dict:
    """Money moved between two of the company's own bank accounts shows as a withdrawal in one and a deposit in the other.
    The withdrawal is suggested as a transfer to the other account; the deposit is flagged to be skipped, because Zoho
    books both sides from one transfer. {line id: (Suggestion, fill the mapping?)}"""
    from app.banking.suggest import Suggestion
    from app.models import DepositAccount

    banks = {d.id: d for d in db.scalars(select(DepositAccount).where(DepositAccount.org_id == org_id))}
    ledger_of = {a.external_account_id: a for a in accounts if a.external_account_id}
    outs = [l for l in lines if l.direction == "DR" and l.bank_account_id and l.date]
    ins = [l for l in lines if l.direction == "CR" and l.bank_account_id and l.date]
    out, used = {}, set()
    for d in sorted(outs, key=lambda x: (x.date, x.id)):
        cands = [c for c in ins if c.id not in used and c.bank_account_id != d.bank_account_id and abs(c.amount) == abs(d.amount)
                 and abs((c.date - d.date).days) <= 3]
        if not cands:
            continue
        c = min(cands, key=lambda x: (abs((x.date - d.date).days), x.id))
        src, dst = banks.get(d.bank_account_id), banks.get(c.bank_account_id)
        to_ledger = ledger_of.get(dst.external_account_id) if dst else None
        from_ledger = ledger_of.get(src.external_account_id) if src else None
        if not to_ledger or not from_ledger:
            continue
        used.add(c.id)
        out[d.id] = (Suggestion("transfer_out", to_ledger.id, None, 90, "own_transfer",
                                f"Transfer to {dst.name}: the same amount arrived there on {c.date:%d %b %Y}"), True)
        out[c.id] = (Suggestion("transfer_in", from_ledger.id, None, 60, "own_transfer",
                                f"Other side of the transfer from {src.name} on {d.date:%d %b %Y}",
                                flags=[f"Skip this line: posting the {src.name} line as a transfer creates this side in Zoho, then match the two in Zoho Banking"]), False)
    return out


def matched_line_ids(db: Session, sid: int) -> set[int]:
    ids: set[int] = set()
    for m in db.scalars(select(BankMatch).where(BankMatch.session_id == sid, BankMatch.status != "rejected")):
        ids.update(m.line_ids)
    return ids


def refresh_stats(db: Session, s: BankSession) -> dict:
    lines = db.scalars(select(BankLine).where(BankLine.session_id == s.id)).all()
    matches = db.scalars(select(BankMatch).where(BankMatch.session_id == s.id)).all()
    in_match = {i for m in matches if m.status != "rejected" for i in m.line_ids}
    free = [l for l in lines if l.id not in in_match]
    st = {
        "lines": len(lines),
        "matches_proposed": sum(1 for m in matches if m.status == "proposed"),
        "matches_accepted": sum(1 for m in matches if m.status in ("accepted", "posted")),
        "to_map": sum(1 for l in free if l.status == "open"),
        "approved": sum(1 for l in free if l.status == "approved"),
        "skipped": sum(1 for l in free if l.status == "skipped"),
        "exported": sum(1 for l in free if l.status == "exported") + sum(1 for m in matches if m.export_id),
        "posted": sum(1 for l in free if l.status == "posted") + sum(1 for m in matches if m.status == "posted"),
        "high_suggestions": sum(1 for l in free if l.status == "open" and (l.suggestion or {}).get("score", 0) >= 90 and l.account_id),
        "credits": str(sum((l.amount for l in lines if l.amount > 0), Decimal(0))),
        "debits": str(sum((-l.amount for l in lines if l.amount < 0), Decimal(0))),
    }
    s.stats = {**(s.stats or {}), **st}
    return st


def lock_is_held_by_other(s: BankSession, user_id: int) -> bool:
    if not s.locked_by or s.locked_by == user_id or not s.locked_at:
        return False
    return (datetime.now(timezone.utc) - s.locked_at).total_seconds() < LOCK_MINUTES * 60
