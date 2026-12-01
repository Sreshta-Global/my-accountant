"""Fixed asset register (FAR): assets from Zoho or an Excel sheet, depreciation (Companies Act SLM / WDV and Income Tax
WDV, with rates that change from a date), the check against the books, and the register as Excel.

The register belongs to the company's org and is kept across years; it is looked at through a financial statements
set, which gives the year and the trial balance to compare with."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.statements import XLSX
from app.core.audit import audit
from app.core.deps import Ctx, current_ctx, has_permission, require
from app.fa import service as fa
from app.fa import sources
from app.fa.rates import CLASS_BLOCK, CLASS_LABELS, CLASSES, IT_BLOCKS, Rates
from app.fs import service as fs
from app.fs.build import plain
from app.fs import tb as tbmod
from app.fs.catalog import format_of
from app.fs.suggest import suggest, type_key
from app.models import Client, FaAsset, FaImport, FsMapping, FsSet, Org

router = APIRouter(prefix="/api", tags=["fixed-assets"])
MOD = "fixed_assets"
D = Decimal
Z = Decimal(0)
BOOK_SUBS = set(CLASSES) | {"ppe_acc_dep", "int_amort", "dep"}  # the ledgers the register is compared with


@dataclass
class Scope:
    """A company's register for one year: the org, the year, and the financial statements set of that year if there is one
    (its trial balance and adjustments are then what the register is compared with)."""
    firm_id: int
    client_id: int
    org_id: int
    period_from: date
    period_to: date
    prior_from: date
    prior_to: date
    set: FsSet | None


def _years_back(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year - n)
    except ValueError:
        return d.replace(year=d.year - n, day=28)


def _scope(ctx: Ctx, oid: int, f: date, t: date, action: str = "view") -> Scope:
    org = ctx.db.get(Org, oid)
    if not org:
        raise HTTPException(404, "Org not found")
    require(ctx, org.client_id, MOD, action)
    if t < f or (t - f).days > 550:
        raise HTTPException(400, "Pick a year of up to 18 months")
    pf, pt = fs.prior_period(f, t)
    st = ctx.db.scalar(select(FsSet).where(FsSet.org_id == oid, FsSet.period_from == f, FsSet.period_to == t)
                       .order_by((FsSet.status == "draft").desc(), FsSet.id.desc()))
    return Scope(org.firm_id, org.client_id, oid,
                 f, t, pf, pt, st)


def _books_key(sc: Scope) -> str:
    return f"{sc.org_id}:{sc.period_from.isoformat()}:{sc.period_to.isoformat()}"


def _lgs(ctx: Ctx, sc: Scope) -> tuple[list[dict], str | None]:
    """The books' balances of the asset, accumulated depreciation and depreciation ledgers, with their mapping:
    from the financial statements set of the year if it has a trial balance, else from the last 'Compare with Zoho'."""
    if sc.set and fs.active_tb(ctx.db, sc.set, "cur"):
        client = ctx.db.get(Client, sc.client_id)
        return fs.ledgers(ctx.db, sc.set, format_of(client.entity_type), client.entity_type), "statements"
    client = ctx.db.get(Client, sc.client_id)
    snap = ((client.fa_settings or {}).get("books") or {}).get(_books_key(sc))
    if not snap:
        return [], None
    maps = fs.mappings(ctx.db, sc.org_id)
    out = []
    for r in snap["rows"]:
        k = tbmod.name_key(r["name"])
        m = maps.get(k)
        out.append({"key": k, "name": r["name"], "zoho_id": r.get("zoho_id"), "sub": m.sub if m else None,
                    "cur": D(str(r["debit"])) - D(str(r["credit"])),
                    "open": D(str(r["opening"])) if r.get("opening") is not None else None, "pri": None})
    return out, "zoho"


def _draft(ctx: Ctx, oid: int, f: date, t: date) -> Scope:
    sc = _scope(ctx, oid, f, t, "prepare")
    if sc.set and sc.set.status == "final":
        raise HTTPException(409, "The financial statements for this year are final. Reopen them to change the register.")
    return sc


def _import_out(i: FaImport | None) -> dict | None:
    if not i:
        return None
    return {"id": i.id, "source": i.source, "filename": i.filename, "rows": i.rows, "issues": i.issues or [],
            "created_at": i.created_at.isoformat()}


def _pending(ctx: Ctx, oid: int) -> FaImport | None:
    return ctx.db.scalar(select(FaImport).where(FaImport.org_id == oid, FaImport.status == "pending").order_by(FaImport.id.desc()))


def _row_out(r: dict) -> dict:
    a = r["asset"]
    return {"id": a["id"], "asset_no": a["asset_no"], "name": a["name"], "cls": a["cls"], "it_block": a["it_block"] or CLASS_BLOCK.get(a["cls"]),
            "it_block_own": a["it_block"], "vendor": a["vendor"], "bill_no": a["bill_no"], "bill_date": a["bill_date"],
            "put_to_use": a["put_to_use"], "cost": a["cost"], "units": a["units"], "ledger_name": a["ledger_name"], "source": a["source"],
            "opening": a["opening"], "life_own": a["life"], "residual_own": a["residual"], "rate_own": a["rate"],
            "disposal_date": a["disposal_date"], "sale_value": a["sale_value"], "note": a["note"],
            **{k: r[k] for k in ("open_cost", "add", "ded", "close_cost", "open_dep", "dep", "dep_out", "close_dep", "gain", "sale",
                                 "life", "residual", "rate", "rebuilt")},
            "nbv_open": r["open_cost"] - r["open_dep"], "nbv_close": r["close_cost"] - r["close_dep"], "as_per_books": r["note"]}


def _ledger_choices(ctx: Ctx, sc: Scope, lgs: list[dict]) -> list[dict]:
    """Ledgers that can be an asset class, accumulated depreciation or depreciation: from the Chart of Accounts (fixed /
    intangible asset types, or 'depreciation' / 'amortisation' in the name) and the books' balances. Never typed."""
    client = ctx.db.get(Client, sc.client_id)
    fmt = format_of(client.entity_type) or "llp"
    maps = fs.mappings(ctx.db, sc.org_id)
    bal = {lg["key"]: lg for lg in lgs}
    out = {}
    for k, a in fs.coa(ctx.db, sc.org_id).items():
        t = type_key(a.account_type)
        if t in ("fixed asset", "intangible asset") or re.search(r"depreciat|amorti", a.name.lower()) or (maps.get(k) and maps[k].sub in BOOK_SUBS):
            out[k] = {"key": k, "name": a.name, "type": a.account_type, "zoho_id": a.external_account_id}
    for k, lg in bal.items():
        if lg.get("sub") in BOOK_SUBS or k in out:
            out.setdefault(k, {"key": k, "name": lg["name"], "type": lg.get("type"), "zoho_id": lg.get("zoho_id")})
    res = []
    for k, o in out.items():
        m = maps.get(k)
        sg = None if (m and m.sub in BOOK_SUBS) else suggest(o["name"], o["type"], None, fmt, client.entity_type)
        if sg and sg["sub"] not in BOOK_SUBS:
            sg = None
        res.append({**o, "sub": m.sub if m else None, "suggestion": sg, "cur": (bal.get(k) or {}).get("cur")})
    return sorted(res, key=lambda o: o["name"].lower())


