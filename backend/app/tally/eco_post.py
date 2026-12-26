"""Marketplace settlements into Tally: the same entries the Zoho route makes (app.sales.eco_service.payout_plan and
settlement_extras), as classic Import Data vouchers every Tally release takes.

Per approved payout
  receipt   Receipt voucher: settlement ledger Dr; each customer Cr, set off bill-wise ("Agst Ref") against the
            invoices the payout pays, at what is left open on them (the full invoice value less its credit notes and
            earlier receipts from here). Money matched to no invoice: On Account to the marketplace's B2C customer,
            or (choice "leave it in the settlement account") left out of the receipt.
  transfer  Contra voucher, the payout moved from the settlement ledger to the bank it reached (switch per marketplace).
Per company (switches per marketplace)
  billpay   Payment voucher: the marketplace's open bills read from Tally paid from the settlement ledger on each bill's
            date, "Agst Ref" the bill. The marketplace's fees are never booked from the settlement itself.
  tcs / tds Journal voucher: each ended month's TCS / TDS at the set rates on net taxable value, receivable Dr,
            settlement ledger Cr.

Every voucher carries REMOTEID "myacc-eco-<firm>-<what>", so Tally takes it once, and is logged in zoho_posts with
action "tally:<what>". Ledgers must already be in Tally (Sync from Tally); nothing is created.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.extract import money
from app.bills.service import norm_no
from app.models import BooksFile, Customer, DepositAccount, EcoPayout, EcoSettlement, LedgerAccount, SalesInvoice, Vendor, ZohoPost
from app.tally.post import Q, settings as tally_settings

ZERO = Decimal(0)
TYPES = {"receipt": ("receipt_type", "Receipt"), "transfer": ("contra_type", "Contra"), "billpay": ("payment_type", "Payment"),
         "tcs": ("journal_type", "Journal"), "tds": ("journal_type", "Journal")}


@dataclass
class TItem:
    id: str
    entity_type: str
    entity_id: int
    action: str  # without the "tally:" of its log row
    label: str
    amount: Decimal
    kind: str
    day: date | None = None
    vtype: str = ""
    entries: list[dict] = field(default_factory=list)  # {ledger, amount (+ = debit), bills?: [{name, type, amount}]}
    narration: str = ""
    problem: str | None = None
    notes: list[str] = field(default_factory=list)
    done: dict | None = None
    last_error: str | None = None
    alloc: dict = field(default_factory=dict)  # sales invoice id -> amount set off (receipts)

    @property
    def log_action(self) -> str:
        return f"tally:{self.action}"[:40]

    def remote_id(self, firm_id: int) -> str:
        return f"myacc-eco-{firm_id}-{self.entity_type}-{self.entity_id}-{self.action}"[:100]

    def out(self) -> dict:
        def e(x):
            return {**x, "amount": str(x["amount"]), **({"bill_ref": ", ".join(f"{b['name']}" for b in x["bills"]),
                                                          "bill_type": x["bills"][0]["type"]} if x.get("bills") else {})}
        return {"id": self.id, "bill_id": self.id, "label": self.label, "amount": str(self.amount), "voucher_type": self.vtype,
                "entries": [{k: v for k, v in e(x).items() if k != "bills"} for x in self.entries], "problem": self.problem,
                "notes": self.notes, "posted": self.done, "last_error": self.last_error}


def _log(db: Session, it: TItem) -> None:
    prev = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == it.entity_type, ZohoPost.entity_id == it.entity_id,
                                            ZohoPost.action == it.log_action, ZohoPost.status.in_(("posting", "posted"))))
    if prev:
        it.done = {"status": prev.status, "where": "Tally", "id": prev.zoho_id, "how": (prev.request or {}).get("how"),
                   "at": prev.created_at.isoformat(), "amount": (prev.request or {}).get("amount")}
        return
    last = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == it.entity_type, ZohoPost.entity_id == it.entity_id,
                                            ZohoPost.action == it.log_action).order_by(ZohoPost.id.desc()).limit(1))
    it.last_error = last.error if last and last.status == "failed" else None


def _open_invoices(db: Session, org_id: int, marketplace: str) -> tuple[dict[int, Decimal], set[int]]:
    """What is still open on each marketplace invoice as far as the app knows: its total, less its credit notes and the
    receipts posted into Tally from here; and which invoices are in Tally (posted from here, or found there)."""
    from app.tally.sales_post import ENTITY

    invs = db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == org_id, SalesInvoice.source == "eco",
                                                 SalesInvoice.marketplace == marketplace)).all()
    rem: dict[int, Decimal] = {}
    by_no: dict[str, list[SalesInvoice]] = defaultdict(list)
    for x in invs:
        if x.doc_type == "invoice" and x.status != "skipped" or (x.doc_type == "invoice" and (x.extracted or {}).get("in_zoho")):
            rem[x.id] = Decimal(x.total or 0)
            by_no[norm_no(x.invoice_no)].append(x)
    for x in invs:
        if x.doc_type == "credit_note" and x.status in ("approved", "posted") and x.ref_invoice_no:
            for o in by_no.get(norm_no(x.ref_invoice_no), [])[:1]:
                rem[o.id] -= Decimal(x.total or 0)
    in_tally = {e for e in db.scalars(select(ZohoPost.entity_id).where(ZohoPost.entity_type == ENTITY, ZohoPost.action == "tally",
                                                                       ZohoPost.status.in_(("posting", "posted")), ZohoPost.org_id == org_id))}
    in_tally |= {x.id for x in invs if ((x.extracted or {}).get("in_zoho") or {}).get("where") == "Tally"}
    for r in db.scalars(select(ZohoPost).where(ZohoPost.org_id == org_id, ZohoPost.entity_type == "eco_payout",
                                               ZohoPost.action == "tally:receipt", ZohoPost.status.in_(("posting", "posted")))):
        for k, v in ((r.request or {}).get("alloc") or {}).items():
            if int(k) in rem:
                rem[int(k)] -= Decimal(str(v))
    return rem, in_tally


def _tally_bills(db: Session, org_id: int, vendor: Vendor | None) -> list[dict]:
    """The marketplace's bills read from Tally that are still open, oldest first, less what was paid from here."""
    if vendor is None:
        return []
    out: dict[str, dict] = {}
    for f in db.scalars(select(BooksFile).where(BooksFile.org_id == org_id, BooksFile.kind == "bill")):
        if (f.data or {}).get("source") != "tally":
            continue
        for d in (f.data or {}).get("docs") or []:
            if (d.get("party") or "").strip().lower() == vendor.name.strip().lower() and Decimal(str(d.get("balance") or 0)) > 0:
                ref = d.get("id") or d.get("number")
                out[ref] = {"ref": ref, "number": d.get("number"), "date": d.get("date"), "balance": Decimal(str(d["balance"]))}
    return sorted(out.values(), key=lambda b: (b["date"] or "", b["number"] or ""))


