"""Marketplace sales and settlements in the app: settings, reading into a sales batch, payouts, and the Zoho entries.

Billing (asked once per org, Sales › Marketplaces):
  marketplace   one B2C customer per marketplace ("Amazon B2C")              the default
  common        one B2C customer for every marketplace ("E-commerce B2C")
  individual    the buyer's name where the report gives a real one; else the marketplace's B2C customer
A sale with a buyer GSTIN (Amazon Business, Flipkart's Business GST Number) is B2B: it goes to that buyer's own customer.

Each payout is posted as (all against the bank account picked for the settlement):
  1. customer payment(s): the sale value less refunds, applied to the payout's invoices
  2. the refunds' credit notes applied to what is still open on those invoices
  3. one journal: TCS receivable debited, the bank credited (TDS 194-O is the tax deducted on the receipt; only TDS on
     orders with no invoice in Zoho goes to TDS receivable here)
  4. a vendor payment to the marketplace for its charges, applied to its open bills (its fee invoices), or left open
so the bank in Zoho moves by exactly the amount that reached the bank.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.extract import money
from app.bills.service import norm_no
from app.core.storage import storage
from app.export.zoho_bills import STATES
from app.models import (Client, Customer, DepositAccount, EcoPayout, EcoSettings, EcoSettlement, LedgerAccount, Org, SalesBatch, SalesInvoice,
                        SourceProfile, Upload, Vendor, ZohoPost)
from app.sales import eco
from app.sales.eco import r2
from app.sales.eco_formats import MARKETPLACES, SALES_FORMATS, SETTLEMENT_FORMATS, preset
from app.sales.eco_read import EcoError
from app.sales.service import TOLERANCE, computed, in_zoho_check, kind_of, mark_duplicates, own_state, stats, suggest_all

ZERO = Decimal(0)
KINDS = {"sales": "eco_sales", "settlement": "eco_settlement"}
MODES = ("marketplace", "common", "individual")


# ---- settings ------------------------------------------------------------------------------------
def settings(db: Session, org_id: int) -> dict:
    row = db.scalar(select(EcoSettings).where(EcoSettings.org_id == org_id))
    cfg = dict(row.config or {}) if row else {}
    cfg.setdefault("customer_mode", "marketplace")
    cfg.setdefault("common_name", "E-commerce B2C")
    names = {m: f"{m} B2C" for m in MARKETPLACES}
    names.update(cfg.get("names") or {})
    cfg["names"] = names
    cfg.setdefault("vendors", {})
    cfg.setdefault("tcs_account_id", None)
    cfg.setdefault("reimburse_account_id", None)  # where marketplace reimbursements (lost / damaged stock) are credited back
    cfg.setdefault("fee_refund_account_id", None)
    cfg.setdefault("unmatched", {})  # marketplace -> "advance" (default) or "fifo": money matched to no invoice
    if cfg.get("post_fees") is None:
        cfg["post_fees"] = True  # the marketplace's fees paid against its bills from the payout; off: the firm books them  # the charges account a vendor credit for a fee reimbursement credits
    cfg["reimbursement_rules"] = cfg.get("reimbursement_rules") or [dict(r) for r in REIMBURSEMENT_RULES]
    cfg.setdefault("tds_account_id", None)
    cfg.setdefault("apply_bills", True)
    cfg.setdefault("gstins", [])
    cfg["hsn_map"] = {**HSN_MAP, **(cfg.get("hsn_map") or {})}
    cfg.setdefault("item_map", {})  # report SKU -> Zoho item (id or name)
    cfg.setdefault("default_item", None)  # the Zoho item for a SKU not mapped (None: the item named like the income account)
    cfg.setdefault("numbering", {})  # marketplace -> {"prefix", "suffix", "when": "clash" | "always"} (eco_rules)
    cfg.setdefault("warehouses", [])  # [{"code", "gstin"}]: warehouse code -> seller GSTIN
    cfg.setdefault("states", {})  # more state spellings -> Zoho state code
    cfg.setdefault("rates", {})  # marketplace -> {"tds", "tcs"} percent of net taxable value
    cfg.setdefault("settlement_accounts", {})  # marketplace -> the clearing account its money goes through
    cfg.setdefault("discount_account_id", None)  # Sales Discount (store credit used on the own website)
    cfg.setdefault("lock_date", None)  # books locked up to (YYYY-MM-DD)
    cfg.setdefault("channels", {})  # marketplace -> eco_rules.channel(): inclusive, date column, repeated total, ...
    cfg.setdefault("inclusive_default", True)  # the company's prices include GST unless a channel says otherwise
    cfg.setdefault("tolerance", 1)  # rupees a document may differ from the report's total
    cfg.setdefault("store_credit", {"mode": "credit_note", "account_id": None})  # web stores: web_payments.py
    cfg.setdefault("debit_note_earlier", "net")  # a debit note reversing an earlier month's credit: "net" | "debit_note"
    cfg.setdefault("products", [])  # product master: [{"key": SKU / name, "item", "hsn", "rate"}] (eco_rules)
    cfg.setdefault("settlement", {})  # marketplace -> settlement_rules(): payout transfers, fee bills, monthly TDS / TCS
    cfg["configured"] = row is not None
    return cfg


def save_settings(db: Session, org: Org, cfg: dict) -> dict:
    row = db.scalar(select(EcoSettings).where(EcoSettings.org_id == org.id))
    if row is None:
        row = EcoSettings(firm_id=org.firm_id, org_id=org.id, config={})
        db.add(row)
    keep = {k: cfg.get(k) for k in ("customer_mode", "common_name", "names", "vendors", "tcs_account_id", "tds_account_id", "reimburse_account_id", "fee_refund_account_id", "reimbursement_rules", "post_fees", "unmatched", "apply_bills", "gstins", "hsn_map", "item_map", "default_item",
                                  "numbering", "warehouses", "states", "rates", "settlement_accounts", "discount_account_id", "lock_date", "settlement", "products", "channels", "inclusive_default", "tolerance", "debit_note_earlier", "store_credit")}
    row.config = keep
    db.flush()
    return settings(db, org.id)


# ---- HSN ------------------------------------------------------------------------------------------
# Zoho / the e-invoice need 6 digits or more; marketplace reports often give 4. A firm adds its own in Marketplace settings.
HSN_MAP = {"3305": "33059090", "330510": "33051090"}


def hsn_codes(db: Session, inv: SalesInvoice) -> list[str]:
    m = settings(db, inv.org_id)["hsn_map"]
    out = []
    for h in (inv.extracted or {}).get("hsn") or []:
        h = re.sub(r"\D", "", str(h))
        h = m.get(h, h)
        if h and h not in out:
            out.append(h)
    return out


def hsn_problem(db: Session, inv: SalesInvoice) -> str | None:
    short = [h for h in hsn_codes(db, inv) if len(h) < 6]
    if short:
        return (f"HSN {', '.join(short)} has fewer than 6 digits: add its full code in Sales › Marketplace settings › HSN codes")
    return None


# ---- the company's own GST registrations ----------------------------------------------------------
def registrations(db: Session, org_id: int) -> list[str]:
    """The GSTINs this Zoho org books sales under: the company's GSTIN, and any more set in Marketplace settings
    (a company has one registration per state it sells from, e.g. Amazon / Flipkart warehouses)."""
    org = db.get(Org, org_id)
    c = db.get(Client, org.client_id) if org else None
    out = [c.gstin.strip().upper()] if c and c.gstin and len(c.gstin.strip()) == 15 else []
    for g in settings(db, org_id).get("gstins") or []:
        if g not in out:
            out.append(g)
    # Zoho Locations of this org that carry a GSTIN of the same company (same PAN)
    for loc in (org.locations or []) if org else []:
        g = (loc.get("gstin") or "").upper()
        if out and len(g) == 15 and g[2:12] == out[0][2:12] and g not in out:
            out.append(g)
    return out


def location_of(db: Session, org: Org | None, gstin: str | None) -> str | None:
    """The Zoho location (location_id) documents of this GSTIN are posted under: the one picked for it in Marketplace
    settings, else the location Zoho shows with that GSTIN. None = Zoho's default (the head office)."""
    g = (gstin or "").strip().upper()
    if not org or not g:
        return None
    ids = {x.get("location_id") for x in org.locations or []}
    hit = (org.gst_locations or {}).get(g)
    if hit and hit in ids:
        return str(hit)
    for loc in org.locations or []:
        if (loc.get("gstin") or "").upper() == g and loc.get("location_id"):
            return str(loc["location_id"])
    return None


def location_problem(db: Session, inv) -> str | None:
    """A document sold under one of the org's other registrations needs that GSTIN's Zoho location to be posted there.
    The company's main GSTIN goes to Zoho's default (head office) when no location is tied to it."""
    sg = ((inv.extracted or {}).get("seller_gstin") or "").strip().upper()
    if not sg:
        return None
    org = db.get(Org, inv.org_id)
    if location_of(db, org, sg):
        return None
    c = db.get(Client, inv.client_id)
    if c and c.gstin and sg == c.gstin.strip().upper():
        return None
    if not (org and org.locations):
        return (f"Sold under GSTIN {sg}, another registration of the company: run Sync from Zoho (Admin) so the app reads "
                "Zoho's locations, then tie this GSTIN to its location in Sales › Marketplace settings")
    return f"Sold under GSTIN {sg}: pick its Zoho location in Sales › Marketplace settings › GST registrations"


def seller_problem(db: Session, inv: SalesInvoice) -> str | None:
    """Why a marketplace document can't be raised in this org: the report says it was sold under a GSTIN that isn't
    one of the org's registrations. None when it is, or when the report gives no seller GSTIN."""
    sg = ((inv.extracted or {}).get("seller_gstin") or "").strip().upper()
    if not sg:
        return None
    mine = registrations(db, inv.org_id)
    if sg in mine:
        return None
    if not mine:
        return (f"The report says this was sold under GSTIN {sg}, but the company's GSTIN isn't set: set it in Admin "
                "(and any other registrations in Sales › Marketplace settings) before raising it")
    others = [o for o in db.scalars(select(Org).where(Org.client_id == inv.client_id, Org.id != inv.org_id))
              if sg in registrations(db, o.id)]
    if others:
        return f"Sold under GSTIN {sg}, which {others[0].name} books, not this Zoho org: upload the report there"
    if any(sg[2:12] == g[2:12] for g in mine):
        return (f"Sold under GSTIN {sg}, the company's registration in state {sg[:2]}, which isn't set up for this Zoho org. "
                "If this org books that registration too, add it in Sales › Marketplace settings › GST registrations")
    return (f"Sold under GSTIN {sg}, which isn't this company's ({', '.join(mine)}): this report is probably another "
            "seller's or another company's. It can't be raised here")


def rule_problems(db: Session, inv: SalesInvoice) -> list[str]:
    """What the company's Marketplace settings hold back: no seller GSTIN where it has several, a ship-to state not in
    the state list, a date in the locked period."""
    from app.sales import eco_rules

    cfg = settings(db, inv.org_id)
    x = inv.extracted or {}
    out = []
    if not (x.get("seller_gstin") or "").strip() and len(registrations(db, inv.org_id)) > 1:
        wh = x.get("warehouse") or (inv.invoice_no or "")[:6]
        out.append(f"Seller GSTIN not in the report and warehouse {wh} isn't mapped: add it in Sales › Marketplace settings › "
                   "Warehouses")
    if not inv.place_of_supply and x.get("state_raw"):
        out.append(f"Ship-to state \"{x['state_raw']}\" isn't in the state list: add it in Sales › Marketplace settings › States")
    if lp := eco_rules.locked(cfg, inv.invoice_date):
        out.append(lp)
    if inv.doc_type in ("invoice", "credit_note") and (zp := eco_rules.zero_rate_problem(inv.lines or [])):
        out.append(zp)
    return out


def run_stoppers(db: Session, b: SalesBatch) -> list[str]:
    """What stops a marketplace batch as a whole (nothing in it is posted until fixed): a document with no seller GSTIN
    where the company has several (warehouse not mapped), a ship-to state the state list doesn't know."""
    several = len(registrations(db, b.org_id)) > 1
    no_gstin: dict[str, int] = defaultdict(int)
    states: dict[str, int] = defaultdict(int)
    for x in db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status != "skipped")):
        ex = x.extracted or {}
        if x.doc_type not in ("invoice", "credit_note"):
            continue
        if several and not (ex.get("seller_gstin") or "").strip():
            no_gstin[ex.get("warehouse") or (x.invoice_no or "")[:6] or "?"] += 1
        if not x.place_of_supply and ex.get("state_raw"):
            states[ex["state_raw"]] += 1
    out = []
    if no_gstin:
        out.append(f"{sum(no_gstin.values())} document(s) have no seller GSTIN: warehouse / fulfilment centre "
                   f"{', '.join(sorted(no_gstin))[:200]} isn't mapped. Add it in Sales › Marketplace settings › Warehouses, then Read files again")
    if states:
        out.append(f"{sum(states.values())} document(s) ship to a state the list doesn't know ({', '.join(sorted(states))[:200]}). "
                   "Add it in Sales › Marketplace settings › States, then Read files again")
    return out


