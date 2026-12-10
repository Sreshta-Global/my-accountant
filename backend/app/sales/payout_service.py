"""Marketplace payouts in the app: read settlement files into a batch, tie each order to its invoice, plan the Zoho entries.

A payout batch is a SalesBatch with source "payout"; its payouts live in stats["payouts"] (no new table). What was
posted is the ZohoPost log (entity "eco_payout", entity id = batch, action = "<payout no>:<part>"), so nothing is
posted twice, and a payout already booked from another batch is set aside.

Per payout (see app.sales.payouts for the rule behind it):
  rcpt:<customer>  customer payment at gross, applied to the invoices, TDS as tax withheld; anything not matched to
                   an invoice stays on the payment as the customer's advance (to knock off later)
  refund:<cn>      refund of a credit note from the same bank (an order returned after its invoice was paid)
  tcs              journal: Dr TCS receivable, Cr bank
  fees             vendor payment to the marketplace from the same bank, applied to its open bills (oldest first);
                   the rest stays as an advance to the marketplace
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import storage
from app.models import Customer, LedgerAccount, SalesBatch, SalesInvoice, Upload, Vendor, ZohoPost
from app.sales import marketplace as mp
from app.sales import payouts as P

ZERO = Decimal(0)
CENT = Decimal("0.01")
ENTITY = "eco_payout"


def D(v) -> Decimal:
    return Decimal(str(v or 0))


def doc_index(db: Session, org_id: int) -> tuple[dict, dict]:
    """order id / order item id -> [invoice ids], and -> [credit note ids], over the org's marketplace documents."""
    invs: dict[str, list[int]] = {}
    cns: dict[str, list[int]] = {}
    rank = {"posted": 0, "skipped": 1, "approved": 2, "draft": 3}
    best: dict[tuple, SalesInvoice] = {}  # the same invoice read twice counts once: posted, then found in Zoho, then the rest
    for x in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == org_id, SalesInvoice.source == "eco").order_by(SalesInvoice.id)):
        ex = x.extracted or {}
        if x.status == "skipped" and not ex.get("in_zoho"):
            continue
        k = (ex.get("doc_type"), (x.invoice_no or f"#{x.id}").upper())
        if k not in best or rank.get(x.status, 9) < rank.get(best[k].status, 9):
            best[k] = x
    for x in sorted(best.values(), key=lambda v: v.id):
        ex = x.extracted or {}
        target = cns if ex.get("doc_type") == "credit_note" else invs
        for k in (ex.get("order_ids") or []) + (ex.get("item_ids") or []):
            lst = target.setdefault(k, [])
            if x.id not in lst:
                lst.append(x.id)
    return invs, cns


def booked_refs(db: Session, org_id: int, batch_id: int) -> dict[str, int]:
    """(eco, payout ref) already posted from another batch -> that batch id."""
    out: dict[str, int] = {}
    for b in db.scalars(select(SalesBatch).where(SalesBatch.org_id == org_id, SalesBatch.source == "payout", SalesBatch.id != batch_id)):
        posted = {int(p.action.split(":")[0]) for p in db.scalars(select(ZohoPost).where(
            ZohoPost.entity_type == ENTITY, ZohoPost.entity_id == b.id, ZohoPost.status.in_(("posting", "posted"))))}
        for i, po in enumerate((b.stats or {}).get("payouts") or []):
            if i in posted:
                out[f"{po['eco']}|{po['ref']}"] = b.id
    return out


def read_payouts(db: Session, b: SalesBatch, progress=lambda p, m: None) -> dict:
    files = (b.stats or {}).get("files") or []
    invs, cns = doc_index(db, b.org_id)
    booked = booked_refs(db, b.org_id, b.id)
    docs = {x.id: x for x in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == b.org_id, SalesInvoice.source == "eco"))}
    out, reports = [], []
    for k, f in enumerate(files):
        up = db.get(Upload, f["upload_id"])
        progress(5 + int(80 * k / max(len(files), 1)), f"Reading {up.filename}")
        p = P.read(storage.path(up.storage_key))
        if p is None:
            reports.append({"file": up.filename, "fits": False})
            continue
        pos = P.payouts(p)
        reports.append({"file": up.filename, "fits": True, **{k2: (v.isoformat() if hasattr(v, "isoformat") else v)
                                                               for k2, v in P.summary(p, pos).items()}})
        for po in pos:
            d = P.as_dict(po)
            d["file"] = up.filename
            d["has_transfers"] = bool(p.transfers)
            tie(d, invs, cns, docs)
            if f"{po.eco}|{po.ref}" in booked:
                d["booked_in"] = booked[f"{po.eco}|{po.ref}"]
            out.append(d)
    out.sort(key=lambda d: (d["eco"], d["date"] or "", d["ref"]))
    b.stats = {**(b.stats or {}), "source": "payout", "reports": reports, "payouts": out, "payout_count": len(out),
               "net": str(sum((D(d["net"]) for d in out), ZERO)), "not_invoiced": sum(len(d["not_invoiced"]) for d in out)}
    return {"payouts": len(out), "files": len(files)}


