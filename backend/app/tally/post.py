"""Posting approved bills into Tally as vouchers.

Every Tally release (Tally.ERP 9 and all TallyPrime) takes the classic "Import Data / Vouchers" XML, so each bill becomes one
voucher in accounting-voucher view, written with ALLLEDGERENTRIES.LIST:

  supplier ledger      Cr  bill total less TDS, with a bill-wise "New Ref" of the bill number (so payments can be set against it)
  expense ledgers      Dr  each line's taxable value (after discounts given before tax)
  Input CGST/SGST/IGST Dr  the GST (left out under reverse charge; added to the expense when the company has no GSTIN)
  Input Cess           Dr  the cess
  TDS ledger           Cr  the TDS deducted on the bill
  discount ledger      Cr  a discount given after tax
  round-off ledger     Dr/Cr the bill's adjustment

A bill with no supplier but a Paid Through (an expense paid at once) becomes a Payment-type voucher crediting that bank or
cash ledger. Tally's sign convention: a debit is a negative AMOUNT with ISDEEMEDPOSITIVE Yes, a credit a positive one with No.

The voucher carries REMOTEID "myacc-bill-<firm>-<bill>", Tally's own key for a voucher, so importing the same bill twice
(by the connector or from a downloaded file) never makes a second voucher; its narration also says "My Accountant bill <id>".
Ledger names are the ones read by Sync from Tally: a ledger that isn't there stops the bill with a message, nothing is created.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.extract import to_dec
from app.bills.service import amounts, bill_discount, gst_cost, line_account, reverse_charge, tds_amount
from app.models import Bill, DepositAccount, LedgerAccount, Org, TdsTax, Vendor, ZohoPost

ACTION = "tally"  # the action of a bill's row in the posts log (zoho_posts) once it is in Tally
ROLES = ("cgst", "sgst", "igst", "cess", "tds", "round_off", "discount", "out_cgst", "out_sgst", "out_igst", "out_cess")
DEFAULTS = {"purchase_type": "Purchase", "payment_type": "Payment", "sales_type": "Sales", "credit_type": "Credit Note",
            "receipt_type": "Receipt", "contra_type": "Contra", "journal_type": "Journal"}
GUESS = {  # role -> name pattern used when the company hasn't picked the ledger
    "cgst": r"input.*\bc\s*gst|\bc\s*gst.*(input|receivable|itc)",
    "sgst": r"input.*\b[su]t?\s*gst|\b[su]t?\s*gst.*(input|receivable|itc)",
    "igst": r"input.*\bi\s*gst|\bi\s*gst.*(input|receivable|itc)",
    "cess": r"input.*cess|cess.*(input|receivable|itc)",
    "tds": r"\btds\b.*payable|\btds\b",
    "round_off": r"round(ed|ing)?[\s-]*off",
    "discount": r"discount.*(received|purchase)|purchase.*discount",
    "out_cgst": r"output.*\bc\s*gst|\bc\s*gst.*(output|payable)",
    "out_sgst": r"output.*\b[su]t?\s*gst|\b[su]t?\s*gst.*(output|payable)",
    "out_igst": r"output.*\bi\s*gst|\bi\s*gst.*(output|payable)",
    "out_cess": r"output.*cess|cess.*(output|payable)",
}
NOT = {r: (r"input|receivable|itc" if r.startswith("out_") else None if r == "tds" else r"output|payable") for r in GUESS}
Q = Decimal("0.01")


def settings(db: Session, org: Org) -> dict:
    """The company's posting settings: voucher types and the ledgers for each role, a saved pick else a guess by name."""
    saved = dict(org.tally_settings or {})
    names = [a.name for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id, LedgerAccount.is_active)
                                        .order_by(LedgerAccount.name))]
    out = {k: saved.get(k) or v for k, v in DEFAULTS.items()}
    led, guessed = {}, {}
    for r in ROLES:
        pick = (saved.get("ledgers") or {}).get(r)
        if pick and pick in names:
            led[r] = pick
        else:
            hit = next((n for n in names if re.search(GUESS[r], n, re.I) and not (NOT[r] and re.search(NOT[r], n, re.I))), None)
            led[r], guessed[r] = hit, bool(hit)
    out["ledgers"], out["guessed"] = led, guessed
    return out


def save_settings(org: Org, body: dict) -> None:
    cur = dict(org.tally_settings or {})
    for k in DEFAULTS:
        if k in body:
            cur[k] = (body[k] or "").strip()[:100] or None
    if "ledgers" in body:
        cur["ledgers"] = {r: (body["ledgers"] or {}).get(r) or None for r in ROLES}
    org.tally_settings = cur


def remote_id(b: Bill) -> str:
    return f"myacc-bill-{b.firm_id}-{b.id}"