def b2c_name(cfg: dict, marketplace: str) -> str:
    if cfg["customer_mode"] == "common":
        return cfg.get("common_name") or "E-commerce B2C"
    return (cfg.get("names") or {}).get(marketplace) or f"{marketplace} B2C"


def real_name(s: str | None) -> bool:
    """A person's or firm's name, not a code (Myntra gives a scrambled id)."""
    return bool(s) and bool(re.fullmatch(r"[A-Za-z][A-Za-z .&'()-]{2,80}", s.strip())) and " " in s.strip()


# ---- formats -----------------------------------------------------------------------------------
def saved_formats(db: Session, client_id: int, kind: str) -> dict[str, dict]:
    out = {}
    for p in db.scalars(select(SourceProfile).where(SourceProfile.client_id == client_id, SourceProfile.kind == KINDS[kind])
                        .order_by(SourceProfile.id.desc())):
        out[f"profile:{p.id}"] = {**p.config, "name": p.name}
    return out


def all_formats(db: Session, client_id: int, kind: str) -> dict[str, dict]:
    return {**saved_formats(db, client_id, kind), **(SALES_FORMATS if kind == "sales" else SETTLEMENT_FORMATS)}


def get_format(db: Session, client_id: int, kind: str, key: str) -> dict:
    if key.startswith("profile:"):
        p = db.get(SourceProfile, int(key.split(":", 1)[1]))
        if not p or p.client_id != client_id or p.kind != KINDS[kind]:
            raise EcoError("That saved format isn't this client's")
        return {**p.config, "name": p.name}
    if key not in (SALES_FORMATS if kind == "sales" else SETTLEMENT_FORMATS):
        raise EcoError("Unknown format")
    return preset(kind, key)


def source_text(source: list, names: dict | None = None) -> str | None:
    """Where a document was read from, for the Zoho log: "april.csv · Sheet1 rows 12, 13, 14"."""
    by: dict = {}
    for f, sheet, row in source or []:
        by.setdefault(((names or {}).get(f, f), sheet), []).append(row)
    parts = []
    for (f, sheet), rows in by.items():
        where = " · ".join(x for x in (f, sheet if sheet and sheet != f else None) if x)
        rs = ", ".join(str(r) for r in rows[:20]) + (" …" if len(rows) > 20 else "")
        parts.append(f"{where} row{'s' if len(rows) > 1 else ''} {rs}".strip())
    return "; ".join(parts)[:500] or None


def paths_of(db: Session, upload_ids: list[int]) -> list[Path]:
    return [storage.path(db.get(Upload, u).storage_key) for u in upload_ids]


# ---- sales batch -----------------------------------------------------------------------------------
def read_eco(db: Session, b: SalesBatch, progress=lambda p, m: None) -> dict:
    st = b.stats or {}
    paths = paths_of(db, st["uploads"])
    fmt = get_format(db, b.client_id, "sales", st["format"])
    mp = st.get("marketplace") or fmt.get("marketplace") or "Marketplace"
    progress(10, f"Reading the {mp} report")
    from app.sales import eco_rules

    cfg = settings(db, b.org_id)
    ch = eco_rules.channel(cfg, mp)
    docs, info = eco.read_sales(paths, eco_rules.with_channel(fmt, ch))
    names = {storage.path(db.get(Upload, u).storage_key).name: db.get(Upload, u).filename for u in st["uploads"]}
    seq, given = None, {}
    if eco_rules.numbering(cfg, mp)["when"] == "sequence":  # the app's own running numbers: after the highest used
        used = [0]
        for no, x in db.execute(select(SalesInvoice.invoice_no, SalesInvoice.extracted).where(
                SalesInvoice.org_id == b.org_id, SalesInvoice.source == "eco", SalesInvoice.marketplace == mp)):
            if (x or {}).get("seq"):
                used.append(int(x["seq"]))
                given[(x.get("report_no") or "", )] = (no, int(x["seq"]))  # a document read before keeps its number
        seq = max(used + [(ch["start_seq"] or 1) - 1])
    b.stats = {**st, "read": info, "customer_mode": cfg["customer_mode"]}
    made = []
    from app.sales import eco_rules

    mine_all = registrations(db, b.org_id)
    for d in docs:
        # seller GSTIN: the report's, else the warehouse map's, else the company's only registration; never blank when
        # the company has several (the document is held until its warehouse is mapped)
        wh = eco_rules.warehouse_gstin(cfg, d.warehouse, d.no)
        if not d.seller_gstin:
            d.seller_gstin = wh or (mine_all[0] if len(mine_all) == 1 else None)
        elif wh and wh != d.seller_gstin:
            d.warnings.append(f"The report says seller GSTIN {d.seller_gstin}, but warehouse {d.warehouse or d.no[:6]} is mapped to "
                              f"{wh} in Marketplace settings: the report's GSTIN is used")
        if not d.state and d.state_raw:
            d.state = eco_rules.state_from(cfg, d.state_raw)
            if d.state:
                d.warnings = [w for w in d.warnings if "ship-to state wasn't in the report" not in w]
        report_no = None
        if d.doc_type == "invoice" and eco_rules.numbering(cfg, mp)["when"] == "always" and (new := eco_rules.renamed(cfg, mp, d.no)):
            report_no, d.no = d.no, new
        elif d.doc_type == "invoice" and seq is not None:
            if (d.no,) in given:
                report_no, (d.no, my_seq) = d.no, given[(d.no,)]
            else:
                seq += 1
                my_seq = seq
                report_no, d.no = d.no, eco_rules.sequence_no(cfg, mp, seq)
        # the report's own figures, before the product master or rounding changes anything (the file check shows both)
        as_reported = {k: money(getattr(d, k)) for k in ("taxable", "tax", "igst", "cgst", "sgst", "cess", "total", "tcs", "tds",
                                                          "discount", "shipping")}
        as_reported["cgst"] = money(d.cgst - d.sgst)  # cgst holds CGST + SGST while reading
        inv = SalesInvoice(firm_id=b.firm_id, client_id=b.client_id, org_id=b.org_id, batch_id=b.id, source="eco",
                           filename=f"{mp} {d.no}"[:300], read_method="eco", read_quality="good", invoice_no=d.no, invoice_date=d.date,
                           place_of_supply=d.state, lines=eco_rules.apply_products(cfg, _lines_of(d), d.warnings),
                           cess=d.cess, adjustment=ZERO, total=d.total, doc_type=d.doc_type, ref_invoice_no=d.original_no,
                           order_id=(d.order_ids[0] if d.order_ids else None), marketplace=mp, warnings=list(d.warnings))
        if d.buyer_gstin:
            inv.customer_gstin, inv.customer_name = d.buyer_gstin, d.customer_name
        elif (cfg["customer_mode"] == "individual" and real_name(d.customer_name)) or (fmt.get("own_customers") and d.customer_name):
            inv.customer_name = d.customer_name
        else:
            inv.customer_name = b2c_name(cfg, mp)
        db.add(inv)
        db.flush()
        # the seller's state is the registration it was sold under (a warehouse state), never assumed: intra-state
        # (CGST + SGST) when the place of supply is that state, IGST otherwise
        mine = d.seller_gstin[:2] if d.seller_gstin else own_state(db, inv)
        if inv.place_of_supply and mine:
            inv.inter_state = inv.place_of_supply != mine
            if (d.igst and not inv.inter_state) or (d.cgst and inv.inter_state):
                inv.warnings = (inv.warnings or []) + [
                    f"The report charged {'IGST' if d.igst else 'CGST + SGST'}, but the place of supply {inv.place_of_supply} "
                    f"{'is' if not inv.inter_state else 'is not'} the seller's state {mine}: posted as "
                    f"{'IGST' if inv.inter_state else 'CGST + SGST'}"]
        elif d.igst:
            inv.inter_state = True
        elif d.cgst:
            inv.inter_state = False
        else:
            inv.inter_state = False
        taxable, tax = computed(inv)
        if any(ln.get("master") for ln in inv.lines or []):  # rates from the product master: the document's GST follows
            d.taxable, d.tax = taxable, tax
        diff = (d.total or ZERO) - (taxable + tax + (d.cess or ZERO))
        if abs(diff) <= max(TOLERANCE, ch["tolerance"]):
            inv.adjustment = diff
        inv.kind = kind_of(inv)
        inv.extracted = {"source": "eco", "marketplace": mp, "sheet": d.sheet, "order_ids": d.order_ids[:50], "item_ids": d.item_ids[:50],
                         "hsn": d.hsn[:10], "tcs": str(d.tcs), "tds": str(d.tds), "eco_gstin": d.eco_gstin, "seller_gstin": d.seller_gstin, "rows": d.rows,
                         "taxable": str(d.taxable), "tax": str(d.tax), "buyer": d.customer_name if d.buyer_gstin else None,
                         "warehouse": d.warehouse, "state_raw": d.state_raw, **({"report_no": report_no} if report_no else {}),
                         **({"seq": my_seq} if seq is not None and report_no else {}), "inclusive": ch["inclusive"],
                         "from_rows": source_text(d.source, names), "reported": as_reported}
        if d.doc_type in ("debit_note", "pending"):
            inv.status = "skipped"
            if d.doc_type == "pending":
                inv.extracted = {**inv.extracted, "pending": True}
        made.append(inv)
    db.flush()
    carry_over(db, b, made, mp)
    # step 1 is the file alone: Zoho is compared only when asked ("Compare with Zoho", step 2)
    b.stats = {**(b.stats or {}), "zoho_check": None, "compared": None, "in_zoho": 0}
    progress(85, "Proposing customers and accounts")
    suggest_all(db, b)
    mark_duplicates(db, b)
    out = stats(db, b)
    invs = [x for x in made if x.status != "skipped"]
    b.stats = {**(b.stats or {}), "credit_notes": sum(1 for x in invs if x.doc_type == "credit_note"),
               "tcs": money(sum((Decimal(x.extracted.get("tcs") or 0) for x in invs), ZERO)),
               "tds": money(sum((Decimal(x.extracted.get("tds") or 0) for x in invs), ZERO))}
    # TDS / TCS at the set rates on net taxable value (sales less credit notes), beside the report's own figures
    rt = eco_rules.rates(cfg, mp)
    net = sum(((Decimal(x.extracted.get("taxable") or 0)) * (-1 if x.doc_type == "credit_note" else 1) for x in made
               if x.doc_type in ("invoice", "credit_note") and (x.status != "skipped" or (x.extracted or {}).get("in_zoho"))), ZERO)
    b.stats = {**b.stats, "net_taxable": money(net), "rates": rt,
               "tcs_at_rate": money(net * Decimal(str(rt["tcs"])) / 100), "tds_at_rate": money(net * Decimal(str(rt["tds"])) / 100)}
    return out


