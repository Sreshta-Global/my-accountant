"""How each Rule 37 and blocked-credit (17(5)) exception is treated, line by line or in bulk, and what reaches the annual working.

A line's own choice is kept on the finding (data["treat"]) and carried to the next run of the checks, like the reviewed tick. A bulk
choice made "for every run" is a company rule kept in orgs.zoho_calls["check_rules"] (no migration while PR #11 holds 0031): it
treats every matching line, in this run and later ones, unless the line has a choice of its own. Lines 8 and 9 of the annual ITC
statement (and GSTR-9 7A / 7E with them) take only what is disallowed or reversed after these choices.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditFinding, AuditRun, Org

KEY = "check_rules"
CHECKS = ("rule37", "blocked")
STATUSES = {
    "blocked": {"disallow": "Disallow (blocked)", "allowed": "Allowed: not blocked", "partly": "Partly allowed"},
    "rule37": {"reverse": "Reverse", "not_applicable": "Not applicable", "reversed_already": "Reversed already in 3B", "partly": "Reverse in part"},
}
DEFAULT = {"blocked": "disallow", "rule37": "reverse"}
NEEDS_REASON = {"allowed", "not_applicable", "partly", "reversed_already"}
MATCH = ("account", "vendor", "hsn")


def _fy(iso: str) -> str:
    y, m = int(iso[:4]), int(iso[5:7])
    y = y if m >= 4 else y - 1
    return f"{y}-{str(y + 1)[2:]}"


def check_treat(check: str, status: str, amount: float | None, reason: str, month: str | None, tax: float | None = None) -> dict:
    """Validated treatment, or ValueError."""
    if check not in STATUSES or status not in STATUSES[check]:
        raise ValueError("Pick one of the treatments shown")
    reason = (reason or "").strip()
    if status in NEEDS_REASON and not reason and status != "reversed_already":
        raise ValueError("Say why")
    out: dict = {"status": status, "reason": reason[:500]}
    if status == "partly":
        if amount is None or amount < 0 or (tax is not None and amount > tax + 0.5):
            raise ValueError("Give the ITC to disallow / reverse: between nil and the line's ITC")
        out["amount"] = round(float(amount), 2)
    if status == "reversed_already":
        if not month or len(month) != 7 or month[4] != "-":
            raise ValueError("Give the GSTR-3B month the credit was reversed in")
        out["month"] = month
    return out


def effective(check: str, tax: float, treat: dict | None, fy: str) -> float:
    """The ITC that counts as disallowed (17(5)) or reversed (Rule 37) in the year's working."""
    st = (treat or {}).get("status") or DEFAULT[check]
    if st in ("disallow", "reverse"):
        return round(tax, 2)
    if st == "partly":
        return round(float(treat.get("amount") or 0), 2)
    if st == "reversed_already":  # still this year's reversal if it was reversed in one of this year's returns
        return round(tax, 2) if treat.get("month") and _fy(treat["month"] + "-01") == fy else 0.0
    return 0.0


# ---- company rules ---------------------------------------------------------------------------------------------------
def rules(org: Org | None) -> list[dict]:
    return list(((org.zoho_calls or {}) if org else {}).get(KEY) or [])


def add_rule(db: Session, org: Org, rule: dict) -> dict:
    db.refresh(org, ["zoho_calls"])
    calls = dict(org.zoho_calls or {})
    have = [r for r in calls.get(KEY) or [] if not (r["check"] == rule["check"] and r["match"] == rule["match"]
                                                    and r["value"].lower() == rule["value"].lower())]
    rule = {"id": uuid.uuid4().hex[:10], **rule}
    calls[KEY] = have + [rule]
    org.zoho_calls = calls
    db.flush()
    return rule


def drop_rule(db: Session, org: Org, rid: str) -> dict | None:
    db.refresh(org, ["zoho_calls"])
    calls = dict(org.zoho_calls or {})
    have = calls.get(KEY) or []
    gone = next((r for r in have if r["id"] == rid), None)
    calls[KEY] = [r for r in have if r["id"] != rid]
    org.zoho_calls = calls
    db.flush()
    return gone


