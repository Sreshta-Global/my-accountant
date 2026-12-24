"""Marketplace sales (Amazon, Flipkart, Myntra, or any channel through the common template): settings, reading the reports
through column mappings, sales batches of invoices and credit notes, and settlements posted as receipts, credit-note
applications, a TCS / TDS journal and a vendor payment for the marketplace's charges."""

from __future__ import annotations

import re
import threading
import time
from decimal import Decimal
from datetime import date
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select

from app.core.audit import audit
from app.core.config import get_settings
from app.core.deps import Ctx, current_ctx, require
from app.core.storage import scan_for_viruses, storage
from app.models import (Client, Customer, DepositAccount, EcoPayout, EcoSettlement, Job, LedgerAccount, Org, SalesBatch, SalesInvoice, SourceProfile, Upload,
                        Vendor, ZohoPost)
from app.bills.service import norm_no
from app.sales import eco, eco_service as es
from app.sales.eco_formats import MARKETPLACES, SALES_FIELDS, SETTLEMENT_FIELDS
from app.sales.eco_read import EcoError, columns_of
from app.sales.eco_template import TEMPLATE_NAME, build_template
from app.zoho import client as zc
from app.zoho import post as zp
from app.zoho.connection import client_for

router = APIRouter(prefix="/api", tags=["marketplace"])
MOD = "sales"
EXT = (".csv", ".xlsx", ".xlsm", ".txt", ".tsv")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _org(ctx: Ctx, org_id: int, action: str = "view") -> Org:
    o = ctx.db.get(Org, org_id)
    if not o:
        raise HTTPException(404, "Org not found")
    require(ctx, o.client_id, MOD, action)
    return o


def _org_of_client(ctx: Ctx, client_id: int, org_id: int, action: str) -> Org:
    require(ctx, client_id, MOD, action)
    o = ctx.db.get(Org, org_id)
    if not o or o.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    return o


def _kind(kind: str) -> str:
    if kind not in ("sales", "settlement"):
        raise HTTPException(400, "kind is sales or settlement")
    return kind


# ---- settings -----------------------------------------------------------------------------------
@router.get("/orgs/{org_id}/eco-settings")
def get_settings_(org_id: int, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id)
    cfg = es.settings(ctx.db, o.id)
    customers = {c.name: c for c in ctx.db.scalars(select(Customer).where(Customer.org_id == o.id, Customer.is_active))}
    used = sorted(set(MARKETPLACES) | set((cfg.get("names") or {}).keys()) | set((cfg.get("vendors") or {}).keys()))
    return {
        "settings": cfg, "marketplaces": used, "modes": list(es.MODES),
        "company_gstin": (lambda c: c.gstin.strip().upper() if c and c.gstin and len(c.gstin.strip()) == 15 else None)(
            ctx.db.get(Client, o.client_id)),
        "registrations": es.registrations(ctx.db, o.id),
        "locations": o.locations or [], "gst_locations": {g: es.location_of(ctx.db, o, g) for g in es.registrations(ctx.db, o.id)},
        "b2c": {m: {"name": es.b2c_name(cfg, m), "in_zoho": es.b2c_name(cfg, m) in customers} for m in used},
        "vendors": [{"id": v.id, "name": v.name, "gstin": v.gstin} for v in ctx.db.scalars(
            select(Vendor).where(Vendor.org_id == o.id, Vendor.is_active).order_by(Vendor.name))],
        "accounts": [{"id": a.id, "name": a.name, "account_type": a.account_type} for a in ctx.db.scalars(
            select(LedgerAccount).where(LedgerAccount.org_id == o.id, LedgerAccount.is_active).order_by(LedgerAccount.account_type, LedgerAccount.name))],
        "banks": [{"id": d.id, "name": d.name} for d in ctx.db.scalars(
            select(DepositAccount).where(DepositAccount.org_id == o.id, DepositAccount.is_active).order_by(DepositAccount.name))],
    }


class SettingsIn(BaseModel):
    customer_mode: str = "marketplace"
    common_name: str = "E-commerce B2C"
    names: dict[str, str] = {}
    vendors: dict[str, int | None] = {}
    tcs_account_id: int | None = None
    tds_account_id: int | None = None
    reimburse_account_id: int | None = None
    fee_refund_account_id: int | None = None
    post_fees: bool = True
    unmatched: dict[str, str] = {}
    reimbursement_rules: list[dict] = []
    apply_bills: bool = True
    gstins: list[str] = []
    hsn_map: dict[str, str] = {}
    item_map: dict[str, str] = {}
    default_item: str | None = None
    gst_locations: dict[str, str | None] | None = None  # GSTIN -> Zoho location_id its documents are posted under
    # left out (None) = kept as saved, so an older screen doesn't wipe them
    numbering: dict[str, dict] | None = None  # marketplace -> {"prefix", "suffix", "when": "clash" | "always"}
    warehouses: list[dict] | None = None  # [{"code", "gstin"}]
    states: dict[str, str] | None = None  # state spelling -> Zoho state code
    rates: dict[str, dict] | None = None  # marketplace -> {"tds", "tcs"} percent
    settlement_accounts: dict[str, int | None] | None = None  # marketplace -> clearing account (DepositAccount id)
    discount_account_id: int | None = None
    lock_date: str | None = None
    settlement: dict[str, dict] | None = None  # marketplace -> {transfers, payout_bank_id, fee_bills, tds_tcs, tds_tcs_entry}
    products: list[dict] | None = None  # product master: [{"key", "item", "hsn", "rate"}]
    channels: dict[str, dict] | None = None  # marketplace -> eco_rules.channel()
    inclusive_default: bool | None = None
    tolerance: float | None = None
    debit_note_earlier: str | None = None  # "net" | "debit_note"
    store_credit: dict | None = None  # {"mode": "credit_note" | "liability", "account_id"}


NEW_KEYS = ("numbering", "warehouses", "states", "rates", "settlement_accounts", "discount_account_id", "lock_date", "settlement", "products", "channels", "inclusive_default", "tolerance", "debit_note_earlier", "store_credit")


@router.put("/orgs/{org_id}/eco-settings")
def put_settings(org_id: int, body: SettingsIn, ctx: Ctx = Depends(current_ctx)):
    o = _org(ctx, org_id, "approve")
    if body.customer_mode not in es.MODES:
        raise HTTPException(400, "Pick how marketplace sales are billed")
    for vid in body.vendors.values():
        if vid is not None:
            v = ctx.db.get(Vendor, vid)
            if not v or v.org_id != o.id:
                raise HTTPException(400, "Pick the vendor from this company's vendor list")
    for r in body.reimbursement_rules:
        if (r.get("to") or "") not in ("account", "vendor credit") or not str(r.get("match") or "").strip():
            raise HTTPException(400, "Each reimbursement rule needs some text to match and goes to an account or a vendor credit")
    for aid in (body.tcs_account_id, body.tds_account_id, body.reimburse_account_id, body.fee_refund_account_id):
        if aid is not None:
            a = ctx.db.get(LedgerAccount, aid)
            if not a or a.org_id != o.id:
                raise HTTPException(400, "Pick the account from this company's Chart of Accounts")
    before = es.settings(ctx.db, o.id)
    cfg = body.model_dump()
    sent = body.model_fields_set
    for k in NEW_KEYS:
        if k not in sent:
            cfg[k] = before.get(k)
    cfg.update(_rule_settings(ctx, o, cfg))
    cfg["names"] = {k.strip(): v.strip()[:200] for k, v in body.names.items() if k.strip() and v.strip()}
    cfg["vendors"] = {k: v for k, v in body.vendors.items() if v}
    cfg["common_name"] = body.common_name.strip()[:200] or "E-commerce B2C"
    cfg["gstins"] = _gstins(ctx, o, body.gstins)
    hm = {}
    for k, v in body.hsn_map.items():
        k, v = re.sub(r"\D", "", k), re.sub(r"\D", "", v)
        if not k:
            continue
        if len(v) < 6 or len(v) > 8:
            raise HTTPException(400, f"HSN {k}: the full code has 6 to 8 digits")
        hm[k] = v
    cfg["hsn_map"] = hm
    cfg["item_map"] = {k.strip()[:100]: v.strip()[:200] for k, v in body.item_map.items() if k.strip() and v.strip()}
    cfg["default_item"] = (body.default_item or "").strip()[:200] or None
    cfg.pop("gst_locations", None)
    if body.gst_locations is not None:
        ids = {str(x.get("location_id")) for x in o.locations or []}
        m = {}
        for g, lid in body.gst_locations.items():
            if not lid:
                continue
            if str(lid) not in ids:
                raise HTTPException(400, "Pick the location from this org's Zoho locations (run Sync from Zoho first)")
            m[g.strip().upper()] = str(lid)
        before_loc = dict(o.gst_locations or {})
        o.gst_locations = m
        if before_loc != m:
            audit(ctx.db, ctx.user, "eco.gst_locations", "org", o.id, client_id=o.client_id, org_id=o.id, before=before_loc, after=m)
    out = es.save_settings(ctx.db, o, cfg)
    audit(ctx.db, ctx.user, "eco.settings", "org", o.id, client_id=o.client_id, org_id=o.id,
          before={k: before.get(k) for k in cfg}, after={k: out.get(k) for k in cfg})
    return get_settings_(org_id, ctx)