def carry_over(db: Session, b: SalesBatch, made: list[SalesInvoice], mp: str) -> None:
    """Across uploads of one marketplace:
      - an order that was in transit in an earlier upload and is invoiced now is no longer pending;
      - a debit note reversing an earlier upload's cash-back credit note of the same order and amount: if that credit
        note isn't in Zoho yet, both are left out; if it is, the debit note stays listed to reverse it by hand."""
    orders = {o for x in made for o in (x.extracted or {}).get("order_ids") or []}
    if not orders:
        return
    earlier = [x for x in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == b.org_id, SalesInvoice.source == "eco",
                                                                SalesInvoice.marketplace == mp, SalesInvoice.batch_id != b.id))
               if orders & set((x.extracted or {}).get("order_ids") or [])]
    resolved = reversed_ = nets = 0
    dn_rule = settings(db, b.org_id).get("debit_note_earlier") or "net"
    for x in made:
        mine = set((x.extracted or {}).get("order_ids") or [])
        if x.doc_type == "invoice":
            for e in earlier:
                if (e.extracted or {}).get("pending") and not e.extracted.get("pending_resolved") and mine & set(e.extracted.get("order_ids") or []):
                    e.extracted = {**e.extracted, "pending_resolved": x.invoice_no}
                    resolved += 1
        elif x.doc_type == "debit_note":
            for e in earlier + [c for c in made if c.doc_type == "credit_note" and c.status != "skipped"]:
                if e.doc_type != "credit_note" or not mine & set((e.extracted or {}).get("order_ids") or []):
                    continue
                same_month = bool(e.invoice_date and x.invoice_date and e.invoice_date.strftime("%Y-%m") == x.invoice_date.strftime("%Y-%m"))
                if not same_month or e.status == "posted" or abs((e.total or ZERO) - (x.total or ZERO)) > Decimal("1"):
                    # an earlier month's credit (or one already in Zoho): the company's setting says how it is reversed
                    if dn_rule == "debit_note":
                        x.status = "draft"
                        x.extracted = {**(x.extracted or {}), "post_dn": True, "reverses": e.invoice_no}
                        x.warnings = (x.warnings or []) + [f"Reverses credit note {e.invoice_no} of {e.invoice_date or 'an earlier upload'}: "
                                                           "posted to Zoho as a debit note (an invoice to the same customer)"]
                    else:
                        x.extracted = {**(x.extracted or {}), "net_open": str(x.total or ZERO), "reverses": e.invoice_no}
                        x.warnings = (x.warnings or []) + [f"Reverses credit note {e.invoice_no} of {e.invoice_date or 'an earlier upload'}: "
                                                           "netted into this order's next credit note"]
                    nets += 1
                elif e.status != "skipped":
                    e.status = "skipped"
                    e.warnings = (e.warnings or []) + [f"Reversed by debit note {x.invoice_no} in a later upload: left out"]
                    x.warnings = (x.warnings or []) + [f"Reverses cash-back credit note {e.invoice_no} of an earlier upload: both left out"]
                    reversed_ += 1
                break
    # a debit note waiting to be netted (this upload's or an earlier one's) reduces the order's next credit note
    waiting = [x for x in made if x.doc_type == "debit_note" and (x.extracted or {}).get("net_open")]
    waiting += [e for e in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == b.org_id, SalesInvoice.source == "eco",
                                                                 SalesInvoice.marketplace == mp, SalesInvoice.doc_type == "debit_note",
                                                                 SalesInvoice.batch_id != b.id))
                if (e.extracted or {}).get("net_open") and orders & set(e.extracted.get("order_ids") or [])]
    for dn in waiting:
        left = Decimal(dn.extracted["net_open"])
        for cn in made:
            if left <= 0 or cn.doc_type != "credit_note" or cn.status == "skipped" or not (cn.total or ZERO) > 0:
                continue
            if not set((cn.extracted or {}).get("order_ids") or []) & set(dn.extracted.get("order_ids") or []):
                continue
            if cn.invoice_date and dn.invoice_date and cn.invoice_date < dn.invoice_date:
                continue  # only a later credit note
            cut = min(left, cn.total)
            k = (cn.total - cut) / cn.total
            cn.lines = [{**ln, "taxable": str(r2(Decimal(str(ln.get("taxable") or 0)) * k)),
                         **({"gross": str(r2(Decimal(str(ln["gross"])) * k))} if ln.get("gross") else {})} for ln in cn.lines or []]
            cn.total = cn.total - cut
            cn.extracted = {**(cn.extracted or {}), "netted": str(cut), "taxable": str(r2(Decimal(str(cn.extracted.get("taxable") or 0)) * k))}
            cn.warnings = (cn.warnings or []) + [f"Reduced by {cut} for debit note {dn.invoice_no} that reverses an earlier credit"]
            if cn.total <= 0:
                cn.status = "skipped"
            left -= cut
        dn.extracted = {**dn.extracted, "net_open": str(left) if left > 0 else None}
    still = sum(1 for e in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == b.org_id, SalesInvoice.source == "eco",
                                                                  SalesInvoice.marketplace == mp, SalesInvoice.doc_type == "pending"))
                if not (e.extracted or {}).get("pending_resolved"))
    b.stats = {**(b.stats or {}), "pending_resolved": resolved, "cashback_reversed_earlier": reversed_, "pending_open": still,
               "debit_notes_earlier": nets}


def dry_run(db: Session, b: SalesBatch) -> dict:
    """What the batch would do, per month and seller GSTIN: invoices and credit notes to post, already in Zoho, held,
    left out; the report's totals beside them; TDS / TCS (report and at the set rates); and warnings, including a month
    or GSTIN of the report with nothing going to Zoho."""
    from app.sales import eco_rules
    from app.sales.service import problems

    cfg = settings(db, b.org_id)
    mp = (b.stats or {}).get("marketplace")
    rt = eco_rules.rates(cfg, mp)
    rows: dict[tuple, dict] = {}
    warn: dict[str, int] = defaultdict(int)
    split: list[str] = []
    for x in db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id).order_by(SalesInvoice.id)):
        ex = x.extracted or {}
        key = (x.invoice_date.strftime("%Y-%m") if x.invoice_date else "no date", (ex.get("seller_gstin") or "not known"))
        r = rows.setdefault(key, {"month": key[0], "gstin": key[1], "inv_n": 0, "inv": ZERO, "cn_n": 0, "cn": ZERO, "in_zoho_n": 0,
                                  "in_zoho": ZERO, "held_n": 0, "held": ZERO, "out_n": 0, "out": ZERO, "report": ZERO, "taxable": ZERO,
                                  "tcs": ZERO, "tds": ZERO, "pending_n": 0})
        sign = -1 if x.doc_type == "credit_note" else 1
        amt = x.total or ZERO
        if x.doc_type == "pending":
            r["pending_n"] += 1
            warn["In transit (pending), not invoiced"] += 1
            continue
        if x.doc_type == "debit_note":
            warn["Debit notes listed, not posted"] += 1
            continue
        if x.doc_type in ("invoice", "credit_note"):
            r["report"] += sign * amt
            r["taxable"] += sign * Decimal(ex.get("taxable") or 0)
            r["tcs"] += sign * Decimal(ex.get("tcs") or 0)
            r["tds"] += sign * Decimal(ex.get("tds") or 0)
        if ex.get("in_zoho"):
            r["in_zoho_n"] += 1
            r["in_zoho"] += sign * amt
            warn["Already in Zoho: left out"] += 1
        elif x.status == "skipped":
            r["out_n"] += 1
            r["out"] += sign * amt
            warn["Left out by hand or reversed"] += 1
        elif x.status in ("draft", "held") and (ps := problems(db, x)):
            r["held_n"] += 1
            r["held"] += sign * amt
            for p in ps:
                warn[p.split(":")[0][:90]] += 1
        elif x.doc_type == "invoice":
            r["inv_n"] += 1
            r["inv"] += amt
        elif x.doc_type == "credit_note":
            r["cn_n"] += 1
            r["cn"] += amt
        if ex.get("report_no"):
            warn["Numbered with the prefix / suffix (Zoho had the number)"] += 1
        for w in x.warnings or []:
            if w.startswith("The report's invoice value") or w.startswith("GST in the report"):
                warn["Report amounts that don't add up"] += 1
            elif "product master says" in w:
                warn["GST rate in the report differs from the product master (posted at the master's rate)"] += 1
            elif "store credit" in w.lower() and x.doc_type == "invoice" and x.invoice_no:
                split.append(x.invoice_no)
    if split:
        from app.sales.web_payments import needs_split

        for n in needs_split(db, b.org_id, mp, split):
            warn["Needs payment split: paid partly with store credit, no payments file uploaded for the order yet"] += 1
    out = []
    for r in sorted(rows.values(), key=lambda r: (r["month"], r["gstin"])):
        booked = r["inv"] - r["cn"] + r["in_zoho"]
        r["difference"] = r["report"] - booked - r["held"] - r["out"]
        r["tcs_rate"] = r["taxable"] * Decimal(str(rt["tcs"])) / 100
        r["tds_rate"] = r["taxable"] * Decimal(str(rt["tds"])) / 100
        if r["inv_n"] + r["cn_n"] + r["in_zoho_n"] == 0 and (r["held_n"] or r["out_n"]):
            warn[f"{r['month']} · GSTIN {r['gstin']}: nothing from the report goes to Zoho"] += 1
        out.append({k: (money(v) if isinstance(v, Decimal) else v) for k, v in r.items()})
    read = (b.stats or {}).get("read") or {}
    for t, n in (read.get("not_invoiced") or {}).items():
        warn[f"Not invoiced in the report: {t}"] += n
    for t, n in (read.get("unknown_types") or {}).items():
        warn[f"Row type nobody has named yet: {t}"] += n
    if read.get("cashback_reversed"):
        warn["Cash back reversed by a debit note in the same file: both left out"] += read["cashback_reversed"]
    stops = run_stoppers(db, b)
    return {"rows": out, "stopped": stops,
            "warnings": [{"text": k, "count": v} for k, v in sorted(warn.items(), key=lambda kv: -kv[1])],
            "rates": rt, "pending_open": (b.stats or {}).get("pending_open", 0)}


def _lines_of(d) -> list[dict]:
    """A line per GST rate and HSN, with the report's own tax-inclusive amount (so the posted total is the report's)."""
    parts = {k: v for k, v in d.parts.items() if money(v[0]) != "0.00"}
    if len({k[0] for k in parts}) != len(d.lines) or not parts:
        return [{"taxable": money(t), "rate": r} for r, t in d.lines.items()]
    return [{"taxable": money(t), "rate": r, "hsn": h or None, "gross": money(g), "sku": sku, "name": (name or "")[:200] or None,
             "qty": str(q.normalize()) if q else None}
            for (r, h, sku, name), (t, g, q) in parts.items()]


# ---- against Zoho -----------------------------------------------------------------------------------
CLASH_DAYS = 60  # Amazon starts its invoice numbers again every 1 April: the same number months apart is another invoice


def cn_reference(marketplace: str | None, no: str | None) -> str:
    """The reference a marketplace credit note carries in Zoho: "Amazon BLR8-C-47"."""
    return f"{marketplace or 'Marketplace'} {no or ''}".strip()[:50]