def attrs(data: dict) -> dict:
    """What a rule can match on: ledger (account), vendor (GSTIN or name) and HSN/SAC."""
    return {"account": str(data.get("account") or "").strip().lower(), "gstin": str(data.get("gstin") or "").strip().upper(),
            "party": str(data.get("party") or "").strip().lower(), "hsn": str(data.get("hsn") or "").strip()}


def rule_for(rs: list[dict], check: str, a: dict) -> dict | None:
    for r in rs:
        if r.get("check") != check:
            continue
        v = str(r.get("value") or "").strip()
        if r["match"] == "account" and a["account"] and a["account"] == v.lower():
            return r
        if r["match"] == "vendor" and ((a["gstin"] and a["gstin"] == v.upper()) or (a["party"] and a["party"] == v.lower())):
            return r
        if r["match"] == "hsn" and a["hsn"] and a["hsn"].startswith(v):
            return r
    return None


def treat_of(f_data: dict, check: str, rs: list[dict]) -> tuple[dict | None, dict | None]:
    """(the treatment in force, the company rule it comes from if any). A line's own choice wins over a rule."""
    own = f_data.get("treat")
    if own:
        return own, None
    r = rule_for(rs, check, attrs(f_data))
    if r:
        return {k: r[k] for k in ("status", "reason", "amount", "month") if r.get(k) is not None}, r
    return None, None


def matches(data: dict, match: str, value: str) -> bool:
    return rule_for([{"check": "x", "match": match, "value": value}], "x", attrs(data)) is not None


# ---- the latest run's choices, for the annual working ---------------------------------------------------------------------
def latest_run(db: Session, org_id: int, fy: str, gstin: str) -> AuditRun | None:
    from app.audit import gst

    y = int(fy[:4])
    start, end = date(y, 4, 1), date(y + 1, 3, 31)
    for r in db.scalars(select(AuditRun).where(AuditRun.org_id == org_id, AuditRun.area == "gst", AuditRun.status.in_(("ready", "partial")),
                                               AuditRun.period_from <= end, AuditRun.period_to >= start).order_by(AuditRun.id.desc())):
        if gst.run_reg(db, r) in (gstin.upper(), "*"):
            return r
    return None


def choices(db: Session, org_id: int, fy: str, gstin: str) -> dict[tuple[str, str], dict]:
    """(check, key) -> the line's own treatment, from the latest checks run covering the year."""
    run = latest_run(db, org_id, fy, gstin)
    if run is None:
        return {}
    out = {}
    for f in db.scalars(select(AuditFinding).where(AuditFinding.run_id == run.id, AuditFinding.check.in_(CHECKS))):
        if (f.data or {}).get("treat"):
            out[(f.check, f.key)] = f.data["treat"]
    return out


def patch(db: Session, org: Org, fy: str, gstin: str, annual: dict) -> dict | None:
    """Lines 8 and 9 of the annual ITC statement after the treatments: from the run's line items (runs before this kept none)."""
    items = annual.get("items") or {}
    if not items:
        return None
    ch, rs = choices(db, org.id, fy, gstin), rules(org)
    out = {}
    for no, check, label in (("8", "blocked", "blocked credit"), ("9", "rule37", "Rule 37")):
        tot = {"cgst": 0.0, "sgst": 0.0, "igst": 0.0}
        treated = 0
        for it in items.get(no) or []:
            t = ch.get((check, it["key"]))
            if t is None:
                t, _ = treat_of(it, check, rs)
            tax = float(it.get("tax") or 0)
            eff = effective(check, tax, t, fy)
            if t:
                treated += 1
            k = eff / tax if tax else 0.0
            for h in tot:
                tot[h] = round(tot[h] + float(it.get(h) or 0) * k, 2)
        src = (annual.get("sources") or {}).get(no, "")
        if treated:
            src = f"{src}. {treated} line{'s' if treated != 1 else ''} treated under Checks (allowed, not applicable or in part)"
        out[no] = (tot, src)
    return out


def stamp(user_name: str) -> dict:
    return {"by": user_name, "at": datetime.now(timezone.utc).isoformat()}