def tie(d: dict, invs: dict, cns: dict, docs: dict) -> None:
    """Per order of the payout: the invoices it pays (gross split over them by total), or the credit note it refunds."""
    pays: list[dict] = []  # {"doc": id, "amount", "tds"}
    refunds: list[dict] = []  # {"doc": id, "amount"}
    loose: list[dict] = []  # paid but no invoice in the app
    for o in d["orders"]:
        sale, tds = D(o["sale"]), D(o["tds"])
        keys = [k for k in [o["order_id"], *o["item_ids"]] if k]
        if sale > 0:
            ids = next((invs[k] for k in keys if k in invs), [])
            if not ids:
                loose.append({"order": o["key"], "amount": str(sale), "tds": str(tds)})
                continue
            totals = [D(docs[i].total) for i in ids]
            whole = sum(totals, ZERO) or Decimal(1)
            left_a, left_t = sale, tds
            for j, (i, t) in enumerate(zip(ids, totals)):
                last = j == len(ids) - 1
                a = left_a if last else (sale * t / whole).quantize(CENT)
                w = left_t if last else (tds * t / whole).quantize(CENT)
                left_a, left_t = left_a - a, left_t - w
                pays.append({"doc": i, "no": docs[i].invoice_no, "amount": str(a), "tds": str(w), "order": o["key"]})
        elif sale < 0:
            ids = next((cns[k] for k in keys if k in cns), [])
            if not ids:
                loose.append({"order": o["key"], "amount": str(sale), "tds": str(tds), "refund": True})
                continue
            refunds.append({"doc": ids[0], "no": docs[ids[0]].invoice_no, "amount": str(-sale), "tds": str(-tds), "order": o["key"]})
    d["pays"], d["refunds"], d["not_invoiced"] = pays, refunds, loose
    del d["orders"]


# ---- Zoho ------------------------------------------------------------------------------------------------------
def settings_for(db: Session, client_id: int) -> dict:
    return mp.settings(db, client_id).get("payout") or {}


def problems_of(d: dict, cfg: dict, ok: set[str]) -> list[str]:
    out = []
    if d.get("booked_in"):
        out.append(f"Already booked from payout batch {d['booked_in']}")
    if d.get("has_transfers") and not d.get("bank") and f"{d['eco']}|{d['ref']}" not in ok:
        out.append("No bank transfer of this amount is in the file (paid later, or kept against a negative balance). "
                   "Confirm it to post anyway")
    if any(D(x["amount"]) < 0 for x in d["not_invoiced"] if x.get("refund")):
        out.append("A refund here has no credit note in the app; read that month's sales report first")
    eco = cfg.get(d["eco"]) or {}
    if not eco.get("bank_id"):
        out.append(f"Pick the bank account {d['eco']} pays into")
    if D(d["kept"]) > 0 and not eco.get("vendor_id"):
        out.append(f"Pick {d['eco']} as a vendor, for its fees")
    if D(d["tcs"]) and not cfg.get("tcs_account_id"):
        out.append("Pick the TCS receivable account")
    if D(d["kept"]) < 0:
        out.append(f"{d['eco']} gave back more than it kept in this payout; record that refund in Zoho by hand")
    return out