def _zday(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _same_customer(z: dict, inv: SalesInvoice) -> bool:
    return (z.get("customer_name") or "").strip().lower() == (inv.customer_name or "").strip().lower()


def zoho_check(db: Session, b: SalesBatch, made: list[SalesInvoice], marketplace: str) -> None:
    """Each document against Zoho, before it is put up for review:
      invoice: Zoho has the number for the same customer on the same date -> set aside, "Already in Zoho";
               the number for another customer, or another date -> held, "Number clash" (Amazon restarts numbers each April)
      credit note: a Zoho credit note with reference "<Marketplace> <number>" for the same customer, the same original
               invoice and the same total -> set aside, "Already in Zoho";
               else the original invoice in Zoho fully paid -> held, "Original invoice already paid: needs decision"."""
    from app.zoho.client import ZohoError
    from app.zoho.connection import client_for

    org = db.get(Org, b.org_id) if hasattr(db, "get") else None  # (tests pass a stand-in session)
    if org is not None and org.provider == "tally":
        return tally_check(db, b, made, marketplace, org)
    try:
        z = client_for(db, b.org_id)
    except ZohoError:
        b.stats = {**(b.stats or {}), "zoho_check": "This org isn't linked to Zoho, so nothing was checked against Zoho"}
        return
    nos = {norm_no(x.invoice_no) for x in made if x.invoice_no}
    earlier = [x for x in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == b.org_id, SalesInvoice.status == "posted",
                                                                SalesInvoice.batch_id != b.id)) if norm_no(x.invoice_no) in nos]
    try:  # an earlier upload's documents deleted in Zoho since don't count any more
        released = release_deleted(db, z, earlier)
    except Exception:  # noqa: BLE001
        released = 0
    invs = [x for x in made if x.doc_type == "invoice" and x.invoice_no and x.status == "draft"]
    cns = [x for x in made if x.doc_type == "credit_note" and x.status == "draft"]
    dates = [x.invoice_date for x in invs + cns if x.invoice_date]
    known: dict[str, list[dict]] = defaultdict(list)  # Zoho invoices by number
    try:
        if dates:
            for r in z.get_all("/invoices", "invoices", date_start=(min(dates) - timedelta(days=CLASH_DAYS + 60)).isoformat(),
                               date_end=max(dates).isoformat()):
                if str(r.get("status") or "").lower() != "void":
                    known[norm_no(r.get("invoice_number"))].append(r)
    except Exception as e:  # noqa: BLE001 - the check is a nicety; the documents still read
        b.stats = {**(b.stats or {}), "zoho_check": f"Couldn't read Zoho's invoices: {e}"}
        return
    looked: set[str] = set()

    def by_number(no: str) -> list[dict]:
        k = norm_no(no)
        if k not in known and k not in looked:  # older than the window: ask Zoho for that number
            looked.add(k)
            for r in z.get("/invoices", invoice_number=no).get("invoices") or []:
                if str(r.get("status") or "").lower() != "void" and norm_no(r.get("invoice_number")) == k:
                    known[k].append(r)
        return known.get(k, [])

    def zinfo(r: dict) -> dict:
        return {"invoice_id": str(r.get("invoice_id")), "invoice_number": r.get("invoice_number"), "date": r.get("date"),
                "total": r.get("total"), "balance": r.get("balance"), "customer": r.get("customer_name")}

    from app.sales import eco_rules

    cfg = settings(db, b.org_id)
    renames: dict[str, str] = {}  # report number -> the number it is posted under (prefix / suffix)
    n_in = n_clash = n_cn = n_paid = n_renamed = 0
    for inv in invs:
        hits = by_number(inv.invoice_no)
        same = [r for r in hits if _same_customer(r, inv) and _zday(r.get("date")) == inv.invoice_date]
        if same:
            r = same[0]
            inv.status = "skipped"
            inv.extracted = {**(inv.extracted or {}), "in_zoho": zinfo(r)}
            inv.warnings = (inv.warnings or []) + [f"Already in Zoho as invoice {r.get('invoice_number')} ({r.get('customer_name')}, "
                                                   f"{r.get('date')}, {r.get('total')}); set aside"]
            n_in += 1
        elif hits:
            r = min(hits, key=lambda h: abs(((_zday(h.get("date")) or inv.invoice_date) - inv.invoice_date).days) if inv.invoice_date else 0)
            new = eco_rules.renamed(cfg, marketplace, inv.invoice_no) if not (inv.extracted or {}).get("report_no") else None
            hits2 = by_number(new) if new else []
            same2 = [h for h in hits2 if _same_customer(h, inv) and _zday(h.get("date")) == inv.invoice_date]
            if new and same2:  # booked before under the prefixed number
                h = same2[0]
                inv.status = "skipped"
                inv.extracted = {**(inv.extracted or {}), "in_zoho": zinfo(h), "report_no": inv.invoice_no}
                inv.warnings = (inv.warnings or []) + [f"Already in Zoho as invoice {h.get('invoice_number')} ({h.get('date')}, "
                                                       f"{h.get('total')}); set aside"]
                renames[norm_no(inv.invoice_no)] = new
                inv.invoice_no = new
                n_in += 1
            elif new and not hits2:  # the marketplace restarted its numbers: post it with the prefix / suffix
                inv.warnings = (inv.warnings or []) + [
                    f"Zoho already has invoice {inv.invoice_no} ({r.get('customer_name')}, {r.get('date')}, {r.get('total')}): "
                    f"this one will be posted as {new} (numbering in Marketplace settings)"]
                inv.extracted = {**(inv.extracted or {}), "report_no": inv.invoice_no, "renamed_for": zinfo(r)}
                renames[norm_no(inv.invoice_no)] = new
                inv.invoice_no = new
                n_renamed += 1
            else:
                inv.extracted = {**(inv.extracted or {}), "clash": zinfo(r)}
                n_clash += 1
    # credit notes against an invoice posted under the prefixed number: in this batch, or an earlier one
    refs = {norm_no(cn.ref_invoice_no) for cn in cns if cn.ref_invoice_no}
    earlier_renamed: dict[str, list[SalesInvoice]] = defaultdict(list)
    if refs - set(renames):
        for x in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == b.org_id, SalesInvoice.source == "eco",
                                                       SalesInvoice.doc_type == "invoice", SalesInvoice.batch_id != b.id)):
            rn = (x.extracted or {}).get("report_no")
            if rn and norm_no(rn) in refs:
                earlier_renamed[norm_no(rn)].append(x)
    for cn in cns:
        if not cn.ref_invoice_no:
            continue
        k = norm_no(cn.ref_invoice_no)
        if k in renames:
            cn.ref_invoice_no = renames[k]
        elif earlier_renamed.get(k):
            orders = set((cn.extracted or {}).get("order_ids") or [])
            cands = earlier_renamed[k]
            pick = next((x for x in cands if orders & set((x.extracted or {}).get("order_ids") or [])), None) or max(
                (x for x in cands if not cn.invoice_date or not x.invoice_date or x.invoice_date <= cn.invoice_date),
                key=lambda x: x.invoice_date or date.min, default=None)
            if pick:
                cn.ref_invoice_no = pick.invoice_no
    for cn in cns:
        ref = cn_reference(marketplace, cn.invoice_no)
        hits = [h for h in z.get("/creditnotes", reference_number=ref).get("creditnotes") or []
                if (h.get("reference_number") or "").strip() == ref and str(h.get("status") or "").lower() != "void"]
        orig = norm_no(cn.ref_invoice_no) if cn.ref_invoice_no else None

        def same_cn(h: dict) -> bool:
            applied = {norm_no(x) for x in str(h.get("applied_invoices") or "").split(",") if x.strip()}
            return (_same_customer(h, cn) and abs(Decimal(str(h.get("total") or 0)) - (cn.total or ZERO)) <= Decimal("0.01")
                    and (not orig or not applied or orig in applied))

        match = [h for h in hits if same_cn(h)]
        if match:
            h = match[0]
            cn.status = "skipped"
            cn.extracted = {**(cn.extracted or {}), "in_zoho": {"creditnote_id": str(h.get("creditnote_id")),
                            "creditnote_number": h.get("creditnote_number"), "date": h.get("date"), "total": h.get("total"),
                            "customer": h.get("customer_name"), "applied": h.get("applied_invoices")}}
            cn.warnings = (cn.warnings or []) + [f"Already in Zoho as credit note {h.get('creditnote_number')} ({ref}, {h.get('total')})"]
            n_cn += 1
            continue
        if hits:
            h = hits[0]
            cn.extracted = {**(cn.extracted or {}), "cn_clash": {"creditnote_number": h.get("creditnote_number"), "total": h.get("total"),
                            "customer": h.get("customer_name"), "applied": h.get("applied_invoices")}}
            continue
        if cn.ref_invoice_no:
            cands = [r for r in by_number(cn.ref_invoice_no) if _same_customer(r, cn)]
            before = [r for r in cands if not cn.invoice_date or (_zday(r.get("date")) or cn.invoice_date) <= cn.invoice_date]
            r = max(before or cands, key=lambda h: str(h.get("date") or ""), default=None)
            if r is not None:
                cn.extracted = {**(cn.extracted or {}), "original_zoho": zinfo(r)}
                try:  # Zoho takes a credit note against an invoice only with the invoice's place of supply
                    pos = (z.get(f"/invoices/{r.get('invoice_id')}").get("invoice") or {}).get("place_of_supply")
                except Exception:  # noqa: BLE001
                    pos = None
                if pos:
                    cn.extracted = {**cn.extracted, "original_zoho": {**cn.extracted["original_zoho"], "place_of_supply": pos}}
                    align_to_original(db, cn, ZOHO_TO_GST.get(pos), r.get("invoice_number"))
                if Decimal(str(r.get("balance") or 0)) <= 0:
                    cn.extracted = {**cn.extracted, "original_paid": True}
                    n_paid += 1
    here = {norm_no(x.invoice_no): x for x in made if x.doc_type == "invoice" and x.invoice_no}
    for cn in cns:  # the original is in this batch, not yet in Zoho
        if cn.status == "draft" and cn.ref_invoice_no and not (cn.extracted or {}).get("original_zoho") and (o := here.get(norm_no(cn.ref_invoice_no))):
            align_to_original(db, cn, o.place_of_supply, o.invoice_no)
    b.stats = {**(b.stats or {}), "zoho_check": "Checked against Zoho's invoices and credit notes", "in_zoho": n_in,
               "number_clash": n_clash, "renumbered": n_renamed, "credit_notes_in_zoho": n_cn, "original_paid": n_paid, "released_elsewhere": released}
    db.flush()


ZOHO_TO_GST = {v: k for k, v in STATES.items()}


def tally_check(db: Session, b: SalesBatch, made: list[SalesInvoice], marketplace: str, org: Org) -> None:
    """zoho_check for a company kept in Tally: the same rules, against the sales and credit-note vouchers read from Tally
    (Audit › GST › Books files › Read from Tally). Months not read yet are asked of the connector now; "Check again" then
    checks them too."""
    from app.models import BooksFile
    from app.sales import eco_rules

    invs = [x for x in made if x.doc_type == "invoice" and x.invoice_no and x.status == "draft"]
    cns = [x for x in made if x.doc_type == "credit_note" and x.status == "draft"]
    dates = [x.invoice_date for x in invs + cns if x.invoice_date]
    known: dict[str, list[dict]] = defaultdict(list)  # Tally sales vouchers by number
    cn_known: dict[str, list[dict]] = defaultdict(list)
    months: set[str] = set()
    for f in db.scalars(select(BooksFile).where(BooksFile.org_id == org.id, BooksFile.kind.in_(("invoice", "creditnote")))):
        if (f.data or {}).get("source") != "tally":
            continue
        if f.date_from:
            months.add(f.date_from.strftime("%Y-%m"))
        for d in (f.data or {}).get("docs") or []:
            r = {"invoice_id": d.get("guid"), "invoice_number": d.get("number"), "date": d.get("date"), "total": d.get("total"),
                 "balance": d.get("balance"), "customer_name": d.get("party"), "gstin": d.get("gstin"),
                 "voucher_type": d.get("voucher_type"), "applied": d.get("applied_to")}
            (cn_known if d.get("kind") == "creditnote" else known)[norm_no(d.get("number"))].append(r)
    want = {x.strftime("%Y-%m") for x in dates}
    unread = sorted(want - months)
    asked = ""
    if unread:
        from app.tally import service as ts

        c = ts.connector_for(db, org)
        if c is not None and org.tally_company:
            frm = date.fromisoformat(unread[0] + "-01")
            last = date.fromisoformat(unread[-1] + "-01")
            to = (last.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            ts.start_vouchers(db, org, c, frm, to, None)
            asked = (f"; {len(unread)} month{'s' if len(unread) != 1 else ''} not read from Tally yet: asked the connector to read "
                     "them (keep Tally open with this company), then press Check again")
        else:
            asked = f"; {len(unread)} month{'s' if len(unread) != 1 else ''} not read from Tally yet (Audit › GST › Books files › Read from Tally)"

    def same(r: dict, inv: SalesInvoice) -> bool:
        g = (r.get("gstin") or "").upper()
        if g and inv.customer_gstin:
            return g == inv.customer_gstin.upper()
        return _same_customer(r, inv)

    def info(r: dict) -> dict:
        return {**{k: r.get(k) for k in ("invoice_id", "invoice_number", "date", "total", "balance")}, "customer": r.get("customer_name"),
                "where": "Tally"}

    cfg = settings(db, b.org_id)
    renames: dict[str, str] = {}
    n_in = n_clash = n_cn = n_renamed = 0
    for inv in invs:
        hits = known.get(norm_no(inv.invoice_no), [])
        hit_same = [r for r in hits if same(r, inv) and _zday(r.get("date")) == inv.invoice_date]
        if hit_same:
            r = hit_same[0]
            inv.status = "skipped"
            inv.extracted = {**(inv.extracted or {}), "in_zoho": info(r)}
            inv.warnings = (inv.warnings or []) + [f"Already in Tally as {r.get('voucher_type') or 'voucher'} {r.get('invoice_number')} "
                                                   f"({r.get('customer_name')}, {r.get('date')}, {r.get('total')}); set aside"]
            n_in += 1
        elif hits:
            r = hits[0]
            new = eco_rules.renamed(cfg, marketplace, inv.invoice_no) if not (inv.extracted or {}).get("report_no") else None
            hits2 = known.get(norm_no(new), []) if new else []
            same2 = [h for h in hits2 if same(h, inv) and _zday(h.get("date")) == inv.invoice_date]
            if new and same2:
                h = same2[0]
                inv.status = "skipped"
                inv.extracted = {**(inv.extracted or {}), "in_zoho": info(h), "report_no": inv.invoice_no}
                inv.warnings = (inv.warnings or []) + [f"Already in Tally as {h.get('invoice_number')} ({h.get('date')}, {h.get('total')}); set aside"]
                renames[norm_no(inv.invoice_no)] = new
                inv.invoice_no = new
                n_in += 1
            elif new and not hits2:
                inv.warnings = (inv.warnings or []) + [
                    f"Tally already has {inv.invoice_no} ({r.get('customer_name')}, {r.get('date')}, {r.get('total')}): "
                    f"this one will be posted as {new} (numbering in Marketplace settings)"]
                inv.extracted = {**(inv.extracted or {}), "report_no": inv.invoice_no, "renamed_for": info(r)}
                renames[norm_no(inv.invoice_no)] = new
                inv.invoice_no = new
                n_renamed += 1
            else:
                inv.extracted = {**(inv.extracted or {}), "clash": info(r)}
                n_clash += 1
    for cn in cns:
        if cn.ref_invoice_no and norm_no(cn.ref_invoice_no) in renames:
            cn.ref_invoice_no = renames[norm_no(cn.ref_invoice_no)]
        hits = cn_known.get(norm_no(cn.invoice_no), [])
        match = [h for h in hits if same(h, cn) and abs(Decimal(str(h.get("total") or 0)) - (cn.total or ZERO)) <= Decimal("1.00")]
        if match:
            h = match[0]
            cn.status = "skipped"
            cn.extracted = {**(cn.extracted or {}), "in_zoho": info(h)}
            cn.warnings = (cn.warnings or []) + [f"Already in Tally as credit note {h.get('invoice_number')} ({h.get('date')}, {h.get('total')}); set aside"]
            n_cn += 1
        elif hits:
            h = hits[0]
            cn.extracted = {**(cn.extracted or {}), "cn_clash": {"creditnote_number": h.get("invoice_number"), "total": h.get("total"),
                                                                  "customer": h.get("customer_name")}}
    b.stats = {**(b.stats or {}), "zoho_check": "Checked against the sales and credit-note vouchers read from Tally" + asked,
               "in_zoho": n_in, "number_clash": n_clash, "renumbered": n_renamed, "credit_notes_in_zoho": n_cn, "original_paid": 0,
               "released_elsewhere": 0, "books": "Tally"}
    db.flush()


def align_to_original(db: Session, cn: SalesInvoice, code: str | None, invoice_no: str | None) -> bool:
    """A credit note takes its original invoice's place of supply (and so its IGST / CGST + SGST), whatever state the
    return row gives: Zoho applies it to that invoice only then. True when it changed."""
    if not code or code == cn.place_of_supply:
        return False
    was = cn.place_of_supply
    seller = ((cn.extracted or {}).get("seller_gstin") or "")[:2] or own_state(db, cn)
    cn.place_of_supply = code
    if seller:
        cn.inter_state = code != seller
    cn.warnings = [w for w in (cn.warnings or []) if not w.startswith("Place of supply set to")] + [
        f"Place of supply set to {STATES.get(code, code)}, the original invoice {invoice_no}'s (the report gave {STATES.get(was or '', was)})"]
    return True


def release_deleted(db: Session, z, invs: list[SalesInvoice], user=None) -> int:
    """Documents posted from here that were deleted in Zoho since: checked one by one in Zoho (not found), then let go,
    the posting row kept as "deleted" for the record, so the same numbers can be posted again and the batch deleted."""
    from app.core.audit import audit
    from app.zoho.client import ZohoError

    posted = [x for x in invs if x.status == "posted"]
    if not posted:
        return 0
    rows = db.scalars(select(ZohoPost).where(ZohoPost.entity_type == "sales_invoice", ZohoPost.entity_id.in_([x.id for x in posted]),
                                             ZohoPost.status == "posted")).all()
    by_doc: dict[int, list] = defaultdict(list)
    for r in rows:
        by_doc[r.entity_id].append(r)
    n = 0
    for inv in posted:
        made = next((r for r in by_doc.get(inv.id, []) if r.action in ("invoice", "creditnote") and r.zoho_id), None)
        if not made:
            continue
        kind = "invoice" if made.action == "invoice" else "creditnote"
        try:
            z.get(f"/{kind}s/{made.zoho_id}")
            continue  # still there
        except ZohoError as e:
            gone = e.status == 404 or "does not exist" in str(e).lower()
            if not gone:
                continue
        today = date.today().isoformat()
        for r in by_doc[inv.id]:
            r.status = "deleted"
            r.error = f"Deleted in Zoho (found missing on {today})"
        inv.status = "skipped"
        inv.notes = f"Deleted in Zoho (found on {today})"
        inv.extracted = {**(inv.extracted or {}), "deleted_in_zoho": {"date": today, "zoho_id": made.zoho_id}}
        audit(db, user, "sales.deleted_in_zoho", "sales_invoice", inv.id, firm_id=inv.firm_id, client_id=inv.client_id,
              org_id=inv.org_id, after={"invoice_no": inv.invoice_no, "zoho_id": made.zoho_id})
        n += 1
    db.flush()
    return n


def recheck(db: Session, b: SalesBatch, user=None) -> dict:
    """Check a marketplace batch against Zoho again without reading the file again: documents posted from here and
    since deleted in Zoho are let go (in this batch, and earlier uploads with the same numbers); then what isn't posted
    is checked again (already in Zoho, number clashes, credit notes, paid originals); then the in-app duplicates."""
    from app.zoho.connection import client_for

    invs = db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id)).all()
    org = db.get(Org, b.org_id) if hasattr(db, "get") else None
    released = 0 if org is not None and org.provider == "tally" else release_deleted(db, client_for(db, b.org_id), invs, user)
    keys = ("in_zoho", "clash", "cn_clash", "original_zoho", "original_paid", "pos_mismatch")
    for x in invs:
        ex = x.extracted or {}
        if x.status == "skipped" and ex.get("in_zoho") or x.status == "draft":
            if x.status == "skipped":
                x.status = "draft"
            x.extracted = {k: v for k, v in ex.items() if k not in keys}
            x.warnings = [w for w in (x.warnings or []) if not w.startswith(("Already in Zoho", "Already in Tally", "Tally already has"))]
    db.flush()
    zoho_check(db, b, invs, (b.stats or {}).get("marketplace") or "Marketplace")
    mark_duplicates(db, b)
    out = stats(db, b)
    b.stats = {**(b.stats or {}), "released": released, "rechecked_at": date.today().isoformat(),
               "compared": datetime.now().isoformat(timespec="minutes")}
    # read again: what was approved before stays approved (same number, nothing to fix now)
    before = b.stats.get("approved_before") or {}
    if before:
        from app.sales.service import problems

        for x in invs:
            was = before.get(norm_no(x.invoice_no)) if x.invoice_no else None
            if was and x.status == "draft" and not problems(db, x):
                x.status, x.approved_by = "approved", was[0]
                x.approved_at = datetime.fromisoformat(was[1]) if was[1] else None
        b.stats = {k: v for k, v in b.stats.items() if k != "approved_before"}
        out = stats(db, b)
    return {**out, "released": released, "released_elsewhere": b.stats.get("released_elsewhere") or 0}