@router.get("/orgs/{oid}/far")
def get_far(oid: int, f: date, t: date, ctx: Ctx = Depends(current_ctx)):
    sc = _scope(ctx, oid, f, t)
    reg = fa.register_for_set(ctx.db, sc)
    lgs, books_from = _lgs(ctx, sc)
    cur = reg["cur"]
    in_year = {r["asset"]["id"] for r in cur["rows"]}
    others = [a for a in reg["assets"] if a["id"] not in in_year]
    client = ctx.db.get(Client, sc.client_id)
    snap = ((client.fa_settings or {}).get("books") or {}).get(_books_key(sc))
    out = {"scope": {"org_id": oid, "client_id": sc.client_id, "period_from": f, "period_to": t,
                     "set_id": sc.set.id if sc.set else None, "set_status": sc.set.status if sc.set else None},
           "can_prepare": has_permission(ctx, sc.client_id, MOD, "prepare") and not (sc.set and sc.set.status == "final"),
           "settings": {k: v for k, v in reg["settings"].items() if k not in ("books", "books_years")}, "rates": Rates(reg["settings"]).table(),
           "classes_list": [{"value": c, "label": CLASS_LABELS[c], "block": CLASS_BLOCK[c]} for c in CLASSES],
           "blocks_list": [{"value": k, "label": v} for k, v in IT_BLOCKS.items()],
           "book_subs": [{"value": c, "label": CLASS_LABELS[c]} for c in CLASSES]
           + [{"value": "ppe_acc_dep", "label": "Accumulated depreciation"}, {"value": "int_amort", "label": "Accumulated amortisation"},
              {"value": "dep", "label": "Depreciation (expense)"}],
           "rows": [_row_out(r) for r in cur["rows"]], "classes": cur["classes"], "total": cur["total"], "it": cur["it"],
           "history": {**reg["history"], "assets": {str(k): v for k, v in reg["history"]["assets"].items()},
                       "rates": {str(k): v for k, v in reg["history"]["rates"].items()}},
           "gain": cur["gain"],
           "outside_year": [{"id": a["id"], "asset_no": a["asset_no"], "name": a["name"], "cls": a["cls"], "bill_date": a["bill_date"],
                             "disposal_date": a["disposal_date"], "cost": a["cost"]} for a in others],
           "checks": _checks(sc, reg, lgs, books_from), "books_from": books_from,
           "books_at": snap.get("at") if snap and books_from == "zoho" else None,
           "ledgers": _ledger_choices(ctx, sc, lgs), "pending": _import_out(_pending(ctx, oid)),
           "zoho_linked": _zoho_linked(ctx, oid), "sources": _source_counts(reg["assets"]),
           "zoho_from": _zoho_from(ctx, sc.org_id, f), "zoho_to": t,
           "books_years": ((client.fa_settings or {}).get("books_years") or {}).get(str(oid))}
    return plain(out)