def plan(db: Session, b: SalesBatch, z, only: set[int] | None = None) -> list:
    """Zoho entries for the batch's payouts. z may be None (preview without Zoho): then no live balances or bills."""
    from app.zoho.post import Item, _f

    cfg = settings_for(db, b.client_id)
    ok = set((b.stats or {}).get("confirmed") or [])
    accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == b.org_id))}
    vendors = {v.id: v for v in db.scalars(select(Vendor).where(Vendor.org_id == b.org_id))}
    customers = {c.id: c for c in db.scalars(select(Customer).where(Customer.org_id == b.org_id))}
    by_name = {c.name.strip().lower(): c for c in customers.values() if c.is_active}
    docs = {x.id: x for x in db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == b.org_id, SalesInvoice.source == "eco"))}
    posted = {(p.action): p for p in db.scalars(select(ZohoPost).where(ZohoPost.entity_type == ENTITY, ZohoPost.entity_id == b.id))}
    live_inv = _live(z, "/invoices", "invoices", "invoice_id") if z is not None else None
    tcs_acc = accounts.get(cfg.get("tcs_account_id"))
    out = []
    for n, d in enumerate((b.stats or {}).get("payouts") or []):
        if only is not None and n not in only:
            continue
        eco = cfg.get(d["eco"]) or {}
        bank = accounts.get(eco.get("bank_id"))
        vendor = vendors.get(eco.get("vendor_id"))
        probs = problems_of(d, cfg, ok)
        when = d["date"]
        label = f"{d['eco']} payout {d['ref']} · {when or 'no date'}"
        parts: list = []

        def item(part: str, what: str, amount: Decimal) -> Item:
            it = Item(f"payout:{n}:{part}", ENTITY, b.id, f"{n}:{part}"[:40], f"{label} · {what}", amount)
            prev = posted.get(it.action)
            if prev and prev.status in ("posting", "posted"):
                it.done = {"status": prev.status, "zoho_id": prev.zoho_id, "at": prev.created_at.isoformat()}
            elif prev and prev.status == "failed":
                it.last_error = prev.error
            it.extra = {"payout": n, "eco": d["eco"], "payout_ref": d["ref"], "part": part.split(":")[0]}
            if probs:
                it.problem = probs[0]
            parts.append(it)
            return it

        # 1. customer receipts, one per customer
        groups: dict[int | None, dict] = {}
        for p in d["pays"]:
            inv = docs.get(p["doc"])
            cid = inv.customer_id if inv else None
            g = groups.setdefault(cid, {"apps": [], "loose": ZERO, "tds": ZERO})
            g["apps"].append(p)
        b2c = by_name.get(f"{d['eco']} b2c".lower()) or by_name.get("e-commerce b2c")
        for x in d["not_invoiced"]:
            if D(x["amount"]) > 0:
                g = groups.setdefault(b2c.id if b2c else None, {"apps": [], "loose": ZERO, "tds": ZERO})
                g["loose"] += D(x["amount"]) - D(x["tds"])
        for cid, g in groups.items():
            c = customers.get(cid) if cid else None
            applied = sum((D(p["amount"]) for p in g["apps"]), ZERO)
            tds = sum((D(p["tds"]) for p in g["apps"]), ZERO)
            cash = applied - tds + g["loose"]
            it = item(f"rcpt:{cid or 0}", f"receipt from {c.name if c else 'customer?'}", cash)
            it.extra.update({"invoices": len(g["apps"]), "advance": str(g["loose"]), "tds": str(tds)})
            if it.problem or it.done:
                continue
            if not c or not c.external_contact_id:
                it.problem = (f"Orders paid without an invoice in the app go to {d['eco']} B2C, which isn't in your Zoho customers yet"
                              if cid is None else "The customer has no Zoho id; run Sync from Zoho")
                continue
            if not bank or not bank.external_account_id:
                it.problem = "The bank account has no Zoho id; run Sync from Zoho"
                continue
            apps, extra_adv = [], ZERO
            for p in g["apps"]:
                inv = docs[p["doc"]]
                zid = _zoho_invoice_id(db, inv)
                a, w = D(p["amount"]), D(p["tds"])
                if not zid:
                    it.problem = f"Invoice {inv.invoice_no} isn't in Zoho yet; post the sales batch first"
                    break
                if live_inv is not None:
                    bal = live_inv.get(zid)
                    if bal is None or bal <= 0:
                        extra_adv += a - w
                        continue
                    if a > bal:
                        extra_adv += a - bal
                        a = bal
                    live_inv[zid] = bal - a
                apps.append({"invoice_id": zid, "amount_applied": _f(a), "tax_amount_withheld": _f(w)})
            if it.problem:
                continue
            it.extra["advance"] = str(g["loose"] + extra_adv)
            it.path = "/customerpayments"
            it.body = {"customer_id": c.external_contact_id, "payment_mode": "Bank Transfer", "amount": _f(cash), "date": when,
                       "reference_number": d["ref"][:50], "account_id": bank.external_account_id, "invoices": apps,
                       "description": f"{d['eco']} payout {d['ref']}: {len(apps)} invoice(s) at gross; TDS 194-O withheld "
                                      f"{tds}; fees paid to {d['eco']} separately"[:500]}
        # 2. refunds of credit notes whose invoice was already paid
        for r in d["refunds"]:
            cn = docs.get(r["doc"])
            amt = D(r["amount"]) - D(r["tds"])
            it = item(f"refund:{r['doc']}", f"refund of credit note {r['no']}", amt)
            if it.problem or it.done:
                continue
            zid = _zoho_creditnote_id(db, cn) if cn else None
            if not zid:
                it.problem = f"Credit note {r['no']} isn't in Zoho yet; post it from its sales batch first"
            elif not bank or not bank.external_account_id:
                it.problem = "The bank account has no Zoho id; run Sync from Zoho"
            else:
                it.path = f"/creditnotes/{zid}/refunds"
                it.body = {"date": when, "refund_mode": "Bank Transfer", "reference_number": d["ref"][:50], "amount": _f(amt),
                           "from_account_id": bank.external_account_id, "description": f"{d['eco']} payout {d['ref']}"}
        # 3. TCS journal
        tcs = D(d["tcs"])
        if tcs:
            it = item("tcs", f"TCS {tcs} to {tcs_acc.name if tcs_acc else 'TCS receivable'}", abs(tcs))
            if not it.problem and not it.done:
                if not tcs_acc or not tcs_acc.external_account_id or not bank or not bank.external_account_id:
                    it.problem = "The TCS or bank account has no Zoho id; run Sync from Zoho"
                else:
                    dr, cr = (tcs_acc, bank) if tcs > 0 else (bank, tcs_acc)
                    it.path = "/journals"
                    it.body = {"journal_date": when, "reference_number": f"TCS {d['ref']}"[:50],
                               "notes": f"TCS collected by {d['eco']} on payout {d['ref']}",
                               "line_items": [{"account_id": dr.external_account_id, "debit_or_credit": "debit", "amount": _f(abs(tcs))},
                                              {"account_id": cr.external_account_id, "debit_or_credit": "credit", "amount": _f(abs(tcs))}]}
        # 4. what the marketplace kept: a vendor payment from the same bank
        kept = D(d["kept"])
        if kept > 0:
            it = item("fees", f"paid to {vendor.name if vendor else d['eco']} for fees", kept)
            if not it.problem and not it.done:
                if not vendor or not vendor.external_contact_id:
                    it.problem = f"{d['eco']} as a vendor has no Zoho id; run Sync from Zoho"
                elif not bank or not bank.external_account_id:
                    it.problem = "The bank account has no Zoho id; run Sync from Zoho"
                else:
                    it.path = "/vendorpayments"
                    it.body = {"vendor_id": vendor.external_contact_id, "payment_mode": "Bank Transfer", "amount": _f(kept), "date": when,
                               "reference_number": d["ref"][:50], "paid_through_account_id": bank.external_account_id, "bills": [],
                               "description": f"Kept by {d['eco']} from payout {d['ref']} (fees, ads, recoveries less credits)"[:500]}
                    it.extra["bills_later"] = True  # filled from the vendor's open bills when posted
        out.extend(parts)
    return out