def compared(b: SalesBatch | None) -> bool:
    """Step 2 done: the batch was compared with Zoho (batches read before the two steps were checked at upload)."""
    st = (b.stats or {}) if b is not None else {}
    return bool(st.get("compared") or ("compared" not in st and st.get("zoho_check")))


def zoho_problems(inv: SalesInvoice, b: SalesBatch | None = None) -> list[str]:
    """What holds a marketplace document back after the Zoho check (it can't be approved or posted)."""
    ex = inv.extracted or {}
    out = []
    if b is not None and not compared(b):
        out.append("Press Compare (step 2, at the top of the batch) first: nothing is approved or posted before it")
    if c := ex.get("clash"):
        out.append(f"Number clash: {c.get('where') or 'Zoho'} invoice {c.get('invoice_number')} dated {c.get('date')} for {c.get('customer')}")
    if c := ex.get("cn_clash"):
        out.append(f"Zoho credit note {c.get('creditnote_number')} has this reference but another customer, total or invoice "
                   f"({c.get('customer')}, {c.get('total')}, against {c.get('applied') or 'no invoice'}): check it")
    if ex.get("original_paid"):
        out.append("Original invoice already paid: needs decision")
    return out


# ---- settlements -----------------------------------------------------------------------------------
def store_payouts(db: Session, s: EcoSettlement, payouts: list[eco.Payout]) -> list[EcoPayout]:
    prev = {p.ref: p for p in db.scalars(select(EcoPayout).where(EcoPayout.org_id == s.org_id, EcoPayout.status != "skipped",
                                                                 EcoPayout.settlement_id != s.id))}
    out = []
    for p in payouts:
        row = EcoPayout(firm_id=s.firm_id, org_id=s.org_id, settlement_id=s.id, ref=p.ref, date=p.date, bank=p.bank, sales=p.sales,
                        refunds=p.refunds, tcs=p.tcs, tds=p.tds, charges=p.charges, orders=p.orders, others=p.others,
                        problems=list(p.problems))
        old = prev.get(p.ref)
        if old:
            row.duplicate_of, row.status = old.id, "skipped"
            row.problems = row.problems + [f"Already read in an earlier upload (payout {old.ref}, {old.status}); set aside"]
        elif p.problems:
            row.status = "skipped"
        db.add(row)
        out.append(row)
    db.flush()
    return out


def invoices_by_order(db: Session, org_id: int, marketplace: str) -> tuple[dict, dict]:
    """(by order id, by number): the org's marketplace documents not skipped, newest last. Those set aside because Zoho
    already has them count too: they tell which Zoho invoice an order is."""
    by_order: dict[str, list[SalesInvoice]] = defaultdict(list)
    by_no: dict[str, SalesInvoice] = {}
    for inv in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == org_id, SalesInvoice.source == "eco",
                                                     SalesInvoice.marketplace == marketplace).order_by(SalesInvoice.id)):
        if inv.status == "skipped" and not (inv.extracted or {}).get("in_zoho"):
            continue
        for o in (inv.extracted or {}).get("order_ids") or ([inv.order_id] if inv.order_id else []):
            by_order[o].append(inv)
        if inv.invoice_no:
            by_no[norm_no(inv.invoice_no)] = inv
        if (rn := (inv.extracted or {}).get("report_no")):  # numbered with the prefix / suffix: the report's number too
            by_no.setdefault(norm_no(rn), inv)
    return by_order, by_no


def docs_for(order: dict, by_order: dict, by_no: dict, doc_type: str) -> list[SalesInvoice]:
    hit = by_no.get(norm_no(order.get("doc_no"))) if order.get("doc_no") else None
    out = [hit] if hit and hit.doc_type == doc_type else []
    for inv in by_order.get(order.get("order_id") or "", []):
        if inv.doc_type == doc_type and inv not in out:
            out.append(inv)
    return out


def sold(o: dict) -> Decimal:
    return Decimal(o["sold"]) if "sold" in o else max(Decimal(o["value"]), ZERO)


def refunded(o: dict) -> Decimal:
    return Decimal(o["refunded"]) if "refunded" in o else max(-Decimal(o["value"]), ZERO)


def payout_links(db: Session, s: EcoSettlement, rows: list[EcoPayout]) -> dict[int, dict]:
    by_order, by_no = invoices_by_order(db, s.org_id, s.marketplace)
    out = {}
    for p in rows:
        found = missing = 0
        miss: list[str] = []
        for o in p.orders or []:
            for typ, amt in (("invoice", sold(o)), ("credit_note", refunded(o))):
                if not amt:
                    continue
                if docs_for(o, by_order, by_no, typ):
                    found += 1
                else:
                    missing += 1
                    if len(miss) < 20:
                        miss.append(("CN " if typ == "credit_note" else "") + (o.get("doc_no") or o.get("order_id") or "?"))
        out[p.id] = {"orders_found": found, "orders_missing": missing, "missing": miss}
    return out


# What a reimbursement line is, by its text: "account" (stock lost or damaged: credited back to the reimbursements
# account in the payout's journal) or "vendor credit" (a refund of the marketplace's own charges: a vendor credit to it).
# A firm edits these in Marketplace settings; a reimbursement no rule names is asked about.
REIMBURSEMENT_RULES = [
    {"match": "FBA Inventory Reimbursement", "to": "account"},
    {"match": "lost or damaged", "to": "account"},
    {"match": "SAFE-T", "to": "account"},
    {"match": "fee reimbursement", "to": "vendor credit"},
    {"match": "Fee Refund", "to": "vendor credit"},
    {"match": "Fee Reversal", "to": "vendor credit"},
    {"match": "commission", "to": "vendor credit"},
]


def reimbursement_kind(cfg: dict, what: str) -> str | None:
    w = (what or "").lower()
    for r in cfg.get("reimbursement_rules") or []:
        if r.get("match") and r["match"].lower() in w:
            return r.get("to")
    return None


def reimbursed(p, cfg: dict | None = None, kind: str | None = None) -> Decimal:
    """What the marketplace reimbursed in this payout: all of it, or (with cfg) only that of one kind (None: unknown)."""
    return sum((Decimal(str(x.get("net") or 0)) for x in (p.others or []) if x.get("reimbursement")
                and (cfg is None or reimbursement_kind(cfg, x.get("what")) == kind)), ZERO)


# The firm's choice: the app posts a payout's receipts (full invoice value) and credit notes only. Fees, TCS, TDS,
# reimbursements and fee refunds stay in the clearing account for the firm to book (TCS from GSTR-2B, TDS from 26AS).
# The code that books them is kept, switched off here.
BOOK_CHARGES = False


def payout_problems(db: Session, s: EcoSettlement, p: EcoPayout) -> list[str]:
    out = []
    if p.duplicate_of:
        out.append("Already read in an earlier upload")
    if not s.bank_account_id:
        out.append("Pick the bank account the payouts went to")
    if not (p.orders or p.others) and p.bank:
        out.append("No settlement lines for this payout in the file")
    if not BOOK_CHARGES:
        return out
    cfg = settings(db, s.org_id)
    for x in p.others or []:
        if x.get("reimbursement") and reimbursement_kind(cfg, x.get("what")) not in ("account", "vendor credit"):
            out.append(f"Reimbursement \"{x.get('what', '').split(' · ', 1)[-1]}\" ({money(Decimal(str(x.get('net') or 0)))}): say in "
                       "Sales › Marketplaces › Reimbursements whether it goes back to an account or is a vendor credit")
    if reimbursed(p, cfg, "account") and not cfg.get("reimburse_account_id"):
        out.append(f"{s.marketplace} reimbursed {money(reimbursed(p, cfg, 'account'))} for lost or damaged stock. Fix once for all payouts: "
                   "Sales › Marketplaces › settings, pick an account in \"Reimbursements credited back to\", then Save")
    if reimbursed(p, cfg, "vendor credit"):
        if not cfg.get("fee_refund_account_id"):
            out.append(f"{s.marketplace} refunded {money(reimbursed(p, cfg, 'vendor credit'))} of its fees. Fix once for all payouts: "
                       "Sales › Marketplaces › settings, pick an account in \"Charges account for vendor credits\", then Save")
        if not (cfg.get("vendors") or {}).get(s.marketplace):
            out.append(f"Fix once for all payouts: Sales › Marketplaces › settings, pick {s.marketplace}'s vendor, then Save")
    if p.charges > 0 and cfg.get("post_fees", True) and not (cfg.get("vendors") or {}).get(s.marketplace):
        out.append(f"Pick the vendor {s.marketplace} is in Zoho (Sales › Marketplaces)")
    if p.charges < 0 and not cfg.get("fee_refund_account_id"):
        out.append(f"{s.marketplace} gave back {money(-p.charges)} more than it charged. Fix once for all payouts: Sales › Marketplaces › "
                   "settings, pick an account in \"Charges account for vendor credits\", then Save")
    return out