def _rule_settings(ctx: Ctx, o: Org, cfg: dict) -> dict:
    """Checks and tidies the settings-driven rules (app/sales/eco_rules.py)."""
    from datetime import date as _date

    from app.export.zoho_bills import STATES

    out: dict = {}
    num = {}
    for m, n in (cfg.get("numbering") or {}).items():
        n = n or {}
        pre, suf = str(n.get("prefix") or "").strip()[:20], str(n.get("suffix") or "").strip()[:20]
        if re.search(r"[^A-Za-z0-9/_.-]", pre + suf):
            raise HTTPException(400, f"{m}: prefix and suffix may hold letters, digits and / - _ . only")
        when = n.get("when") or "clash"
        if when not in ("clash", "always", "sequence"):
            raise HTTPException(400, f"{m}: apply the prefix / suffix always, only when Zoho already has the number, or number in sequence")
        if pre or suf or when == "sequence":
            num[m.strip()] = {"prefix": pre, "suffix": suf, "when": when}
    out["numbering"] = num
    regs = set(es.registrations(ctx.db, o.id))
    wh, seen = [], set()
    for w in cfg.get("warehouses") or []:
        code, g = str(w.get("code") or "").strip().upper()[:20], str(w.get("gstin") or "").strip().upper()
        if not code and not g:
            continue
        if not code:
            raise HTTPException(400, f"Give the warehouse code for GSTIN {g}")
        if g not in regs:
            raise HTTPException(400, f"Warehouse {code}: pick one of the company's GSTINs ({', '.join(sorted(regs)) or 'none set'})")
        if code in seen:
            raise HTTPException(400, f"Warehouse {code} is listed twice")
        seen.add(code)
        wh.append({"code": code, "gstin": g})
    out["warehouses"] = wh
    zcodes = set(STATES.values())
    st = {}
    for k, v in (cfg.get("states") or {}).items():
        k, v = str(k).strip()[:60], str(v or "").strip().upper()
        if not k:
            continue
        if v not in zcodes:
            raise HTTPException(400, f"State {k!r}: give the Zoho state code (e.g. KL, TS, AD, OD), not {v or 'nothing'}")
        st[k] = v
    out["states"] = st
    rt = {}
    for m, r in (cfg.get("rates") or {}).items():
        r = r or {}
        x = {}
        for k in ("tds", "tcs"):
            if r.get(k) in (None, ""):
                continue
            try:
                f = float(r[k])
            except (TypeError, ValueError):
                raise HTTPException(400, f"{m}: the {k.upper()} rate is a percent, e.g. 0.1") from None
            if not 0 <= f <= 5:
                raise HTTPException(400, f"{m}: the {k.upper()} rate should be between 0 and 5 percent")
            x[k] = f
        if x:
            rt[m.strip()] = x
    out["rates"] = rt
    sa = {}
    for m, did in (cfg.get("settlement_accounts") or {}).items():
        if not did:
            continue
        d = ctx.db.get(DepositAccount, did)
        if not d or d.org_id != o.id:
            raise HTTPException(400, f"{m}: pick the settlement account from this company's accounts")
        sa[m.strip()] = did
    out["settlement_accounts"] = sa
    if cfg.get("discount_account_id") is not None:
        a = ctx.db.get(LedgerAccount, cfg["discount_account_id"])
        if not a or a.org_id != o.id:
            raise HTTPException(400, "Pick the Sales Discount account from this company's Chart of Accounts")
    lk = (cfg.get("lock_date") or "").strip() or None
    if lk:
        try:
            _date.fromisoformat(lk)
        except ValueError:
            raise HTTPException(400, "Books locked up to: give a date (YYYY-MM-DD)") from None
    out["lock_date"] = lk
    st_ = {}
    for m, r in (cfg.get("settlement") or {}).items():
        r = r or {}
        bid = r.get("payout_bank_id") or None
        if bid:
            d = ctx.db.get(DepositAccount, bid)
            if not d or d.org_id != o.id:
                raise HTTPException(400, f"{m}: pick the bank payouts reach from this company's accounts")
        if r.get("transfers") and not bid:
            raise HTTPException(400, f"{m}: pick the bank payouts reach, to book them as transfers")
        entry = r.get("tds_tcs_entry") or "transfer"
        if entry not in ("transfer", "journal"):
            raise HTTPException(400, f"{m}: TDS / TCS go to the receivables as a transfer or a journal")
        x = {"transfers": bool(r.get("transfers")), "payout_bank_id": bid, "fee_bills": bool(r.get("fee_bills")),
             "tds_tcs": bool(r.get("tds_tcs")), "tds_tcs_entry": entry}
        if x["transfers"] or x["fee_bills"] or x["tds_tcs"] or bid:
            st_[m.strip()] = x
    out["settlement"] = st_
    from app.sales.eco_rules import master_rate, pkey

    pr, seen_p = [], set()
    for p in cfg.get("products") or []:
        key = str(p.get("key") or "").strip()[:200]
        if not key:
            continue
        if pkey(key) in seen_p:
            raise HTTPException(400, f"Product {key} is listed twice")
        seen_p.add(pkey(key))
        hsn = re.sub(r"\D", "", str(p.get("hsn") or ""))
        if hsn and not 6 <= len(hsn) <= 8:
            raise HTTPException(400, f"Product {key}: the HSN needs 6 to 8 digits")
        rate = str(p.get("rate") if p.get("rate") is not None else "").strip()
        if rate and master_rate({"rate": rate})[0] is None:
            raise HTTPException(400, f"Product {key}: the GST rate is a percent (0, 5, 12, 18, 28) or exempt / nil")
        pr.append({"key": key, "item": str(p.get("item") or "").strip()[:200] or None, "hsn": hsn or None, "rate": rate or None})
    out["products"] = pr
    chs = {}
    for m, c in (cfg.get("channels") or {}).items():
        c = c or {}
        x: dict = {}
        if c.get("inclusive") is not None:
            x["inclusive"] = bool(c["inclusive"])
        if str(c.get("date_column") or "").strip():
            x["date_column"] = str(c["date_column"]).strip()[:100]
        if c.get("repeated_total") in ("yes", "no"):
            x["repeated_total"] = c["repeated_total"]
        if c.get("receipts") == "day":
            x["receipts"] = "day"
        for k, lo, hi in (("tolerance", 0, 100), ("start_seq", 1, 10**9)):
            if c.get(k) not in (None, ""):
                try:
                    v = float(c[k])
                except (TypeError, ValueError):
                    raise HTTPException(400, f"{m}: {k.replace('_', ' ')} is a number") from None
                if not lo <= v <= hi:
                    raise HTTPException(400, f"{m}: {k.replace('_', ' ')} should be between {lo} and {hi}")
                x[k] = int(v) if k == "start_seq" else v
        ops = {str(g).strip().upper(): str(v).strip()[:200] for g, v in (c.get("operators") or {}).items() if str(v or "").strip()}
        if ops:
            x["operators"] = ops
        for k in ("cod_account_id", "fee_account_id"):
            if c.get(k):
                ok = ctx.db.get(DepositAccount, c[k]) if k == "cod_account_id" else ctx.db.get(LedgerAccount, c[k])
                if not ok or ok.org_id != o.id:
                    raise HTTPException(400, f"{m}: pick the {'COD' if k.startswith('cod') else 'fee'} account from this company's accounts")
                x[k] = c[k]
        acc = {}
        for meth, aid in (c.get("accounts") or {}).items():
            if not aid or not str(meth).strip():
                continue
            d = ctx.db.get(DepositAccount, aid)
            if not d or d.org_id != o.id:
                raise HTTPException(400, f"{m}: pick the account for {meth} from this company's accounts")
            acc[str(meth).strip()[:60]] = aid
        if acc:
            x["accounts"] = acc
        words = {str(t).strip()[:60]: v for t, v in (c.get("methods") or {}).items() if str(t).strip() and v}
        for t, v in words.items():
            if v not in ("store_credit", "cod", "gateway"):
                raise HTTPException(400, f"{m}: payment method {t!r} is store_credit, cod or gateway")
        if words:
            x["methods"] = words
        if x:
            chs[m.strip()] = x
    out["channels"] = chs
    sc = cfg.get("store_credit") or {}
    mode = sc.get("mode") or "credit_note"
    if mode not in ("credit_note", "liability"):
        raise HTTPException(400, "Store credit is booked as a Sales Discount credit note or from a liability account")
    if sc.get("account_id"):
        d = ctx.db.get(DepositAccount, sc["account_id"])
        if not d or d.org_id != o.id:
            raise HTTPException(400, "Pick the store-credit liability account from this company's accounts")
    out["store_credit"] = {"mode": mode, "account_id": sc.get("account_id") or None}
    out["inclusive_default"] = True if cfg.get("inclusive_default") is None else bool(cfg["inclusive_default"])
    tol = cfg.get("tolerance")
    out["tolerance"] = 1 if tol in (None, "") else max(0.0, min(float(tol), 100.0))
    out["debit_note_earlier"] = cfg.get("debit_note_earlier") if cfg.get("debit_note_earlier") in ("net", "debit_note") else "net"
    return out


