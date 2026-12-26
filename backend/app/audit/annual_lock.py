"""The year's annual working (annual ITC statement, GSTR-9 and GSTR-9C, and everything they are built from) for one GSTIN.

"Finalise and lock" saves the working as it stands, so later uploads, Zoho changes or new runs no longer move a locked year. The copy is
kept on a gst_approvals row of area "annual" (totals holds the copy). While it stands, the GSTR-1 and ITC review approvals can't be
unlocked and no figure of the working can be changed; a firm admin unlocks it with a reason.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import itc_review as ir
from app.audit.recon import fy_months
from app.models import AuditFinding, GstApproval, User

AREA = "annual"
TABLES = ("r1_books", "r1_sections", "r1_3b", "3b_out", "3b_other", "itc_books", "itc_net_parts", "itc_rows", "itc_3b_only", "itc_2a",
          "itc_2a_parts")
DETAILS = ("amendments", "suppliers", "r1_invoices", "itc_ledger", "itc_setoff")


def locked(db: Session, org_id: int, fy: str, reg: str = "") -> GstApproval | None:
    return ir.approval(db, org_id, fy, AREA, reg)


def info(db: Session, a: GstApproval | None) -> dict | None:
    if a is None:
        return None
    u = db.get(User, a.approved_by)
    snap = a.totals or {}
    return {"by": u.name if u else "", "at": a.approved_at.isoformat(), "reco_id": (snap.get("reco") or {}).get("id")}


def _checks(db: Session, org_id: int, fy: str, gstin: str) -> tuple[dict | None, list[dict]]:
    """Rule 37 (reversals falling in the year) and blocked credit from the latest GST checks run covering the year."""
    from app.audit import treat
    from app.audit.excel import _falls_in
    from app.audit.gst import CHECKS
    from app.models import Org

    months = fy_months(fy)
    start, end = date.fromisoformat(months[0] + "-01"), date(int(fy[:4]) + 1, 3, 31)
    run = treat.latest_run(db, org_id, fy, gstin)
    if run is None:
        return None, []
    rs = treat.rules(db.get(Org, org_id))
    fs = list(db.scalars(select(AuditFinding).where(AuditFinding.run_id == run.id, AuditFinding.check.in_(("rule37", "blocked")))
                         .order_by(AuditFinding.id)))
    out = []
    for code, title, about, cols in CHECKS:
        if code not in ("rule37", "blocked"):
            continue
        rows = []
        for f in fs:
            if f.check != code:
                continue
            data = {**f.data, "falls_in": _falls_in(f.data)} if code == "rule37" else dict(f.data)
            if code == "rule37" and data["falls_in"] and data["falls_in"] != fy:
                continue
            if code == "blocked" and f.doc_date and not (start <= f.doc_date <= end):
                continue
            t, rule = treat.treat_of(f.data or {}, code, rs)
            st = (t or {}).get("status") or treat.DEFAULT[code]
            rows.append({**data, "treatment": treat.STATUSES[code][st] + (" (company rule)" if rule else ""),
                         "treat_reason": " ".join(x for x in [(t or {}).get("reason") or "", (t or {}).get("month") or ""] if x),
                         "treat_by": (t or {}).get("by") or "", "counted": treat.effective(code, float(f.tax or 0), t, fy),
                         "reviewed": "Yes" if f.reviewed else "", "remark": f.remark or ""})
        out.append({"code": "check_" + code, "title": title, "about": about + (" Only the bills whose 180 days ran out in the year."
                                                                              if code == "rule37" else ""),
                    "columns": [{"key": k, "label": lb, "type": t} for k, lb, t in cols] +
                               [{"key": "treatment", "label": "Treatment", "type": "text"},
                                {"key": "treat_reason", "label": "Reason", "type": "text"}, {"key": "treat_by", "label": "Decided by", "type": "text"},
                                {"key": "counted", "label": "Disallowed / reversed in the year", "type": "money"},
                                {"key": "reviewed", "label": "Reviewed", "type": "text"}, {"key": "remark", "label": "Remark", "type": "text"}],
                    "rows": rows})
    return {"id": run.id, "from": run.period_from.isoformat(), "to": run.period_to.isoformat(),
            "at": run.created_at.isoformat()}, out


def build(db: Session, org, fy: str, gstin: str) -> dict:
    """The working as it stands now."""
    from app.audit import gstr9, regs
    from app.audit.recon import annual_rows, recos_for
    from app.models import GstAnnual

    g = gstin or regs.main_gstin(db, org)
    reg = regs.key(db, org, g)
    reco = next(iter(recos_for(db, org.id, fy, g, ("ready", "partial"))), None)
    res = (reco.result or {}) if reco else {}
    annual = ir.annual_view(db, org, fy, g, res.get("annual") or {})
    missing = gstr9.gate(db, org.id, fy, reg)
    a = db.scalar(select(GstAnnual).where(GstAnnual.org_id == org.id, GstAnnual.reg == reg, GstAnnual.fy == fy))
    forms = gstr9.prepare(db, org.id, fy, a.overrides if a else None, g) if not missing else None
    lines = ir.lines_of(db, org.id, fy, reg)
    ids = {ln.set_by for ln in lines if ln.set_by}
    users = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    appr = {}
    for area in ("gstr1", "itc"):
        x = ir.approval(db, org.id, fy, area, reg)
        if x:
            u = db.get(User, x.approved_by)
            appr[area] = {"by": u.name if u else "", "at": x.approved_at.isoformat()}
    check_run, checks = _checks(db, org.id, fy, g)
    tabs = {t["code"]: t for t in res.get("tables") or []}
    dets = {d["code"]: d for d in res.get("details") or []}
    return {
        "fy": fy, "gstin": g, "built_at": datetime.now(timezone.utc).isoformat(),
        "reco": {"id": reco.id, "status": reco.status, "created_at": reco.created_at.isoformat(),
                 "source": (reco.stats or {}).get("source")} if reco else None,
        "approvals": appr, "missing": missing,
        "annual": {"rows": annual_rows(annual, reco.overrides if reco else None), "source": annual.get("source")} if reco and annual else None,
        "forms": forms,
        "months": res.get("months") or [], "coverage": res.get("coverage") or {}, "warnings": res.get("warnings") or [],
        "tables": [tabs[c] for c in TABLES if c in tabs], "details": [dets[c] for c in DETAILS if c in dets],
        "review": {"statuses": ir.STATUSES, "groups": ir.GROUPS, "lines": [ir.line_out(ln, users) for ln in lines],
                   "totals": ir.totals([ln for ln in lines if ln.seen]), "approval": appr.get("itc"), "fy": fy},
        "check_run": check_run, "checks": checks,
    }


def lock(db: Session, org, fy: str, gstin: str, user_id: int) -> GstApproval:
    from app.audit import regs

    g = gstin or regs.main_gstin(db, org)
    reg = regs.key(db, org, g)
    w = build(db, org, fy, g)
    if w["missing"]:
        raise ValueError("; ".join(w["missing"]))
    if not w["reco"]:
        raise ValueError(f"Run GST returns vs books for FY {fy} first")
    if w["reco"]["status"] != "ready":
        raise ValueError("The latest Returns vs books run did not read everything: run it again to completion before locking")
    a = GstApproval(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, reg=reg, fy=fy, area=AREA, totals=w, approved_by=user_id)
    db.add(a)
    db.flush()
    return a


def working(db: Session, org, fy: str, gstin: str) -> tuple[dict, dict | None]:
    """The locked copy if the year is locked, else the working as it stands now; with the lock's details."""
    from app.audit import regs

    g = gstin or regs.main_gstin(db, org)
    a = locked(db, org.id, fy, regs.key(db, org, g))
    if a is not None:
        return a.totals or {}, info(db, a)
    return build(db, org, fy, g), None