@dataclass
class Plan:
    bill_id: int
    label: str
    amount: Decimal
    vtype: str = ""
    entries: list[dict] = field(default_factory=list)  # {ledger, amount (+ = debit), bill_ref?}
    problem: str | None = None
    notes: list[str] = field(default_factory=list)
    done: dict | None = None
    last_error: str | None = None

    def out(self) -> dict:
        return {"bill_id": self.bill_id, "id": self.bill_id, "label": self.label, "amount": str(self.amount), "voucher_type": self.vtype,
                "entries": [{**e, "amount": str(e["amount"])} for e in self.entries], "problem": self.problem, "notes": self.notes,
                "posted": self.done, "last_error": self.last_error}


def _existing(db: Session, b: Bill) -> dict | None:
    p = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "bill", ZohoPost.entity_id == b.id,
                                         ZohoPost.status.in_(("posting", "posted")), ZohoPost.action.notin_(("attach", "open"))).limit(1))
    if not p:
        return None
    return {"status": p.status, "where": "Tally" if p.action == ACTION else "Zoho", "id": p.zoho_id,
            "how": (p.request or {}).get("how"), "at": p.created_at.isoformat()}


def _last_error(db: Session, b: Bill) -> str | None:
    p = db.scalar(select(ZohoPost).where(ZohoPost.entity_type == "bill", ZohoPost.entity_id == b.id, ZohoPost.action == ACTION)
                  .order_by(ZohoPost.id.desc()).limit(1))
    return p.error if p and p.status == "failed" else None


def _line_nets(b: Bill) -> list[tuple[dict, Decimal, Decimal]]:
    """(line, taxable after its own discount and its share of a discount before tax, GST rate), as amounts() spreads it."""
    nets = []
    for ln in b.lines or []:
        t, r, d = (to_dec(ln.get("taxable")) or Decimal(0)), (to_dec(ln.get("rate")) or Decimal(0)), (to_dec(ln.get("discount")) or Decimal(0))
        nets.append((ln, t - d, r))
    sub = sum((n for _, n, _ in nets), Decimal(0))
    before = bool(b.discount_before_tax) if b.discount_before_tax is not None else True
    disc = bill_discount(b, sub) if before else Decimal(0)
    out, left = [], disc
    for k, (ln, n, r) in enumerate(nets):
        share = left if k == len(nets) - 1 else ((disc * n / sub).quantize(Q) if sub else Decimal(0))
        left -= share
        out.append((ln, n - share, r))
    return out