def fill_bills(z, items: list, vendor_bills: dict) -> None:
    """Apply each fee payment to the marketplace's open bills, oldest first; the rest stays as an advance."""
    from app.zoho.post import _f

    for it in items:
        if not (it.extra or {}).get("bills_later") or it.problem or it.done or not it.body:
            continue
        vid = it.body["vendor_id"]
        if vid not in vendor_bills:
            vendor_bills[vid] = sorted(z.get_all("/bills", "bills", vendor_id=vid, filter_by="Status.Unpaid") if z else [],
                                       key=lambda x: (x.get("date") or "", x.get("bill_number") or ""))
        left = Decimal(str(it.body["amount"]))
        apps = []
        for bl in vendor_bills[vid]:
            bal = Decimal(str(bl.get("balance") or 0))
            if left <= 0 or bal <= 0:
                continue
            a = min(bal, left)
            apps.append({"bill_id": bl["bill_id"], "amount_applied": _f(a)})
            bl["balance"] = float(bal - a)
            left -= a
        it.body["bills"] = apps
        it.extra["advance"] = str(left)


def _live(z, path: str, key: str, idk: str) -> dict:
    from app.zoho.sync import _open_docs

    return {str(r[idk]): Decimal(str(r.get("balance") or 0)) for r in _open_docs(z, path, key, ["Status.Unpaid", "Status.PartiallyPaid",
                                                                                                "Status.OverDue"])}


def _zoho_invoice_id(db: Session, inv: SalesInvoice) -> str | None:
    from app.zoho.post import _existing

    done = _existing(db, "sales_invoice", inv.id)
    if done and done.get("zoho_id"):
        return done["zoho_id"]
    z = (inv.extracted or {}).get("in_zoho") or {}
    return str(z["invoice_id"]) if z.get("invoice_id") else None


def _zoho_creditnote_id(db: Session, cn: SalesInvoice) -> str | None:
    from app.zoho.post import _existing

    done = _existing(db, "sales_invoice", cn.id)
    if done and done.get("zoho_id"):
        return done["zoho_id"]
    z = (cn.extracted or {}).get("in_zoho") or {}
    return str(z["creditnote_id"]) if z.get("creditnote_id") else None
