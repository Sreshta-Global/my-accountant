"""Financial statements: trial balance from Zoho (or its export), ledger mapping, adjustments, statements, Excel."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select

from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, has_permission, require
from app.fs import service
from app.fs import tb as tbmod
from app.fs.build import UNITS, for_layout, plain
from app.fs.catalog import ENTITY_TYPES, HEADS, SUBS, format_of, head_title, subs_for
from app.models import Client, FsAdjustment, FsMapping, FsSet, FsTrialBalance, LedgerAccount, Org, Upload, User

router = APIRouter(prefix="/api", tags=["statements"])
MOD = "statements"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _d(v):
    return v.isoformat() if v else None


# ---- nature of the entity -------------------------------------------------------------------------
@router.get("/fs/entity-types")
def entity_types():
    return [{"value": k, "label": lb, "format": f} for k, (lb, f) in ENTITY_TYPES.items()]


class EntityIn(BaseModel):
    entity_type: str
    small_company: bool = False


class AuditorIn(BaseModel):
    firm: str = ""
    frn: str = ""
    name: str = ""
    designation: str = ""
    membership_no: str = ""


class SignatoryIn(BaseModel):
    name: str
    designation: str = ""
    din: str = ""  # DIN for directors, DPIN for designated partners
    share: Decimal | None = None  # profit-sharing ratio in per cent, for partners
    current_ledger: str | None = None  # name key of the partner's current account ledger (from the Chart of Accounts)
    drawings_ledger: str | None = None


class ProfileIn(BaseModel):
    id_no: str = ""  # LLPIN / CIN / registration number
    address: str = ""
    auditor: AuditorIn = AuditorIn()
    signatories: list[SignatoryIn] = []


ID_LABEL = {"llp": "LLP Identification No.", "schedule3": "CIN"}


def profile_of(c: Client) -> dict:
    p = dict(c.fs_profile or {})
    p.setdefault("id_no", "")
    p.setdefault("address", "")
    p.setdefault("auditor", {})
    p.setdefault("signatories", [])
    p["id_label"] = ID_LABEL.get(format_of(c.entity_type) or "", "Registration No.")
    return p


@router.get("/clients/{client_id}/entity")
def get_entity(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    c = ctx.db.get(Client, client_id)
    return {"client_id": c.id, "name": c.name, "entity_type": c.entity_type, "small_company": c.small_company,
            "format": format_of(c.entity_type), "can_edit": has_permission(ctx, client_id, MOD, "prepare"),
            "types": entity_types(), "profile": profile_of(c)}


@router.put("/clients/{client_id}/fs-profile")
def set_profile(client_id: int, body: ProfileIn, ctx: Ctx = Depends(current_ctx)):
    """What the statements print about the company: its number, address, auditor and who signs (with partners' shares)."""
    require(ctx, client_id, MOD, "prepare")
    c = ctx.db.get(Client, client_id)
    names = [x.name.strip() for x in body.signatories]
    if any(not n for n in names):
        raise HTTPException(400, "Give every partner or director a name")
    shares = [x.share for x in body.signatories if x.share is not None]
    if shares and (any(x < 0 for x in shares) or sum(shares) != 100):
        raise HTTPException(400, f"Profit-sharing ratios must add up to 100% (they add up to {sum(shares)}%)")
    chart: set[str] = set()
    for oid in ctx.db.scalars(select(Org.id).where(Org.client_id == c.id)):
        chart |= set(service.coa(ctx.db, oid))
    for x in body.signatories:
        for k in (x.current_ledger, x.drawings_ledger):
            if k and chart and k not in chart:
                raise HTTPException(400, f"Pick {x.name}'s ledgers from the Chart of Accounts")
    data = body.model_dump(mode="json")
    for x in data["signatories"]:
        x["name"] = x["name"].strip()
    before = c.fs_profile
    c.fs_profile = data
    audit(ctx.db, ctx.user, "client.fs_profile", "client", c.id, client_id=c.id, before=before, after=data)
    return get_entity(client_id, ctx)


@router.put("/clients/{client_id}/entity")
def set_entity(client_id: int, body: EntityIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    if body.entity_type not in ENTITY_TYPES:
        raise HTTPException(400, "Pick the nature of the entity from the list")
    c = ctx.db.get(Client, client_id)
    before = {"entity_type": c.entity_type, "small_company": c.small_company}
    c.entity_type = body.entity_type
    c.small_company = bool(body.small_company) and format_of(body.entity_type) == "schedule3"
    audit(ctx.db, ctx.user, "client.entity_type", "client", c.id, client_id=c.id, before=before,
          after={"entity_type": c.entity_type, "small_company": c.small_company})
    return get_entity(client_id, ctx)


@router.get("/fs/catalog")
def catalog(fmt: str = "schedule3"):
    if fmt not in ("schedule3", "llp", "firm"):
        raise HTTPException(400, "Unknown format")
    return {"subs": [{"code": s, "label": SUBS[s][1], "head": SUBS[s][0], "head_title": head_title(fmt, SUBS[s][0]),
                      "nature": HEADS[SUBS[s][0]][0]} for s in subs_for(fmt)],
            "units": [{"value": k, "label": v} for k, v in UNITS.items()]}


# ---- sets -----------------------------------------------------------------------------------------
def _set(ctx: Ctx, sid: int, action: str = "view") -> FsSet:
    s = ctx.db.get(FsSet, sid)
    if not s:
        raise HTTPException(404, "Financial statements not found")
    require(ctx, s.client_id, MOD, action)
    return s


def _draft(ctx: Ctx, sid: int) -> FsSet:
    s = _set(ctx, sid, "prepare")
    if s.status == "final":
        raise HTTPException(409, "These statements are final. Reopen them to make changes.")
    return s


def _tb_out(t: FsTrialBalance | None) -> dict | None:
    if not t:
        return None
    return {"id": t.id, "which": t.which, "status": t.status, "source": t.source, "filename": t.filename,
            "period_from": _d(t.period_from), "period_to": _d(t.period_to), "ledgers": len(t.rows), "totals": t.totals,
            "issues": t.issues or [], "created_at": t.created_at.isoformat()}


def _set_out(ctx: Ctx, s: FsSet) -> dict:
    org = ctx.db.get(Org, s.org_id)
    cur, pri = service.active_tb(ctx.db, s, "cur"), service.active_tb(ctx.db, s, "pri")
    return {"id": s.id, "client_id": s.client_id, "org_id": s.org_id, "org_name": org.name if org else None,
            "period_from": _d(s.period_from), "period_to": _d(s.period_to), "prior_from": _d(s.prior_from), "prior_to": _d(s.prior_to),
            "settings": s.settings or {}, "status": s.status, "created_at": s.created_at.isoformat(),
            "finalised_at": s.finalised_at.isoformat() if s.finalised_at else None,
            "tb": {"cur": _tb_out(cur), "pri": _tb_out(pri)}}


class SetIn(BaseModel):
    org_id: int
    period_from: date
    period_to: date
    prior_from: date | None = None
    prior_to: date | None = None


@router.get("/clients/{client_id}/fs-sets")
def list_sets(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    q = select(FsSet).where(FsSet.client_id == client_id).order_by(FsSet.period_to.desc(), FsSet.id.desc())
    return [_set_out(ctx, s) for s in ctx.db.scalars(q)]


@router.post("/clients/{client_id}/fs-sets")
def create_set(client_id: int, body: SetIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    c = ctx.db.get(Client, client_id)
    if not c.entity_type:
        raise HTTPException(400, f"Set the nature of the entity for {c.name} first; the format of the statements depends on it")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    if body.period_to < body.period_from:
        raise HTTPException(400, "The period ends before it starts")
    if (body.period_to - body.period_from).days > 550:
        raise HTTPException(400, "Pick a period of up to 18 months")
    pf, pt = (body.prior_from, body.prior_to) if body.prior_from and body.prior_to else service.prior_period(body.period_from, body.period_to)
    if pt >= body.period_from:
        raise HTTPException(400, "The comparative period must end before this period starts")
    fmt = format_of(c.entity_type)
    s = FsSet(firm_id=c.firm_id, client_id=c.id, org_id=org.id, period_from=body.period_from, period_to=body.period_to,
              prior_from=pf, prior_to=pt, created_by=ctx.user.id,
              settings={"layout": "t" if fmt == "firm" else "vertical", "unit": 1})
    ctx.db.add(s)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fs.create", "fs_set", s.id, client_id=c.id, org_id=org.id,
          after={"from": body.period_from, "to": body.period_to, "prior_from": pf, "prior_to": pt, "entity_type": c.entity_type})
    return _set_out(ctx, s)


class SettingsIn(BaseModel):
    layout: str | None = None
    unit: int | None = None
    profit_to: str | None = None
    opening_stock_cur: str | None = None
    opening_stock_pri: str | None = None
    udin: str | None = None
    sign_place: str | None = None
    sign_date: str | None = None  # as printed, e.g. 01-09-2026


def _money(v: str | None, what: str) -> str | None:
    if v is None or str(v).strip() == "":
        return None
    try:
        return str(Decimal(str(v).replace(",", "")).quantize(Decimal("0.01")))
    except InvalidOperation:
        raise HTTPException(400, f"{what} must be an amount") from None


@router.patch("/fs-sets/{sid}")
def update_settings(sid: int, body: SettingsIn, ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, sid)
    st = dict(s.settings or {})
    data = body.model_dump(exclude_unset=True)
    if "layout" in data:
        if data["layout"] not in ("vertical", "t"):
            raise HTTPException(400, "Layout is vertical or t")
        st["layout"] = data["layout"]
    if "unit" in data:
        if data["unit"] not in UNITS:
            raise HTTPException(400, "Pick the rounding from the list")
        st["unit"] = data["unit"]
    if "profit_to" in data:
        if data["profit_to"] not in (None, "", "reserves", "partner_current", "capital"):
            raise HTTPException(400, "Profit goes to reserves, partners' current accounts or capital")
        st["profit_to"] = data["profit_to"] or None
    if "opening_stock_cur" in data or "opening_stock_pri" in data:
        os_ = dict(st.get("opening_stock") or {})
        if "opening_stock_cur" in data:
            os_["cur"] = _money(data["opening_stock_cur"], "Opening stock")
        if "opening_stock_pri" in data:
            os_["pri"] = _money(data["opening_stock_pri"], "Opening stock")
        st["opening_stock"] = os_
    sign = dict(st.get("sign") or {})
    for k, key in (("udin", "udin"), ("sign_place", "place"), ("sign_date", "date")):
        if k in data:
            sign[key] = (data[k] or "").strip()[:60]
    if sign:
        st["sign"] = sign
    audit(ctx.db, ctx.user, "fs.settings", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id, before=s.settings, after=st)
    s.settings = st
    return _set_out(ctx, s)


@router.delete("/fs-sets/{sid}")
def delete_set(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, sid)
    audit(ctx.db, ctx.user, "fs.delete", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id,
          before={"from": s.period_from, "to": s.period_to})
    for m in (FsAdjustment, FsTrialBalance):
        for x in ctx.db.scalars(select(m).where(m.set_id == s.id)):
            ctx.db.delete(x)
    ctx.db.delete(s)
    return {"ok": True}


def _ledger_out(lg: dict) -> dict:
    return plain({k: lg[k] for k in ("key", "name", "code", "type", "group", "zoho_id", "in_coa", "tb", "adj", "cur", "pri", "sub",
                                     "mapped", "sub_allowed", "suggestion", "tb_debit", "tb_credit", "pri_debit", "pri_credit")})


@router.get("/fs-sets/{sid}")
def get_set(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _set(ctx, sid)
    client = ctx.db.get(Client, s.client_id)
    out = _set_out(ctx, s)
    out["pending"] = {w: _tb_out(service.pending_tb(ctx.db, s, w)) for w in ("cur", "pri")}
    out["client"] = {"id": client.id, "name": client.name, "entity_type": client.entity_type, "small_company": client.small_company,
                     "format": format_of(client.entity_type),
                     "entity_label": ENTITY_TYPES.get(client.entity_type, ("", ""))[0]}
    out["can_prepare"] = has_permission(ctx, s.client_id, MOD, "prepare")
    adj = service.adjustments(ctx.db, s)
    users = {u.id: u.name for u in ctx.db.scalars(select(User).where(User.id.in_({a.created_by for a in adj} or {0})))}
    out["adjustments"] = [{"id": a.id, "entry_no": a.entry_no, "date": _d(a.date), "narration": a.narration, "lines": a.lines,
                           "by": users.get(a.created_by)} for a in adj]
    if s.status == "final" and s.final_result:
        out["result"] = s.final_result
        out["ledgers"] = s.final_result.get("ledgers", [])
        return out
    if not client.entity_type:
        out["result"], out["ledgers"] = None, []
        return out
    result, lgs = service.compute(ctx.db, s)
    out["ledgers"] = [_ledger_out(lg) for lg in lgs]
    out["result"] = _presented(result, s)
    return out


def _presented(result: dict, s: FsSet) -> dict:
    layout = (s.settings or {}).get("layout", "vertical")
    r = dict(result)
    r["statements"] = {k: for_layout(v, layout) for k, v in result["statements"].items()}
    r["unit"] = (s.settings or {}).get("unit", 1)
    return plain(r)


# ---- trial balances -------------------------------------------------------------------------------
def _new_tb(ctx: Ctx, s: FsSet, which: str, source: str, rows, warnings, period_text, filename=None, upload_id=None, raw=None):
    f, t = (s.period_from, s.period_to) if which == "cur" else (s.prior_from, s.prior_to)
    totals = tbmod.totals(rows)
    issues = service.tb_issues(ctx.db, s, which, rows, totals, warnings, period_text, t)
    for old in ctx.db.scalars(select(FsTrialBalance).where(FsTrialBalance.set_id == s.id, FsTrialBalance.which == which,
                                                           FsTrialBalance.status == "pending")):
        ctx.db.delete(old)
    tb = FsTrialBalance(firm_id=s.firm_id, client_id=s.client_id, set_id=s.id, which=which, source=source, period_from=f, period_to=t,
                        filename=filename, upload_id=upload_id, rows=rows, totals=totals, issues=issues, raw=raw, created_by=ctx.user.id,
                        status="pending")
    ctx.db.add(tb)
    ctx.db.flush()
    if not issues:
        _activate(ctx, s, tb)
    audit(ctx.db, ctx.user, "fs.tb_read", "fs_trial_balance", tb.id, client_id=s.client_id, org_id=s.org_id,
          after={"set": s.id, "which": which, "source": source, "file": filename, "ledgers": len(rows), "totals": totals,
                 "issues": [i["kind"] for i in issues], "status": tb.status})
    return _tb_out(tb)


def _activate(ctx: Ctx, s: FsSet, tb: FsTrialBalance) -> None:
    for old in ctx.db.scalars(select(FsTrialBalance).where(FsTrialBalance.set_id == s.id, FsTrialBalance.which == tb.which,
                                                           FsTrialBalance.status == "active")):
        old.status = "replaced"
    tb.status, tb.accepted_by = "active", ctx.user.id
    ctx.db.flush()


def _which(which: str) -> str:
    if which not in ("cur", "pri"):
        raise HTTPException(400, "Which year: cur or pri")
    return which


@router.post("/fs-sets/{sid}/tb/{which}/zoho")
def tb_from_zoho(sid: int, which: str, ctx: Ctx = Depends(current_ctx)):
    from app.zoho.client import ZohoError
    from app.zoho.connection import conn_for

    s = _draft(ctx, sid)
    _which(which)
    org = ctx.db.get(Org, s.org_id)
    if not conn_for(ctx.db, org.id):
        raise HTTPException(400, "Link this org to Zoho first (Admin › Zoho Books), or upload Zoho's Trial Balance export")
    f, t = (s.period_from, s.period_to) if which == "cur" else (s.prior_from, s.prior_to)
    try:
        rows, warnings, raw = service.pull_zoho(ctx.db, org, f, t)
    except ZohoError as e:
        audit(ctx.db, ctx.user, "fs.tb_zoho_failed", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id,
              after={"which": which, "error": str(e), "status": e.status, "code": e.code})
        ctx.db.commit()
        raise HTTPException(502, str(e)) from None
    if not rows:
        raise HTTPException(502, "Zoho's Trial Balance report came back without balances for this period. "
                                 "Upload Zoho's Trial Balance export instead.")
    return _new_tb(ctx, s, which, "zoho", rows, warnings, None, raw=raw)


@router.post("/fs-sets/{sid}/tb/{which}/upload")
async def tb_upload(sid: int, which: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    from app.core.config import get_settings
    from app.core.storage import scan_for_viruses, storage
    from app.ingest.parser import ProfileError

    s = _draft(ctx, sid)
    _which(which)
    data = await file.read()
    name = Path(file.filename or "trial-balance.xlsx").name
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(400, f"The file is larger than {get_settings().max_upload_mb} MB")
    if Path(name).suffix.lower() not in (".xlsx", ".xlsm", ".csv"):
        raise HTTPException(400, "Upload the trial balance as Excel (.xlsx) or CSV")
    key, sha = storage.save(ctx.user.firm_id or 0, name, data)
    try:
        rows, warnings, meta = tbmod.read_export(storage.path(key))
    except ProfileError as e:
        raise HTTPException(400, str(e)) from None
    except Exception:  # noqa: BLE001 - a damaged or renamed file
        raise HTTPException(400, "The file couldn't be read; export it from Zoho again") from None
    u = Upload(firm_id=ctx.user.firm_id, client_id=s.client_id, filename=name, storage_key=key, sha256=sha, size=len(data),
               scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
    ctx.db.add(u)
    ctx.db.flush()
    return _new_tb(ctx, s, which, "upload", rows, warnings, meta.get("period_text"), filename=name, upload_id=u.id)


@router.post("/fs-tbs/{tid}/accept")
def tb_accept(tid: int, ctx: Ctx = Depends(current_ctx)):
    t = ctx.db.get(FsTrialBalance, tid)
    if not t:
        raise HTTPException(404, "Trial balance not found")
    s = _draft(ctx, t.set_id)
    if t.status != "pending":
        raise HTTPException(409, "This trial balance was already dealt with")
    _activate(ctx, s, t)
    audit(ctx.db, ctx.user, "fs.tb_accept", "fs_trial_balance", t.id, client_id=s.client_id, org_id=s.org_id,
          after={"issues": [i["text"] for i in t.issues or []]})
    return _tb_out(t)


@router.delete("/fs-tbs/{tid}")
def tb_discard(tid: int, ctx: Ctx = Depends(current_ctx)):
    t = ctx.db.get(FsTrialBalance, tid)
    if not t:
        raise HTTPException(404, "Trial balance not found")
    s = _draft(ctx, t.set_id)
    if t.status != "pending":
        raise HTTPException(409, "Only a trial balance not yet accepted can be discarded")
    ctx.db.delete(t)
    audit(ctx.db, ctx.user, "fs.tb_discard", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id, after={"which": t.which})
    return {"ok": True}


# ---- mapping -------------------------------------------------------------------------------------
class MapItem(BaseModel):
    key: str
    sub: str | None


class MapIn(BaseModel):
    items: list[MapItem]


def _known(ctx: Ctx, s: FsSet) -> dict[str, dict]:
    client = ctx.db.get(Client, s.client_id)
    fmt = format_of(client.entity_type)
    return {lg["key"]: lg for lg in service.ledgers(ctx.db, s, fmt, client.entity_type)}, fmt


def _save_maps(ctx: Ctx, s: FsSet, pairs: list[tuple[dict, str | None]]) -> int:
    maps = service.mappings(ctx.db, s.org_id)
    n = 0
    changes = []
    for lg, sub in pairs:
        m = maps.get(lg["key"])
        if sub is None:
            if m:
                ctx.db.delete(m)
                changes.append({"ledger": lg["name"], "from": m.sub, "to": None})
                n += 1
            continue
        if m is None:
            m = FsMapping(firm_id=s.firm_id, org_id=s.org_id, name_key=lg["key"], ledger_name=lg["name"], sub=sub)
            ctx.db.add(m)
            maps[lg["key"]] = m
            changes.append({"ledger": lg["name"], "from": None, "to": sub})
        elif m.sub != sub:
            changes.append({"ledger": lg["name"], "from": m.sub, "to": sub})
        m.sub, m.zoho_account_id, m.updated_by = sub, lg.get("zoho_id"), ctx.user.id
        n += 1
    ctx.db.flush()
    if changes:
        audit(ctx.db, ctx.user, "fs.mapping", "org", s.org_id, client_id=s.client_id, org_id=s.org_id,
              after={"set": s.id, "changes": changes[:500], "count": len(changes)})
    return n


@router.put("/fs-sets/{sid}/mappings")
def set_mappings(sid: int, body: MapIn, ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, sid)
    known, fmt = _known(ctx, s)
    allowed = set(subs_for(fmt))
    pairs = []
    for it in body.items:
        lg = known.get(it.key)
        if not lg:
            raise HTTPException(400, "Only ledgers in the trial balance or an adjustment can be mapped")
        if it.sub is not None and it.sub not in allowed:
            raise HTTPException(400, f"'{it.sub}' is not a line in this format")
        pairs.append((lg, it.sub))
    return {"saved": _save_maps(ctx, s, pairs)}


class AcceptIn(BaseModel):
    keys: list[str] | None = None  # None: every unmapped ledger that has a suggestion


@router.post("/fs-sets/{sid}/mappings/accept-suggestions")
def accept_suggestions(sid: int, body: AcceptIn, ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, sid)
    known, _ = _known(ctx, s)
    want = set(body.keys) if body.keys is not None else None
    pairs = [(lg, lg["suggestion"]["sub"]) for k, lg in known.items()
             if (not lg["mapped"] or lg["sub"] in service.REFINE) and lg["suggestion"] and (want is None or k in want)]
    return {"saved": _save_maps(ctx, s, pairs)}


# ---- adjustments ---------------------------------------------------------------------------------
class AdjLine(BaseModel):
    name: str
    debit: str | None = None
    credit: str | None = None


class AdjIn(BaseModel):
    date: date
    narration: str
    lines: list[AdjLine]


@router.get("/fs-sets/{sid}/adjustment-ledgers")
def adjustment_ledgers(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Ledgers an adjustment may use: the trial balance's and the org's Chart of Accounts (synced or uploaded). Never typed."""
    s = _set(ctx, sid)
    known, _ = _known(ctx, s)
    names = {k: lg["name"] for k, lg in known.items()}
    for a in ctx.db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == s.org_id, LedgerAccount.is_active.is_(True))):
        names.setdefault(tbmod.name_key(a.name), a.name)
    return sorted(names.values(), key=str.lower)


@router.post("/fs-sets/{sid}/adjustments")
def add_adjustment(sid: int, body: AdjIn, ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, sid)
    allowed = {tbmod.name_key(n): n for n in adjustment_ledgers(sid, ctx)}
    if not body.narration.strip():
        raise HTTPException(400, "Say what the adjustment is for")
    if not (s.period_from <= body.date <= s.period_to):
        raise HTTPException(400, f"The date must fall in the period {s.period_from:%d-%b-%Y} to {s.period_to:%d-%b-%Y}")
    lines, dr, cr = [], Decimal(0), Decimal(0)
    for ln in body.lines:
        name = allowed.get(tbmod.name_key(ln.name))
        if not name:
            raise HTTPException(400, f"'{ln.name}' is not a ledger in the trial balance or the Chart of Accounts; pick it from the list")
        d, c = Decimal(_money(ln.debit, "Debit") or 0), Decimal(_money(ln.credit, "Credit") or 0)
        if d < 0 or c < 0 or (d and c) or not (d or c):
            raise HTTPException(400, "Each line has either a debit or a credit, more than zero")
        dr, cr = dr + d, cr + c
        lines.append({"name": name, "debit": str(d) if d else None, "credit": str(c) if c else None})
    if len(lines) < 2:
        raise HTTPException(400, "An adjustment needs at least two lines")
    if dr != cr:
        raise HTTPException(400, f"Debits ({dr:,.2f}) and credits ({cr:,.2f}) must be equal")
    no = (ctx.db.scalar(select(func.max(FsAdjustment.entry_no)).where(FsAdjustment.set_id == s.id)) or 0) + 1
    a = FsAdjustment(firm_id=s.firm_id, client_id=s.client_id, set_id=s.id, entry_no=no, date=body.date,
                     narration=body.narration.strip()[:1000], lines=lines, created_by=ctx.user.id)
    ctx.db.add(a)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fs.adjustment_add", "fs_adjustment", a.id, client_id=s.client_id, org_id=s.org_id,
          after={"set": s.id, "entry": no, "date": body.date, "narration": a.narration, "lines": lines})
    return {"id": a.id, "entry_no": no}


@router.delete("/fs-adjustments/{aid}")
def delete_adjustment(aid: int, ctx: Ctx = Depends(current_ctx)):
    a = ctx.db.get(FsAdjustment, aid)
    if not a:
        raise HTTPException(404, "Adjustment not found")
    s = _draft(ctx, a.set_id)
    audit(ctx.db, ctx.user, "fs.adjustment_delete", "fs_adjustment", a.id, client_id=s.client_id, org_id=s.org_id,
          before={"entry": a.entry_no, "narration": a.narration, "lines": a.lines})
    ctx.db.delete(a)
    return {"ok": True}


@router.get("/fs-sets/{sid}/journal-sheet")
def journal_sheet(sid: int, format: str = "xlsx", ctx: Ctx = Depends(current_ctx)):
    """The adjustments as Zoho's Manual Journals import sheet (Accountant › Manual Journals › Import)."""
    from app.export.zoho_banking import to_csv, to_xlsx

    s = _set(ctx, sid)
    adj = service.adjustments(ctx.db, s)
    if not adj:
        raise HTTPException(400, "There are no adjustments to export")
    rows = []
    for a in adj:
        for ln in a.lines:
            rows.append({"Journal Date": a.date.isoformat(), "Journal Number": f"MA-FS{s.id}-{a.entry_no}",
                         "Reference Number": f"FS adj {a.entry_no}", "Notes": a.narration[:250], "Account": ln["name"],
                         "Contact Name": "", "Description": a.narration[:250],
                         "Debit": float(ln["debit"]) if ln.get("debit") else "", "Credit": float(ln["credit"]) if ln.get("credit") else ""})
    audit(ctx.db, ctx.user, "fs.journal_sheet", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id,
          after={"entries": len(adj), "format": format})
    if format == "csv":
        return Response(to_csv("journals", rows), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="fs-{s.id}-adjustments-manual-journals.csv"'})
    return Response(to_xlsx("journals", rows), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="fs-{s.id}-adjustments-manual-journals.xlsx"'})


# ---- drill down to Zoho --------------------------------------------------------------------------
@router.get("/fs-sets/{sid}/ledger")
def ledger_detail(sid: int, key: str, which: str = "cur", ctx: Ctx = Depends(current_ctx)):
    """A ledger's transactions for the period, read from Zoho (read only)."""
    from app.zoho.client import ZohoError
    from app.zoho.connection import conn_for

    s = _set(ctx, sid)
    _which(which)
    known, _ = _known(ctx, s)
    lg = known.get(key)
    if not lg:
        raise HTTPException(404, "Ledger not found in this set")
    adj = [{"entry_no": a.entry_no, "date": _d(a.date), "narration": a.narration, **ln}
           for a in service.adjustments(ctx.db, s) for ln in a.lines if tbmod.name_key(ln["name"]) == key] if which == "cur" else []
    out = {"ledger": _ledger_out(lg), "adjustments": adj, "transactions": None, "zoho_error": None}
    org = ctx.db.get(Org, s.org_id)
    if not lg.get("zoho_id"):
        out["zoho_error"] = "The app doesn't know this ledger's Zoho id yet. Sync the Chart of Accounts from Zoho (Admin › Zoho Books)."
        return out
    if not conn_for(ctx.db, org.id):
        out["zoho_error"] = "This org is not linked to Zoho, so its transactions can't be read."
        return out
    f, t = (s.period_from, s.period_to) if which == "cur" else (s.prior_from, s.prior_to)
    try:
        out["transactions"] = service.ledger_transactions(ctx.db, org, lg["zoho_id"], f, t)
    except ZohoError as e:
        out["zoho_error"] = str(e)
    return out


# ---- final, and the workbook -----------------------------------------------------------------------
@router.post("/fs-sets/{sid}/finalise")
def finalise(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, sid)
    client = ctx.db.get(Client, s.client_id)
    if not service.active_tb(ctx.db, s, "cur"):
        raise HTTPException(400, "Load this year's trial balance first")
    if service.pending_tb(ctx.db, s, "cur") or service.pending_tb(ctx.db, s, "pri"):
        raise HTTPException(400, "A trial balance is waiting for you to accept or discard it")
    result, lgs = service.compute(ctx.db, s)
    problems = []
    if result["unmapped"]:
        problems.append(f"{len(result['unmapped'])} ledger(s) are not mapped")
    diff = result["checks"]["bs_difference"]
    if any(diff.values()):
        problems.append("the Balance Sheet does not tally")
    if problems:
        raise HTTPException(400, "Can't finalise: " + " and ".join(problems))
    snap = _presented(result, s)
    snap["ledgers"] = [_ledger_out(lg) for lg in lgs]
    s.final_result, s.final_entity = snap, client.entity_type
    s.status, s.finalised_by, s.finalised_at = "final", ctx.user.id, datetime.now(timezone.utc)
    audit(ctx.db, ctx.user, "fs.finalise", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id,
          after={"profit": snap["calc"]["profit"], "entity_type": client.entity_type})
    return _set_out(ctx, s)


@router.post("/fs-sets/{sid}/reopen")
def reopen(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _set(ctx, sid, "approve")
    if s.status != "final":
        raise HTTPException(409, "These statements are not final")
    audit(ctx.db, ctx.user, "fs.reopen", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id,
          before={"finalised_at": s.finalised_at})
    s.status, s.final_result = "draft", None
    return _set_out(ctx, s)


@router.get("/fs-sets/{sid}/excel")
def excel(sid: int, ctx: Ctx = Depends(current_ctx)):
    from app.fs.excel import workbook

    s = _set(ctx, sid)
    client = ctx.db.get(Client, s.client_id)
    org = ctx.db.get(Org, s.org_id)
    if s.status == "final" and s.final_result:
        result, lgs, entity = s.final_result, s.final_result.get("ledgers", []), s.final_entity
    else:
        if not client.entity_type:
            raise HTTPException(400, "Set the nature of the entity first")
        r, l_ = service.compute(ctx.db, s)
        result, lgs, entity = _presented(r, s), [_ledger_out(x) for x in l_], client.entity_type
    data = workbook(s, client.name, org.name if org else "", entity, result, lgs, service.adjustments(ctx.db, s),
                    profile=client.fs_profile)
    audit(ctx.db, ctx.user, "fs.excel", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id, after={"status": s.status})
    safe = "".join(ch for ch in client.name if ch.isalnum() or ch in " -_").strip().replace(" ", "-")[:40] or "company"
    return Response(data, media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{safe}-financial-statements-{s.period_to:%Y-%m-%d}.xlsx"'})