def plan(db: Session, s: EcoSettlement, rows: list[EcoPayout], today: date | None = None) -> list[TItem]:
    from app.models import Org
    from app.sales import eco_rules
    from app.sales import eco_service as es

    org = db.get(Org, s.org_id)
    cfg = es.settings(db, s.org_id)
    ts = tally_settings(db, org)
    vt = lambda k: (org.tally_settings or {}).get(TYPES[k][0]) or TYPES[k][1]  # noqa: E731
    bank = db.get(DepositAccount, s.bank_account_id) if s.bank_account_id else None
    sr = es.settlement_rules(cfg, s.marketplace)
    payout_bank = db.get(DepositAccount, sr["payout_bank_id"]) if sr["transfers"] else None
    cname = es.b2c_name(cfg, s.marketplace)
    b2c = db.scalar(select(Customer).where(Customer.org_id == s.org_id, Customer.name == cname, Customer.is_active))
    customers = {c.id: c for c in db.scalars(select(Customer).where(Customer.org_id == s.org_id))}
    by_order, by_no = es.invoices_by_order(db, s.org_id, s.marketplace)
    rem, in_tally = _open_invoices(db, s.org_id, s.marketplace)
    choice = es.unmatched_choice(cfg, s)
    _ = ts
    out: list[TItem] = []

    def base_problem(day: date | None) -> str | None:
        if not org.tally_company:
            return "This company isn't linked to a Tally company (Connect › Tally)"
        if not bank or not bank.external_account_id:
            return "Pick a settlement account read from Tally (run Sync from Tally)"
        return eco_rules.locked(cfg, day)

    for p in rows:
        when = p.date
        # 1. the receipt
        it = TItem(f"payout:{p.id}:receipt", "eco_payout", p.id, "receipt", "", ZERO, "receipt", when, vt("receipt"))
        _log(db, it)
        if it.done:
            it.amount = Decimal(str(it.done.get("amount") or 0))
            it.label = f"Receipt {money(it.amount)} · payout {p.ref} ({when or 'no date'})"
        else:
            it.problem = base_problem(when) or (None if p.status in ("approved", "posted") else "Approve the payout first")
            parties: dict[int, list[dict]] = defaultdict(list)  # customer id -> bill allocations
            matched = ZERO
            missing: list[str] = []
            for o in p.orders or []:
                ds = es.docs_for(o, by_order, by_no, "invoice")
                if not ds:
                    continue
                matched += es.sold(o) - es.refunded(o)
                for inv in ds:
                    a = rem.get(inv.id, ZERO)
                    if a <= 0:
                        continue
                    if inv.id not in in_tally:
                        missing.append(inv.invoice_no or str(inv.id))
                        continue
                    if not inv.customer_id:
                        missing.append(inv.invoice_no or str(inv.id))
                        continue
                    parties[inv.customer_id].append({"name": inv.invoice_no, "type": "Agst Ref", "amount": a})
                    it.alloc[str(inv.id)] = str(a)
                    if not it.done:
                        rem[inv.id] = ZERO
            unmatched = max(Decimal(p.sales or 0) - Decimal(p.refunds or 0) - matched, ZERO)
            if unmatched and choice != "leave":
                if b2c is None:
                    it.problem = it.problem or f"{cname} isn't a customer read from Tally: create it, then run Sync from Tally"
                else:
                    parties[b2c.id].append({"name": f"{s.marketplace} payout {p.ref}"[:60], "type": "On Account", "amount": unmatched})
                    it.notes.append(f"{money(unmatched)} matched to no invoice goes On Account to {cname}")
            elif unmatched:
                it.notes.append(f"{money(unmatched)} matched to no invoice stays in the settlement account")
            if missing:
                it.problem = it.problem or (f"{len(missing)} invoice{'s' if len(missing) != 1 else ''} this payout pays "
                                            f"{'aren' if len(missing) != 1 else 'isn'}'t in Tally yet ({', '.join(missing[:5])}"
                                            f"{'…' if len(missing) > 5 else ''}): post them from the sales batch first")
            total = ZERO
            for cid, bills in parties.items():
                c = customers.get(cid)
                amt = sum((b["amount"] for b in bills), ZERO).quantize(Q)
                if c is None or not c.external_contact_id:
                    it.problem = it.problem or f"Customer “{c.name if c else cid}” isn't a ledger read from Tally; run Sync from Tally"
                    continue
                it.entries.append({"ledger": c.name, "amount": -amt, "bills": [{**b, "amount": Decimal(b["amount"]).quantize(Q)} for b in bills]})
                total += amt
            it.amount = total
            it.label = f"Receipt {money(total)} · payout {p.ref} ({when or 'no date'})"
            if total > 0 and bank:
                it.entries.insert(0, {"ledger": bank.name, "amount": total})
            elif not it.problem:
                it.problem = "Nothing to receive in this payout" if not it.done else None
        it.narration = f"{s.marketplace} payout {p.ref}"
        out.append(it)
        # 2. the payout moved to the bank
        if sr["transfers"] and p.bank:
            amt = abs(Decimal(p.bank)).quantize(Q)
            tr = TItem(f"payout:{p.id}:transfer", "eco_payout", p.id, "transfer",
                       f"Transfer {money(amt)} {'to' if p.bank > 0 else 'back from'} {payout_bank.name if payout_bank else 'the payout bank'}",
                       amt, "transfer", when, vt("transfer"))
            _log(db, tr)
            tr.problem = base_problem(when) or (None if p.status in ("approved", "posted") else "Approve the payout first")
            if not tr.problem and not (payout_bank and payout_bank.external_account_id):
                tr.problem = "Pick the payout bank read from Tally in Sales › Marketplaces › Rules"
            elif not tr.problem and payout_bank.id == bank.id:
                tr.problem = "The payout bank is the settlement account itself: pick another in Sales › Marketplaces › Rules"
            if not tr.problem:
                dst, src = (payout_bank, bank) if p.bank > 0 else (bank, payout_bank)
                tr.entries = [{"ledger": dst.name, "amount": amt}, {"ledger": src.name, "amount": -amt}]
            tr.narration = f"{s.marketplace} payout {p.ref}"
            out.append(tr)
    days = [p.date for p in rows if p.date]
    # 3. the marketplace's bills paid from the settlement account
    if sr["fee_bills"]:
        vid = (cfg.get("vendors") or {}).get(s.marketplace)
        vendor = db.get(Vendor, vid) if vid else None
        last = max(days).isoformat() if days else None
        paid = defaultdict(lambda: ZERO)
        for r in db.scalars(select(ZohoPost).where(ZohoPost.org_id == s.org_id, ZohoPost.entity_type == "eco_org",
                                                   ZohoPost.action.like("tally:billpay:%"), ZohoPost.status.in_(("posting", "posted")))):
            paid[(r.request or {}).get("bill")] += Decimal(str((r.request or {}).get("amount") or 0))
        if vendor is None or not vendor.external_contact_id:
            x = TItem(f"org:{s.org_id}:billpay", "eco_org", s.org_id, "billpay:none", f"Pay {s.marketplace}'s bills from the settlement account",
                      ZERO, "billpay")
            x.problem = f"Pick the supplier {s.marketplace} is in Tally (Sales › Marketplaces) and run Sync from Tally"
            out.append(x)
        for b in _tally_bills(db, s.org_id, vendor) if vendor else []:
            if last and b["date"] and b["date"] > last:
                continue
            key = norm_no(b["ref"])[:24]
            x = TItem(f"org:{s.org_id}:billpay:{key}", "eco_org", s.org_id, f"billpay:{key}", "", b["balance"], "billpay",
                      date.fromisoformat(b["date"]) if b["date"] else None, vt("billpay"))
            _log(db, x)
            amt = b["balance"] if x.done else max(b["balance"] - paid[b["ref"]], ZERO)
            x.amount = amt
            x.label = f"Pay {s.marketplace} bill {b['number']} ({b['date']}) {money(amt)} from the settlement account"
            x.problem = base_problem(x.day)
            if not x.problem and amt <= 0 and not x.done:
                continue
            if not x.problem:
                x.entries = [{"ledger": vendor.name, "amount": amt.quantize(Q), "bills": [{"name": b["ref"], "type": "Agst Ref", "amount": amt.quantize(Q)}]},
                             {"ledger": bank.name, "amount": -amt.quantize(Q)}]
            x.narration = f"{s.marketplace} bill {b['number']} paid from the settlement account"
            x.alloc = {"bill": b["ref"], "amount": str(amt)}
            out.append(x)
    # 4. each ended month's TDS / TCS to the receivables
    if sr["tds_tcs"]:
        today = today or date.today()
        accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == s.org_id))}
        rt = eco_rules.rates(cfg, s.marketplace)
        regs = es.registrations(db, s.org_id)
        main = regs[0] if regs else ""
        for mo in sorted({d.strftime("%Y-%m") for d in days}):
            y, m = int(mo[:4]), int(mo[5:7])
            end = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
            if end >= today:
                continue
            for g, r in sorted(es.month_net(db, s.org_id, s.marketplace, mo).items()):
                for kind in ("tcs", "tds"):
                    amt = (r["taxable"] * Decimal(str(rt[kind])) / 100).quantize(Q)
                    if amt <= 0:
                        continue
                    gst = g or main
                    act = f"{kind}:{s.marketplace[:8]}:{mo}:{gst[-6:]}"
                    x = TItem(f"org:{s.org_id}:{act}", "eco_org", s.org_id, act,
                              f"{kind.upper()} {mo} · {gst or 'GSTIN not known'}: {money(amt)} ({rt[kind]}% of {money(r['taxable'])}; "
                              f"report {money(r[kind])}) to receivable", amt, kind, end, vt(kind))
                    _log(db, x)
                    acc = accounts.get(cfg.get(f"{kind}_account_id"))
                    x.problem = base_problem(end)
                    if not x.problem and not (acc and acc.external_account_id):
                        x.problem = f"Pick the {kind.upper()} receivable ledger read from Tally in Sales › Marketplaces"
                    if not x.problem:
                        x.entries = [{"ledger": acc.name, "amount": amt}, {"ledger": bank.name, "amount": -amt}]
                    x.narration = f"{kind.upper()} {mo} on {s.marketplace} sales ({gst}), {rt[kind]}% of net taxable {money(r['taxable'])}"
                    out.append(x)
    return out


