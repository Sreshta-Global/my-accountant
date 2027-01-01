"""The month's salary entry: one journal, for Tally or Zoho Books, made once."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LedgerAccount, Org, PayMonth, ZohoPost
from app.payroll import engine as g
from app.tally.eco_post import TItem
from app.zoho.post import Item

ENTITY = "pay_month"
# role: (what it is, side, the name looked for when none was chosen, words that rule a name out)
ROLES = {"salaries": ("Salaries", "Dr", r"^salar|salar(y|ies).*(expense|staff|employee)|^staff salar", r"payable|advance|outstanding"),
         "pf_exp": ("Company's PF, insurance and charges", "Dr", r"(employer|company|contribution).*\b(e?pf|provident)|\b(e?pf|provident).*(employer|contribution|expense)", r"payable|employee"),
         "esi_exp": ("Company's ESI", "Dr", r"(employer|company|contribution).*\besi|\besi.*(employer|contribution|expense)", r"payable|employee"),
         "lwf_exp": ("Company's welfare fund", "Dr", r"welfare fund", r"payable"),
         "pf_pay": ("PF payable", "Cr", r"\b(e?pf|provident fund)\b.*payable", None), "esi_pay": ("ESI payable", "Cr", r"\besic?\b.*payable", None),
         "pt_pay": ("Professional tax payable", "Cr", r"(prof(essional|ession)?\.? ?tax|\bpt\b).*payable", None), "lwf_pay": ("Welfare fund payable", "Cr", r"(welfare fund|lwf).*payable", None),
         "tds_pay": ("TDS on salary payable", "Cr", r"tds.*salar", None), "loans": ("Staff loans", "Cr", r"(staff|employee|salary).*(loan|advance)|(loan|advance).*(staff|employee)", None),
         "net_pay": ("Salaries payable", "Cr", r"salar(y|ies).*(payable|outstanding)", None)}


def amounts(t: dict) -> dict[str, int]:
    pt = sum(v["pt"] for v in t["states"].values())
    return {"salaries": t["gross"], "pf_exp": t["pf"] + t["insurance"] + t["charges"], "esi_exp": t["esi_co"], "lwf_exp": t["lwf_co"], "pf_pay": t["pf_all"], "esi_pay": t["esi_all"],
            "pt_pay": pt, "lwf_pay": t["lwf"] + t["lwf_co"], "tds_pay": t["tds"], "loans": t["loan"], "net_pay": t["net"]}


def ledgers(db: Session, org: Org | None, chosen: dict) -> tuple[list[str], dict[str, str | None], dict[str, LedgerAccount]]:
    """(names to choose from, the ledger of each role, by name). A name chosen before that is gone now is dropped."""
    if org is None:
        return [], {r: None for r in ROLES}, {}
    acc = {a.name: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id, LedgerAccount.is_active).order_by(LedgerAccount.name))}
    got = {}
    for r, (_, _, rx, no) in ROLES.items():
        pick = chosen.get(r)
        got[r] = pick if pick in acc else next((n for n in acc if re.search(rx, n, re.I) and not (no and re.search(no, n, re.I))), None)
    return list(acc), got, acc


def lines(t: dict, names: dict[str, str | None]) -> list[tuple[str, int, int]]:
    a = amounts(t)
    return [(names.get(r) or f"{ROLES[r][0]} (ledger not chosen)", a[r] if ROLES[r][1] == "Dr" else 0, a[r] if ROLES[r][1] == "Cr" else 0) for r in ROLES if a[r]]


def posted(db: Session, m: PayMonth) -> ZohoPost | None:
    return db.scalar(select(ZohoPost).where(ZohoPost.entity_type == ENTITY, ZohoPost.entity_id == m.id, ZohoPost.status.in_(("posting", "posted"))).limit(1))


def _common(db: Session, org: Org, m: PayMonth, chosen: dict) -> tuple[dict, dict, dict, str | None]:
    _, names, acc = ledgers(db, org, chosen)
    a = {r: v for r, v in amounts(m.totals).items() if v}
    if any(v < 0 for v in a.values()):
        return a, names, acc, "An amount in the entry is below zero"
    miss = [ROLES[r][0] for r in a if not names.get(r)]
    if miss:
        return a, names, acc, "Choose the ledger for " + ", ".join(miss)
    old = [names[r] for r in a if not acc[names[r]].external_account_id]
    if old:
        return a, names, acc, f"“{old[0]}” was not read from the books. Run the sync first"
    return a, names, acc, None


def _label(m: PayMonth) -> str:
    return f"Salary for {m.month:%B %Y}"


def tally_item(db: Session, org: Org, m: PayMonth, chosen: dict) -> TItem:
    a, names, _, problem = _common(db, org, m, chosen)
    last = g.ends(m.month)[1]
    it = TItem(f"pay:{m.id}", ENTITY, m.id, "salary", _label(m), Decimal(m.totals["gross"]), "salary", last, (org.tally_settings or {}).get("journal_type") or "Journal")
    it.narration = _label(m)
    p = posted(db, m)
    if p:
        it.done = {"status": p.status, "where": "Tally" if p.action.startswith("tally") else "Zoho", "id": p.zoho_id, "how": (p.request or {}).get("how"), "at": p.created_at.isoformat()}
    else:
        bad = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == ENTITY, ZohoPost.entity_id == m.id, ZohoPost.action == it.log_action).order_by(ZohoPost.id.desc()).limit(1))
        it.last_error = bad.error if bad else None
    it.problem = "This company is not linked to a Tally company (Connect › Tally)" if not org.tally_company else problem
    if not it.problem:
        it.entries = [{"ledger": names[r], "amount": Decimal(v if ROLES[r][1] == "Dr" else -v)} for r, v in a.items()]
    return it


def zoho_item(db: Session, org: Org, m: PayMonth, chosen: dict) -> Item:
    a, names, acc, problem = _common(db, org, m, chosen)
    it = Item(f"pay:{m.id}", ENTITY, m.id, "salary", _label(m), Decimal(m.totals["gross"]))
    p = posted(db, m)
    if p:
        it.done = {"status": p.status, "zoho_id": p.zoho_id, "at": p.created_at.isoformat()}
    else:
        bad = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == ENTITY, ZohoPost.entity_id == m.id, ZohoPost.action == "salary").order_by(ZohoPost.id.desc()).limit(1))
        it.last_error = bad.error if bad else None
    it.problem = problem
    it.path = "/journals"
    if not problem:
        last: date = g.ends(m.month)[1]
        it.body = {"journal_date": last.isoformat(), "reference_number": f"PAY-{m.month:%Y-%m}", "notes": _label(m),
                   "line_items": [{"account_id": acc[names[r]].external_account_id, "debit_or_credit": "debit" if ROLES[r][1] == "Dr" else "credit", "amount": float(v), "description": ROLES[r][0]}
                                  for r, v in a.items()]}
    return it