# ---- Zoho entries ---------------------------------------------------------------------------------
@dataclass
class Live:
    invoices: dict  # number -> {invoice_id, customer_id, balance}
    credits: dict  # number -> {creditnote_id, customer_id, balance}
    bills: list  # the marketplace vendor's open bills, oldest first
    paid: set = field(default_factory=set)  # (number, date) of the marketplace customer's invoices Zoho has as paid


def live_state(db: Session, z, s: EcoSettlement) -> Live:
    from app.zoho.sync import _open_docs

    inv = {}
    for r in _open_docs(z, "/invoices", "invoices", ["Status.Unpaid", "Status.PartiallyPaid", "Status.OverDue"]):
        if r.get("invoice_number"):
            inv[norm_no(r["invoice_number"])] = {"invoice_id": str(r["invoice_id"]), "customer_id": str(r.get("customer_id")),
                                                 "balance": Decimal(str(r.get("balance") or 0)), "number": r["invoice_number"],
                                                 "date": r.get("date"), "location_id": r.get("location_id") or None}
    cns = {}
    for r in z.get_all("/creditnotes", "creditnotes", filter_by="Status.Open"):
        if r.get("creditnote_number"):
            cns[norm_no(r["creditnote_number"])] = {"creditnote_id": str(r["creditnote_id"]), "customer_id": str(r.get("customer_id")),
                                                    "balance": Decimal(str(r.get("balance") or r.get("total") or 0)),
                                                    "date": r.get("date")}
    bills = []
    cfg = settings(db, s.org_id)
    vid = (cfg.get("vendors") or {}).get(s.marketplace)
    v = db.get(Vendor, vid) if vid else None
    if cfg.get("apply_bills") and v and v.external_contact_id:
        seen = {}
        for f in ("Status.Open", "Status.Overdue", "Status.PartiallyPaid"):  # bills: Overdue, not OverDue as on invoices
            for r in z.get_all("/bills", "bills", vendor_id=v.external_contact_id, filter_by=f):
                if str(r.get("vendor_id")) == str(v.external_contact_id):  # Zoho drops vendor_id with some filters
                    seen[str(r["bill_id"])] = r
        bills = sorted(({"bill_id": k, "number": r.get("bill_number"), "date": r.get("date"), "balance": Decimal(str(r.get("balance") or 0))}
                        for k, r in seen.items()), key=lambda x: (x["date"] or "", x["number"] or ""))
        bills = [b for b in bills if b["balance"] > 0]
    # invoices already paid in Zoho (the firm booked those receipts itself): an order on one is already received.
    # Keyed by number and date: marketplaces restart their numbering each year.
    paid = set()
    cust = db.scalar(select(Customer).where(Customer.org_id == s.org_id, Customer.name == b2c_name(cfg, s.marketplace),
                                            Customer.is_active))
    days = [d for d in db.scalars(select(EcoPayout.date).where(EcoPayout.settlement_id == s.id)) if d] if s.id else []
    if cust and cust.external_contact_id and days:
        for r in z.get_all("/invoices", "invoices", customer_id=cust.external_contact_id, filter_by="Status.Paid",
                           date_start=(min(days) - timedelta(days=120)).isoformat(), date_end=max(days).isoformat()):
            if r.get("invoice_number") and str(r.get("customer_id")) == str(cust.external_contact_id):
                paid.add((norm_no(r["invoice_number"]), r.get("date")))
    return Live(inv, cns, bills, paid)


def fifo_apply(alloc: list, left: Decimal, queue: list, balances: dict, when: str | None) -> Decimal:
    """Apply `left` to the open invoices in `queue` (oldest first) dated on or before `when`; returns what is left."""
    from app.zoho import post as zp

    done = {a["invoice_id"]: a for a in alloc}
    for k, z in queue:
        if left <= 0:
            break
        if when and z.get("date") and z["date"] > when:
            break  # the queue is by date: the rest are later than the payment
        b = balances.get(k, ZERO)
        if b <= 0:
            continue
        x = min(b, left)
        if z["invoice_id"] in done:
            done[z["invoice_id"]]["amount_applied"] = zp._f(Decimal(str(done[z["invoice_id"]]["amount_applied"])) + x)
        else:
            alloc.append({"invoice_id": z["invoice_id"], "amount_applied": zp._f(x)})
        balances[k] = b - x
        left -= x
    return left


def same_day(z: dict, inv: SalesInvoice) -> bool:
    """A Zoho document and ours with the same number are the same only on the same date (marketplaces restart their
    numbering each year). Without a date on either side, the number decides."""
    return not (z.get("date") and inv.invoice_date) or z["date"] == inv.invoice_date.isoformat()


def settlement_rules(cfg: dict, marketplace: str | None) -> dict:
    """Per marketplace, all off unless switched on (a firm that books these itself is not doubled):
    transfers: each payout moved from the settlement account to payout_bank_id (a bank transfer, never a journal);
    fee_bills: the marketplace's open bills paid from the settlement account on each bill's date;
    tds_tcs: each ended month's TDS / TCS at the set rates on net taxable value, moved from the settlement account to the
    receivable, as a transfer or (if Zoho refuses a transfer into that account) a journal."""
    r = (cfg.get("settlement") or {}).get(marketplace or "") or {}
    return {"transfers": bool(r.get("transfers")) and bool(r.get("payout_bank_id")), "payout_bank_id": r.get("payout_bank_id"),
            "fee_bills": bool(r.get("fee_bills")), "tds_tcs": bool(r.get("tds_tcs")),
            "tds_tcs_entry": r.get("tds_tcs_entry") if r.get("tds_tcs_entry") in ("transfer", "journal") else "transfer"}


def month_net(db: Session, org_id: int, marketplace: str, month: str) -> dict:
    """{seller GSTIN: {"taxable", "tcs", "tds"}} of the marketplace's sales less credit notes in a month (YYYY-MM), as the
    app holds them (documents Zoho already had count; one per number and date across uploads)."""
    y, m = int(month[:4]), int(month[5:7])
    start = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1)
    seen: dict = {}
    for x in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == org_id, SalesInvoice.source == "eco",
                                                   SalesInvoice.marketplace == marketplace, SalesInvoice.invoice_date >= start,
                                                   SalesInvoice.invoice_date < end).order_by(SalesInvoice.id)):
        ex = x.extracted or {}
        if x.doc_type not in ("invoice", "credit_note") or (x.status == "skipped" and not ex.get("in_zoho")):
            continue
        seen[(x.doc_type, norm_no(ex.get("report_no") or x.invoice_no or ""), x.invoice_date)] = x
    out: dict = defaultdict(lambda: {"taxable": ZERO, "tcs": ZERO, "tds": ZERO})
    for x in seen.values():
        ex = x.extracted or {}
        sign = -1 if x.doc_type == "credit_note" else 1
        r = out[ex.get("seller_gstin") or ""]
        for k in ("taxable", "tcs", "tds"):
            r[k] += sign * Decimal(str(ex.get(k) or 0))
    return dict(out)


def _posted_amount(rec: ZohoPost) -> str:
    body = (rec.request or {}).get("body") or {}
    if body.get("amount") is not None:
        return str(body["amount"])
    lines = body.get("line_items") or []
    return str(lines[0].get("amount")) if lines else ""


def settlement_extras(db: Session, s: EcoSettlement, rows: list[EcoPayout], live: Live | None, today: date | None = None) -> list:
    """The settlement account's other entries (section 5 of the marketplace rules), each switched on per marketplace:
    the marketplace's fee bills paid from it, and each ended month's TDS / TCS moved to the receivables."""
    from app.zoho import post as zp

    from app.sales import eco_rules

    cfg = settings(db, s.org_id)
    sr = settlement_rules(cfg, s.marketplace)
    if not (sr["fee_bills"] or sr["tds_tcs"]):
        return []
    today = today or date.today()
    bank = db.get(DepositAccount, s.bank_account_id) if s.bank_account_id else None
    org = db.get(Org, s.org_id)
    out = []

    def item(action: str, label: str, amount: Decimal) -> zp.Item:
        action = action[:40]
        it = zp.Item(f"org:{s.org_id}:{action}", "eco_org", s.org_id, action, label, amount)
        prev = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "eco_org", ZohoPost.entity_id == s.org_id,
                                                ZohoPost.action == action, ZohoPost.status.in_(("posting", "posted"))))
        it.done = {"status": prev.status, "zoho_id": prev.zoho_id, "at": prev.created_at.isoformat(),
                   "amount": _posted_amount(prev)} if prev else None
        it.extra = {}
        if live is None:
            it.problem = "Not connected to Zoho for this company"
        elif not bank or not bank.external_account_id:
            it.problem = "The settlement account has no Zoho id; run Sync from Zoho in Admin"
        return it

    days = [p.date for p in rows if p.date]
    if sr["fee_bills"]:
        vid = (cfg.get("vendors") or {}).get(s.marketplace)
        vendor = db.get(Vendor, vid) if vid else None
        last = max(days).isoformat() if days else None
        for b in (live.bills if live else []):
            if last and b["date"] and b["date"] > last:
                continue  # a bill after this settlement's payouts waits for the next one
            it = item(f"billpay:{b['bill_id']}", f"Pay {s.marketplace} bill {b['number']} ({b['date']}) {money(b['balance'])} "
                                                  "from the settlement account", b["balance"])
            it.extra = {"date": b["date"], "bill": b["number"]}
            it.problem = it.problem or (eco_rules.locked(cfg, date.fromisoformat(b["date"])) if b["date"] else None)
            if not it.problem and not (vendor and vendor.external_contact_id):
                it.problem = f"Pick the vendor {s.marketplace} is in Zoho (Sales › Marketplaces)"
            if not it.problem:
                it.path = "/vendorpayments"
                it.body = {"vendor_id": vendor.external_contact_id, "amount": zp._f(b["balance"]), "date": b["date"],
                           "reference_number": (b["number"] or "")[:50], "payment_mode": "Bank Transfer",
                           "paid_through_account_id": bank.external_account_id,
                           "description": f"{s.marketplace} bill {b['number']} paid from the settlement account"[:500],
                           "bills": [{"bill_id": b["bill_id"], "amount_applied": zp._f(b["balance"])}]}
            out.append(it)
    if sr["tds_tcs"]:
        accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == s.org_id))}
        rt = eco_rules.rates(cfg, s.marketplace)
        main = registrations(db, s.org_id)[0] if registrations(db, s.org_id) else ""
        months = sorted({d.strftime("%Y-%m") for d in days})
        for mo in months:
            y, m = int(mo[:4]), int(mo[5:7])
            end = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
            if end >= today:
                continue  # the month hasn't ended: its sales may not all be in yet
            for g, r in sorted(month_net(db, s.org_id, s.marketplace, mo).items()):
                for kind in ("tcs", "tds"):
                    amt = r2(r["taxable"] * Decimal(str(rt[kind])) / 100)
                    if amt <= 0:
                        continue
                    acc = accounts.get(cfg.get(f"{kind}_account_id"))
                    gst = g or main
                    it = item(f"{kind}:{s.marketplace[:10]}:{mo}:{gst}", f"{kind.upper()} {mo} · {gst or 'GSTIN not known'}: {money(amt)} "
                              f"({rt[kind]}% of {money(r['taxable'])}; report {money(r[kind])}) to receivable", amt)
                    it.extra = {"month": mo, "gstin": gst, "taxable": money(r["taxable"]), "rate": rt[kind], "report": money(r[kind]),
                                "date": end.isoformat()}
                    if it.done and it.done.get("amount") and Decimal(it.done["amount"]) != amt:
                        it.extra["now"] = money(amt)
                        it.label += f" · posted {money(Decimal(it.done['amount']))}: sales changed since, correct it by hand"
                    it.problem = it.problem or eco_rules.locked(cfg, end)
                    if not it.problem and not (acc and acc.external_account_id):
                        it.problem = f"Pick the {kind.upper()} receivable account in Sales › Marketplaces (and Sync from Zoho)"
                    if not it.problem:
                        what = f"{kind.upper()} {mo} on {s.marketplace} sales, {rt[kind]}% of net taxable {money(r['taxable'])}"
                        loc = location_of(db, org, gst) if gst else None
                        if sr["tds_tcs_entry"] == "transfer":
                            it.path = "/banktransactions"
                            it.body = {"transaction_type": "transfer_fund", "from_account_id": bank.external_account_id,
                                       "to_account_id": acc.external_account_id, "amount": zp._f(amt), "date": end.isoformat(),
                                       "reference_number": f"{s.marketplace} {kind.upper()} {mo}"[:50], "description": what[:500]}
                        else:
                            it.path = "/journals"
                            it.body = {"journal_date": end.isoformat(), "reference_number": f"{s.marketplace} {kind.upper()} {mo}"[:50],
                                       "notes": what[:500],
                                       "line_items": [{"account_id": acc.external_account_id, "debit_or_credit": "debit", "amount": zp._f(amt),
                                                       "description": what[:500]},
                                                      {"account_id": bank.external_account_id, "debit_or_credit": "credit", "amount": zp._f(amt),
                                                       "description": what[:500]}]}
                        if loc:
                            it.body["location_id"] = loc
                    out.append(it)
    return out


