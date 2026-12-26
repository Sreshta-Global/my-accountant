"""What the TDS check needs to know about a company, kept on orgs.tds_settings:

  ledgers    {ledger name: section code, or "" for no TDS}, prepared by staff; {"confirmed": {by, at}} once a firm admin confirms it
  tds        {TDS ledger name: section family, or "any"}; left out, the ledgers are told by their names
  parties    [{"party", "rule": "exempt" | "lower", "section": code or "" for all, "rate", "from", "to", "note"}]
  payer      {"kind": company | firm | individual, "years": {fy: {"turnover": last year's, "nature": business | profession}}}
  locks      {fy: {"run_id", "by", "at"}}
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import tds_rules as tr
from app.models import Client, LedgerAccount, Org

# Account types whose ledgers can bear TDS: expenses, purchases and assets bought or built
SPEND = ("expense", "other expense", "cost of goods sold", "fixed asset", "purchase accounts", "direct expenses", "indirect expenses",
         "misc. expenses (asset)", "fixed assets")
EXPENSE = tuple(t for t in SPEND if "asset" not in t)
GOODS = ("cost of goods sold", "purchase accounts")
KINDS = {"company": "Company", "firm": "Partnership firm or LLP", "individual": "Individual or HUF (proprietorship)"}
BY_ENTITY = {"private_company": "company", "public_company": "company", "opc": "company", "llp": "firm", "partnership": "firm",
             "proprietorship": "individual"}
BY_PAN = {"C": "company", "F": "firm", "P": "individual", "H": "individual"}
AUDIT_LIMIT = {"business": 1_00_00_000, "profession": 50_00_000}  # last year's turnover above which an individual or HUF must deduct
GOODS_LIMIT = 10_00_00_000  # last year's turnover above which a buyer deducts under 194Q


def norm_type(t: str | None) -> str:
    return re.sub(r"[_\s]+", " ", t or "").strip().lower()


def settings(org: Org) -> dict:
    return dict(org.tds_settings or {})


def is_tds_ledger(name: str, group: str) -> bool:
    """A ledger holding TDS deducted from others: named for it, and not the TDS others deducted from the company."""
    low = name.lower()
    if not re.search(r"\btds\b|tax deducted at source|\b19[2-6][a-z]{0,3}\b.*payable", low):
        return False
    if re.search(r"receivable|recoverable|refund|asset|interest|penalt|late fee|expense", low):
        return False
    return "asset" not in group and "expense" not in group and "income" not in group


def suggest(name: str, group: str) -> str:
    sec = tr.guess(name)
    if not sec and group in GOODS and re.search(r"purchase|cost of goods|material|stock", name.lower()) and "return" not in name.lower():
        return "194Q"
    return sec


def ledgers(db: Session, org: Org) -> list[dict]:
    """Every ledger that can bear TDS, with the saved section, or the suggested one where none is saved."""
    saved = settings(org).get("ledgers") or {}
    out = []
    for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id).order_by(LedgerAccount.name)):
        g = norm_type(a.account_type)
        if g not in SPEND or not (a.is_active or a.name in saved):
            continue
        s = suggest(a.name, g)
        out.append({"name": a.name, "type": a.account_type or "", "suggested": s, "section": saved.get(a.name, s), "saved": a.name in saved})
    return out


def tds_ledgers(db: Session, org: Org) -> list[dict]:
    saved = settings(org).get("tds")
    out = []
    for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id).order_by(LedgerAccount.name)):
        g = norm_type(a.account_type)
        if g in SPEND or "income" in g or "bank" in g or "cash" in g:
            continue
        auto = is_tds_ledger(a.name, g)
        on = a.name in saved if saved is not None else auto
        if on or auto or re.search(r"\btds\b|tax", a.name.lower()):
            out.append({"name": a.name, "type": a.account_type or "", "on": on,
                        "family": (saved or {}).get(a.name) or tr.tds_family(a.name) or "any"})
    return out


def payer(db: Session, org: Org, fy: str) -> dict:
    """Who deducts: the kind of person the client is, and last year's turnover for the year asked."""
    st = settings(org).get("payer") or {}
    c = db.get(Client, org.client_id)
    pan = (c.pan or (c.gstin or "")[2:12] or "").upper() if c else ""
    auto = BY_ENTITY.get((c.entity_type if c else None) or "") or (BY_PAN.get(pan[3]) if tr.pan_ok(pan) else None)
    y = (st.get("years") or {}).get(fy) or {}
    return {"kind": st.get("kind") or auto, "kind_auto": auto, "turnover": y.get("turnover"), "nature": y.get("nature") or "business"}


def missing(p: dict) -> str | None:
    """What still has to be filled in before a year can be checked."""
    if not p["kind"]:
        return "Say whether the client is a company, a firm or LLP, or an individual or HUF (Who deducts)"
    if p["kind"] == "individual" and p["turnover"] is None:
        return "Enter last year's turnover (Who deducts): an individual or HUF deducts TDS only above the turnover limit"
    return None


def must_deduct(p: dict) -> bool:
    return p["kind"] != "individual" or float(p["turnover"] or 0) > AUDIT_LIMIT[p["nature"]]


def lock_of(org: Org, fy: str) -> dict | None:
    return (settings(org).get("locks") or {}).get(fy)