def plan(db: Session, org: Org, bills: list[Bill]) -> list[Plan]:
    st = settings(db, org)
    led = st["ledgers"]
    accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id))}
    vendors = {v.id: v for v in db.scalars(select(Vendor).where(Vendor.org_id == org.id))}
    deps = {d.id: d for d in db.scalars(select(DepositAccount).where(DepositAccount.org_id == org.id))}
    tds = {t.id: t for t in db.scalars(select(TdsTax).where(TdsTax.org_id == org.id))}
    out = []
    for b in bills:
        v = vendors.get(b.vendor_id) if b.vendor_id else None
        p = Plan(b.id, f"{b.bill_no or b.filename or b.id} · {v.name if v else (b.supplier_name or 'expense')}", b.total or Decimal(0))
        p.done, p.last_error = _existing(db, b), None
        if not p.done:
            p.last_error = _last_error(db, b)
        out.append(p)
        if not org.tally_company:
            p.problem = "This company isn't linked to a Tally company (Connect › Tally)"
            continue
        if b.status not in ("approved", "posted"):
            p.problem = "Approve it first" if b.status == "draft" else "Skipped"
            continue
        if b.export_id and not p.done:
            p.problem = "Already in a Zoho import sheet"
            continue
        if not b.bill_date:
            p.problem = "The bill has no date"
            continue
        dep = deps.get(b.paid_through_id) if not v else None
        if v is None and dep is None:
            p.problem = "Pick a supplier, or the bank or cash it was paid from"
            continue
        p.vtype = st["purchase_type"] if v else st["payment_type"]
        unreg = gst_cost(db, b)
        rcm = reverse_charge(b)
        a = amounts(b)
        entries: list[dict] = []
        missing = []

        def add(ledger, amt, **kw):
            amt = Decimal(amt).quantize(Q)
            if amt:
                entries.append({"ledger": ledger, "amount": amt, **kw})

        lines = _line_nets(b)
        if not lines:
            p.problem = "The bill has no lines"
            continue
        cgst = sgst = igst = Decimal(0)
        for k, (ln, net, rate) in enumerate(lines):
            acc = accounts.get(line_account(b, ln))
            if not acc:
                p.problem = "Pick the expense ledger for every line"
                break
            if not acc.external_account_id:
                p.problem = f"Ledger “{acc.name}” isn't from Tally; run Sync from Tally"
                break
            gst = (net * rate / 100).quantize(Q)
            amt = net
            if unreg:  # no GSTIN: the GST (and the bill's cess, on the last line) is part of the cost
                amt += gst + ((b.cess or Decimal(0)) if k == len(lines) - 1 else Decimal(0))
            elif not rcm and gst:
                if b.inter_state:
                    igst += gst
                else:
                    half = (gst / 2).quantize(Q)
                    cgst, sgst = cgst + half, sgst + gst - half
            add(acc.name, amt)
        if p.problem:
            continue
        for role, amt in (("cgst", cgst), ("sgst", sgst), ("igst", igst), ("cess", Decimal(0) if unreg else (b.cess or 0))):
            if amt:
                if led.get(role):
                    add(led[role], amt)
                else:
                    missing.append({"cgst": "Input CGST", "sgst": "Input SGST", "igst": "Input IGST", "cess": "Input Cess"}[role])
        if rcm and not unreg and a["tax"]:
            p.notes.append(f"Reverse charge: GST {a['tax']} is not on this voucher; book the self-assessed GST as you usually do")
        after = Decimal(0) if (b.discount_before_tax is not False) else bill_discount(b, a["taxable"] + (Decimal(0) if rcm else a["tax"]))
        if after:
            add(led["discount"], -after) if led.get("discount") else missing.append("Discount")
        if b.adjustment:
            add(led["round_off"], b.adjustment) if led.get("round_off") else missing.append("Round off")
        t = tds.get(b.tds_tax_id) if b.tds_tax_id else None
        tamt = tds_amount(b, t) if v else Decimal(0)
        if tamt:
            add(led["tds"], -tamt) if led.get("tds") else missing.append("TDS")
        if missing:
            p.problem = "Pick the Tally ledger for " + ", ".join(missing) + " in Post to Tally › Settings"
            continue
        total = sum((e["amount"] for e in entries), Decimal(0))
        if v:
            if not v.external_contact_id:
                p.problem = f"Supplier “{v.name}” isn't a ledger read from Tally: create it in Tally, then run Sync from Tally"
                continue
            add(v.name, -total, bill_ref=(b.bill_no or f"MA-{b.id}")[:60])
        else:
            if not dep.external_account_id:
                p.problem = f"“{dep.name}” isn't a ledger read from Tally; run Sync from Tally"
                continue
            add(dep.name, -total)
        if b.total is not None and abs(total - (b.total - tamt)) > Decimal("1.00"):
            p.notes.append(f"The supplier is credited {total:,.2f}, but the bill's total less TDS is {b.total - tamt:,.2f}")
        p.entries = entries
    return out


def _entry(e: dict) -> str:
    debit = e["amount"] > 0
    amt = -e["amount"]  # Tally: debits negative, credits positive
    x = (f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(e['ledger'])}</LEDGERNAME>"
         f"<ISDEEMEDPOSITIVE>{'Yes' if debit else 'No'}</ISDEEMEDPOSITIVE><AMOUNT>{amt:.2f}</AMOUNT>")
    if e.get("bill_ref"):
        x += "<ISPARTYLEDGER>Yes</ISPARTYLEDGER>"
        x += (f"<BILLALLOCATIONS.LIST><NAME>{escape(e['bill_ref'])}</NAME><BILLTYPE>{escape(e.get('bill_type') or 'New Ref')}</BILLTYPE>"
              f"<AMOUNT>{amt:.2f}</AMOUNT></BILLALLOCATIONS.LIST>")
    return x + "</ALLLEDGERENTRIES.LIST>"


def voucher_xml(b: Bill, p: Plan, party: str | None) -> str:
    d = b.bill_date.strftime("%Y%m%d")
    narr = " · ".join(filter(None, [f"Bill {b.bill_no}" if b.bill_no else None, (b.notes or "").strip()[:300] or None,
                                    f"My Accountant bill {b.id}"]))
    x = (f'<VOUCHER REMOTEID="{remote_id(b)}" VCHTYPE="{escape(p.vtype)}" ACTION="Create" OBJVIEW="Accounting Voucher View">'
         f"<DATE>{d}</DATE><EFFECTIVEDATE>{d}</EFFECTIVEDATE><VOUCHERTYPENAME>{escape(p.vtype)}</VOUCHERTYPENAME>"
         "<PERSISTEDVIEW>Accounting Voucher View</PERSISTEDVIEW>")
    if b.bill_no:
        x += f"<REFERENCE>{escape(b.bill_no)}</REFERENCE><REFERENCEDATE>{d}</REFERENCEDATE>"
    if party:
        x += f"<PARTYLEDGERNAME>{escape(party)}</PARTYLEDGERNAME>"
    x += f"<NARRATION>{escape(narr)}</NARRATION>"
    # Tally lists the party first; the order of the rest doesn't matter
    ents = sorted(p.entries, key=lambda e: 0 if e.get("bill_ref") or e["ledger"] == party else 1)
    return x + "".join(_entry(e) for e in ents) + "</VOUCHER>"