def unmatched_choice(cfg: dict, s: EcoSettlement) -> str | None:
    """What to do with receipt money matched to no invoice: the choice made on this settlement, else None (asked)."""
    return (s.stats or {}).get("unmatched")


def _by_day(it, inv_day: dict, c, loc, make) -> list:
    """A payout's receipt split into one receipt per invoice date (the company's setting "receipts by day"): each dated the
    invoices' date, the same reference; money applied to no invoice (an advance) goes with the latest day."""
    from app.zoho import post as zp

    days: dict[str, list] = defaultdict(list)
    for a in it.body["invoices"]:
        days[inv_day.get(a["invoice_id"]) or it.body["date"] or ""].append(a)
    if len(days) == 1 and next(iter(days)) == it.body["date"]:
        return [it]
    out = []
    last = max(days)
    for d in sorted(days):
        alloc = days[d]
        amt = sum((Decimal(str(a["amount_applied"])) for a in alloc), ZERO)
        if d == last:
            amt += Decimal(str(it.body["amount"])) - sum((Decimal(str(a["amount_applied"])) for a in it.body["invoices"]), ZERO)
        tag = f"{(c or 'b2c')[-10:]}" + (f"@{loc[-6:]}" if loc else "")
        x = make(f"payment:{d.replace('-', '')[2:]}:{tag}", f"{it.label} · invoices of {d}", amt)
        x.problem, x.path, x.params = it.problem, it.path, it.params
        x.body = {**it.body, "amount": zp._f(amt), "date": d or it.body["date"], "invoices": alloc}
        x.extra = {**(it.extra or {}), **(x.extra or {}), "applied": len(alloc), "day": d}
        out.append(x)
    return out