def _source_counts(assets: list[dict]) -> dict:
    out: dict[str, int] = {}
    for a in assets:
        k = a.get("source") or "manual"
        out[k] = out.get(k, 0) + 1
    return out


def _zoho_linked(ctx: Ctx, oid: int) -> bool:
    from app.zoho.connection import conn_for

    return bool(conn_for(ctx.db, oid))


class LedgerMap(BaseModel):
    key: str
    sub: str | None


class LedgersIn(BaseModel):
    items: list[LedgerMap]


@router.put("/orgs/{oid}/far/ledgers")
def set_ledgers(oid: int, body: LedgersIn, f: date, t: date, ctx: Ctx = Depends(current_ctx)):
    """Which ledger is which asset class, accumulated depreciation or depreciation. Kept with the company's ledger
    mapping, so the financial statements use the same."""
    sc = _draft(ctx, oid, f, t)
    lgs, _ = _lgs(ctx, sc)
    known = {o["key"]: o for o in _ledger_choices(ctx, sc, lgs)}
    maps = fs.mappings(ctx.db, oid)
    changes = []
    for it in body.items:
        o = known.get(it.key)
        if not o:
            raise HTTPException(400, "Pick the ledger from the Chart of Accounts (sync it from Zoho in Admin first)")
        if it.sub is not None and it.sub not in BOOK_SUBS:
            raise HTTPException(400, "Pick an asset class, accumulated depreciation or depreciation")
        m = maps.get(it.key)
        if it.sub is None:
            if m and m.sub in BOOK_SUBS:
                ctx.db.delete(m)
                changes.append({"ledger": o["name"], "from": m.sub, "to": None})
            continue
        if m is None:
            m = FsMapping(firm_id=sc.firm_id, org_id=oid, name_key=it.key, ledger_name=o["name"], sub=it.sub)
            ctx.db.add(m)
            maps[it.key] = m
            changes.append({"ledger": o["name"], "from": None, "to": it.sub})
        elif m.sub != it.sub:
            changes.append({"ledger": o["name"], "from": m.sub, "to": it.sub})
        m.sub, m.zoho_account_id, m.updated_by = it.sub, o.get("zoho_id"), ctx.user.id
    ctx.db.flush()
    if changes:
        audit(ctx.db, ctx.user, "fa.ledgers", "org", oid, client_id=sc.client_id, org_id=oid, after={"changes": changes})
    return {"saved": len(changes)}