def import_xml(company: str, vouchers: list[str]) -> str:
    """One Import Data request with the given vouchers: what the connector sends, and the file for Gateway › Import › Transactions."""
    msgs = "".join(f'<TALLYMESSAGE xmlns:UDF="TallyUDF">{v}</TALLYMESSAGE>' for v in vouchers)
    return ("<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDESC>"
            f"<REPORTNAME>Vouchers</REPORTNAME><STATICVARIABLES><SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY>"
            f"</STATICVARIABLES></REQUESTDESC><REQUESTDATA>{msgs}</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")


def party_of(db: Session, b: Bill) -> str | None:
    if b.vendor_id:
        v = db.get(Vendor, b.vendor_id)
        return v.name if v else None
    d = db.get(DepositAccount, b.paid_through_id) if b.paid_through_id else None
    return d.name if d else None


def read_result(root) -> dict:
    """Tally's answer to an import: counts (CREATED, ALTERED, ERRORS, ...) wherever they sit (ERP 9 puts them under RESPONSE,
    TallyPrime under BODY/DATA/IMPORTRESULT), the new voucher's id, and every LINEERROR."""
    def num(tag):
        el = root.find(f".//{tag}")
        try:
            return int((el.text or "0").strip()) if el is not None else 0
        except ValueError:
            return 0
    errors = [(e.text or "").strip() for e in root.iter("LINEERROR") if (e.text or "").strip()]
    vid = root.find(".//LASTVCHID")
    return {"created": num("CREATED"), "altered": num("ALTERED"), "ignored": num("IGNORED"), "errors": num("ERRORS"),
            "combined": num("COMBINED"), "exceptions": num("EXCEPTIONS"), "lines": errors,
            "voucher_id": (vid.text or "").strip() if vid is not None and (vid.text or "").strip() not in ("", "0") else None}


# ---- supplier ledgers -----------------------------------------------------------------------
def ledger_xml(company: str, name: str, gstin: str | None, state: str | None, parent: str = "Sundry Creditors") -> str:
    """An Import of one party ledger (a supplier under Sundry Creditors, a customer under Sundry Debtors), bill-wise on. GST details are written both the old way
    (PARTYGSTIN, GSTREGISTRATIONTYPE, LEDSTATENAME: Tally.ERP 9 and TallyPrime before 3.0) and the dated way TallyPrime 3.0+
    keeps them (LEDGSTREGDETAILS.LIST, LEDMAILINGDETAILS.LIST); each release takes the fields it knows."""
    reg = "Regular" if gstin else "Unregistered/Consumer"
    x = (f'<LEDGER NAME="{escape(name)}" ACTION="Create"><NAME.LIST><NAME>{escape(name)}</NAME></NAME.LIST>'
         f"<PARENT>{escape(parent)}</PARENT><ISBILLWISEON>Yes</ISBILLWISEON><COUNTRYNAME>India</COUNTRYNAME>"
         f"<GSTREGISTRATIONTYPE>{reg}</GSTREGISTRATIONTYPE>")
    if gstin:
        x += f"<PARTYGSTIN>{escape(gstin)}</PARTYGSTIN><INCOMETAXNUMBER>{escape(gstin[2:12])}</INCOMETAXNUMBER>"
    if state:
        x += f"<LEDSTATENAME>{escape(state)}</LEDSTATENAME>"
    x += (f"<LEDGSTREGDETAILS.LIST><APPLICABLEFROM>20170701</APPLICABLEFROM><GSTREGISTRATIONTYPE>{reg}</GSTREGISTRATIONTYPE>"
          + (f"<PLACEOFSUPPLY>{escape(state)}</PLACEOFSUPPLY>" if state else "")
          + (f"<GSTIN>{escape(gstin)}</GSTIN>" if gstin else "") + "</LEDGSTREGDETAILS.LIST>")
    x += ("<LEDMAILINGDETAILS.LIST><APPLICABLEFROM>20170701</APPLICABLEFROM>"
          f"<MAILINGNAME>{escape(name)}</MAILINGNAME>" + (f"<STATE>{escape(state)}</STATE>" if state else "")
          + "<COUNTRY>India</COUNTRY></LEDMAILINGDETAILS.LIST></LEDGER>")
    return ("<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDESC>"
            f"<REPORTNAME>All Masters</REPORTNAME><STATICVARIABLES><SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY>"
            f'</STATICVARIABLES></REQUESTDESC><REQUESTDATA><TALLYMESSAGE xmlns:UDF="TallyUDF">{x}</TALLYMESSAGE>'
            "</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")
