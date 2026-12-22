"""Joining a set's trial balances, the company's ledger mappings and the adjustments, and reading from Zoho."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.fs import tb as tbmod
from app.fs.build import build
from app.fs.catalog import SUBS, format_of, subs_for
from app.fs.suggest import suggest
from app.models import Client, FsAdjustment, FsMapping, FsSet, FsTrialBalance, LedgerAccount, Org

Z = Decimal(0)
REFINE = {"ppe_gross", "int_gross"}  # "Others" asset classes, which a more specific class may replace


def prior_period(f: date, t: date) -> tuple[date, date]:
    """The same period a year earlier (29 Feb safe)."""
    def back(d: date) -> date:
        try:
            return d.replace(year=d.year - 1)
        except ValueError:
            return d.replace(year=d.year - 1, day=28)
    pf, pt = back(f), back(t)
    if t.month == 3 and t.day == 31:
        pt = date(t.year - 1, 3, 31)
    return pf, pt


def active_tb(db: Session, s: FsSet, which: str) -> FsTrialBalance | None:
    return db.scalar(select(FsTrialBalance).where(FsTrialBalance.set_id == s.id, FsTrialBalance.which == which,
                                                  FsTrialBalance.status == "active").order_by(FsTrialBalance.id.desc()))


def pending_tb(db: Session, s: FsSet, which: str) -> FsTrialBalance | None:
    return db.scalar(select(FsTrialBalance).where(FsTrialBalance.set_id == s.id, FsTrialBalance.which == which,
                                                  FsTrialBalance.status == "pending").order_by(FsTrialBalance.id.desc()))


def mappings(db: Session, org_id: int) -> dict[str, FsMapping]:
    return {m.name_key: m for m in db.scalars(select(FsMapping).where(FsMapping.org_id == org_id))}


def firm_memory(db: Session, firm_id: int, org_id: int) -> dict[str, str]:
    """Ledger name -> the sub-schedule other companies of the firm mapped it to most often."""
    c: dict[str, Counter] = {}
    for m in db.scalars(select(FsMapping).where(FsMapping.firm_id == firm_id, FsMapping.org_id != org_id)):
        c.setdefault(m.name_key, Counter())[m.sub] += 1
    return {k: v.most_common(1)[0][0] for k, v in c.items()}


def coa(db: Session, org_id: int) -> dict[str, LedgerAccount]:
    return {tbmod.name_key(a.name): a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org_id))}


def ledgers(db: Session, s: FsSet, fmt: str, entity_type: str | None) -> list[dict]:
    """Every ledger in this year's or last year's trial balance or in an adjustment, with its mapping (or a suggestion)."""
    cur, pri = active_tb(db, s, "cur"), active_tb(db, s, "pri")
    maps = mappings(db, s.org_id)
    chart = coa(db, s.org_id)
    memory = firm_memory(db, s.firm_id, s.org_id)
    out: dict[str, dict] = {}

    def get(row_name, row=None):
        k = tbmod.name_key(row_name)
        if k not in out:
            a = chart.get(k)
            out[k] = {"key": k, "name": row_name.strip(), "code": (row or {}).get("code") or (a.code if a else None),
                      "type": (a.account_type if a else None) or (row or {}).get("type"), "group": (row or {}).get("group"),
                      "zoho_id": (row or {}).get("zoho_id") or (a.external_account_id if a else None),
                      "in_coa": (a is not None) if chart else None,
                      "tb": Z, "adj": Z, "cur": Z, "pri": Z, "tb_debit": Z, "tb_credit": Z, "pri_debit": Z, "pri_credit": Z,
                      "open": None, "pri_open": None}
        elif row:
            o = out[k]
            o["type"] = o["type"] or row.get("type")
            o["group"] = o["group"] or row.get("group")
            o["zoho_id"] = o["zoho_id"] or row.get("zoho_id")
            o["code"] = o["code"] or row.get("code")
        return out[k]

    for r in (cur.rows if cur else []):
        o = get(r["name"], r)
        o["tb_debit"] += Decimal(r["debit"])
        o["tb_credit"] += Decimal(r["credit"])
        o["tb"] += Decimal(r["debit"]) - Decimal(r["credit"])
        if r.get("opening") is not None:
            o["open"] = (o["open"] or Z) + Decimal(r["opening"])
    for r in (pri.rows if pri else []):
        o = get(r["name"], r)
        o["pri_debit"] += Decimal(r["debit"])
        o["pri_credit"] += Decimal(r["credit"])
        o["pri"] += Decimal(r["debit"]) - Decimal(r["credit"])
        if r.get("opening") is not None:
            o["pri_open"] = (o["pri_open"] or Z) + Decimal(r["opening"])
    for a in adjustments(db, s):
        for ln in a.lines:
            o = get(ln["name"])
            o["adj"] += Decimal(str(ln.get("debit") or 0)) - Decimal(str(ln.get("credit") or 0))
    allowed = set(subs_for(fmt))
    for o in out.values():
        o["cur"] = o["tb"] + o["adj"]
        m = maps.get(o["key"])
        o["sub"] = m.sub if m else None
        o["mapped"] = m is not None
        o["sub_allowed"] = (m.sub in allowed) if m else None
        o["suggestion"] = None if m else suggest(o["name"], o["type"], o["group"], fmt, entity_type, memory)
        if m and m.sub in REFINE:  # mapped before asset classes existed: suggest the class
            sg = suggest(o["name"], o["type"], o["group"], fmt, entity_type, memory)
            if sg and sg["sub"] != m.sub and SUBS.get(sg["sub"], ("",))[0] == SUBS[m.sub][0]:
                o["suggestion"] = {**sg, "why": f"asset class: {sg['why']}"}
    return sorted(out.values(), key=lambda o: (o["code"] or "~", o["name"].lower()))


def adjustments(db: Session, s: FsSet) -> list[FsAdjustment]:
    return list(db.scalars(select(FsAdjustment).where(FsAdjustment.set_id == s.id).order_by(FsAdjustment.entry_no)))


def compute(db: Session, s: FsSet) -> tuple[dict, list[dict]]:
    client = db.get(Client, s.client_id)
    fmt = format_of(client.entity_type)
    lgs = ledgers(db, s, fmt, client.entity_type)
    has_prior = active_tb(db, s, "pri") is not None
    result = build(fmt, client.entity_type, lgs, s.settings or {}, has_prior=has_prior,
                   partners=(client.fs_profile or {}).get("signatories"))
    _far_split(db, s, result)
    return result, lgs


def _far_split(db: Session, s: FsSet, result: dict) -> None:
    """Depreciation class by class in the fixed asset schedule, from the register, where it agrees with the books."""
    from app.fa import service as fa
    from app.models import FaAsset

    if not result.get("ppe") or not db.scalar(select(FaAsset.id).where(FaAsset.org_id == s.org_id).limit(1)):
        return
    reg = fa.register_for_set(db, s)
    split = fa.ppe_split(reg, result["ppe"])
    off = False
    for head, p in result["ppe"].items():
        if head in split:
            p["dep_classes"] = split[head]
        elif any(c["head"] == head for c in reg["cur"]["classes"]):
            off = True
    if off:
        result["warnings"].append("The fixed asset register's accumulated depreciation doesn't agree with the books, so "
                                  "the fixed asset schedule shows depreciation in total only. See Fixed assets › "
                                  "Differences with the books.")


# ---- checks shown in the pop-up before a trial balance is kept ----------------------------------------
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def dates_in(text: str) -> list[date]:
    out = []
    for d, m, y in re.findall(r"\b(\d{1,2})[/\-. ](\d{1,2})[/\-. ](\d{4})\b", text or ""):
        try:
            out.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    for d, m, y in re.findall(r"\b(\d{1,2})[\- ]([A-Za-z]{3})[A-Za-z]*[\-, ]+(\d{4})\b", text or ""):
        if m.lower()[:3] in MONTHS:
            try:
                out.append(date(int(y), MONTHS[m.lower()[:3]], int(d)))
            except ValueError:
                pass
    return out


def tb_issues(db: Session, s: FsSet, which: str, rows: list[dict], totals: dict, warnings: list[str], period_text: str | None,
              want_to: date) -> list[dict]:
    issues = [{"kind": "warning", "text": w} for w in warnings]
    diff = Decimal(totals["difference"])
    if diff != 0:
        issues.append({"kind": "unbalanced", "text": f"Debits ({Decimal(totals['debit']):,.2f}) and credits "
                       f"({Decimal(totals['credit']):,.2f}) differ by {diff:,.2f}. The Balance Sheet will not tally until "
                       "this is sorted out in Zoho."})
    found = dates_in(period_text or "")
    if found and want_to not in found:
        issues.append({"kind": "period", "text": f"The file mentions {', '.join(d.strftime('%d-%b-%Y') for d in found[:3])}, "
                       f"but {'this' if which == 'cur' else 'last'} year ends on {want_to:%d-%b-%Y}. Check it is the right trial balance."})
    chart = coa(db, s.org_id)
    if chart:
        unknown = [r["name"] for r in rows if tbmod.name_key(r["name"]) not in chart]
        if unknown:
            issues.append({"kind": "not_in_coa", "text": f"{len(unknown)} ledger{'s are' if len(unknown) != 1 else ' is'} not in the "
                           f"Chart of Accounts the app has for this org: {', '.join(unknown[:8])}{'…' if len(unknown) > 8 else ''}. "
                           "Sync from Zoho (Admin › Zoho Books) or upload the Chart of Accounts again if the names changed."})
    old = active_tb(db, s, which)
    if old:
        issues.append({"kind": "replace", "text": f"This replaces the {'current' if which == 'cur' else 'previous'} year's trial "
                       f"balance loaded on {old.created_at:%d-%b-%Y} ({old.source}, {len(old.rows)} ledgers)."})
    return issues


# ---- Zoho -----------------------------------------------------------------------------------------
def pull_zoho(db: Session, org: Org, f: date, t: date) -> tuple[list[dict], list[str], dict]:
    """Zoho's Trial Balance report for the period. Raises ZohoError with a plain reason."""
    from app.zoho.client import ZohoError
    from app.zoho.connection import client_for
    from app.zoho.sync import sync_accounts

    z = client_for(db, org.id)
    try:
        sync_accounts(db, org, z)  # names, types and Zoho ids of every ledger
    except ZohoError:
        pass
    chart = coa(db, org.id)

    def report(a: date, b: date) -> dict:
        # without filter_by Zoho ignores the dates and answers as at today
        try:
            return z.get("/reports/trialbalance", filter_by="TransactionDate.CustomDate", from_date=a.isoformat(),
                         to_date=b.isoformat(), cash_based="false")
        except ZohoError as e:
            if e.status in (401, 403) or e.code in (57, 14):
                raise ZohoError("Zoho did not let this sign-in read the Trial Balance report. In Admin › Zoho Books click "
                                "Sign in again for this Zoho account and Accept, so the app may read reports; or upload Zoho's "
                                "Trial Balance export instead (Reports › Trial Balance › Export as XLSX).", e.status, e.code) from None
            if e.status == 404:
                raise ZohoError("Zoho's API did not offer the Trial Balance report for this organization. Upload Zoho's Trial "
                                "Balance export instead (Reports › Trial Balance › Export as XLSX).", e.status, e.code) from None
            raise

    # Zoho's report gives movements within the dates. Balance sheet ledgers need everything up to the year end; Zoho
    # allows at most 10 years in one report, so the span starts 9 years before this year's start.
    start = _years_back(f, 9)
    span_d, year_d = report(start, t), report(f, t)
    span, w1 = tbmod.read_report(span_d)
    year, w2 = tbmod.read_report(year_d)

    def pl(r):
        a = chart.get(tbmod.name_key(r["name"]))
        return tbmod.is_pl(r, a.account_type if a else None)

    rows, earlier = tbmod.closing_tb(span, year, pl)
    # balances at the start of the year, for the movement columns of the fixed asset schedule
    open_d = report(start, f - timedelta(days=1)) if f > start else {}
    opening, _ = tbmod.read_report(open_d) if open_d else ([], [])
    tbmod.add_opening(rows, [r for r in opening if not pl(r)])
    warnings = list(dict.fromkeys(w1 + w2))
    raw = {"calls": [{"from": start.isoformat(), "to": t.isoformat(), "for": "balance sheet ledgers (closing balances)"},
                     {"from": f.isoformat(), "to": t.isoformat(), "for": "income and expense ledgers (this year)"}],
           "earlier_years_profit_in_retained_earnings": str(earlier), "span": _trim(span_d), "year": _trim(year_d),
           "opening_call": {"from": start.isoformat(), "to": (f - timedelta(days=1)).isoformat()}}
    return rows, warnings, raw


