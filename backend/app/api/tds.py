"""TDS check setup (Audit > Income Tax): ledger mapping, TDS ledgers, who deducts, party exceptions, limits and rates, and the year's lock.
The runs themselves go through app.api.audit (area income_tax)."""

from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.api.audit import MOD, _fy_ok, _org, _run
from app.audit import tds_rules as tr
from app.audit import tds_setup as ts
from app.audit.gst import fy_of
from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, require, require_firm_admin
from app.models import Firm, LedgerAccount, Org, Vendor
from app.zoho.connection import conn_for

router = APIRouter(prefix="/api", tags=["tds"])
FAMILIES = ["any", "194J", "194C", "194I", "194H", "194A", "194T", "194Q", "192"]


def ready_to_run(ctx: Ctx, org: Org, frm: date, to: date) -> str:
    """Whether the year can be checked; returns where its books are read from (zoho | tally)."""
    from app.audit import tds, tds_books

    fy = fy_of(frm.isoformat())
    if (frm.month, frm.day) != (4, 1) or fy_of(to.isoformat()) != fy:
        raise HTTPException(400, "TDS limits run for a financial year: start the period on 1 April and end it by 31 March")
    if frm > date.today():
        raise HTTPException(400, "That year hasn't started yet")
    lk = ts.lock_of(org, fy)
    if lk:
        raise HTTPException(409, f"The TDS check for FY {fy} is finalised by {lk['by']}: a firm admin must unlock it first")
    types = {ts.norm_type(t) for t in ctx.db.scalars(select(LedgerAccount.account_type).where(LedgerAccount.org_id == org.id).distinct())}
    if not types & set(ts.EXPENSE):
        raise HTTPException(400, ("The app has none of the company's expense ledgers, so there is nothing to check" if types else "The company's ledgers aren't in the app yet")
                            + ": run Sync from " + ("Tally" if org.provider == "tally" else "Zoho") + " first")
    why = ts.missing(ts.payer(ctx.db, org, fy))
    if why:
        raise HTTPException(400, why)
    src = tds.source_of(org)
    if src == "zoho" and not conn_for(ctx.db, org.id):
        raise HTTPException(400, "This org isn't linked to Zoho. Link it in Connect › Zoho: the TDS check reads the ledgers, which exported files don't hold")
    if src == "tally" and not any(f.date_to >= frm and f.date_from <= to for f in tds_books.tally_months(ctx.db, org)):
        raise HTTPException(400, f"No vouchers are read from Tally for FY {fy} with their TDS entries. Read them again under Audit › GST › Books files "
                                 "(vouchers read before the TDS check was added don't hold them)")
    return src


def _out(ctx: Ctx, org: Org, fy: str) -> dict:
    st = ts.settings(org)
    p = ts.payer(ctx.db, org, fy)
    return {"fy": fy, "ledgers": ts.ledgers(ctx.db, org), "tds_ledgers": ts.tds_ledgers(ctx.db, org), "families": FAMILIES,
            "sections": [{"code": c, "about": s[0], "old": s[1], "new": s[2], "pay_code": s[3]} for c, s in tr.SECTIONS.items()],
            "confirmed": st.get("confirmed"), "saved": bool(st.get("ledgers")), "parties": st.get("parties") or [],
            "party_names": list(ctx.db.scalars(select(Vendor.name).where(Vendor.org_id == org.id, Vendor.is_active).order_by(Vendor.name))),
            "payer": {**p, "missing": ts.missing(p), "kinds": ts.KINDS}, "lock": ts.lock_of(org, fy), "locks": st.get("locks") or {},
            "source": "tally" if org.provider == "tally" else "zoho", "can_confirm": ctx.is_firm_admin}


@router.get("/orgs/{org_id}/tds-setup")
def get_setup(org_id: int, fy: str, ctx: Ctx = Depends(current_ctx)):
    return _out(ctx, _org(ctx, org_id, "view"), _fy_ok(fy))


class PartyRule(BaseModel):
    party: str
    rule: str  # exempt | lower
    section: str = ""
    rate: float | None = None
    from_: date | None = None
    to: date | None = None
    note: str = ""

    model_config = {"populate_by_name": True, "alias_generator": lambda n: "from" if n == "from_" else n}


class PayerIn(BaseModel):
    kind: str | None = None
    turnover: float | None = None
    nature: str = "business"