@router.get("/orgs/{org_id}/eco-settings/file")
def settings_file(org_id: int, ctx: Ctx = Depends(current_ctx)):
    """The company's marketplace settings as a JSON file, to keep, edit, or load into the app again."""
    import json

    from fastapi.responses import Response

    o = _org(ctx, org_id)
    cfg = {k: v for k, v in es.settings(ctx.db, o.id).items() if k != "configured"}
    body = json.dumps({"company": o.name, "marketplace_settings": cfg}, indent=2, ensure_ascii=False, default=str)
    name = re.sub(r"[^A-Za-z0-9 _-]", "", o.name)[:60] or "company"
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="Marketplace settings - {name}.json"'})


class SettingsFileIn(BaseModel):
    marketplace_settings: dict


@router.post("/orgs/{org_id}/eco-settings/file")
def load_settings_file(org_id: int, body: SettingsFileIn, ctx: Ctx = Depends(current_ctx)):
    """Load a settings file (as downloaded, possibly edited): checked like the settings screen; what it leaves out is kept."""
    cur = es.settings(ctx.db, org_id)
    known = set(SettingsIn.model_fields)
    merged = {k: v for k, v in cur.items() if k in known}
    merged.update({k: v for k, v in body.marketplace_settings.items() if k in known})
    try:
        model = SettingsIn(**merged)
    except Exception as e:  # noqa: BLE001 - pydantic's message names the field
        raise HTTPException(400, f"The file doesn't read as marketplace settings: {e}") from None
    return put_settings(org_id, model, ctx)


def _gstins(ctx: Ctx, o: Org, given: list[str]) -> list[str]:
    """More registrations of the same company (same PAN as its GSTIN), one per state it sells from."""
    from app.bills.extract import GSTIN_RE
    from app.models import Client

    c = ctx.db.get(Client, o.client_id)
    main = (c.gstin or "").strip().upper()
    if given and len(main) != 15:
        raise HTTPException(400, "Set the company's own GSTIN in Admin first; the other registrations must share its PAN")
    out: list[str] = []
    for g in given:
        g = g.strip().upper()
        if not g or g == main or g in out:
            continue
        if len(g) != 15 or not GSTIN_RE.fullmatch(g):
            raise HTTPException(400, f"{g} isn't a GSTIN (15 characters, like 29ABCDE1234F1Z5)")
        if g[2:12] != main[2:12]:
            raise HTTPException(400, f"{g} has another PAN than the company's GSTIN {main}: it is another business's registration")
        out.append(g)
    return out


def seller_check(ctx: Ctx, org_id: int | None, docs) -> dict:
    """Per seller GSTIN in the report: how many documents, and why they can't be raised in this org (None if they can)."""
    from collections import Counter

    from app.models import SalesInvoice

    counts = Counter(d.seller_gstin for d in docs if d.seller_gstin)
    if not org_id or not counts:
        return {}
    o = ctx.db.get(Org, org_id)
    out = {}
    for g, n in counts.items():
        probe = SalesInvoice(org_id=o.id, client_id=o.client_id, source="eco", extracted={"seller_gstin": g})
        out[g] = {"documents": n, "problem": es.seller_problem(ctx.db, probe)}
    return out


# ---- files and formats ---------------------------------------------------------------------------
def _uploads(ctx: Ctx, client_id: int, ids: list[int]) -> list[Path]:
    if not ids:
        raise HTTPException(400, "Upload the report first")
    out = []
    for i in ids:
        u = ctx.db.get(Upload, i)
        if not u or u.client_id != client_id:
            raise HTTPException(404, "Upload not found")
        out.append(storage.path(u.storage_key))
    return out


def _formats_out(ctx: Ctx, client_id: int, kind: str) -> list[dict]:
    return [{"key": k, "name": f.get("name") or k, "marketplace": f.get("marketplace"), "saved": k.startswith("profile:")}
            for k, f in es.all_formats(ctx.db, client_id, kind).items()]


def _summary(kind: str, paths: list[Path], fmt: dict, ctx: Ctx | None = None, org_id: int | None = None) -> dict:
    if kind == "sales":
        docs, info = eco.read_sales(paths, fmt)
        sellers = seller_check(ctx, org_id, docs) if ctx else {}
        inv = [d for d in docs if d.doc_type == "invoice"]
        cns = [d for d in docs if d.doc_type == "credit_note"]
        return {"invoices": len(inv), "credit_notes": len(cns), "debit_notes": sum(d.doc_type == "debit_note" for d in docs), "pending": sum(d.doc_type == "pending" for d in docs),
                "invoice_total": str(sum((d.total for d in inv), eco.ZERO)), "credit_total": str(sum((d.total for d in cns), eco.ZERO)),
                "tcs": str(sum((d.tcs for d in docs), eco.ZERO)), "tds": str(sum((d.tds for d in docs), eco.ZERO)),
                "warnings": sum(len(d.warnings) for d in docs), "info": info, "sellers": sellers,
                "sample": [{"type": d.doc_type, "no": d.no, "date": d.date.isoformat() if d.date else None, "original": d.original_no,
                            "state": d.state, "taxable": str(d.taxable), "tax": str(d.tax), "total": str(d.total)} for d in docs[:8]]}
    pays, info = eco.read_settlement(paths, fmt)
    good = [p for p in pays if not p.problems]
    return {"payouts": len(pays), "bank": str(sum((p.bank for p in good), eco.ZERO)), "sales": str(sum((p.sales for p in good), eco.ZERO)),
            "refunds": str(sum((p.refunds for p in good), eco.ZERO)), "tcs": str(sum((p.tcs for p in good), eco.ZERO)),
            "tds": str(sum((p.tds for p in good), eco.ZERO)), "charges": str(sum((p.charges for p in good), eco.ZERO)),
            "with_problems": len(pays) - len(good), "info": {k: (len(v) if isinstance(v, list) else v) for k, v in info.items()},
            "sample": [{"ref": p.ref, "date": p.date.isoformat() if p.date else None, "bank": str(p.bank), "sales": str(p.sales),
                        "charges": str(p.charges)} for p in pays[:8]]}


@router.post("/clients/{client_id}/eco/inspect")
async def inspect(client_id: int, org_id: int = Form(...), kind: str = Form("sales"), files: list[UploadFile] = File(...),
                  ctx: Ctx = Depends(current_ctx)):
    """Keep the files and say which format reads them (the client's own mappings first). When none does, the columns of
    each table are returned for the Map columns screen."""
    _org_of_client(ctx, client_id, org_id, "prepare")
    _kind(kind)
    limit = get_settings().max_upload_mb * 1024 * 1024
    ids, paths = [], []
    for f in files:
        data = await f.read()
        name = Path(f.filename or "report.csv").name
        if Path(name).suffix.lower() not in EXT:
            raise HTTPException(400, f"{name}: upload the report as Excel (.xlsx) or CSV")
        if len(data) > limit:
            raise HTTPException(413, f"{name} is larger than {get_settings().max_upload_mb} MB")
        key, sha = storage.save(ctx.user.firm_id or 0, name, data)
        u = Upload(firm_id=ctx.user.firm_id, client_id=client_id, filename=name, storage_key=key, sha256=sha, size=len(data),
                   scan_status=scan_for_viruses(data), uploaded_by=ctx.user.id)
        ctx.db.add(u)
        ctx.db.flush()
        ids.append(u.id)
        paths.append(storage.path(key))
    try:
        formats = es.all_formats(ctx.db, client_id, kind)
        key = eco.detect(paths, formats)
    except EcoError as e:
        raise HTTPException(400, str(e)) from e
    out = {"upload_ids": ids, "files": [Path(p).name for p in paths], "formats": _formats_out(ctx, client_id, kind),
           "format_key": key, "fields": SALES_FIELDS if kind == "sales" else SETTLEMENT_FIELDS}
    if key:
        fmt = formats[key]
        out.update(format_name=fmt.get("name"), marketplace=fmt.get("marketplace"))
        try:
            out["summary"] = _summary(kind, paths, fmt, ctx, org_id)
        except EcoError as e:
            out.update(format_key=None, error=str(e), missing=e.missing)
    if not out.get("format_key"):
        out["tables"] = columns_of(paths)
        out.setdefault("error", "None of the known formats reads this file. Map its columns once; the mapping is kept for next time.")
    return out