@router.post("/orgs/{oid}/far/books")
def compare_with_zoho(oid: int, f: date, t: date, ctx: Ctx = Depends(current_ctx)):
    """Read this year's balances from Zoho's Trial Balance (read only) to compare the register with."""
    from app.zoho.client import ZohoError
    from app.zoho.connection import conn_for

    sc = _scope(ctx, oid, f, t, "prepare")
    org = ctx.db.get(Org, oid)
    if not conn_for(ctx.db, oid):
        raise HTTPException(400, "Link this org to Zoho first (Admin › Zoho Books)")
    try:
        rows, _, _ = fs.pull_zoho(ctx.db, org, f, t)
    except ZohoError as e:
        raise HTTPException(502, str(e)) from None
    client = ctx.db.get(Client, sc.client_id)
    st = dict(client.fa_settings or {})
    books = dict(st.get("books") or {})
    books[_books_key(sc)] = {"at": datetime.now(timezone.utc).isoformat(),
                             "rows": [{k: r.get(k) for k in ("name", "zoho_id", "type", "debit", "credit", "opening")} for r in rows]}
    st["books"] = books
    client.fa_settings = st
    audit(ctx.db, ctx.user, "fa.books_read", "org", oid, client_id=sc.client_id, org_id=oid, after={"from": f, "to": t, "ledgers": len(rows)})
    return {"ledgers": len(rows)}


@router.post("/orgs/{oid}/far/books-years")
def compare_years_with_zoho(oid: int, f: date, t: date, ctx: Ctx = Depends(current_ctx)):
    """Zoho's Trial Balance at each year end the register covers (at most the last 10), read only: cost of each asset
    class and accumulated depreciation, to set the register's WDV against year by year."""
    from app.zoho.client import ZohoError
    from app.zoho.connection import conn_for

    sc = _scope(ctx, oid, f, t, "prepare")
    org = ctx.db.get(Org, oid)
    if not conn_for(ctx.db, oid):
        raise HTTPException(400, "Link this org to Zoho first (Admin › Zoho Books)")
    reg = fa.register_for_set(ctx.db, sc)
    years = [(y["from"], y["to"]) for y in reg["history"]["years"]][-10:] or [(f, t)]
    out = {}
    for ys, ye in years:
        try:
            rows, _, _ = fs.pull_zoho(ctx.db, org, ys, ye)
        except ZohoError as e:
            raise HTTPException(502, f"{ye:%d-%b-%Y}: {e}") from None
        subs = {lg["zoho_id"]: lg.get("sub") for lg in _ledger_choices(ctx, sc, []) if lg.get("zoho_id")}
        maps = fs.mappings(ctx.db, oid)
        cost, dep = {}, Z
        for r in rows:
            m = maps.get(tbmod.name_key(r["name"]))
            sub = (m.sub if m else None) or subs.get(r.get("zoho_id"))
            bal = D(str(r.get("debit") or 0)) - D(str(r.get("credit") or 0))
            if sub in CLASSES:
                cost[sub] = cost.get(sub, Z) + bal
            elif sub in ("ppe_acc_dep", "int_amort"):
                dep -= bal
        tot = sum(cost.values(), Z)
        out[ye.isoformat()] = {"cost": str(tot), "acc_dep": str(dep), "wdv": str(tot - dep),
                               "classes": {k: str(v) for k, v in cost.items()}}
    client = ctx.db.get(Client, sc.client_id)
    st = dict(client.fa_settings or {})
    by = dict(st.get("books_years") or {})
    by[str(oid)] = {"at": datetime.now(timezone.utc).isoformat(), "years": {**((by.get(str(oid)) or {}).get("years") or {}), **out}}
    st["books_years"] = by
    client.fa_settings = st
    audit(ctx.db, ctx.user, "fa.books_years_read", "org", oid, client_id=sc.client_id, org_id=oid, after={"years": list(out)})
    return {"years": len(out)}