def _years_back(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year - n)
    except ValueError:
        return d.replace(year=d.year - n, day=28)


def _trim(d, depth=0):
    """A small copy of Zoho's answer (first few items of each list) for checking field names later."""
    if depth > 6:
        return "…"
    if isinstance(d, dict):
        return {k: _trim(v, depth + 1) for k, v in list(d.items())[:40]}
    if isinstance(d, list):
        return [_trim(v, depth + 1) for v in d[:4]]
    return d


def ledger_transactions(db: Session, org: Org, zoho_account_id: str, f: date, t: date) -> list[dict]:
    from app.zoho.connection import client_for

    from app.zoho import ledger
    from app.zoho.client import ZohoError

    z = client_for(db, org.id)
    out = []
    for page in range(1, 6):  # up to 1,000 lines on screen; the rest are in Zoho
        try:
            d = z.get("/chartofaccounts/transactions", account_id=zoho_account_id, **{"date.start": f.isoformat(), "date.end": t.isoformat()},
                      page=page, per_page=200)
        except ZohoError as e:  # an empty body for some organizations: the Account Transactions report, filtered to the ledger
            if "without JSON" not in str(e):
                raise
            d = {"transactions": [ledger.as_txn(r) for r in ledger.report_rows(z.get, f, t, {str(zoho_account_id)})][:1000],
                 "page_context": {"has_more_page": False}}
        for x in d.get("transactions") or []:
            out.append({"date": x.get("transaction_date") or x.get("date"), "type": x.get("transaction_type") or x.get("type"),
                        "number": x.get("entry_number") or x.get("transaction_number") or x.get("reference_number"),
                        "reference": x.get("reference_number"), "party": x.get("payee") or x.get("contact_name") or x.get("customer_name"),
                        "description": x.get("description"), "debit": str(x.get("debit_amount") or x.get("debit") or 0),
                        "credit": str(x.get("credit_amount") or x.get("credit") or 0)})
        if not (d.get("page_context") or {}).get("has_more_page"):
            return out
    return out


def end_of_day_before(d: date) -> date:
    return d - timedelta(days=1)