class SetupIn(BaseModel):
    """Only what is sent is changed."""

    fy: str
    ledgers: dict[str, str] | None = None
    tds: dict[str, str] | None = None
    parties: list[PartyRule] | None = None
    payer: PayerIn | None = None


@router.put("/orgs/{org_id}/tds-setup")
def put_setup(org_id: int, body: SetupIn, ctx: Ctx = Depends(current_ctx)):
    org, fy = _org(ctx, org_id, "prepare"), _fy_ok(body.fy)
    st = ts.settings(org)
    before = {k: st.get(k) for k in ("ledgers", "tds", "parties", "payer", "confirmed")}
    if body.ledgers is not None:
        known = {x["name"] for x in ts.ledgers(ctx.db, org)}
        bad = [n for n, s in body.ledgers.items() if n not in known or (s and s not in tr.SECTIONS)]
        if bad:
            raise HTTPException(400, f"Pick ledgers and sections from the list ({bad[0]})")
        if body.ledgers != st.get("ledgers"):
            st["ledgers"] = body.ledgers
            st.pop("confirmed", None)  # a changed mapping is confirmed again
    if body.tds is not None:
        names = set(ctx.db.scalars(select(LedgerAccount.name).where(LedgerAccount.org_id == org.id)))
        if any(n not in names or f not in FAMILIES for n, f in body.tds.items()):
            raise HTTPException(400, "Pick the TDS ledgers from the company's own ledgers")
        if body.tds != st.get("tds"):
            st["tds"] = body.tds
            st.pop("confirmed", None)
    if body.parties is not None:
        rows = []
        for r in body.parties:
            if not r.party.strip():
                continue
            if r.rule not in ("exempt", "lower") or (r.section and r.section not in tr.SECTIONS):
                raise HTTPException(400, "Pick a rule and section from the list")
            if r.rule == "lower" and (r.rate is None or not 0 <= r.rate <= 30):
                raise HTTPException(400, f"Enter the certificate's rate for {r.party}")
            rows.append({"party": r.party.strip(), "rule": r.rule, "section": r.section, "rate": r.rate if r.rule == "lower" else None,
                         "from": r.from_.isoformat() if r.from_ else None, "to": r.to.isoformat() if r.to else None, "note": r.note.strip()[:300]})
        st["parties"] = rows
    if body.payer is not None:
        if (body.payer.kind and body.payer.kind not in ts.KINDS) or body.payer.nature not in ts.AUDIT_LIMIT or (body.payer.turnover or 0) < 0:
            raise HTTPException(400, "Pick who deducts from the list, and a turnover of zero or more")
        p = dict(st.get("payer") or {})
        p["kind"] = body.payer.kind
        p["years"] = {**(p.get("years") or {}), fy: {"turnover": body.payer.turnover, "nature": body.payer.nature}}
        st["payer"] = p
    org.tds_settings = st
    audit(ctx.db, ctx.user, "tds.setup", "org", org.id, client_id=org.client_id, org_id=org.id, before=before,
          after={k: st.get(k) for k in before})
    ctx.db.flush()
    return _out(ctx, org, fy)


class FyIn(BaseModel):
    fy: str


