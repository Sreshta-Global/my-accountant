"""Web-store payments: the store's transactions export (Shopify › Orders › Export transactions) or a gateway's payments
report, split per order by how it was paid, and the Zoho entries for each split.

Reading: one line per transaction (order, kind, gateway, date, status, amount). Successful sales / captures count +,
refunds -; authorisations, voids and failures are left out. Lines are grouped per day and payment method, so each
group is one "payout" of the settlement screen.

Methods (company settings, Marketplace settings › Rules; these words are only the built-in guesses):
  store_credit  store credit, gift card, loyalty points, wallet: booked as the company says (store_credit.mode):
                "credit_note" a credit note to the Sales Discount account, applied to the invoice (out of GST scope);
                "liability"   a receipt from the store-credit liability account
  cod           cash on delivery: a receipt into the channel's COD account
  anything else a payment gateway: a receipt into the gateway's account (channel accounts[method]), else the
                settlement's account
A receipt is only what reaches the orders' open invoices in Zoho: no advances; what has no invoice is listed.
A refund is paid out of the same account against the refund's credit note (posted from the sales batch first).
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.sales.eco_read import clean, day, num

ZERO = Decimal(0)
HEADER = ["Payout Ref", "Payout Date", "Order", "Value", "Net", "Method"]
STORE_CREDIT = re.compile(r"store.?credit|gift.?card|loyalty|points|wallet|reward", re.I)
COD = re.compile(r"cash.?on.?delivery|\bcod\b|manual", re.I)


def k(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def looks_like(header: list) -> bool:
    keys = {k(h) for h in header if h}
    return {"kind", "gateway", "amount"} <= keys and ({"name"} & keys or {"order"} & keys)


def method_of(gateway: str | None, cfg_methods: dict | None = None) -> str:
    g = (gateway or "").strip()
    for text, m in (cfg_methods or {}).items():  # the company's own words first
        if text and text.lower() in g.lower():
            return m
    if STORE_CREDIT.search(g):
        return "store_credit"
    if COD.search(g):
        return "cod"
    return g or "gateway"


def transactions_table(rows: list[list[Any]], methods: dict | None = None) -> list[list[Any]]:
    head = [k(h) for h in rows[0]]

    def get(r, *names):
        for n in names:
            if n in head:
                i = head.index(n)
                if i < len(r) and clean(r[i]):
                    return clean(r[i])
        return None

    out: list[list[Any]] = [HEADER]
    for r in rows[1:]:
        kind = (get(r, "kind") or "").lower()
        status = (get(r, "status") or "success").lower()
        if status not in ("success", "captured", "paid", "settled"):
            continue
        if kind in ("sale", "capture", "captured", "payment"):
            sign = 1
        elif kind in ("refund", "refunded"):
            sign = -1
        else:
            continue  # authorisation, void, change
        order = get(r, "name", "ordername", "order")
        when = day(get(r, "createdat", "date", "processedat"))
        amount = num(get(r, "amount")) * sign
        if not order or not amount:
            continue
        m = method_of(get(r, "gateway", "paymentmethod", "method"), methods)
        out.append([f"{when.isoformat() if when else 'no date'} · {m}", when.isoformat() if when else None, order, amount, amount, m])
    return out


def classify(method: str, cfg_methods: dict | None = None) -> str:
    """store_credit | cod | gateway, the company's own words first."""
    for text, m in (cfg_methods or {}).items():
        if text and text.lower() in (method or "").lower() and m in ("store_credit", "cod", "gateway"):
            return m
    return method if method in ("store_credit", "cod") else "gateway"