@router.get("/clients/{client_id}/eco/formats")
def list_formats(client_id: int, kind: str = "sales", ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    return _formats_out(ctx, client_id, _kind(kind))


@router.get("/clients/{client_id}/eco/formats/{key}")
def get_format(client_id: int, key: str, kind: str = "sales", ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    try:
        return es.get_format(ctx.db, client_id, _kind(kind), key)
    except EcoError as e:
        raise HTTPException(404, str(e)) from e


class TryIn(BaseModel):
    kind: str = "sales"
    upload_ids: list[int]
    format_key: str | None = None
    config: dict | None = None  # a mapping being made on the Map columns screen
    org_id: int | None = None  # to check the report's seller GSTINs against the org's registrations


def _fmt(ctx: Ctx, client_id: int, body: TryIn) -> dict:
    if body.config:
        parts = body.config.get("parts")
        if not isinstance(parts, list) or not parts:
            raise HTTPException(400, "The mapping has no tables")
        return body.config
    if not body.format_key:
        raise HTTPException(400, "Pick the format")
    try:
        return es.get_format(ctx.db, client_id, body.kind, body.format_key)
    except EcoError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/clients/{client_id}/eco/preview")
def preview(client_id: int, body: TryIn, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "prepare")
    _kind(body.kind)
    paths = _uploads(ctx, client_id, body.upload_ids)
    try:
        org_id = body.org_id if body.org_id and ctx.db.get(Org, body.org_id) and ctx.db.get(Org, body.org_id).client_id == client_id else None
        return _summary(body.kind, paths, _fmt(ctx, client_id, body), ctx, org_id)
    except EcoError as e:
        raise HTTPException(400, str(e)) from e


class FormatIn(TryIn):
    name: str
    marketplace: str
    profile_id: int | None = None


@router.post("/clients/{client_id}/eco/formats")
def save_format(client_id: int, body: FormatIn, ctx: Ctx = Depends(current_ctx)):
    """A client's own mapping, checked on the uploaded file before it is kept. Tried before the built-in ones."""
    require(ctx, client_id, MOD, "prepare")
    _kind(body.kind)
    name, mp = body.name.strip()[:200], body.marketplace.strip()[:30]
    if not name or not mp:
        raise HTTPException(400, "Name the format and the marketplace")
    cfg = {**_fmt(ctx, client_id, body), "marketplace": mp}
    cfg.pop("name", None)
    try:
        summary = _summary(body.kind, _uploads(ctx, client_id, body.upload_ids), cfg)
    except EcoError as e:
        raise HTTPException(400, str(e)) from e
    kind = es.KINDS[body.kind]
    if body.profile_id:
        p = ctx.db.get(SourceProfile, body.profile_id)
        if not p or p.client_id != client_id or p.kind != kind:
            raise HTTPException(404, "Format not found")
        before = {"name": p.name, "config": p.config}
        p.name, p.config = name, cfg
        audit(ctx.db, ctx.user, "profile.update", "source_profile", p.id, client_id=client_id, before=before, after={"name": name, "config": cfg})
    else:
        p = SourceProfile(firm_id=ctx.user.firm_id, client_id=client_id, key=f"eco_{body.kind}_{mp}".lower().replace(" ", "_")[:80],
                          name=name, kind=kind, config=cfg)
        ctx.db.add(p)
        ctx.db.flush()
        audit(ctx.db, ctx.user, "profile.create", "source_profile", p.id, client_id=client_id, after={"name": name, "kind": kind, "config": cfg})
    return {"key": f"profile:{p.id}", "summary": summary}


@router.get("/eco-template")
def template(ctx: Ctx = Depends(current_ctx)):
    return Response(build_template(), media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{TEMPLATE_NAME}"'})


# ---- sales batch ------------------------------------------------------------------------------------
class SalesIn(BaseModel):
    org_id: int
    upload_ids: list[int]
    format_key: str
    name: str = ""
    marketplace: str | None = None


@router.post("/clients/{client_id}/eco/sales-batches")
def create_sales(client_id: int, body: SalesIn, ctx: Ctx = Depends(current_ctx)):
    from app.api.sales import _batch_out, _new_job, _start

    o = _org_of_client(ctx, client_id, body.org_id, "prepare")
    paths = _uploads(ctx, client_id, body.upload_ids)
    try:
        fmt = es.get_format(ctx.db, client_id, "sales", body.format_key)
        docs, _ = eco.read_sales(paths, fmt)  # refuse now, not in the background, if the mapping doesn't read the file
    except EcoError as e:
        raise HTTPException(400, str(e)) from e
    sellers = seller_check(ctx, o.id, docs)
    if sellers and all(v["problem"] for v in sellers.values()):
        # nothing in the report was sold under this org's registrations: it is not this company's report
        raise HTTPException(400, next(iter(sellers.values()))["problem"])
    mp = (body.marketplace or fmt.get("marketplace") or "Marketplace").strip()[:30]
    job = _new_job(ctx, client_id)
    names = [ctx.db.get(Upload, i).filename for i in body.upload_ids]
    b = SalesBatch(firm_id=ctx.user.firm_id, client_id=client_id, org_id=o.id, name=body.name.strip() or f"{mp} sales {date.today():%d %b %Y}",
                   status="running", source="eco", source_upload_id=body.upload_ids[0], job_id=job.id, created_by=ctx.user.id,
                   stats={"uploads": body.upload_ids, "files": names, "format": body.format_key, "format_name": fmt.get("name"),
                          "marketplace": mp})
    ctx.db.add(b)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "sales.create", "sales_batch", b.id, client_id=client_id, org_id=o.id,
          after={"name": b.name, "source": "eco", "marketplace": mp, "files": names, "format": fmt.get("name")})
    return _start(ctx, b, job)


# ---- settlements --------------------------------------------------------------------------------------
def _settlement(ctx: Ctx, sid: int, action: str = "view") -> EcoSettlement:
    s = ctx.db.get(EcoSettlement, sid)
    if not s:
        raise HTTPException(404, "Settlement not found")
    require(ctx, s.client_id, MOD, action)
    return s


def _s_out(ctx: Ctx, s: EcoSettlement) -> dict:
    bank = ctx.db.get(DepositAccount, s.bank_account_id) if s.bank_account_id else None
    org = ctx.db.get(Org, s.org_id)
    return {"id": s.id, "name": s.name, "client_id": s.client_id, "org_id": s.org_id, "org_name": org.name if org else None,
            "provider": org.provider if org else None, "marketplace": s.marketplace, "format_key": s.format_key, "bank_account_id": s.bank_account_id,
            "bank_name": bank.name if bank else None, "stats": s.stats or {}, "created_at": s.created_at.isoformat()}


def _p_out(ctx: Ctx, s: EcoSettlement, p: EcoPayout, links: dict | None = None) -> dict:
    return {"id": p.id, "ref": p.ref, "date": p.date.isoformat() if p.date else None, "bank": str(p.bank), "sales": str(p.sales),
            "refunds": str(p.refunds), "tcs": str(p.tcs), "tds": str(p.tds), "charges": str(p.charges), "orders": p.orders or [],
            "others": p.others or [], "status": p.status, "duplicate_of": p.duplicate_of, "notes": p.problems or [],
            "problems": es.payout_problems(ctx.db, s, p) if p.status == "draft" else [], **((links or {}).get(p.id) or {})}


class SettlementIn(BaseModel):
    org_id: int
    upload_ids: list[int]
    format_key: str
    name: str = ""
    bank_account_id: int | None = None
    marketplace: str | None = None


@router.post("/clients/{client_id}/eco/settlements")
def create_settlement(client_id: int, body: SettlementIn, ctx: Ctx = Depends(current_ctx)):
    o = _org_of_client(ctx, client_id, body.org_id, "prepare")
    paths = _uploads(ctx, client_id, body.upload_ids)
    if body.bank_account_id:
        d = ctx.db.get(DepositAccount, body.bank_account_id)
        if not d or d.org_id != o.id:
            raise HTTPException(400, "Pick the bank account from this company's list")
    try:
        fmt = es.get_format(ctx.db, client_id, "settlement", body.format_key)
        pays, info = eco.read_settlement(paths, fmt)
    except EcoError as e:
        raise HTTPException(400, str(e)) from e
    mp = (body.marketplace or fmt.get("marketplace") or "Marketplace").strip()[:30]
    if not body.bank_account_id:  # the marketplace's settlement account, from Marketplace settings › Rules
        body.bank_account_id = (es.settings(ctx.db, o.id).get("settlement_accounts") or {}).get(mp)
    names = [ctx.db.get(Upload, i).filename for i in body.upload_ids]
    s = EcoSettlement(firm_id=ctx.user.firm_id, client_id=client_id, org_id=o.id, marketplace=mp, format_key=body.format_key,
                      name=body.name.strip()[:200] or f"{mp} settlement {date.today():%d %b %Y}", bank_account_id=body.bank_account_id,
                      upload_ids=body.upload_ids, created_by=ctx.user.id,
                      stats={"files": names, "format_name": fmt.get("name"), "read": {k: v for k, v in info.items() if k != "not_paid_out"},
                             "not_paid_out": (info.get("not_paid_out") or [])[:200]})
    ctx.db.add(s)
    ctx.db.flush()
    es.store_payouts(ctx.db, s, pays)
    es.settlement_stats(ctx.db, s)
    audit(ctx.db, ctx.user, "eco_settlement.create", "eco_settlement", s.id, client_id=client_id, org_id=o.id,
          after={"name": s.name, "marketplace": mp, "files": names, "payouts": len(pays)})
    return _s_out(ctx, s)


@router.get("/clients/{client_id}/eco/settlements")
def list_settlements(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require(ctx, client_id, MOD, "view")
    return [_s_out(ctx, s) for s in ctx.db.scalars(select(EcoSettlement).where(EcoSettlement.client_id == client_id).order_by(EcoSettlement.id.desc()))]


@router.get("/eco-settlements/{sid}")
def get_settlement(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _settlement(ctx, sid)
    rows = ctx.db.scalars(select(EcoPayout).where(EcoPayout.settlement_id == s.id).order_by(EcoPayout.date, EcoPayout.id)).all()
    links = es.payout_links(ctx.db, s, rows)
    cfg = es.settings(ctx.db, s.org_id)
    banks = [{"id": d.id, "name": d.name} for d in ctx.db.scalars(select(DepositAccount).where(DepositAccount.org_id == s.org_id,
                                                                                            DepositAccount.is_active).order_by(DepositAccount.name))]
    return {"settlement": _s_out(ctx, s), "payouts": [_p_out(ctx, s, p, links) for p in rows], "banks": banks,
            "settings": {"b2c": es.b2c_name(cfg, s.marketplace), "vendor_id": (cfg.get("vendors") or {}).get(s.marketplace),
                         "tcs_account_id": cfg.get("tcs_account_id"), "tds_account_id": cfg.get("tds_account_id")}}


class BankIn(BaseModel):
    bank_account_id: int | None


@router.put("/eco-settlements/{sid}")
def set_bank(sid: int, body: BankIn, ctx: Ctx = Depends(current_ctx)):
    s = _settlement(ctx, sid, "prepare")
    if body.bank_account_id:
        d = ctx.db.get(DepositAccount, body.bank_account_id)
        if not d or d.org_id != s.org_id:
            raise HTTPException(400, "Pick the bank account from this company's list")
    if ctx.db.scalar(select(ZohoPost.id).join(EcoPayout, EcoPayout.id == ZohoPost.entity_id).where(
            ZohoPost.entity_type == "eco_payout", EcoPayout.settlement_id == s.id, ZohoPost.status.in_(("posting", "posted"))).limit(1)):
        raise HTTPException(409, "Some payouts are already in Zoho, so the bank account can no longer change")
    before = s.bank_account_id
    s.bank_account_id = body.bank_account_id
    audit(ctx.db, ctx.user, "eco_settlement.bank", "eco_settlement", s.id, client_id=s.client_id, org_id=s.org_id,
          before={"bank_account_id": before}, after={"bank_account_id": s.bank_account_id})
    return _s_out(ctx, s)


class IdsIn(BaseModel):
    ids: list[int] = []


def _pick(ctx: Ctx, s: EcoSettlement, ids: list[int], statuses: tuple) -> list[EcoPayout]:
    q = select(EcoPayout).where(EcoPayout.settlement_id == s.id, EcoPayout.status.in_(statuses)).order_by(EcoPayout.id)
    if ids:
        q = q.where(EcoPayout.id.in_(ids))
    return list(ctx.db.scalars(q))


@router.post("/eco-settlements/{sid}/approve")
def approve(sid: int, body: IdsIn, ctx: Ctx = Depends(current_ctx)):
    s = _settlement(ctx, sid, "approve")
    n = left = 0
    for p in _pick(ctx, s, body.ids, ("draft",)):
        if es.payout_problems(ctx.db, s, p):
            left += 1
            continue
        p.status, p.approved_by, p.approved_at = "approved", ctx.user.id, es_now()
        n += 1
    audit(ctx.db, ctx.user, "eco_settlement.approve", "eco_settlement", s.id, client_id=s.client_id, org_id=s.org_id,
          after={"approved": n, "ids": body.ids[:200]})
    es.settlement_stats(ctx.db, s)
    return {"approved": n, "need_fixing": left}


def es_now():
    from app.sales.service import now

    return now()


@router.post("/eco-settlements/{sid}/skip")
def skip(sid: int, body: IdsIn, ctx: Ctx = Depends(current_ctx)):
    s = _settlement(ctx, sid, "prepare")
    rows = _pick(ctx, s, body.ids, ("draft", "approved"))
    for p in rows:
        p.status = "skipped"
    audit(ctx.db, ctx.user, "eco_settlement.skip", "eco_settlement", s.id, client_id=s.client_id, org_id=s.org_id,
          after={"skipped": [p.ref for p in rows][:200]})
    es.settlement_stats(ctx.db, s)
    return {"skipped": len(rows)}


@router.post("/eco-settlements/{sid}/reopen")
def reopen(sid: int, body: IdsIn, ctx: Ctx = Depends(current_ctx)):
    s = _settlement(ctx, sid, "approve")
    rows = [p for p in _pick(ctx, s, body.ids, ("approved", "skipped")) if not p.duplicate_of]
    for p in rows:
        p.status, p.approved_by, p.approved_at = "draft", None, None
    es.settlement_stats(ctx.db, s)
    return {"reopened": len(rows)}


@router.delete("/eco-settlements/{sid}")
def delete_settlement(sid: int, ctx: Ctx = Depends(current_ctx)):
    s = _settlement(ctx, sid, "prepare")
    if ctx.db.scalar(select(ZohoPost.id).join(EcoPayout, EcoPayout.id == ZohoPost.entity_id).where(
            ZohoPost.entity_type == "eco_payout", EcoPayout.settlement_id == s.id, ZohoPost.status.in_(("posting", "posted"))).limit(1)):
        raise HTTPException(409, "Some payouts are already in Zoho, so this settlement is kept")
    audit(ctx.db, ctx.user, "eco_settlement.delete", "eco_settlement", s.id, client_id=s.client_id, org_id=s.org_id,
          before={"name": s.name, "marketplace": s.marketplace, "stats": s.stats})
    ctx.db.delete(s)
    return {"ok": True}


def _plan(ctx: Ctx, s: EcoSettlement, z) -> list:
    rows = _pick(ctx, s, [], ("approved", "posted"))
    live = es.live_state(ctx.db, z, s) if z is not None and rows else None
    if _is_web(ctx, s):
        from app.sales.web_payments import web_payment_plan

        return web_payment_plan(ctx.db, s, rows, live) + es.settlement_extras(ctx.db, s, rows, live)
    return es.payout_plan(ctx.db, s, rows, live) + es.settlement_extras(ctx.db, s, rows, live)


def _is_web(ctx: Ctx, s: EcoSettlement) -> bool:
    try:
        return bool(es.get_format(ctx.db, s.client_id, "settlement", s.format_key).get("web_payments"))
    except EcoError:
        return False


@router.get("/eco-settlements/{sid}/unmatched")
def unmatched_question(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Receipt money in the payouts still to post that matches no invoice, and what clearing it oldest first would do."""
    from app.api.sales import _zerr

    s = _settlement(ctx, sid)
    o = ctx.db.get(Org, s.org_id)
    if o is not None and o.provider == "tally":  # Tally: what matches no invoice is shown on each receipt (On Account, or left)
        return {"choice": es.unmatched_choice(es.settings(ctx.db, s.org_id), s), "default": None, "advance": "0",
                "fifo_applied": "0", "fifo_left": "0", "fifo": []}
    try:
        z = client_for(ctx.db, s.org_id)
        rows = [p for p in _pick(ctx, s, [], ("approved",))]
        live = es.live_state(ctx.db, z, s) if rows else None
        kept = es.payout_plan(ctx.db, s, rows, live, "advance") if rows else []
        live = es.live_state(ctx.db, z, s) if rows else None
        fifo = es.payout_plan(ctx.db, s, rows, live, "fifo") if rows else []
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    adv = lambda items: sum((Decimal(i.extra.get("advance") or 0) for i in items
                             if i.action.startswith("payment") and not i.done and not i.problem and i.extra), Decimal(0))
    refs = {p.id: p.ref for p in rows}
    lines = [{"payout": refs.get(i.entity_id), "payout_date": (i.body or {}).get("date"), **f}
             for i in fifo if i.action.startswith("payment") and not i.done and i.extra for f in i.extra.get("fifo") or []]
    return {"choice": es.unmatched_choice(es.settings(ctx.db, s.org_id), s),
            "default": (es.settings(ctx.db, s.org_id).get("unmatched") or {}).get(s.marketplace),
            "advance": str(adv(kept)), "fifo_applied": str(sum((Decimal(x["amount"]) for x in lines), Decimal(0))),
            "fifo_left": str(adv(fifo)), "fifo": lines}


class UnmatchedIn(BaseModel):
    to: str
    remember: bool = False


@router.put("/eco-settlements/{sid}/unmatched")
def unmatched_answer(sid: int, body: UnmatchedIn, ctx: Ctx = Depends(current_ctx)):
    s = _settlement(ctx, sid, "approve")
    if body.to not in ("advance", "fifo", "leave"):
        raise HTTPException(400, "Keep as advance, clear open invoices oldest first, or leave it in the settlement account")
    s.stats = {**(s.stats or {}), "unmatched": body.to}
    if body.remember:
        o = ctx.db.get(Org, s.org_id)
        cfg = es.settings(ctx.db, s.org_id)
        cfg["unmatched"] = {**(cfg.get("unmatched") or {}), s.marketplace: body.to}
        es.save_settings(ctx.db, o, cfg)
    audit(ctx.db, ctx.user, "eco_settlement.unmatched", "eco_settlement", s.id, client_id=s.client_id, org_id=s.org_id,
          after={"unmatched": body.to, "remember": body.remember})
    return {"ok": True}


@router.get("/eco-settlements/{sid}/zoho-preview")
def zoho_preview(sid: int, ctx: Ctx = Depends(current_ctx)):
    from app.api.sales import _zerr

    s = _settlement(ctx, sid)
    try:
        z = client_for(ctx.db, s.org_id)
        items = _plan(ctx, s, z)
    except (zc.ZohoError, httpx.HTTPError) as e:
        return {"items": [], "ready": 0, "posted": 0, "error": str(_zerr(e).detail)}
    return {"items": [i.out() for i in items], "ready": sum(1 for i in items if not i.problem and not i.done),
            "posted": sum(1 for i in items if i.done)}


class PostIn(BaseModel):
    refs: list[str]


@router.post("/eco-settlements/{sid}/zoho-post")
def zoho_post(sid: int, body: PostIn, ctx: Ctx = Depends(current_ctx)):
    from app.api.sales import _scope_check, _zerr

    s = _settlement(ctx, sid, "post")
    if not body.refs:
        raise HTTPException(400, "Choose what to post")
    for label, what in (("apply credit notes to invoices", "applying credit notes"), ("create journals", "journals for TCS and TDS")):
        _scope_check(ctx, s.org_id, label, what)
    try:
        z = client_for(ctx.db, s.org_id)
        items = _plan(ctx, s, z)
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    want = set(body.refs)
    if not (s.stats or {}).get("unmatched") and any(
            i.ref in want and i.action.startswith("payment") and not i.done and Decimal((i.extra or {}).get("advance") or 0) > 0 for i in items):
        raise HTTPException(409, "Some receipt money isn't matched to an invoice. Choose above: keep it as advance, or clear open "
                                 "invoices oldest first, then post.")
    # receipts first, then the credit notes they leave room for, then the journal and the charges
    if any(i.action in ("vendorcredit", "vcrefund") for i in items if i.ref in set(body.refs)):
        _scope_check(ctx, s.org_id, "create vendor credits", "vendor credits for refunded charges")
    order = {"storecredit": 0, "payment": 0, "cn": 1, "refund": 1, "journal": 2, "vendorcredit": 3, "vcrefund": 4, "vendorpayment": 5,
             "transfer": 6, "billpay": 7, "tcs": 8, "tds": 8}
    items = sorted([i for i in items if i.ref in want], key=lambda i: (i.entity_type != "eco_payout", i.entity_id,
                                                                       order.get(i.action.split(":")[0], 9)))
    results = zp.execute(ctx.db, z, items, user=ctx.user, client_id=s.client_id, org_id=s.org_id, firm_id=s.firm_id,
                         platform=ctx.is_platform_admin, on_posted=lambda it, zid: None)
    # a vendor credit's refund needs its Zoho id: post those now
    made = {i.entity_id for i in items if i.action == "vendorcredit"}
    if made:
        refunds = [i for i in _plan(ctx, s, z) if i.action == "vcrefund" and i.entity_id in made and not i.done and not i.problem]
        results += zp.execute(ctx.db, z, refunds, user=ctx.user, client_id=s.client_id, org_id=s.org_id, firm_id=s.firm_id,
                              platform=ctx.is_platform_admin, on_posted=lambda it, zid: None)
    # a payout is posted once every entry it needs is in Zoho
    after = {i.ref: i for i in _plan(ctx, s, z)}
    for p in _pick(ctx, s, [], ("approved",)):
        mine = [i for i in after.values() if i.entity_type == "eco_payout" and i.entity_id == p.id]
        if mine and all(i.done for i in mine):
            p.status = "posted"
    es.settlement_stats(ctx.db, s)
    return {"results": results, "posted": sum(1 for r in results if r["result"] == "posted"),
            "failed": sum(1 for r in results if r["result"] in ("failed", "unknown"))}


@router.post("/eco/sales-batches/{bid}/read-again")
def read_sales_again(bid: int, ctx: Ctx = Depends(current_ctx)):
    """Read a marketplace batch's files again (after the reading was improved), checking against Zoho afresh. Only while
    nothing in it is in Zoho; its documents are made again from the files."""
    from app.api.sales import _batch, _delete_inv, _new_job, _posted_ids, _start

    b = _batch(ctx, bid, "prepare")
    if b.source != "eco" or not (b.stats or {}).get("uploads"):
        raise HTTPException(400, "Only a marketplace report batch can be read again")
    if b.status == "running":
        raise HTTPException(409, "The batch is still being read; wait for it to finish")
    if _posted_ids(ctx, b):
        raise HTTPException(409, "Something in this batch is already in Zoho, so it can't be read again; upload the report as a new batch")
    invs = ctx.db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id)).all()
    audit(ctx.db, ctx.user, "sales_batch.read_again", "sales_batch", b.id, client_id=b.client_id, org_id=b.org_id,
          before={"documents": len(invs), "stats": {k: v for k, v in (b.stats or {}).items() if k in ("invoices", "total", "files")}})
    approved = {norm_no(i.invoice_no): [i.approved_by, i.approved_at.isoformat() if i.approved_at else None]
                for i in invs if i.status == "approved" and i.invoice_no}
    edited = sum(1 for i in invs if i.edited)
    for inv in invs:
        _delete_inv(ctx, b, inv)
    job = _new_job(ctx, b.client_id)
    keep = ("uploads", "files", "format", "format_name", "marketplace")
    b.stats = {**{k: v for k, v in (b.stats or {}).items() if k in keep}, "approved_before": approved, "edits_dropped": edited}
    b.status, b.job_id = "running", job.id
    ctx.db.flush()
    return _start(ctx, b, job)


@router.post("/eco-settlements/{sid}/read-again")
def read_settlement_again(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Read a settlement's files again; payouts approved before stay approved. Only while nothing from it is in Zoho."""
    s = _settlement(ctx, sid, "prepare")
    if ctx.db.scalar(select(ZohoPost.id).join(EcoPayout, EcoPayout.id == ZohoPost.entity_id).where(
            ZohoPost.entity_type == "eco_payout", EcoPayout.settlement_id == s.id, ZohoPost.status.in_(("posting", "posted"))).limit(1)):
        raise HTTPException(409, "Some payouts are already in Zoho, so this settlement can't be read again")
    try:
        fmt = es.get_format(ctx.db, s.client_id, "settlement", s.format_key)
        pays, info = eco.read_settlement(es.paths_of(ctx.db, s.upload_ids), fmt)
    except EcoError as e:
        raise HTTPException(400, str(e)) from e
    old = ctx.db.scalars(select(EcoPayout).where(EcoPayout.settlement_id == s.id)).all()
    approved = {p.ref for p in old if p.status == "approved"}
    for p in old:
        ctx.db.delete(p)
    ctx.db.flush()
    s.stats = {**(s.stats or {}), "read": {k: v for k, v in info.items() if k != "not_paid_out"},
               "not_paid_out": (info.get("not_paid_out") or [])[:200]}
    rows = es.store_payouts(ctx.db, s, pays)
    for p in rows:
        if p.ref in approved and p.status == "draft" and not p.problems:
            p.status = "approved"
    es.settlement_stats(ctx.db, s)
    audit(ctx.db, ctx.user, "eco_settlement.read_again", "eco_settlement", s.id, client_id=s.client_id, org_id=s.org_id,
          before={"payouts": len(old)}, after={"payouts": len(rows)})
    return _s_out(ctx, s)


# ---- "To fix" on a settlement: each reason once, with its fix right beside it ---------------------------------
FIXES = [  # (text in the problem, key, what the fix picks, the plain reason)
    ("Reimbursements credited back to", "reimburse_account_id", "account",
     "Stock lost or damaged that the marketplace paid for: pick the account to credit it back to"),
    ("Charges account for vendor credits", "fee_refund_account_id", "account",
     "Fees the marketplace gave back (a vendor credit): pick the fees account to credit"),
    ("TCS and TDS receivable", "tcs_tds", "account", "TCS and TDS kept by the marketplace: pick their receivable accounts"),
    ("vendor", "vendor", "vendor", "Pick the marketplace's vendor in Zoho (its fees are paid to it)"),
    ("whether it goes back to an account or is a vendor credit", "kind", "kind",
     "A kind of reimbursement the app hasn't seen: say where it goes"),
]
SETTABLE = {"reimburse_account_id", "fee_refund_account_id", "tcs_account_id", "tds_account_id"}


def _fix_key(text: str) -> tuple[str, str, str]:
    for needle, key, kind, plain in FIXES:
        if needle in text:
            return key, kind, plain
    return "other:" + re.sub(r"[\d.,]+", "…", text)[:200], "none", text


@router.get("/eco-settlements/{sid}/to-fix")
def settlement_to_fix(sid: int, ctx: Ctx = Depends(current_ctx)):
    """What stops the payouts from being posted, each reason once with how many payouts and the fix; and what is set
    aside with no action needed."""
    s = _settlement(ctx, sid)
    rows = ctx.db.scalars(select(EcoPayout).where(EcoPayout.settlement_id == s.id).order_by(EcoPayout.date)).all()
    fix: dict[str, dict] = {}
    info: dict[str, dict] = {}
    for p in rows:
        if p.status == "skipped":
            for t in (p.problems or ["Same payout as in another upload" if p.duplicate_of else "Set aside"]):
                k = re.sub(r"[\d.,]+", "…", t)[:200]
                g = info.setdefault(k, {"text": t, "count": 0, "amount": Decimal(0)})
                g["count"] += 1
                g["amount"] += p.bank or 0
            continue
        for t in es.payout_problems(ctx.db, s, p):
            key, kind, plain = _fix_key(t)
            g = fix.setdefault(key, {"key": key, "kind": kind, "text": plain, "count": 0, "examples": []})
            g["count"] += 1
            if t not in g["examples"] and len(g["examples"]) < 3:
                g["examples"].append(t)
            if kind == "kind":
                g.setdefault("whats", [])
                for x in p.others or []:
                    if x.get("reimbursement") and es.reimbursement_kind(es.settings(ctx.db, s.org_id), x.get("what")) is None:
                        w = x["what"].split(" · ", 1)[-1]
                        if w not in g["whats"]:
                            g["whats"].append(w)
    live = [p for p in rows if p.status != "skipped"]
    left = clearing_left(live)
    return {"left_for_you": left, "payouts": len(rows), "to_post": len(live), "posted": sum(1 for p in rows if p.status == "posted"),
            "set_aside": len(rows) - len(live), "to_fix": sorted(fix.values(), key=lambda g: -g["count"]),
            "no_action": [{**g, "amount": str(g["amount"])} for g in info.values()],
            "org_id": s.org_id, "marketplace": s.marketplace}


def clearing_left(rows) -> dict:
    """What the app doesn't post and the firm books itself, as the report gives it: the clearing account holds exactly
    this after the receipts and the transfers to the bank (TCS + TDS + fees - reimbursements)."""
    z = Decimal(0)
    tcs = sum((p.tcs for p in rows), z)
    tds = sum((p.tds for p in rows), z)
    fees = sum((p.charges for p in rows), z)
    back = sum((es.reimbursed(p) for p in rows), z)
    types: dict[str, Decimal] = {}
    for p in rows:
        for x in p.others or []:
            if not x.get("reimbursement"):
                w = x["what"].split(" · ", 1)[-1][:60]
                types[w] = types.get(w, z) - Decimal(str(x.get("net") or 0))
    on_orders = fees - sum(types.values(), z)
    top = sorted(types.items(), key=lambda kv: -kv[1])
    shown = [{"what": "Fees on orders (referral, closing, shipping, FBA)", "amount": str(on_orders)}] + \
        [{"what": k, "amount": str(v)} for k, v in top[:8] if v]
    rest = sum((v for _, v in top[8:]), z)
    if rest:
        shown.append({"what": "Other charges", "amount": str(rest)})
    return {"tcs": str(tcs), "tds": str(tds), "fees": str(fees), "fee_types": shown, "reimbursements": str(back),
            "total": str(tcs + tds + fees - back)}


class OneSetting(BaseModel):
    key: str
    value: int | None = None
    marketplace: str | None = None
    match: str | None = None  # for key "kind": the reimbursement text
    to: str | None = None  # for key "kind": "account" or "vendor credit"


@router.patch("/orgs/{org_id}/eco-settings")
def set_one(org_id: int, body: OneSetting, ctx: Ctx = Depends(current_ctx)):
    """One marketplace setting, fixed from where it was asked for (a settlement's To fix list)."""
    o = _org(ctx, org_id, "approve")
    cfg = dict(es.settings(ctx.db, o.id))
    if body.key in SETTABLE:
        if body.value is not None:
            a = ctx.db.get(LedgerAccount, body.value)
            if not a or a.org_id != o.id:
                raise HTTPException(400, "Pick the account from this company's chart of accounts")
        cfg[body.key] = body.value
    elif body.key == "vendor":
        v = ctx.db.get(Vendor, body.value) if body.value else None
        if not v or v.org_id != o.id or not body.marketplace:
            raise HTTPException(400, "Pick the vendor from this company's list")
        cfg["vendors"] = {**(cfg.get("vendors") or {}), body.marketplace: v.id}
    elif body.key == "unmatched":
        if body.to not in ("advance", "fifo", "leave") or not body.marketplace:
            raise HTTPException(400, "Say what happens to money no invoice was matched to")
        cfg["unmatched"] = {**(cfg.get("unmatched") or {}), body.marketplace: body.to}
    elif body.key == "kind":
        if body.to not in ("account", "vendor credit") or not (body.match or "").strip():
            raise HTTPException(400, "Say whether it goes back to an account or is a vendor credit")
        cfg["reimbursement_rules"] = [{"match": body.match.strip()[:200], "to": body.to}] + list(cfg.get("reimbursement_rules") or [])
    else:
        raise HTTPException(400, "This setting can't be changed here")
    before = es.settings(ctx.db, o.id)
    es.save_settings(ctx.db, o, cfg)
    audit(ctx.db, ctx.user, "eco.settings", "org", o.id, client_id=o.client_id, org_id=o.id,
          before={body.key: before.get(body.key) if body.key in SETTABLE else None}, after=body.model_dump())
    return {"ok": True}


@router.get("/eco-settlements/{sid}/clearing.csv")
def clearing_csv(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Per payout: what reached the bank, the sales and refunds, and the TCS, TDS and fees the firm books itself."""
    import csv
    import io

    s = _settlement(ctx, sid)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Payout", "Date", "Status", "Reached the bank", "Sales", "Refunds", "TCS (book from GSTR-2B)", "TDS (book from 26AS)",
                "Fees", "Reimbursements and fee refunds", "Left in the clearing account"])
    for p in ctx.db.scalars(select(EcoPayout).where(EcoPayout.settlement_id == s.id).order_by(EcoPayout.date, EcoPayout.id)):
        w.writerow([p.ref, p.date.isoformat() if p.date else "", p.status, p.bank, p.sales, p.refunds, p.tcs, p.tds, p.charges, es.reimbursed(p),
                    p.tcs + p.tds + p.charges - es.reimbursed(p)])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{s.marketplace} payouts {s.id}.csv"'})



# ---- a settlement's receipts already in Zoho with money not applied: to the open invoices, oldest first ---------
def _advance_plan(ctx: Ctx, s: EcoSettlement, z) -> tuple[list, dict]:
    """Each posted receipt of this settlement with an unused amount in Zoho, applied to the marketplace customer's open
    invoices oldest first (only invoices dated on or before the receipt)."""
    from app.bills.service import norm_no as _n

    cfg = es.settings(ctx.db, s.org_id)
    cust = ctx.db.scalar(select(Customer).where(Customer.org_id == s.org_id, Customer.name == es.b2c_name(cfg, s.marketplace),
                                                Customer.is_active))
    if not cust or not cust.external_contact_id:
        raise HTTPException(400, f"{es.b2c_name(cfg, s.marketplace)} isn't a customer in Zoho")
    rows = {p.ref[:50]: p for p in ctx.db.scalars(select(EcoPayout).where(EcoPayout.settlement_id == s.id))}
    pays = [r for r in z.get_all("/customerpayments", "customerpayments", customer_id=cust.external_contact_id)
            if str(r.get("customer_id")) == str(cust.external_contact_id) and (r.get("reference_number") or "") in rows
            and Decimal(str(r.get("unused_amount") or 0)) > 0]
    pays.sort(key=lambda r: (r.get("date") or "", str(r.get("payment_number") or "")))
    live = es.live_state(ctx.db, z, s)
    queue = sorted(((k, v) for k, v in live.invoices.items() if v["customer_id"] == str(cust.external_contact_id)),
                   key=lambda kv: (kv[1].get("date") or "", kv[1]["number"]))
    balances = {k: v["balance"] for k, v in queue}
    out = []
    later = 0
    for r in pays:
        alloc: list = []
        left = es.fifo_apply(alloc, Decimal(str(r["unused_amount"])), queue, balances, r.get("date"))
        if left > 0 and any(balances[k] > 0 for k, _ in queue):
            later += 1
        byid = {v["invoice_id"]: v for _, v in queue}
        for a in alloc:
            v = byid[a["invoice_id"]]
            p = rows[r["reference_number"]]
            # the plan is worked out from Zoho's balances now, so all of it is still to do; a pair applied before (part of an
            # invoice) gets the next number, so the record of each application stays one of its own
            base = f"fifo:{str(r['payment_id'])[-12:]}:{v['invoice_id'][-12:]}"
            n = ctx.db.scalar(select(func.count()).select_from(ZohoPost).where(
                ZohoPost.entity_type == "eco_payout", ZohoPost.entity_id == p.id, ZohoPost.status == "posted",
                ZohoPost.action.like(base + "%")))
            it = zp.Item(f"{base}:{n}", "eco_payout", p.id, base if not n else f"{base}:{n}",
                         f"Receipt {r.get('payment_number')} ({r.get('date')}) to invoice {v['number']} ({v.get('date')})",
                         Decimal(str(a["amount_applied"])))
            it.path = f"/invoices/{v['invoice_id']}/credits"
            it.body = {"invoice_payments": [{"payment_id": str(r["payment_id"]), "amount_applied": a["amount_applied"]}]}
            it.extra = {"payment": r.get("payment_number"), "payment_date": r.get("date"), "invoice": v["number"],
                        "invoice_date": v.get("date")}
            out.append(it)
    unused = sum((Decimal(str(r["unused_amount"])) for r in pays), Decimal(0))
    applied = sum((i.amount for i in out), Decimal(0))
    return out, {"receipts": len(pays), "unused": str(unused), "applied": str(applied), "left": str(unused - applied),
                 "invoices": len({i.extra["invoice"] for i in out}), "open_after": str(sum(balances.values(), Decimal(0))),
                 "oldest": min((i.extra["invoice_date"] for i in out), default=None),
                 "newest": max((i.extra["invoice_date"] for i in out), default=None), "receipts_left_with_later_invoices": later}


@router.get("/eco-settlements/{sid}/advance-fifo")
def advance_preview(sid: int, ctx: Ctx = Depends(current_ctx)):
    from app.api.sales import _scope_check, _zerr

    s = _settlement(ctx, sid)
    _scope_check(ctx, s.org_id, "read customer payments", "reading receipts' unused amounts")
    try:
        items, summary = _advance_plan(ctx, s, client_for(ctx.db, s.org_id))
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    return {"summary": summary, "items": [i.out() for i in items]}


_FIFO_LOCKS: dict[int, threading.Lock] = {}  # the API runs as one process


class FifoIn(BaseModel):
    limit: int | None = None  # post this many first (check one in Zoho before the rest)


@router.post("/eco-settlements/{sid}/advance-fifo")
def advance_apply(sid: int, body: FifoIn, ctx: Ctx = Depends(current_ctx)):
    from app.api.sales import _scope_check, _zerr

    s = _settlement(ctx, sid, "post")
    _scope_check(ctx, s.org_id, "read customer payments", "reading receipts' unused amounts")
    try:
        z = client_for(ctx.db, s.org_id)
        items, _ = _advance_plan(ctx, s, z)  # Zoho's balances now, never an old preview
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    todo = [i for i in items if not i.done]
    if body.limit:
        todo = todo[:body.limit]
    # one run at a time per settlement: two runs at once make Zoho refuse half the entries ("please try again")
    lock = _FIFO_LOCKS.setdefault(s.id, threading.Lock())
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "The advance is being applied already (another click or another tab). Wait for it to "
                                 "finish, then click Show what would be applied to see what is left.")
    try:
        results = []
        for it in todo:
            r = zp.execute(ctx.db, z, [it], user=ctx.user, client_id=s.client_id, org_id=s.org_id, firm_id=s.firm_id,
                           platform=ctx.is_platform_admin, on_posted=lambda it, zid: None)
            if r[0]["result"] == "failed" and "try again" in (r[0].get("message") or "").lower():
                time.sleep(2)
                r = zp.execute(ctx.db, z, [it], user=ctx.user, client_id=s.client_id, org_id=s.org_id, firm_id=s.firm_id,
                               platform=ctx.is_platform_admin, on_posted=lambda it, zid: None)
            results += r
    finally:
        lock.release()
    return {"results": results, "posted": sum(1 for r in results if r["result"] == "posted"),
            "failed": sum(1 for r in results if r["result"] in ("failed", "unknown"))}


READ_NOTES = 80


@router.get("/eco-settlements/{sid}/invoice-report.xlsx")
def invoice_report(sid: int, ctx: Ctx = Depends(current_ctx)):
    """Invoice-wise: invoice, order id, value, payout and Zoho receipt, amount matched, date, how; what stayed as advance."""
    from app.api.sales import _scope_check, _zerr
    from app.sales import eco_report

    s = _settlement(ctx, sid)
    _scope_check(ctx, s.org_id, "read customer payments", "reading the receipts")
    cfg = es.settings(ctx.db, s.org_id)
    cust = ctx.db.scalar(select(Customer).where(Customer.org_id == s.org_id, Customer.name == es.b2c_name(cfg, s.marketplace),
                                                Customer.is_active))
    if not cust or not cust.external_contact_id:
        raise HTTPException(400, f"{es.b2c_name(cfg, s.marketplace)} isn't a customer in Zoho")
    rows = ctx.db.scalars(select(EcoPayout).where(EcoPayout.settlement_id == s.id)).all()
    ids = [p.id for p in rows]
    posts = [{"entity_id": z.entity_id, "action": z.action, "path": (z.request or {}).get("path"), "body": (z.request or {}).get("body")}
             for z in ctx.db.scalars(select(ZohoPost).where(ZohoPost.entity_type == "eco_payout", ZohoPost.entity_id.in_(ids),
                                                            ZohoPost.status == "posted").order_by(ZohoPost.id))] if ids else []
    cid = str(cust.external_contact_id)
    try:
        z = client_for(ctx.db, s.org_id)
        invoices = [i for i in z.get_all("/invoices", "invoices", customer_id=cid) if str(i.get("customer_id")) == cid]
        payments = [p for p in z.get_all("/customerpayments", "customerpayments", customer_id=cid) if str(p.get("customer_id")) == cid]
        cns = {str(c["creditnote_id"]): c["creditnote_number"] for c in z.get_all("/creditnotes", "creditnotes", customer_id=cid)} \
            if any(p["action"].startswith("cn") for p in posts) else {}
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    # Zoho's invoice list leaves out the notes, where imported invoices carry the order id: read once per invoice and kept
    # on the settlement, at most READ_NOTES a download so it stays quick (the rest come on the next download)
    touched = {a["invoice_id"] for p in posts for a in ((p["body"] or {}).get("invoices") or [])}
    touched |= {m.group(1) for p in posts for m in [re.search(r"/invoices/(\d+)/", p["path"] or "")] if m}
    known = dict((s.stats or {}).get("invoice_notes") or {})
    todo = [i["invoice_id"] for i in invoices if i["invoice_id"] in touched and i["invoice_id"] not in known]
    for iid in todo[:READ_NOTES]:
        try:
            known[iid] = ((z.get(f"/invoices/{iid}").get("invoice") or {}).get("notes") or "")[:300]
        except (zc.ZohoError, httpx.HTTPError):
            break
    s.stats = {**(s.stats or {}), "invoice_notes": known}
    for i in invoices:
        i.setdefault("notes", known.get(i["invoice_id"], ""))
    pending = len([x for x in todo if x not in known])
    payouts = [{"id": p.id, "ref": p.ref, "date": p.date.isoformat() if p.date else None, "orders": p.orders or []} for p in rows]
    rep = eco_report.build(payouts, posts, invoices, payments, cns)
    if pending:
        rep["summary"].append((f"Order ids not read from Zoho yet for {pending} invoice(s): download again in a minute", ""))
    data = eco_report.workbook(rep, f"{s.marketplace} settlement: {s.name}")
    audit(ctx.db, ctx.user, "eco_settlement.invoice_report", "eco_settlement", s.id, client_id=s.client_id, org_id=s.org_id)
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"{s.marketplace}_invoice_wise_{s.name}").strip("_")
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'})