# ---- reading assets in ------------------------------------------------------------------------------
def _known_refs(ctx: Ctx, org_id: int) -> set[tuple]:
    out = set()
    for ref in ctx.db.scalars(select(FaAsset.source_ref).where(FaAsset.org_id == org_id)):
        if ref:
            out.add((ref.get("type"), str(ref.get("id")), str(ref.get("line"))))
    return out


SOURCE_LABEL = {"zoho": "Zoho", "upload": "an uploaded sheet", "manual": "added by hand"}


def _mark_overlaps(ctx: Ctx, org_id: int, source: str, rows: list[dict], issues: list[str]) -> None:
    """Rows that look like an asset already in the register from another source (same cost to the rupee, bought within
    a year of each other) start unticked, so the same asset isn't counted twice when a register is uploaded after
    reading Zoho, or the other way round."""
    if source == "upload":  # an uploaded register replaces the whole register when kept
        return
    others = [a for a in ctx.db.scalars(select(FaAsset).where(FaAsset.org_id == org_id)) if (a.source or "manual") != source]
    if not others:
        return
    used: set[int] = set()
    n = 0
    for r in rows:
        if r.get("kind") != "asset" or r.get("duplicate"):
            continue
        try:
            cost = D(str(r.get("cost") or 0))
        except InvalidOperation:
            continue
        on = _d(r.get("put_to_use")) or _d(r.get("bill_date"))
        best = None
        for a in others:
            if a.id in used or abs(D(a.cost) - cost) > 2:
                continue
            gap = abs(((a.put_to_use or a.bill_date) - on).days) if on and (a.put_to_use or a.bill_date) else 0
            if gap <= 366 and (best is None or gap < best[0]):
                best = (gap, a)
        if best:
            a = best[1]
            used.add(a.id)
            r["keep"] = False
            r["overlap"] = {"id": a.id, "asset_no": a.asset_no, "name": a.name, "source": a.source or "manual"}
            n += 1
    if n:
        src = " and ".join(sorted({SOURCE_LABEL.get(r["overlap"]["source"], r["overlap"]["source"]) for r in rows if r.get("overlap")}))
        verb = "look like assets" if n != 1 else "looks like an asset"
        issues.insert(0, f"{n} row{'s' if n != 1 else ''} {verb} already in the register (from {src}), so "
                         f"{'they are' if n != 1 else 'it is'} left unticked and not counted twice. Tick a row only if it "
                         "is a different asset.")


def _new_import(ctx: Ctx, s: Scope, source: str, rows: list[dict], issues: list[str], filename: str | None = None) -> dict:
    _mark_overlaps(ctx, s.org_id, source, rows, issues)
    for old in ctx.db.scalars(select(FaImport).where(FaImport.org_id == s.org_id, FaImport.status == "pending")):
        old.status = "discarded"
    i = FaImport(firm_id=s.firm_id, client_id=s.client_id, org_id=s.org_id, source=source, filename=filename, rows=rows,
                 issues=issues, created_by=ctx.user.id)
    ctx.db.add(i)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fa.import_read", "fa_import", i.id, client_id=s.client_id, org_id=s.org_id,
          after={"source": source, "file": filename, "rows": len(rows), "issues": issues[:20]})
    return _import_out(i)