@router.post("/orgs/{org_id}/tds-setup/confirm")
def confirm(org_id: int, body: FyIn, ctx: Ctx = Depends(current_ctx)):
    """A firm admin confirms the mapping. What is on screen is kept whole, suggestions included."""
    org, fy = _org(ctx, org_id, "view"), _fy_ok(body.fy)
    if not ctx.is_firm_admin:
        raise HTTPException(403, "Only a firm admin confirms the mapping")
    st = ts.settings(org)
    st["ledgers"] = {x["name"]: x["section"] for x in ts.ledgers(ctx.db, org)}
    st["tds"] = {x["name"]: x["family"] for x in ts.tds_ledgers(ctx.db, org) if x["on"]}
    st["confirmed"] = {"by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}
    org.tds_settings = st
    audit(ctx.db, ctx.user, "tds.confirm", "org", org.id, client_id=org.client_id, org_id=org.id, after={"ledgers": st["ledgers"], "tds": st["tds"]})
    ctx.db.flush()
    return _out(ctx, org, fy)


# ---- limits and rates, for the whole firm ------------------------------------------------------------------------
class RateIn(BaseModel):
    section: str
    from_: date
    single: float | None = None
    limit: float = 0
    period: str = "year"
    ind: float
    other: float
    excess: bool = False

    model_config = {"populate_by_name": True, "alias_generator": lambda n: "from" if n == "from_" else n}


class RatesIn(BaseModel):
    rows: list[RateIn]  # only the firm's own rows; the built-in ones stay


def _rates_out(ctx: Ctx) -> dict:
    f = ctx.db.get(Firm, ctx.user.firm_id) if ctx.user.firm_id else None
    return {"rows": [{**r, "about": tr.SECTIONS[r["section"]][0], "cite": tr.SECTIONS[r["section"]][1]} for r in tr.table(f.tds_rates if f else None)],
            "can_edit": ctx.is_firm_admin}


@router.get("/tds-rates")
def get_rates(ctx: Ctx = Depends(current_ctx)):
    return _rates_out(ctx)


@router.put("/tds-rates")
def put_rates(body: RatesIn, ctx: Ctx = Depends(require_firm_admin)):
    f = ctx.db.get(Firm, ctx.user.firm_id) if ctx.user.firm_id else None
    if f is None:
        raise HTTPException(400, "Sign in as an admin of the firm")
    rows = []
    for r in body.rows:
        if r.section not in tr.SECTIONS or r.period not in ("year", "month"):
            raise HTTPException(400, "Pick the section and period from the list")
        if min(r.limit, r.single or 0, r.ind, r.other) < 0 or max(r.ind, r.other) > 40:
            raise HTTPException(400, f"Check the limit and rates of {r.section}")
        rows.append({"section": r.section, "from": r.from_.isoformat(), "single": r.single or None, "limit": r.limit, "period": r.period,
                     "ind": r.ind, "other": r.other, "excess": r.excess})
    if len({(r["section"], r["from"]) for r in rows}) != len(rows):
        raise HTTPException(400, "Two rows have the same section and start date")
    before, f.tds_rates = f.tds_rates, rows
    audit(ctx.db, ctx.user, "tds.rates", "firm", f.id, before={"rows": before}, after={"rows": rows})
    ctx.db.flush()
    return _rates_out(ctx)


# ---- finalise and lock -------------------------------------------------------------------------------------------
@router.post("/audit-runs/{rid}/tds-lock")
def lock(rid: int, ctx: Ctx = Depends(current_ctx)):
    r = _run(ctx, rid, "prepare")
    if r.area != "income_tax":
        raise HTTPException(404, "Not a TDS check")
    org = ctx.db.get(Org, r.org_id)
    fy = fy_of(r.period_from.isoformat())
    st = ts.settings(org)
    if r.status != "ready":
        raise HTTPException(409, "This run didn't read everything: run it again to completion before finalising")
    if not (r.stats or {}).get("mapping_confirmed"):
        raise HTTPException(409, "This run used a mapping no firm admin had confirmed: have it confirmed, run again, then finalise")
    if r.period_to >= date.today() or (r.period_to.month, r.period_to.day) != (3, 31):
        raise HTTPException(409, "The year isn't over yet: finalise it on a run of the full year")
    if (st.get("locks") or {}).get(fy):
        raise HTTPException(409, f"FY {fy} is already finalised")
    lk = {"run_id": r.id, "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}
    org.tds_settings = {**st, "locks": {**(st.get("locks") or {}), fy: lk}}
    audit(ctx.db, ctx.user, "tds.lock", "audit_run", r.id, client_id=r.client_id, org_id=r.org_id, after={"fy": fy})
    ctx.db.flush()
    return {"lock": lk}


class UnlockIn(BaseModel):
    fy: str
    reason: str


@router.post("/orgs/{org_id}/tds-unlock")
def unlock(org_id: int, body: UnlockIn, ctx: Ctx = Depends(current_ctx)):
    org, fy = _org(ctx, org_id, "view"), _fy_ok(body.fy)
    if not ctx.is_firm_admin:
        raise HTTPException(403, "Only a firm admin can unlock a finalised year")
    if not body.reason.strip():
        raise HTTPException(400, "Say why the year is unlocked")
    st = ts.settings(org)
    locks = dict(st.get("locks") or {})
    was = locks.pop(fy, None)
    if not was:
        raise HTTPException(404, f"FY {fy} isn't finalised")
    org.tds_settings = {**st, "locks": locks}
    audit(ctx.db, ctx.user, "tds.unlock", "org", org.id, client_id=org.client_id, org_id=org.id, before={"fy": fy, "lock": was},
          after={"reason": body.reason.strip()[:500]})
    ctx.db.flush()
    return {"unlocked": fy}