def _entry(e: dict) -> str:
    debit = e["amount"] > 0
    amt = -e["amount"]
    x = (f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(e['ledger'])}</LEDGERNAME>"
         f"<ISDEEMEDPOSITIVE>{'Yes' if debit else 'No'}</ISDEEMEDPOSITIVE><AMOUNT>{amt:.2f}</AMOUNT>")
    if e.get("bills"):
        x += "<ISPARTYLEDGER>Yes</ISPARTYLEDGER>"
        for b in e["bills"]:
            ba = -Decimal(b["amount"]) if debit else Decimal(b["amount"])
            x += (f"<BILLALLOCATIONS.LIST><NAME>{escape(str(b['name']))}</NAME><BILLTYPE>{escape(b['type'])}</BILLTYPE>"
                  f"<AMOUNT>{ba:.2f}</AMOUNT></BILLALLOCATIONS.LIST>")
    return x + "</ALLLEDGERENTRIES.LIST>"


def voucher_xml(firm_id: int, it: TItem) -> str:
    d = (it.day or date.today()).strftime("%Y%m%d")
    party = next((e["ledger"] for e in it.entries if e.get("bills")), None)
    x = (f'<VOUCHER REMOTEID="{escape(it.remote_id(firm_id))}" VCHTYPE="{escape(it.vtype)}" ACTION="Create" OBJVIEW="Accounting Voucher View">'
         f"<DATE>{d}</DATE><EFFECTIVEDATE>{d}</EFFECTIVEDATE><VOUCHERTYPENAME>{escape(it.vtype)}</VOUCHERTYPENAME>"
         "<PERSISTEDVIEW>Accounting Voucher View</PERSISTEDVIEW>")
    if party:
        x += f"<PARTYLEDGERNAME>{escape(party)}</PARTYLEDGERNAME>"
    x += f"<NARRATION>{escape((it.narration + ' · My Accountant').strip(' ·'))}</NARRATION>"
    return x + "".join(_entry(e) for e in it.entries) + "</VOUCHER>"