def _zoho_from(ctx: Ctx, org_id: int, period_from: date) -> date:
    """Where reading Zoho starts unless the person picks a date: the day after the financial year of the latest asset in
    an uploaded register (the sheet covers everything up to then), else ten years back."""
    last = max((max(d for d in (a.bill_date, a.put_to_use) if d)
                for a in ctx.db.scalars(select(FaAsset).where(FaAsset.org_id == org_id, FaAsset.source == "upload"))), default=None)
    if not last:
        return _years_back(period_from, 9)
    return date(last.year + (1 if last.month >= 4 else 0), 4, 1)


@router.post("/orgs/{oid}/far/zoho")
def far_from_zoho(oid: int, f: date, t: date, start: date | None = None, end: date | None = None, mode: str = "date",
                  method: str | None = None, ctx: Ctx = Depends(current_ctx)):
    """Only the cost of each asset comes from Zoho (bill, expense or journal line); its depreciation is worked out.

    mode "inception": as far back as Zoho goes (10 years); "date": from `start`. When the register holds nothing from
    before the start, what the ledgers held the day before comes in as an opening line per ledger."""
    from app.zoho.client import ZohoError
    from app.zoho.connection import client_for, conn_for

    s = _draft(ctx, oid, f, t)
    org = ctx.db.get(Org, s.org_id)
    if not conn_for(ctx.db, org.id):
        raise HTTPException(400, "Link this org to Zoho first (Admin › Zoho Books), or upload the register as Excel")
    lgs = [lg for lg in _ledger_choices(ctx, s, _lgs(ctx, s)[0]) if lg.get("sub") in CLASSES]
    if not lgs:
        raise HTTPException(400, "No ledger is set to an asset class yet. Pick the class of each fixed asset ledger under "
                                 "Asset ledgers first.")
    if method is not None:
        if method not in ("slm", "wdv", "it"):
            raise HTTPException(400, "Pick the method of depreciation")
        client = ctx.db.get(Client, s.client_id)
        client.fa_settings = {**(client.fa_settings or {}), "book_method": method}
    end = end or s.period_to
    if mode == "inception":
        start = _years_back(end, 10) + timedelta(days=1)
    start = start or _zoho_from(ctx, s.org_id, s.period_from)
    if end < start:
        raise HTTPException(400, "The 'to' date is before the 'from' date")
    if start < _years_back(end, 10):
        raise HTTPException(400, "Zoho gives at most 10 years of a ledger's entries; pick a later 'from' date")
    held = [a for a in ctx.db.scalars(select(FaAsset).where(FaAsset.org_id == s.org_id)) if (a.put_to_use or a.bill_date) < start]
    dep_lgs = [lg for lg in _ledger_choices(ctx, s, _lgs(ctx, s)[0]) if lg.get("sub") in ("ppe_acc_dep", "int_amort")]
    try:
        rows, notes = sources.pull_zoho(client_for(ctx.db, org.id), lgs, start, end, acc_dep=dep_lgs, opening=not held)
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
    if any((r.get("source_ref") or {}).get("type") == "balance" for r in rows):
        issues.insert(0, "Zoho gives at most 10 years, so anything older comes in as Zoho's opening balance."
                      if mode == "inception" else
                      f"What the ledgers held on {start - timedelta(days=1):%d-%b-%Y} comes in as one opening line per ledger.")
    issues.append(f"Read the fixed asset ledgers' entries from {start:%d-%b-%Y} to {end:%d-%b-%Y}. Only the cost comes "
                  "from Zoho; depreciation is worked out in the register.")
    return _new_import(ctx, s, "zoho", rows, issues)


@router.get("/fa/template")
def far_template(ctx: Ctx = Depends(current_ctx)):
    return Response(sources.template(), media_type=XLSX,
                    headers={"Content-Disposition": 'attachment; filename="fixed-asset-register-template.xlsx"'})