def payout_plan(db: Session, s: EcoSettlement, rows: list[EcoPayout], live: Live | None, unmatched: str | None = None) -> list:
    """The Zoho entries for the given payouts, worked out against Zoho's open documents now (each payout uses what the
    ones before it leave open)."""
    from app.zoho import post as zp

    from app.sales import eco_rules

    cfg = settings(db, s.org_id)
    bank = db.get(DepositAccount, s.bank_account_id) if s.bank_account_id else None
    accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == s.org_id))}
    tcs_acc, tds_acc = accounts.get(cfg.get("tcs_account_id")), accounts.get(cfg.get("tds_account_id"))
    back_acc = accounts.get(cfg.get("reimburse_account_id"))
    fee_acc = accounts.get(cfg.get("fee_refund_account_id"))
    vid = (cfg.get("vendors") or {}).get(s.marketplace)
    vendor = db.get(Vendor, vid) if vid else None
    cname = b2c_name(cfg, s.marketplace)
    cust = db.scalar(select(Customer).where(Customer.org_id == s.org_id, Customer.name == cname, Customer.is_active))
    by_order, by_no = invoices_by_order(db, s.org_id, s.marketplace)
    balances = {k: v["balance"] for k, v in (live.invoices if live else {}).items()}
    credits = {k: v["balance"] for k, v in (live.credits if live else {}).items()}
    bills = [dict(b) for b in (live.bills if live else [])]
    out = []

    def item(p: EcoPayout, action: str, label: str, amount: Decimal) -> zp.Item:
        it = zp.Item(f"payout:{p.id}:{action}", "eco_payout", p.id, action[:40], label, amount)
        prev = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "eco_payout", ZohoPost.entity_id == p.id,
                                                ZohoPost.action == action[:40], ZohoPost.status.in_(("posting", "posted"))))
        it.done = {"status": prev.status, "zoho_id": prev.zoho_id, "at": prev.created_at.isoformat()} if prev else None
        if not it.done:
            last = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "eco_payout", ZohoPost.entity_id == p.id,
                                                    ZohoPost.action == action[:40]).order_by(ZohoPost.id.desc()).limit(1))
            it.last_error = last.error if last and last.status == "failed" else None
        it.extra = {"payout": p.ref, "date": p.date.isoformat() if p.date else None, "source": f"{s.name} · payout {p.ref}"[:300]}
        return it

    choice = unmatched or unmatched_choice(cfg, s)
    by_day = eco_rules.channel(cfg, s.marketplace).get("receipts") == "day"  # one receipt per invoice date, not per payout
    fifo = choice == "fifo"
    leave = choice == "leave"  # the receipt is only what reaches invoices; the rest stays in the settlement account
    sr = settlement_rules(cfg, s.marketplace)
    payout_bank = db.get(DepositAccount, sr["payout_bank_id"]) if sr["transfers"] else None
    main_id = str(cust.external_contact_id) if cust and cust.external_contact_id else None
    fifo_queue = sorted(((k, z) for k, z in (live.invoices if live else {}).items() if z["customer_id"] == main_id),
                        key=lambda kz: (kz[1].get("date") or "", kz[1]["number"]))
    knocked: set = set()  # invoices this plan knocks off in full: a later part of the same order (Myntra pays in parts) is received
    for p in rows:
        ref, when = p.ref[:50], p.date.isoformat() if p.date else None
        blocked = None
        if live is None:
            blocked = "Not connected to Zoho for this company"
        elif not bank or not bank.external_account_id:
            blocked = "The bank account has no Zoho id; run Sync from Zoho in Admin"
        elif p.status not in ("approved", "posted"):
            blocked = "Approve the payout first"
        blocked = blocked or eco_rules.locked(cfg, p.date)
        # 1. receipts, per Zoho customer, applied to the payout's invoices
        apply: dict[tuple, list] = defaultdict(list)  # (customer_id, Zoho location or None) -> [(number, invoice_id, amount)]
        withheld: dict[str, Decimal] = defaultdict(lambda: ZERO)  # invoice_id -> TDS 194-O shown on the payment as tax deducted
        inv_day: dict[str, str | None] = {}  # invoice_id -> its date, for receipts grouped by day
        unapplied = ZERO
        # orders whose invoices Zoho already has as paid: received already, so neither the sale nor its refund is in the receipt
        # A report that names each order's invoice (Flipkart does) is matched to Zoho by that number when the app has
        # no sales report for it: only the marketplace customer's invoices count.
        paid = live.paid if live else set()
        paid_nos = {n for n, _ in paid}
        main = cust.external_contact_id if cust and cust.external_contact_id else None
        got, got_n = ZERO, set()
        extra_full = ZERO
        refunded_here = defaultdict(lambda: ZERO)
        for o in p.orders or []:
            refunded_here[o.get("order_id") or o.get("doc_no")] += refunded(o)
        for o in p.orders or []:
            ds = docs_for(o, by_order, by_no, "invoice")
            direct = not ds and o.get("doc_no") and norm_no(o["doc_no"]) in paid_nos
            keys = [norm_no(d.invoice_no) for d in ds if d.invoice_no] or ([norm_no(o["doc_no"])] if o.get("doc_no") else [])
            if keys and all(k in knocked for k in keys):
                direct = True
            if direct or ds and all((norm_no(d.invoice_no), d.invoice_date.isoformat() if d.invoice_date else None) in paid for d in ds):
                got += sold(o) - refunded(o)
                got_n.add(o.get("order_id") or o.get("doc_no"))
        for o in p.orders or []:
            v = sold(o)
            if v <= 0 or (o.get("order_id") or o.get("doc_no")) in got_n:
                continue
            tds_o = Decimal(o.get("tds") or 0) if Decimal(o.get("tds") or 0) > 0 else ZERO
            left = v
            for inv in docs_for(o, by_order, by_no, "invoice"):
                k = norm_no(inv.invoice_no)
                z = (live.invoices if live else {}).get(k)
                if not z or balances.get(k, ZERO) <= 0 or left <= 0 or not same_day(z, inv):
                    continue  # another year's invoice with the same number is not this one
                # the order is paid: its invoice is knocked off in full; what the report shows less (a discount,
                # shipping, rounding) stays in the clearing account with the fees
                full = not refunded_here[o.get("order_id") or o.get("doc_no")]  # a refund here: its credit note clears the rest
                a = balances[k] if full else min(left, balances[k])
                extra_full += max(a - left, ZERO)
                if a == balances[k]:
                    knocked.add(k)
                apply[(z["customer_id"], zp.sales_location(db, inv))].append((z["number"], z["invoice_id"], a))
                inv_day[z["invoice_id"]] = inv.invoice_date.isoformat() if inv.invoice_date else z.get("date")
                withheld[z["invoice_id"]] += r2(tds_o * a / v)
                balances[k] -= a
                left -= a
            if not docs_for(o, by_order, by_no, "invoice") and o.get("doc_no") and live and left > 0:
                k = norm_no(o["doc_no"])
                z = live.invoices.get(k)
                if z and z["customer_id"] == str(main) and balances.get(k, ZERO) > 0:
                    a = balances[k] if not refunded_here[o.get("order_id") or o.get("doc_no")] else min(left, balances[k])
                    extra_full += max(a - left, ZERO)
                    if a == balances[k]:
                        knocked.add(k)
                    apply[(z["customer_id"], z.get("location_id"))].append((z["number"], z["invoice_id"], a))
                    inv_day[z["invoice_id"]] = z.get("date")
                    balances[k] -= a
                    left -= a
            unapplied += max(left, ZERO)
        receipts = p.sales - p.refunds - got
        if got_n:
            it = item(p, "received", f"Already received in Zoho: {len(got_n)} order{'s' if len(got_n) != 1 else ''}, "
                                     f"{money(got)} (invoices paid there; not posted)", got)
            it.done = {"status": "in_zoho", "zoho_id": None, "at": None}
            it.extra = {**it.extra, "orders": len(got_n)}
            out.append(it)
        tds_on_payments = ZERO
        sums = {k: sum((a for _, _, a in xs), ZERO) for k, xs in apply.items()}
        receipts += extra_full  # full invoice values, even where the report shows less
        others = {k: v for k, v in sums.items() if k[0] != main}
        main_amount = receipts - sum(others.values(), ZERO)
        # the B2C receipt, one per Zoho location (GSTIN) its invoices are under; what isn't applied goes with the largest
        mains = sorted(((k, v) for k, v in sums.items() if k[0] == main), key=lambda kv: -kv[1]) or [((main, None), ZERO)]
        diff = main_amount - sum((v for _, v in mains), ZERO)
        split = []
        for k, v in mains:
            x = v
            if k == mains[0][0] or diff < 0:
                x = max(v + diff, ZERO)
                diff -= x - v
            split.append((k, x))
        if main_amount < 0:  # refunds over sales: shown as a problem on the one receipt
            split = [((main, None), main_amount)]
        pays = list(others.items()) + [(k, x) for k, x in split if x]
        locs: dict = defaultdict(lambda: ZERO)
        for (_, loc), x in pays:
            locs[loc] += x
        payout_loc = max(locs.items(), key=lambda kv: kv[1])[0] if locs else None
        for (c, loc), amt in pays:
            tag = f"{c or 'b2c'}@{loc[-8:]}" if loc else f"{c or 'b2c'}"
            it = item(p, f"payment:{tag}", f"Receipt {money(amt)} · {cname if c == main else 'B2B customer'}", amt)
            it.problem = blocked
            if not it.problem and c is None:
                it.problem = f"{cname} isn't a customer in Zoho yet: create it (Sales › Marketplaces) and run Sync from Zoho"
            elif not it.problem and amt <= 0:
                it.problem = ((f"Leaving out {money(got)} already received in Zoho, this payout's refunds are more than its sales: "
                               "they are refunds on invoices paid earlier. Post their credit notes from the sales batch first, "
                               "or record this receipt by hand") if got else
                              "The refunds in this payout are more than its sales: record it by hand")

            if not it.problem:
                left, alloc, tds_here = amt, [], ZERO
                for number, iid, a in apply.get((c, loc), []):
                    x = min(a, left)
                    if x > 0:
                        # the full invoice value: TDS and TCS are the firm's to book (from 26AS and GSTR-2B)
                        alloc.append({"invoice_id": iid, "amount_applied": zp._f(x)})
                        left -= x
                    if x < a:  # what the payment couldn't cover stays open for the credit notes
                        balances[norm_no(number)] += a - x
                # money no invoice was matched to: with FIFO for this marketplace, the customer's open invoices, oldest
                # first, dated on or before the payout; what is left stays as advance
                if left > 0 and c == main and fifo:
                    extra: list = []
                    left = fifo_apply(extra, left, fifo_queue, balances, when)
                    byid = {z["invoice_id"]: z for _, z in fifo_queue}
                    it.extra = {**(it.extra or {}), "fifo": [{"invoice": byid[a["invoice_id"]]["number"], "date": byid[a["invoice_id"]].get("date"),
                                                              "amount": str(a["amount_applied"])} for a in extra]}
                    have = {a["invoice_id"]: a for a in alloc}
                    for a in extra:
                        if a["invoice_id"] in have:
                            have[a["invoice_id"]]["amount_applied"] = zp._f(Decimal(str(have[a["invoice_id"]]["amount_applied"])) + Decimal(str(a["amount_applied"])))
                        else:
                            alloc.append(a)
                kept = ZERO
                if left > 0 and leave:
                    kept, amt, left = left, amt - left, ZERO
                tds_on_payments += tds_here
                it.amount = amt
                it.path = "/customerpayments"
                it.body = {"customer_id": c, "payment_mode": "Bank Transfer", "amount": zp._f(amt), "date": when,
                           "reference_number": ref, "description": f"{s.marketplace} payout {p.ref}"[:500],
                           "account_id": bank.external_account_id, "invoices": alloc}
                if loc:
                    it.body["location_id"] = loc
                it.extra = {**it.extra, "applied": len(alloc), "advance": str(max(left, ZERO)), "tds_withheld": str(tds_here)}
                if kept:
                    it.extra["left_in_settlement"] = str(kept)
                    it.label = f"Receipt {money(amt)} · {cname if c == main else 'B2B customer'} ({money(kept)} matched to no invoice stays in the settlement account)"
                    if amt <= 0:
                        it.done = {"status": "nothing", "zoho_id": None, "at": None}
            if by_day and it.body and len(it.body.get("invoices") or []) > 0:
                out.extend(_by_day(it, inv_day, c, loc, lambda a, lb, am, p=p: item(p, a, lb, am)))
                continue
            out.append(it)
        # 2. refunds: apply each credit note to what is open on its invoice, then on the payout's other invoices
        open_here = [(n, iid, c) for (c, _), xs in apply.items() for n, iid, _ in xs]
        for o in p.orders or []:
            if refunded(o) <= 0:
                continue
            for cn in docs_for(o, by_order, by_no, "credit_note"):
                k = norm_no(cn.invoice_no)
                zc = (live.credits if live else {}).get(k)
                if not zc or credits.get(k, ZERO) <= 0 or not same_day(zc, cn):
                    continue
                targets = []
                if cn.ref_invoice_no and norm_no(cn.ref_invoice_no) in (live.invoices if live else {}):
                    zi = live.invoices[norm_no(cn.ref_invoice_no)]
                    orig = by_no.get(norm_no(cn.ref_invoice_no))
                    if orig is None or same_day(zi, orig):
                        targets.append((zi["number"], zi["invoice_id"], zi["customer_id"]))
                targets += [t for t in open_here if t[0] != (targets[0][0] if targets else None)]
                left, alloc = credits[k], []
                for number, iid, c in targets:
                    if c != zc["customer_id"] or left <= 0:
                        continue
                    a = min(left, balances.get(norm_no(number), ZERO))
                    if a > 0:
                        alloc.append({"invoice_id": iid, "amount_applied": zp._f(a)})
                        balances[norm_no(number)] -= a
                        left -= a
                if not alloc:
                    continue
                credits[k] = left
                it = item(p, f"cn:{cn.invoice_no}", f"Apply credit note {cn.invoice_no}", credits.get(k, ZERO) + sum(Decimal(str(x["amount_applied"])) for x in alloc))
                it.problem = blocked
                it.path, it.body = f"/creditnotes/{zc['creditnote_id']}/invoices", {"invoices": alloc}
                out.append(it)
        # 2b. the payout itself: moved from the settlement account to the bank it reached (a transfer, never a journal)
        if sr["transfers"] and p.bank:
            amt = abs(p.bank)
            it = item(p, "transfer", f"Transfer {money(amt)} {'to' if p.bank > 0 else 'back from'} "
                                     f"{payout_bank.name if payout_bank else 'the payout bank'}", amt)
            it.problem = blocked
            if not it.problem and not (payout_bank and payout_bank.external_account_id):
                it.problem = "The payout bank has no Zoho id; run Sync from Zoho in Admin"
            elif not it.problem and payout_bank.id == bank.id:
                it.problem = "The payout bank is the settlement account itself: pick another in Sales › Marketplaces › Rules"
            if not it.problem:
                src, dst = (bank, payout_bank) if p.bank > 0 else (payout_bank, bank)
                it.path = "/banktransactions"
                it.body = {"transaction_type": "transfer_fund", "from_account_id": src.external_account_id,
                           "to_account_id": dst.external_account_id, "amount": zp._f(amt), "date": when,
                           "reference_number": ref, "description": f"{s.marketplace} payout {p.ref}"[:500]}
            out.append(it)
        if BOOK_CHARGES:
            # 3. reimbursements (lost / damaged stock) credited back to their account, received in the same bank. TCS and TDS
            # are not posted: the firm books them from GSTR-2B and 26AS; they stay in the clearing account until then.
            tds_left = ZERO
            tcs_here = ZERO
            back = reimbursed(p, cfg, "account")
            if back:
                label = " + ".join(x for x in (f"TCS {money(tcs_here)}" if tcs_here else "", f"TDS {money(tds_left)}" if tds_left else "") if x)
                label = (label + " to receivable" if label else "") + (f"{'; ' if label else ''}reimbursement {money(back)}" if back else "")
                it = item(p, "journal", label, tcs_here + tds_left + back)
                it.problem = blocked
                if not it.problem and (tcs_here or tds_left) and not (tcs_acc and tcs_acc.external_account_id and (not tds_left or (tds_acc and tds_acc.external_account_id))):
                    it.problem = "Pick the TCS and TDS receivable accounts in Sales › Marketplaces (and Sync from Zoho)"
                if not it.problem and back and not (back_acc and back_acc.external_account_id):
                    it.problem = "Pick the account reimbursements are credited back to in Sales › Marketplaces (and Sync from Zoho)"
                if not it.problem:
                    lines = []
                    for acc, amt, what in ((tcs_acc, tcs_here, "TCS"), (tds_acc, tds_left, "TDS u/s 194-O not on a receipt")):
                        if amt:
                            lines.append({"account_id": acc.external_account_id, "debit_or_credit": "debit" if amt > 0 else "credit",
                                          "amount": zp._f(abs(amt)), "description": f"{what} deducted by {s.marketplace}, payout {p.ref}"[:500]})
                    if back:
                        whats = "; ".join(x["what"].split(" · ", 1)[-1] for x in p.others
                                          if x.get("reimbursement") and reimbursement_kind(cfg, x.get("what")) == "account")
                        lines.append({"account_id": back_acc.external_account_id, "debit_or_credit": "credit" if back > 0 else "debit",
                                      "amount": zp._f(abs(back)), "description": f"{s.marketplace} reimbursement, payout {p.ref}: {whats}"[:500]})
                    tot = tcs_here + tds_left - back
                    if tot:
                        lines.append({"account_id": bank.external_account_id, "debit_or_credit": "credit" if tot > 0 else "debit",
                                      "amount": zp._f(abs(tot)), "description": f"{s.marketplace} payout {p.ref}"[:500]})
                    it.path = "/journals"
                    it.body = {"journal_date": when, "reference_number": ref,
                           "notes": f"{s.marketplace} {'TCS / TDS' if tcs_here or tds_left else ''}{' and ' if (tcs_here or tds_left) and back else ''}{'reimbursement' if back else ''} on payout {p.ref}"[:500],
                               "line_items": lines}
                    if payout_loc:
                        it.body["location_id"] = payout_loc
                out.append(it)
            # 3b. a refund of the marketplace's own charges: a vendor credit to it, refunded into the same bank
            unknown = reimbursed(p, cfg, None)
            if unknown:
                it = item(p, "reimbursement", f"Reimbursement {money(unknown)} not yet classified", unknown)
                it.problem = blocked or ("A reimbursement in this payout isn't classified: say in Sales › Marketplaces › Reimbursements "
                                         "whether it goes back to an account or is a vendor credit")
                out.append(it)
            # ... and when the marketplace gave back more than it charged, that credit is a vendor credit too
            fee_back = reimbursed(p, cfg, "vendor credit") + (-p.charges if p.charges < 0 else ZERO)
            if fee_back:
                whats = "; ".join(x["what"].split(" · ", 1)[-1] for x in p.others
                                  if x.get("reimbursement") and reimbursement_kind(cfg, x.get("what")) == "vendor credit")
                if p.charges < 0:
                    whats = "; ".join(x for x in (whats, f"credits over charges {money(-p.charges)}") if x)
                vc = item(p, "vendorcredit", f"Vendor credit {money(fee_back)} from {vendor.name if vendor else s.marketplace}", fee_back)
                vc.problem = blocked
                if not vc.problem and not (vendor and vendor.external_contact_id):
                    vc.problem = f"Pick the vendor {s.marketplace} is in Zoho (Sales › Marketplaces)"
                elif not vc.problem and not (fee_acc and fee_acc.external_account_id):
                    vc.problem = "Pick the charges account for vendor credits in Sales › Marketplaces (and Sync from Zoho)"
                if not vc.problem:
                    vc.path = "/vendorcredits"
                    vc.body = {"vendor_id": vendor.external_contact_id, "date": when, "reference_number": ref,
                               "notes": f"{s.marketplace} refund of charges, payout {p.ref}: {whats}"[:500],
                               "line_items": [{"account_id": fee_acc.external_account_id, "rate": zp._f(fee_back), "quantity": 1,
                                               "description": whats[:2000]}]}
                    if payout_loc:
                        vc.body["location_id"] = payout_loc
                out.append(vc)
                rf = item(p, "vcrefund", f"Refund of vendor credit {money(fee_back)} into the bank", fee_back)
                rf.problem = vc.problem
                if not rf.problem and not (vc.done and vc.done.get("zoho_id")):
                    rf.problem = "Goes in right after the vendor credit"
                if not rf.problem:
                    rf.path = f"/vendorcredits/{vc.done['zoho_id']}/refunds"
                    rf.body = {"date": when, "refund_mode": "Bank Transfer", "reference_number": ref, "amount": zp._f(fee_back),
                               "account_id": bank.external_account_id, "description": f"{s.marketplace} payout {p.ref}"[:500]}
                out.append(rf)
            # 4. the marketplace's charges, paid from the same bank
            if p.charges > 0 and cfg.get("post_fees", True):
                it = item(p, "vendorpayment", f"Charges {money(p.charges)} to {vendor.name if vendor else s.marketplace}", p.charges)
                it.problem = blocked
                if not it.problem and p.charges < 0:
                    it.problem = f"{s.marketplace} credited {money(-p.charges)} more than it charged: record it by hand"
                elif not it.problem and not (vendor and vendor.external_contact_id):
                    it.problem = f"Pick the vendor {s.marketplace} is in Zoho (Sales › Marketplaces)"
                if not it.problem:
                    left, alloc = p.charges, []
                    for b in bills:
                        if left <= 0:
                            break
                        a = min(left, b["balance"])
                        if a > 0:
                            alloc.append({"bill_id": b["bill_id"], "amount_applied": zp._f(a)})
                            b["balance"] -= a
                            left -= a
                    it.path = "/vendorpayments"
                    it.body = {"vendor_id": vendor.external_contact_id, "amount": zp._f(p.charges), "date": when, "reference_number": ref,
                               "payment_mode": "Bank Transfer", "paid_through_account_id": bank.external_account_id,
                               "description": f"{s.marketplace} charges kept from payout {p.ref}"[:500], "bills": alloc}
                    if payout_loc:
                        it.body["location_id"] = payout_loc
                    it.extra = {**it.extra, "bills_applied": len(alloc), "left_open": str(left)}
                out.append(it)
        if unapplied > 0:
            for it in out:
                if it.entity_id == p.id and it.action.startswith("payment:") and it.extra is not None:
                    it.extra["not_found"] = str(unapplied)
    return out


def settlement_stats(db: Session, s: EcoSettlement) -> dict:
    rows = db.scalars(select(EcoPayout).where(EcoPayout.settlement_id == s.id)).all()
    live = [p for p in rows if p.status != "skipped"]
    out = {"payouts": len(rows), "draft": sum(p.status == "draft" for p in rows), "approved": sum(p.status == "approved" for p in rows),
           "posted": sum(p.status == "posted" for p in rows), "skipped": sum(p.status == "skipped" for p in rows)}
    for k in ("bank", "sales", "refunds", "tcs", "tds", "charges"):
        out[k] = money(sum((getattr(p, k) or ZERO for p in live), ZERO))
    s.stats = {**(s.stats or {}), **out}
    return out