def web_payment_plan(db: Session, s, rows: list, live) -> list:
    """The Zoho entries for the given day x method groups of a web-store payments upload."""
    from app.models import Customer, DepositAccount, LedgerAccount, SalesInvoice, ZohoPost
    from app.sales import eco_rules
    from app.sales.eco_service import b2c_name, invoices_by_order, norm_no, settings
    from app.zoho import post as zp

    cfg = settings(db, s.org_id)
    ch = eco_rules.channel(cfg, s.marketplace)
    accounts = (cfg.get("channels") or {}).get(s.marketplace, {}).get("accounts") or {}
    words = (cfg.get("channels") or {}).get(s.marketplace, {}).get("methods") or {}
    sc = cfg.get("store_credit") or {}
    disc = db.get(LedgerAccount, cfg.get("discount_account_id")) if cfg.get("discount_account_id") else None
    cust = db.scalar(select(Customer).where(Customer.org_id == s.org_id, Customer.name == b2c_name(cfg, s.marketplace),
                                            Customer.is_active))
    by_order, by_no = invoices_by_order(db, s.org_id, s.marketplace)
    balances = {kk: v["balance"] for kk, v in (live.invoices if live else {}).items()}
    out = []

    def item(p, action, label, amount):
        it = zp.Item(f"payout:{p.id}:{action}", "eco_payout", p.id, action[:40], label, amount)
        prev = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "eco_payout", ZohoPost.entity_id == p.id,
                                                ZohoPost.action == action[:40], ZohoPost.status.in_(("posting", "posted"))))
        it.done = {"status": prev.status, "zoho_id": prev.zoho_id, "at": prev.created_at.isoformat()} if prev else None
        it.extra = {"payout": p.ref, "date": p.date.isoformat() if p.date else None, "source": f"{s.name} · {p.ref}"[:300]}
        return it

    def account_for(method: str):
        kind = classify(method, words)
        aid = (ch.get("cod_account_id") if kind == "cod" else sc.get("account_id") if kind == "store_credit" else None) \
            or accounts.get(method) or (s.bank_account_id if kind == "gateway" else None)
        return db.get(DepositAccount, aid) if aid else None

    def zinv(order: dict):
        """The order's Zoho invoice (open) and our record of it."""
        docs = [d for d in (by_order.get(order.get("doc_no") or "") or []) if d.doc_type == "invoice"]
        mine = docs[-1] if docs else by_no.get(norm_no(order.get("doc_no")))
        if mine is not None and mine.doc_type != "invoice":
            mine = None
        no = mine.invoice_no if mine is not None else order.get("doc_no")
        z = (live.invoices if live else {}).get(norm_no(no))
        return z, mine

    def zcn(order: dict):
        """The Zoho id of the refund's credit note for this order, posted from the sales batch."""
        no = norm_no(order.get("doc_no"))
        cands = list(by_order.get(order.get("doc_no") or "") or []) + [d for d in by_no.values()
                                                                        if norm_no(d.ref_invoice_no) == no]
        for d in cands:
            if d.doc_type != "credit_note":
                continue
            p = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "sales_invoice", ZohoPost.entity_id == d.id,
                                                 ZohoPost.action == "creditnote", ZohoPost.status == "posted").limit(1))
            if p and p.zoho_id:
                return p.zoho_id, d
        return None, None

    for p in rows:
        method = next((o.get("method") for o in p.orders or [] if o.get("method")), None) or "gateway"
        kind = classify(method, words)
        when = p.date.isoformat() if p.date else None
        acc = account_for(method)
        blocked = None
        if live is None:
            blocked = "Not connected to Zoho for this company"
        elif p.status not in ("approved", "posted"):
            blocked = "Approve the payout first"
        blocked = blocked or eco_rules.locked(cfg, p.date)
        sales = [o for o in p.orders or [] if Decimal(str(o.get("value") or 0)) > 0]
        refunds = [o for o in p.orders or [] if Decimal(str(o.get("value") or 0)) < 0]
        # 1. store credit as a Sales Discount credit note, one per order, applied to its invoice
        if kind == "store_credit" and (sc.get("mode") or "credit_note") == "credit_note":
            for o in sales:
                amt = Decimal(str(o["value"]))
                it = item(p, f"storecredit:{o['doc_no']}", f"Store credit {amt} on {o['doc_no']}: "
                                                           "credit note to Sales Discount", amt)
                z, mine = zinv(o)
                it.problem = blocked
                if not it.problem and not (disc and disc.external_account_id):
                    it.problem = "Pick the Sales Discount account in Sales › Marketplaces › Rules (and Sync from Zoho)"
                elif not it.problem and not z:
                    it.problem = f"Invoice {o['doc_no']} isn't open in Zoho: post it from the sales batch first"
                if not it.problem:
                    pos = mine.place_of_supply if mine is not None else None
                    it.path, it.params = "/creditnotes", {"invoice_id": z["invoice_id"]}
                    it.body = {"customer_id": z["customer_id"], "date": when, "reference_number": f"Store credit {o['doc_no']}"[:50],
                               "line_items": [{"account_id": disc.external_account_id, "name": "Store credit used",
                                               "description": f"Store credit / gift card used on order {o['doc_no']} (not a supply: no GST)",
                                               "rate": zp._f(amt), "quantity": 1}],
                               "notes": f"Store credit used on order {o['doc_no']}"}
                    if pos:
                        from app.export.zoho_bills import STATES

                        it.body["place_of_supply"] = STATES.get(pos, pos)
                    balances[norm_no(z["number"])] = balances.get(norm_no(z["number"]), ZERO) - amt
                out.append(it)
        # 2. a receipt into the method's account, applied to the orders' open invoices only (no advance)
        elif sales:
            alloc, missing, total = [], [], ZERO
            for o in sales:
                z, _ = zinv(o)
                kk = norm_no(z["number"]) if z else None
                a = min(Decimal(str(o["value"])), balances.get(kk, ZERO)) if z else ZERO
                if a > 0:
                    alloc.append({"invoice_id": z["invoice_id"], "amount_applied": zp._f(a)})
                    balances[kk] -= a
                    total += a
                if a < Decimal(str(o["value"])):
                    missing.append(o["doc_no"])
            label = {"cod": "COD receipt", "store_credit": "Store credit receipt"}.get(kind, f"{method} receipt")
            it = item(p, "payment", f"{label} {total} · {len(alloc)} order(s)", total)
            it.problem = blocked
            if not it.problem and not acc:
                it.problem = (f"Pick the account for {method} in Sales › Marketplaces › Rules"
                              if kind != "store_credit" else "Pick the store-credit liability account in Sales › Marketplaces › Rules")
            elif not it.problem and not acc.external_account_id:
                it.problem = f"{acc.name} has no Zoho id: run Sync from Zoho in Admin"
            elif not it.problem and not (cust and cust.external_contact_id):
                it.problem = f"{b2c_name(cfg, s.marketplace)} isn't a customer in Zoho yet"
            elif not it.problem and not alloc:
                it.problem = "None of these orders has an open invoice in Zoho: post the sales batch first"
            if not it.problem:
                it.path = "/customerpayments"
                it.body = {"customer_id": cust.external_contact_id, "payment_mode": "Cash" if kind == "cod" else "Bank Transfer",
                           "amount": zp._f(total), "date": when, "reference_number": p.ref[:50],
                           "description": f"{s.marketplace} {method} {when}"[:500], "account_id": acc.external_account_id,
                           "invoices": alloc}
            it.extra = {**it.extra, "method": method, "not_applied": missing[:50]}
            out.append(it)
        # 3. refunds out of the same account, against the refund's credit note
        for o in refunds:
            amt = -Decimal(str(o["value"]))
            it = item(p, f"refund:{o['doc_no']}", f"Refund {amt} on {o['doc_no']} from {acc.name if acc else method}", amt)
            cn_id, _ = zcn(o)
            it.problem = blocked
            if not it.problem and not (acc and acc.external_account_id):
                it.problem = f"Pick the account for {method} in Sales › Marketplaces › Rules (and Sync from Zoho)"
            elif not it.problem and not cn_id:
                it.problem = f"The credit note for {o['doc_no']}'s refund isn't in Zoho: post it from the sales batch first"
            if not it.problem:
                it.path = f"/creditnotes/{cn_id}/refunds"
                it.body = {"date": when, "refund_mode": "Bank Transfer", "amount": zp._f(amt), "from_account_id": acc.external_account_id,
                           "reference_number": p.ref[:50], "description": f"Refund on order {o['doc_no']}"[:500]}
            out.append(it)
    return out


def needs_split(db: Session, org_id: int, marketplace: str, order_names: list[str]) -> list[str]:
    """The orders paid partly with store credit that no uploaded payments file splits."""
    from app.models import EcoPayout, EcoSettlement

    seen = set()
    for p in db.scalars(select(EcoPayout).join(EcoSettlement, EcoSettlement.id == EcoPayout.settlement_id)
                        .where(EcoPayout.org_id == org_id, EcoSettlement.marketplace == marketplace)):
        for o in p.orders or []:
            if o.get("method") == "store_credit" and o.get("doc_no"):
                seen.add(o["doc_no"])
    return [n for n in order_names if n not in seen]


def tag_methods(payouts: list) -> None:
    """Each order line of a day x method group carries its method (read from the group's reference)."""
    for p in payouts:
        m = p.ref.split(" · ", 1)[1] if " · " in p.ref else "gateway"
        for o in p.orders or []:
            o["method"] = m
        p.charges = ZERO