@router.post("/orgs/{oid}/far/upload")
async def far_upload(oid: int, f: date, t: date, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, oid, f, t)
    data = await file.read()
    name = Path(file.filename or "assets.xlsx").name
    if Path(name).suffix.lower() not in (".xlsx", ".xlsm"):
        raise HTTPException(400, "Upload the register as Excel (.xlsx), filled in from the template")
    try:
        rows = sources.read_excel(data, before=s.period_from)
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
    replaced = []
    if i.source == "upload":  # the uploaded register takes the place of everything in the register before it
        replaced = list(ctx.db.scalars(select(FaAsset).where(FaAsset.org_id == i.org_id)))
        if replaced:
            audit(ctx.db, ctx.user, "fa.register_replace", "fa_import", i.id, client_id=i.client_id, org_id=i.org_id,
                  before={"assets": [_snap(a) for a in replaced][:500]})
        for a in replaced:
            ctx.db.delete(a)
        ctx.db.flush()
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
                    cost=cost, units=_dec(r.get("units"), "Units"), ledger_name=r.get("ledger_name"), source=i.source, source_ref=r.get("source_ref"), opening=opening,
                    life=_dec(r.get("life"), "Life"), residual=_dec(r.get("residual"), "Residual"), rate=_dec(r.get("rate"), "Rate"),
                    disposal_date=_d(r.get("disposal_date")), sale_value=_dec(r.get("sale_value"), "Sale value"),
                    note=r.get("note"), created_by=ctx.user.id)
        if r.get("years"):  # past years' depreciation as in the uploaded register
            a.overrides = {ye: {"dep": v.get("dep"), "wdv": v.get("wdv"), "src": "sheet"} for ye, v in r["years"].items()
                           if v.get("dep") not in (None, "") or v.get("wdv") not in (None, "")}
        if r.get("rate_sheet") and a.rate is None:
            now = Rates(fa.settings_of(ctx.db.get(Client, i.client_id))).it(r.get("it_block") or CLASS_BLOCK.get(cls, "plant"), date.today())
            if D(r["rate_sheet"]) != now:
                a.rate = D(r["rate_sheet"])  # the register's own rate for this asset
        if not r.get("asset_no"):
            no += 1
        ctx.db.add(a)
        made.append(a)
    i.status = "kept"
    ctx.db.flush()
    audit(ctx.db, ctx.user, "fa.import_keep", "fa_import", i.id, client_id=i.client_id, org_id=i.org_id,
          after={"assets": [{"no": a.asset_no, "name": a.name, "cost": str(a.cost), "class": a.cls} for a in made][:500],
                 "disposed": disposed})
    return {"kept": len(made), "disposed": len(disposed), "replaced": len(replaced)}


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
    units: str | None = None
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
    a.units = _dec(b.units, "Units")
    a.opening = {"as_at": b.opening_as_at.isoformat(), "acc_dep": str(acc)} if acc is not None else None
    a.life, a.residual, a.rate = _dec(b.life, "Life"), _dec(b.residual, "Residual value"), _dec(b.rate, "Rate")
    a.disposal_date, a.sale_value = b.disposal_date, _dec(b.sale_value, "Sale value")
    a.note = b.note or None


def _snap(a: FaAsset) -> dict:
    return plain({k: (v.isoformat() if isinstance(v, date) else v) for k, v in fa.as_dict(a).items() if k not in ("acquired",)})


@router.post("/orgs/{oid}/far/assets")
def add_asset(oid: int, f: date, t: date, body: AssetIn, ctx: Ctx = Depends(current_ctx)):
    s = _draft(ctx, oid, f, t)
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


