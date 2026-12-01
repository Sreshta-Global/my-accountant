"""Fixed asset register (FAR): assets from Zoho or an Excel sheet, depreciation (Companies Act SLM / WDV and Income Tax
WDV, with rates that change from a date), the check against the books, and the register as Excel.

The register belongs to the company's org and is kept across years; it is looked at through a financial statements
set, which gives the year and the trial balance to compare with."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.statements import MOD, XLSX, _draft, _set
from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, has_permission, require
from app.fa import service as fa
from app.fa import sources
from app.fa.rates import CLASS_BLOCK, CLASS_LABELS, CLASSES, IT_BLOCKS, Rates
from app.fs import service as fs
from app.fs.build import plain
from app.fs.catalog import ACC_DEP, format_of
from app.models import Client, FaAsset, FaImport, FsAdjustment, FsSet, Org

router = APIRouter(prefix="/api", tags=["fixed-assets"])
D = Decimal


def _years_back(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year - n)
    except ValueError:
        return d.replace(year=d.year - n, day=28)


def _lgs(ctx: Ctx, s: FsSet) -> list[dict]:
    client = ctx.db.get(Client, s.client_id)
    return fs.ledgers(ctx.db, s, format_of(client.entity_type), client.entity_type)


def _import_out(i: FaImport | None) -> dict | None:
    if not i:
        return None
    return {"id": i.id, "source": i.source, "filename": i.filename, "rows": i.rows, "issues": i.issues or [],
            "created_at": i.created_at.isoformat()}


def _pending(ctx: Ctx, s: FsSet) -> FaImport | None:
    return ctx.db.scalar(select(FaImport).where(FaImport.org_id == s.org_id, FaImport.status == "pending").order_by(FaImport.id.desc()))


def _row_out(r: dict) -> dict:
    a = r["asset"]
    return {"id": a["id"], "asset_no": a["asset_no"], "name": a["name"], "cls": a["cls"], "it_block": a["it_block"] or CLASS_BLOCK.get(a["cls"]),
            "it_block_own": a["it_block"], "vendor": a["vendor"], "bill_no": a["bill_no"], "bill_date": a["bill_date"],
            "put_to_use": a["put_to_use"], "cost": a["cost"], "ledger_name": a["ledger_name"], "source": a["source"],
            "opening": a["opening"], "life_own": a["life"], "residual_own": a["residual"], "rate_own": a["rate"],
            "disposal_date": a["disposal_date"], "sale_value": a["sale_value"], "note": a["note"],
            **{k: r[k] for k in ("open_cost", "add", "ded", "close_cost", "open_dep", "dep", "dep_out", "close_dep", "gain", "sale",
                                 "life", "residual", "rate", "rebuilt")},
            "nbv_open": r["open_cost"] - r["open_dep"], "nbv_close": r["close_cost"] - r["close_dep"], "as_per_books": r["note"]}


@router.get("/fs-sets/{sid}/far")
def get_far(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _set(ctx, sid)
    reg = fa.register_for_set(ctx.db, s)
    lgs = _lgs(ctx, s)
    has_tb = fs.active_tb(ctx.db, s, "cur") is not None
    cur = reg["cur"]
    in_year = {r["asset"]["id"] for r in cur["rows"]}
    others = [a for a in reg["assets"] if a["id"] not in in_year]
    asset_ledgers = [{"key": lg["key"], "name": lg["name"], "sub": lg["sub"], "zoho_id": lg["zoho_id"], "cur": lg["cur"]}
                     for lg in lgs if lg.get("sub") in CLASSES]
    out = {"set": {"id": s.id, "period_from": s.period_from, "period_to": s.period_to, "prior_from": s.prior_from,
                   "prior_to": s.prior_to, "status": s.status},
           "can_prepare": has_permission(ctx, s.client_id, MOD, "prepare") and s.status != "final",
           "settings": reg["settings"], "rates": Rates(reg["settings"]).table(),
           "classes_list": [{"value": c, "label": CLASS_LABELS[c], "block": CLASS_BLOCK[c]} for c in CLASSES],
           "blocks_list": [{"value": k, "label": v} for k, v in IT_BLOCKS.items()],
           "rows": [_row_out(r) for r in cur["rows"]], "classes": cur["classes"], "total": cur["total"], "it": cur["it"],
           "gain": cur["gain"],
           "outside_year": [{"id": a["id"], "asset_no": a["asset_no"], "name": a["name"], "bill_date": a["bill_date"],
                             "disposal_date": a["disposal_date"], "cost": a["cost"]} for a in others],
           "checks": fa.checks(reg, lgs, has_tb), "has_tb": has_tb, "asset_ledgers": asset_ledgers,
           "pending": _import_out(_pending(ctx, s)),
           "zoho_linked": _zoho_linked(ctx, s)}
    return plain(out)


def _zoho_linked(ctx: Ctx, s: FsSet) -> bool:
    from app.zoho.connection import conn_for

    return bool(conn_for(ctx.db, s.org_id))


# ---- reading assets in ------------------------------------------------------------------------------
def _known_refs(ctx: Ctx, org_id: int) -> set[tuple]:
    out = set()
    for ref in ctx.db.scalars(select(FaAsset.source_ref).where(FaAsset.org_id == org_id)):
        if ref:
            out.add((ref.get("type"), str(ref.get("id")), str(ref.get("line"))))
    return out


def _new_import(ctx: Ctx, s: FsSet, source: str, rows: list[dict], issues: list[str], filename: str | None = None) -> dict:
    for old in ctx.db.scalars(select(FaImport).where(FaImport.org_id == s.org_id, FaImport.status == "pending")):
        old.status = "discarded"
    i = FaImport(firm_id=s.firm_id, client_id=s.client_id, org_id=s.org_id, source=source, filename=filename, rows=rows,
                 issues=issues, created_by=ctx.user.id)
    ctx.db.add(i)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fa.import_read", "fa_import", i.id, client_id=s.client_id, org_id=s.org_id,
          after={"source": source, "file": filename, "rows": len(rows), "issues": issues[:20]})
    return _import_out(i)


@router.post("/fs-sets/{sid}/far/zoho")
def far_from_zoho(sid: int, ctx: Ctx = Depends(current_ctx)):
    from app.zoho.client import ZohoError
    from app.zoho.connection import client_for, conn_for

    s = _draft(ctx, sid)
    org = ctx.db.get(Org, s.org_id)
    if not conn_for(ctx.db, org.id):
        raise HTTPException(400, "Link this org to Zoho first (Admin › Zoho Books), or upload the register as Excel")
    lgs = [lg for lg in _lgs(ctx, s) if lg.get("sub") in CLASSES]
    if not lgs:
        raise HTTPException(400, "No ledger is mapped to a fixed asset class yet. Load the trial balance and map the fixed "
                                 "asset ledgers (Mapping) first.")
    start = _years_back(s.period_from, 9)
    try:
        rows, notes = sources.pull_zoho(client_for(ctx.db, org.id), lgs, start, s.period_to)
    except ZohoError as e:
        raise HTTPException(502, str(e)) from None
    known = _known_refs(ctx, s.org_id)
    dup = 0
    for r in rows:
        ref = r.get("source_ref") or {}
        if (ref.get("type"), str(ref.get("id")), str(ref.get("line"))) in known:
            r["keep"], r["duplicate"] = False, True
            r["problems"].append("Already in the register")
            dup += 1
    issues = list(notes)
    if dup:
        issues.append(f"{dup} entr{'ies are' if dup != 1 else 'y is'} already in the register and left out.")
    issues.append(f"Read the fixed asset ledgers' entries from {start:%d-%b-%Y} to {s.period_to:%d-%b-%Y} "
                  "(Zoho gives at most 10 years); anything older is in the Zoho opening balance.")
    return _new_import(ctx, s, "zoho", rows, issues)


@router.get("/fa/template")
def far_template(ctx: Ctx = Depends(current_ctx)):
    return Response(sources.template(), media_type=XLSX,
                    headers={"Content-Disposition": 'attachment; filename="fixed-asset-register-template.xlsx"'})


@router.post("/fs-sets/{sid}/far/upload")
async def far_upload(sid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, sid)
    data = await file.read()
    name = Path(file.filename or "assets.xlsx").name
    if Path(name).suffix.lower() not in (".xlsx", ".xlsm"):
        raise HTTPException(400, "Upload the register as Excel (.xlsx), filled in from the template")
    try:
        rows = sources.read_excel(data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except Exception:  # noqa: BLE001 - damaged file
        raise HTTPException(400, "The file couldn't be read; save it again as .xlsx") from None
    if not rows:
        raise HTTPException(400, "The sheet has no assets in it")
    bad = sum(1 for r in rows if r["problems"])
    issues = [f"{bad} row{'s have' if bad != 1 else ' has'} problems and won't be kept until corrected in the sheet."] if bad else []
    return _new_import(ctx, s, "upload", rows, issues, filename=name)


class KeepRow(BaseModel):
    key: int
    keep: bool
    name: str | None = None
    cls: str | None = None
    put_to_use: date | None = None
    dispose_of: int | None = None  # for a credit row: the asset sold or written off
    sale_value: str | None = None


class KeepIn(BaseModel):
    rows: list[KeepRow]


def _dec(v, what: str) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return D(str(v).replace(",", ""))
    except InvalidOperation:
        raise HTTPException(400, f"{what} must be a number") from None


def _d(v) -> date | None:
    return date.fromisoformat(str(v)[:10]) if v else None


@router.post("/fa-imports/{iid}/keep")
def keep_import(iid: int, body: KeepIn, ctx: Ctx = Depends(current_ctx)):
    i = ctx.db.get(FaImport, iid)
    if not i or i.status != "pending":
        raise HTTPException(404, "Nothing is waiting to be kept")
    require(ctx, i.client_id, MOD, "prepare")
    by = {r["key"]: r for r in i.rows}
    made, disposed = [], []
    no = None
    for k in body.rows:
        r = by.get(k.key)
        if not r or not k.keep:
            continue
        if r.get("problems") and not r.get("duplicate") and r["kind"] == "asset" and i.source == "upload":
            raise HTTPException(400, f"Row {r.get('line_no')} has problems: {'; '.join(r['problems'])}")
        if r.get("duplicate"):
            continue
        if r["kind"] == "credit":
            if not k.dispose_of:
                continue
            a = ctx.db.get(FaAsset, k.dispose_of)
            if not a or a.org_id != i.org_id:
                raise HTTPException(400, "Pick the asset from this company's register")
            a.disposal_date = _d(r["bill_date"])
            a.sale_value = _dec(k.sale_value, "Sale value") or D(0)
            disposed.append({"asset": a.asset_no, "on": r["bill_date"], "sale_value": str(a.sale_value)})
            continue
        cls = k.cls or r.get("cls")
        if cls not in CLASSES:
            raise HTTPException(400, f"Pick an asset class for '{r.get('name')}'")
        cost = _dec(r.get("cost"), "Cost")
        if not cost or cost <= 0:
            raise HTTPException(400, f"'{r.get('name')}' has no cost")
        if no is None:
            no = int("".join(ch for ch in fa.next_asset_no(ctx.db, i.org_id) if ch.isdigit()))
        opening = None
        if r.get("opening_acc_dep") not in (None, ""):
            opening = {"as_at": r["opening_as_at"], "acc_dep": str(_dec(r["opening_acc_dep"], "Accumulated depreciation"))}
        a = FaAsset(firm_id=i.firm_id, client_id=i.client_id, org_id=i.org_id, asset_no=r.get("asset_no") or f"FA-{no:04d}",
                    name=(k.name or r.get("name") or "Asset").strip()[:300], cls=cls, it_block=r.get("it_block"),
                    vendor=(r.get("vendor") or None), bill_no=(str(r["bill_no"])[:80] if r.get("bill_no") else None),
                    bill_date=_d(r["bill_date"]), put_to_use=k.put_to_use or _d(r.get("put_to_use")) or _d(r["bill_date"]),
                    cost=cost, ledger_name=r.get("ledger_name"), source=i.source, source_ref=r.get("source_ref"), opening=opening,
                    life=_dec(r.get("life"), "Life"), residual=_dec(r.get("residual"), "Residual"), rate=_dec(r.get("rate"), "Rate"),
                    disposal_date=_d(r.get("disposal_date")), sale_value=_dec(r.get("sale_value"), "Sale value"),
                    note=r.get("note"), created_by=ctx.user.id)
        if not r.get("asset_no"):
            no += 1
        ctx.db.add(a)
        made.append(a)
    i.status = "kept"
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fa.import_keep", "fa_import", i.id, client_id=i.client_id, org_id=i.org_id,
          after={"assets": [{"no": a.asset_no, "name": a.name, "cost": str(a.cost), "class": a.cls} for a in made][:500],
                 "disposed": disposed})
    return {"kept": len(made), "disposed": len(disposed)}


@router.delete("/fa-imports/{iid}")
def discard_import(iid: int, ctx: Ctx = Depends(current_ctx)):
    i = ctx.db.get(FaImport, iid)
    if not i or i.status != "pending":
        raise HTTPException(404, "Nothing is waiting")
    require(ctx, i.client_id, MOD, "prepare")
    i.status = "discarded"
    audit(ctx.db, ctx.user, "fa.import_discard", "fa_import", i.id, client_id=i.client_id, org_id=i.org_id)
    return {"ok": True}


# ---- one asset --------------------------------------------------------------------------------------
class AssetIn(BaseModel):
    name: str
    cls: str
    it_block: str | None = None
    vendor: str | None = None
    bill_no: str | None = None
    bill_date: date
    put_to_use: date | None = None
    cost: str
    opening_as_at: date | None = None
    opening_acc_dep: str | None = None
    life: str | None = None
    residual: str | None = None
    rate: str | None = None
    disposal_date: date | None = None
    sale_value: str | None = None
    note: str | None = None


def _apply(a: FaAsset, b: AssetIn) -> None:
    if b.cls not in CLASSES:
        raise HTTPException(400, "Pick the asset class from the list")
    if b.it_block and b.it_block not in IT_BLOCKS:
        raise HTTPException(400, "Pick the Income Tax block from the list")
    cost = _dec(b.cost, "Cost")
    if not cost or cost <= 0:
        raise HTTPException(400, "Cost must be more than zero")
    if not b.name.strip():
        raise HTTPException(400, "Describe the asset")
    acc = _dec(b.opening_acc_dep, "Accumulated depreciation")
    if acc is not None and not b.opening_as_at:
        raise HTTPException(400, "Give the date the accumulated depreciation is worked out to")
    if acc is not None and acc > cost:
        raise HTTPException(400, "Accumulated depreciation can't be more than the cost")
    if b.disposal_date and b.disposal_date < (b.put_to_use or b.bill_date):
        raise HTTPException(400, "The asset can't be sold before it was bought")
    a.name, a.cls, a.it_block = b.name.strip()[:300], b.cls, b.it_block or None
    a.vendor, a.bill_no, a.bill_date, a.put_to_use = b.vendor or None, b.bill_no or None, b.bill_date, b.put_to_use or b.bill_date
    a.cost = cost
    a.opening = {"as_at": b.opening_as_at.isoformat(), "acc_dep": str(acc)} if acc is not None else None
    a.life, a.residual, a.rate = _dec(b.life, "Life"), _dec(b.residual, "Residual value"), _dec(b.rate, "Rate")
    a.disposal_date, a.sale_value = b.disposal_date, _dec(b.sale_value, "Sale value")
    a.note = b.note or None


def _snap(a: FaAsset) -> dict:
    return plain({k: (v.isoformat() if isinstance(v, date) else v) for k, v in fa.as_dict(a).items() if k not in ("acquired",)})


@router.post("/fs-sets/{sid}/far/assets")
def add_asset(sid: int, body: AssetIn, ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, sid)
    a = FaAsset(firm_id=s.firm_id, client_id=s.client_id, org_id=s.org_id, asset_no=fa.next_asset_no(ctx.db, s.org_id),
                source="manual", created_by=ctx.user.id, name="", cls="ppe_gross", bill_date=s.period_from, cost=D(1))
    _apply(a, body)
    ctx.db.add(a)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fa.asset_add", "fa_asset", a.id, client_id=s.client_id, org_id=s.org_id, after=_snap(a))
    return {"id": a.id}


def _asset(ctx: Ctx, aid: int) -> FaAsset:
    a = ctx.db.get(FaAsset, aid)
    if not a:
        raise HTTPException(404, "Asset not found")
    require(ctx, a.client_id, MOD, "prepare")
    return a


@router.put("/fa-assets/{aid}")
def edit_asset(aid: int, body: AssetIn, ctx: Ctx = Depends(current_ctx)):
    a = _asset(ctx, aid)
    before = _snap(a)
    _apply(a, body)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fa.asset_edit", "fa_asset", a.id, client_id=a.client_id, org_id=a.org_id, before=before, after=_snap(a))
    return {"ok": True}


@router.delete("/fa-assets/{aid}")
def delete_asset(aid: int, ctx: Ctx = Depends(current_ctx)):
    a = _asset(ctx, aid)
    audit(ctx.db, ctx.user, "fa.asset_delete", "fa_asset", a.id, client_id=a.client_id, org_id=a.org_id, before=_snap(a))
    ctx.db.delete(a)
    return {"ok": True}


@router.delete("/fa-assets/{aid}/books/{year_end}")
def clear_books_figure(aid: int, year_end: date, ctx: Ctx = Depends(current_ctx)):
    """Go back to the register's own figure for a year where the books' figure had been kept."""
    a = _asset(ctx, aid)
    ov = dict(a.overrides or {})
    before = ov.pop(year_end.isoformat(), None)
    a.overrides = ov
    audit(ctx.db, ctx.user, "fa.books_figure_clear", "fa_asset", a.id, client_id=a.client_id, org_id=a.org_id,
          before={"year_end": year_end.isoformat(), "figures": before})
    return {"ok": True}


# ---- settings: method, rates, Income Tax opening ------------------------------------------------------
class FaSettingsIn(BaseModel):
    book_method: str = "slm"
    book_rates: list[dict] = []
    it_rates: list[dict] = []
    it_opening: dict | None = None


@router.put("/clients/{client_id}/fa-settings")
def set_fa_settings(client_id: int, body: FaSettingsIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    c = ctx.db.get(Client, client_id)
    if body.book_method not in ("slm", "wdv"):
        raise HTTPException(400, "Book depreciation is SLM or WDV")
    book = []
    for r in body.book_rates:
        if r.get("cls") not in CLASSES:
            raise HTTPException(400, "Pick the asset class for each book rate")
        try:
            f = date.fromisoformat(str(r.get("from")))
        except ValueError:
            raise HTTPException(400, "Each rate needs the date it applies from") from None
        row = {"cls": r["cls"], "from": f.isoformat()}
        for k, what in (("life", "Useful life"), ("residual", "Residual value"), ("rate", "Rate")):
            v = _dec(r.get(k), what)
            if v is not None and v < 0:
                raise HTTPException(400, f"{what} can't be negative")
            row[k] = str(v) if v is not None else None
        if row["life"] is None and row["rate"] is None and row["cls"] != "ppe_land":
            raise HTTPException(400, f"{CLASS_LABELS[row['cls']]}: give a useful life or a rate")
        book.append(row)
    it = []
    for r in body.it_rates:
        if r.get("block") not in IT_BLOCKS:
            raise HTTPException(400, "Pick the Income Tax block for each rate")
        try:
            f = date.fromisoformat(str(r.get("from")))
        except ValueError:
            raise HTTPException(400, "Each rate needs the date it applies from") from None
        v = _dec(r.get("rate"), "Rate")
        if v is None or v < 0 or v > 100:
            raise HTTPException(400, "Income Tax rates are between 0 and 100%")
        it.append({"block": r["block"], "from": f.isoformat(), "rate": str(v)})
    op = None
    if body.it_opening and body.it_opening.get("from"):
        try:
            f = date.fromisoformat(str(body.it_opening["from"]))
        except ValueError:
            raise HTTPException(400, "Give the year the Income Tax opening WDV is for") from None
        wdv = {}
        for b, v in (body.it_opening.get("wdv") or {}).items():
            if b not in IT_BLOCKS:
                raise HTTPException(400, "Unknown Income Tax block")
            x = _dec(v, "Opening WDV")
            if x is not None:
                wdv[b] = str(x)
        op = {"from": f.isoformat(), "wdv": wdv}
    data = {"book_method": body.book_method, "book_rates": book, "it_rates": it, "it_opening": op}
    before = c.fa_settings
    c.fa_settings = data
    audit(ctx.db, ctx.user, "fa.settings", "client", c.id, client_id=c.id, before=before, after=data)
    return data


# ---- differences with the books ------------------------------------------------------------------------
class CheckIn(BaseModel):
    check: str
    action: str  # use_books | adjust | balancing_item


@router.post("/fs-sets/{sid}/far/resolve")
def resolve(sid: int, body: CheckIn, ctx: Ctx = Depends(current_ctx)):
    """Act on a difference between the register and the books, after the user confirmed it in the pop-up."""
    s = _draft(ctx, sid)
    reg = fa.register_for_set(ctx.db, s)
    lgs = _lgs(ctx, s)
    found = {c["id"]: c for c in fa.checks(reg, lgs, fs.active_tb(ctx.db, s, "cur") is not None)}
    ck = found.get(body.check)
    if not ck:
        raise HTTPException(409, "That difference is no longer there; reload the page")
    if body.action not in ck["actions"]:
        raise HTTPException(400, "That can't be done for this difference")
    if body.action == "use_books":
        changes = fa.use_books(ctx.db, s, ck, reg)
        audit(ctx.db, ctx.user, "fa.use_books", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id,
              after={"check": ck["what"], "books": str(ck["books"]), "register": str(ck["far"]), "changes": changes[:500]})
        return {"ok": True, "changed": len(changes)}
    if body.action == "balancing_item":
        a = fa.balancing_item(ctx.db, s, ck, ctx.user.id)
        audit(ctx.db, ctx.user, "fa.balancing_item", "fa_asset", a.id, client_id=s.client_id, org_id=s.org_id, after=_snap(a))
        return {"ok": True, "asset": a.asset_no}
    # adjust: the register's depreciation charged in the statements, as an adjustment entry
    dep_lg = next((lg for lg in lgs if lg.get("sub") == "dep"), None)
    acc = {h: next((lg for lg in lgs if lg.get("sub") == ACC_DEP[h]), None) for h in ACC_DEP}
    if not dep_lg or not acc["ppe"]:
        raise HTTPException(400, "Map a depreciation ledger and an accumulated depreciation ledger first (Mapping)")
    diff = D(str(ck["far"])) - D(str(ck["books"]))
    # the difference goes to each head's accumulated ledger in the register's proportion (all to PPE if no intangibles ledger)
    far_head = {h: sum((c["dep"] for c in reg["cur"]["classes"] if c["head"] == h), D(0)) for h in ACC_DEP}
    parts = {"ppe": diff}
    if acc["intangible"] and far_head["intangible"] and (far_head["ppe"] + far_head["intangible"]):
        parts["intangible"] = (diff * far_head["intangible"] / (far_head["ppe"] + far_head["intangible"])).quantize(D("0.01"))
        parts["ppe"] = diff - parts["intangible"]
    lines = []
    for h, amt in parts.items():
        if not amt:
            continue
        a_lg = acc[h]
        if amt > 0:
            lines += [{"name": dep_lg["name"], "debit": str(amt), "credit": None}, {"name": a_lg["name"], "debit": None, "credit": str(amt)}]
        else:
            lines += [{"name": a_lg["name"], "debit": str(-amt), "credit": None}, {"name": dep_lg["name"], "debit": None, "credit": str(-amt)}]
    no = (ctx.db.scalar(select(func.max(FsAdjustment.entry_no)).where(FsAdjustment.set_id == s.id)) or 0) + 1
    adj = FsAdjustment(firm_id=s.firm_id, client_id=s.client_id, set_id=s.id, entry_no=no, date=s.period_to,
                       narration=f"Depreciation as per the fixed asset register ({reg['cur']['method'].upper()}): "
                                 f"{D(str(ck['far'])):,.2f} against {D(str(ck['books'])):,.2f} in the books",
                       lines=lines, created_by=ctx.user.id)
    ctx.db.add(adj)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fs.adjustment_add", "fs_adjustment", adj.id, client_id=s.client_id, org_id=s.org_id,
          after={"set": s.id, "entry": no, "from": "fixed asset register", "lines": lines})
    return {"ok": True, "adjustment": no}


# ---- the register as Excel ------------------------------------------------------------------------------
@router.get("/fs-sets/{sid}/far/excel")
def far_excel(sid: int, ctx: Ctx = Depends(current_ctx)):
    from app.fa.excel import workbook

    s = _set(ctx, sid)
    client = ctx.db.get(Client, s.client_id)
    reg = fa.register_for_set(ctx.db, s)
    data = workbook(client.name, s, reg)
    audit(ctx.db, ctx.user, "fa.excel", "fs_set", s.id, client_id=s.client_id, org_id=s.org_id)
    safe = "".join(ch for ch in client.name if ch.isalnum() or ch in " -_").strip().replace(" ", "-")[:40] or "company"
    return Response(data, media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{safe}-fixed-asset-register-{s.period_to:%Y-%m-%d}.xlsx"'})