@router.delete("/orgs/{oid}/far/assets")
def delete_assets_from(oid: int, f: date, t: date, source: str, ctx: Ctx = Depends(current_ctx)):
    """Take out every asset that came from one source (say the ones read from Zoho, when the firm's own register was
    uploaded as well). The person confirms this in the app first."""
    s = _draft(ctx, oid, f, t)
    gone = [a for a in ctx.db.scalars(select(FaAsset).where(FaAsset.org_id == s.org_id)) if (a.source or "manual") == source]
    audit(ctx.db, ctx.user, "fa.assets_delete_source", "org", s.org_id, client_id=s.client_id, org_id=s.org_id,
          before={"source": source, "assets": [_snap(a) for a in gone][:500]})
    for a in gone:
        ctx.db.delete(a)
    return {"deleted": len(gone)}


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
    if body.book_method not in ("slm", "wdv", "it"):
        raise HTTPException(400, "Prepare the register on SLM or WDV (Companies Act), or on Income Tax rates only")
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
    before = {k: v for k, v in (c.fa_settings or {}).items() if k != "books"}
    c.fa_settings = {**data, "books": (c.fa_settings or {}).get("books") or {},  # keep the balances read from Zoho
                     "books_years": (c.fa_settings or {}).get("books_years") or {}}
    audit(ctx.db, ctx.user, "fa.settings", "client", c.id, client_id=c.id, before=before, after=data)
    return data


# ---- differences with the books ------------------------------------------------------------------------
class CheckIn(BaseModel):
    check: str
    action: str  # use_books | balancing_item


@router.post("/orgs/{oid}/far/resolve")
def resolve(oid: int, f: date, t: date, body: CheckIn, ctx: Ctx = Depends(current_ctx)):
    """Act on a difference between the register and the books, after the user confirmed it in the pop-up."""
    s = _draft(ctx, oid, f, t)
    reg = fa.register_for_set(ctx.db, s)
    lgs, books_from = _lgs(ctx, s)
    found = {c["id"]: c for c in _checks(s, reg, lgs, books_from)}
    ck = found.get(body.check)
    if not ck:
        raise HTTPException(409, "That difference is no longer there; reload the page")
    if body.action not in ck["actions"]:
        raise HTTPException(400, "That can't be done for this difference")
    if body.action == "use_books":
        changes = fa.use_books(ctx.db, s, ck, reg)
        audit(ctx.db, ctx.user, "fa.use_books", "org", oid, client_id=s.client_id, org_id=s.org_id,
              after={"check": ck["what"], "books": str(ck["books"]), "register": str(ck["far"]), "changes": changes[:500]})
        return {"ok": True, "changed": len(changes)}
    if body.action == "balancing_item":
        a = fa.balancing_item(ctx.db, s, ck, ctx.user.id)
        audit(ctx.db, ctx.user, "fa.balancing_item", "fa_asset", a.id, client_id=s.client_id, org_id=s.org_id, after=_snap(a))
        return {"ok": True, "asset": a.asset_no}
    raise HTTPException(400, "That can't be done for this difference")


def _checks(sc: Scope, reg: dict, lgs: list[dict], books_from: str | None) -> list[dict]:
    """The differences with the books. The register is only compared; nothing is written to Zoho or Tally from it."""
    return fa.checks(reg, lgs, bool(books_from))


# ---- the register as Excel ------------------------------------------------------------------------------
@router.get("/orgs/{oid}/far/excel")
def far_excel(oid: int, f: date, t: date, ctx: Ctx = Depends(current_ctx)):
    from app.fa.excel import workbook

    s = _scope(ctx, oid, f, t)
    client = ctx.db.get(Client, s.client_id)
    reg = fa.register_for_set(ctx.db, s)
    data = workbook(client.name, s, reg)
    audit(ctx.db, ctx.user, "fa.excel", "org", oid, client_id=s.client_id, org_id=s.org_id)
    safe = "".join(ch for ch in client.name if ch.isalnum() or ch in " -_").strip().replace(" ", "-")[:40] or "company"
    return Response(data, media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{safe}-fixed-asset-register-{s.period_to:%Y-%m-%d}.xlsx"'})

