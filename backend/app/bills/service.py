"""Bills workflow: read each file, propose vendor and account, check duplicates, validate, learn.

Vendor proposal, strongest first:
  approved before for this supplier (GSTIN, else name)   95
  vendor list GSTIN equals the seller's GSTIN            95
  vendor list PAN equals the seller's PAN (other state)  85
  vendor list name close to the name on the bill         80 / 60
Account proposal, per item line, strongest first:
  this supplier's line with a close description, approved before        93
  the vendor's bill line in Zoho with a close description                  91
  approved before for this supplier                                        90
  approved before for this HSN/SAC                                         88
  the account most used on the vendor's recent Zoho bills                  85
  any supplier's line with a close description, approved before          80
  the HSN/SAC map                                                          75
  words on the line (or the bill)                                          70
A line without its own account uses the bill's account.
TDS: as deducted before for this supplier, on the vendor's last Zoho bill, or the vendor's default in Zoho. Only the
org's own TDS rates (synced from Zoho) are used; a guess from the nature of the bill is shown but never filled in.
A bill made out to a GSTIN other than the company's is held until someone moves it, keeps it here, or skips it.
With a vendor the bill goes to Zoho as a Bill; without one it goes as an Expense and needs Paid Through.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banking.narration import party_key
from app.banking.suggest import KEYWORDS
from app.bills.extract import GST_RATES, Extracted, extract, money, quality, to_dec
from app.bills import gstr2b, hsn
from app.bills.reader import read_file, tesseract_cmd
from app.core.storage import storage
from app.models import Bill, BillBatch, BillMemory, Client, DepositAccount, LedgerAccount, Org, TdsTax, Upload, Vendor

TOLERANCE = Decimal("1.00")
# Words on a purchase bill and the accounts they usually mean (only accounts that exist in the org are proposed).
BILL_KEYWORDS: list[tuple[str, list[str]]] = [
    (r"REPAIR|MAINTENANCE|SERVICING|PLUMBING|CARPENT|AMC\b", ["Repairs and Maintenance"]),
    (r"STATIONERY|PRINTING|XEROX|PHOTOCOPY|TONER|CARTRIDGE", ["Printing and Stationery", "Office Supplies"]),
    (r"ADVERTIS|MARKETING|PROMOTION|HOARDING|BANNER|\bFLEX\b", ["Advertising And Marketing", "Advertising and Marketing"]),
    (r"CONSULT|PROFESSIONAL\s+(?:FEE|CHARGE)|LEGAL\s+FEE|AUDIT\s+FEE|RETAINER", ["Consultant Expense", "Professional Fees", "Legal and Professional Fees"]),
    (r"COURIER|POSTAGE|FREIGHT|LOGISTICS", ["Postage", "Freight and Forwarding", "Courier Charges"]),
    (r"HOTEL|LODGING|\bTRAVEL|FLIGHT|AIRLINE|\bCAB\b|TAXI|\bUBER\b|\bOLA\b", ["Travel Expense", "Travel Expenses", "Lodging"]),
    (r"RESTAURANT|CATERING|\bMEALS?\b|SNACKS|\bFOOD\b", ["Meals and Entertainment", "Staff Welfare"]),
    (r"\bRENT\b|\bLEASE\b|LICEN[CS]E\s+FEE", ["Rent Expense", "Rent"]),
    (r"HOSTING|\bCLOUD\b|DOMAIN|\bSERVER\b|SOFTWARE|SUBSCRIPTION|\bSAAS\b|\bPOS\b", ["IT and Internet Expenses", "Software Subscription", "Software Expenses"]),
    (r"CCTV|CAMERA|COMPUTER|LAPTOP|PRINTER|HARD\s*DIS[KC]|MONITOR", ["Computer Equipment", "Office Equipment", "Furniture and Equipment"]),
] + [(rx, names) for rx, _d, cat, names in KEYWORDS if cat == "expense" and "Bank Fees and Charges" not in names]


# ---- reading ----------------------------------------------------------------------
def read_batch(db: Session, b: BillBatch, progress=lambda p, m: None) -> dict:
    if b.source == "gstr2b":
        return read_2b(db, b, progress)
    bills = db.scalars(select(Bill).where(Bill.batch_id == b.id).order_by(Bill.id)).all()
    results: list[tuple[Bill, Extracted]] = []
    org, client = db.get(Org, b.org_id), db.get(Client, b.client_id)
    buyer_names = [n for n in (company_name(org.name) if org else None, client.name if client else None) if n]
    others_named = other_company_names(db, b.client_id)
    company_names = [n for names in others_named.values() for n in names]
    for k, bill in enumerate(bills):
        progress(5 + int(80 * k / max(len(bills), 1)), f"Reading {bill.filename} ({k + 1} of {len(bills)})")
        up = db.get(Upload, bill.upload_id)
        path = storage.path(up.storage_key)
        rr = read_file(path, up.filename)
        ex = extract(rr.text, buyer_names, company_names, purchase=True)
        if rr.method == "text" and quality(ex, "text") != "good" and tesseract_cmd():
            # the text layer may be partial (images inside) or a scanner's poor OCR: read the pages ourselves too
            rr2 = read_file(path, up.filename, ocr=True)
            ex2 = extract(rr2.text, buyer_names, company_names, purchase=True)
            if rr2.method == "ocr" and _score(ex2) > _score(ex):
                rr, ex = rr2, ex2
        bill.read_method, bill.raw_text = rr.method, rr.text[:200_000]
        bill.warnings = list(rr.warnings)
        results.append((bill, ex))
    buyer = buyer_gstins(db, b, [ex for _, ex in results])
    own = own_gstins(db, b.client_id)
    others = other_companies(db, b.client_id)
    vendors = db.scalars(select(Vendor).where(Vendor.org_id == b.org_id, Vendor.is_active)).all()
    unreg = company_ctx(db, b.client_id, org)[4]
    for bill, ex in results:
        apply_extracted(bill, ex, buyer, vendors, others)
        set_company_check(bill, own, others, buyer_names, others_named, unreg)
    progress(90, "Proposing vendors and accounts")
    db.flush()
    suggest_all(db, b)
    _with_history(db, b)
    mark_duplicates(db, b)
    progress(95, "Checking which bills Zoho already has")
    in_zoho_check(db, b, [bill for bill, _ in results if bill.status != "skipped" and bill.bill_no])
    return stats(db, b)


def _score(ex: Extracted) -> int:
    return (len(set(ex.found)) * 2 + (2 if ex.gstins else 0) + (1 if ex.rate is not None else 0) + (1 if ex.supplier_name else 0)
            - 3 * sum(1 for c in ex.checks if "add up" in c or "largest amount" in c))


# ---- GSTR-2B ------------------------------------------------------------------------
def _rate_str(r) -> str | None:
    if r is None:
        return None
    return format(Decimal(str(r)).normalize(), "f")


def _no_itc(v: str | None) -> bool:
    return str(v or "").strip().lower() in ("n", "no")


def read_2b(db: Session, b: BillBatch, progress=lambda p, m: None) -> dict:
    """One bill per supplier invoice in the 2B. Credit and debit notes are listed in the stats, not made into bills."""
    up = db.get(Upload, b.source_upload_id)
    path = storage.path(up.storage_key)
    progress(10, f"Reading {up.filename}")
    docs = gstr2b.parse_gstr2b(path)
    own = gstr2b.own_gstin(path)
    known = own_gstins(db, b.client_id) or ({own} if own else set())  # the upload already refused a 2B of another GSTIN
    b.stats = {**(b.stats or {}), "buyer_gstins": sorted(known), "source": "gstr2b", "own_gstin": own}
    buyer = known
    notes, made = [], []
    for d in docs:
        if d.doc_type != "INV":
            notes.append({"type": "Credit note" if d.doc_type == "CN" else "Debit note", "gstin": d.gstin, "party": d.party,
                          "no": d.doc_no, "date": d.date.isoformat() if d.date else None, "total": str(d.total if d.total is not None else d.taxable + d.tax),
                          "period": d.filing_period})
            continue
        by_rate: dict[str | None, Decimal] = {}
        for ln in d.lines:
            r = _rate_str(ln.get("rate"))
            by_rate[r] = by_rate.get(r, Decimal(0)) + Decimal(ln["taxable"])
        rcm = bool(d.reverse_charge)
        warn = []
        bill = Bill(firm_id=b.firm_id, client_id=b.client_id, org_id=b.org_id, batch_id=b.id, upload_id=None, source="gstr2b",
                    filename=f"GSTR-2B {d.doc_no}"[:255], read_method="gstr2b", read_quality="good",
                    supplier_name=d.party, vendor_gstin=d.gstin, bill_no=d.doc_no[:60], bill_date=d.date,
                    lines=[{"taxable": money(t), "rate": r} for r, t in by_rate.items()], cess=d.cess, adjustment=Decimal(0))
        if d.igst:
            bill.inter_state = True
        elif d.cgst or d.sgst:
            bill.inter_state = False
        else:
            bill.inter_state = bool(d.gstin and buyer and all(d.gstin[:2] != g[:2] for g in buyer))
        taxable, tax = computed(bill)
        if rcm:
            bill.cess = Decimal(0)  # under reverse charge GST and cess are paid to the government, not the supplier
            bill.total = taxable
            warn.append(f"Reverse charge: you pay the GST of {money(d.tax)} to the government, so the bill is for the taxable value "
                        f"{money(taxable)} and goes to Zoho marked as reverse charge")
        else:
            value = d.total if d.total is not None else taxable + d.tax
            diff = value - (taxable + tax + (d.cess or 0))
            if abs(diff) <= TOLERANCE:
                bill.adjustment = diff
            else:
                warn.append(f"Invoice value in the 2B is {money(value)}, but taxable {money(taxable)} + GST {money(tax)} + cess is "
                            f"{money(taxable + tax + (d.cess or 0))}; check with the supplier's invoice")
            bill.total = value
            if abs(tax - (d.igst + d.cgst + d.sgst)) > TOLERANCE:
                warn.append(f"GST in the 2B is {money(d.igst + d.cgst + d.sgst)}, but the rate gives {money(tax)}")
        if any(r is None or to_dec(r) not in GST_RATES for r in by_rate):
            warn.append("The 2B rate isn't a GST slab; pick the rate")
        if _no_itc(d.itc_available):
            reason = next((ln.get("reason") for ln in d.lines if ln.get("reason")), None)
            warn.append("The 2B says ITC is not available on this invoice" + (f" ({reason})" if reason else ""))
        bill.warnings = warn
        bill.extracted = {"source": "gstr2b", "sheet": d.source, "period": d.filing_period, "place_of_supply": d.pos,
                          "reverse_charge": rcm, "itc_available": d.itc_available, "invoice_value": str(d.total) if d.total is not None else None,
                          "taxable": money(d.taxable), "igst": money(d.igst), "cgst": money(d.cgst), "sgst": money(d.sgst), "cess": money(d.cess),
                          "rates": [{"rate": ln.get("rate"), "taxable": ln["taxable"], "igst": ln["igst"], "cgst": ln["cgst"], "sgst": ln["sgst"], "cess": ln["cess"]}
                                    for ln in d.lines]}
        db.add(bill)
        made.append(bill)
    if not made and not notes:
        raise gstr2b.ProfileError("No invoices found in this GSTR-2B")
    b.stats = {**b.stats, "credit_debit_notes": notes[:500], "notes_count": len(notes)}
    db.flush()
    progress(60, "Checking which invoices are already in Zoho")
    in_zoho_check(db, b, made)
    progress(85, "Proposing vendors and accounts")
    suggest_all(db, b)
    _with_history(db, b)
    mark_duplicates(db, b)
    return stats(db, b)


def in_zoho_check(db: Session, b: BillBatch, bills: list[Bill]) -> None:
    """Set aside bills Zoho already has (same vendor and bill number). They can be brought back."""
    from app.zoho.client import ZohoError
    from app.zoho.connection import client_for

    if not bills:
        return
    org = db.get(Org, b.org_id)
    if org is not None and org.provider == "tally":
        return in_tally_check(db, b, bills, org)
    try:
        zc = client_for(db, b.org_id)
    except ZohoError:
        b.stats = {**b.stats, "zoho_check": "This org isn't linked to Zoho, so the bills weren't checked against Zoho's bills"}
        return
    dates = [x.bill_date for x in bills if x.bill_date]
    params = {"date_start": min(dates).isoformat(), "date_end": max(dates).isoformat()} if dates else {}
    try:
        zbills = zc.get_all("/bills", "bills", **params)
    except ZohoError as e:
        b.stats = {**b.stats, "zoho_check": f"Couldn't read Zoho's bills: {e}"}
        return
    by_no: dict[str, list[dict]] = {}
    for z in zbills:
        if str(z.get("status") or "").lower() == "void":
            continue
        by_no.setdefault(norm_no(z.get("bill_number")), []).append(z)
    vendors = db.scalars(select(Vendor).where(Vendor.org_id == b.org_id)).all()
    contact_ids: dict[str, set[str]] = {}
    by_id = {v.id: v for v in vendors}
    for v in vendors:
        if v.gstin and v.external_contact_id:
            contact_ids.setdefault(v.gstin, set()).add(str(v.external_contact_id))
    org = db.get(Org, b.org_id)
    company = org.name if org else "this company"
    n = 0
    for bill in bills:
        for z in by_no.get(norm_no(bill.bill_no), []) if norm_no(bill.bill_no) else []:
            ids = set(contact_ids.get(bill.vendor_gstin or "", set()))
            v = by_id.get(bill.vendor_id) if bill.vendor_id else None
            if v is not None and v.external_contact_id:
                ids.add(str(v.external_contact_id))
            same_vendor = str(z.get("vendor_id") or "") in ids if ids else \
                fuzz.token_sort_ratio(party_key(bill.supplier_name), party_key(z.get("vendor_name") or "")) >= 85
            if same_vendor:
                bill.status = "skipped"
                bill.extracted = {**(bill.extracted or {}), "in_zoho": {"bill_id": z.get("bill_id"), "bill_number": z.get("bill_number"),
                                                                         "date": z.get("date"), "total": z.get("total"), "vendor": z.get("vendor_name")}}
                bill.warnings = (bill.warnings or []) + [
                    f"Already in {company}'s Zoho as bill {z.get('bill_number')} ({z.get('vendor_name')}, {z.get('date')}); set aside"]
                n += 1
                break
    b.stats = {**b.stats, "zoho_check": f"Checked against {len(zbills)} bills in Zoho", "in_zoho": n}
    db.flush()


def in_tally_check(db: Session, b: BillBatch, bills: list[Bill], org: Org) -> None:
    """For a company kept in Tally: set aside bills already among the purchase vouchers read from Tally (Audit › GST › Books
    files › Read from Tally), by supplier GSTIN (else name) and bill number. Only the months read so far can be checked."""
    from app.models import BooksFile

    have: dict[str, list[dict]] = {}
    months = set()
    for f in db.scalars(select(BooksFile).where(BooksFile.org_id == org.id, BooksFile.kind == "bill")):
        if (f.data or {}).get("source") != "tally":
            continue
        if f.date_from:
            months.add(f.date_from.strftime("%Y-%m"))
        for d in (f.data or {}).get("docs") or []:
            for no in {norm_no(d.get("number")), norm_no(d.get("id"))} - {""}:
                have.setdefault(no, []).append(d)
    if not months:
        b.stats = {**b.stats, "zoho_check": "No vouchers read from Tally yet (Audit › GST › Books files › Read from Tally), so the "
                                            "bills weren't checked against Tally's purchases"}
        return
    n = 0
    unchecked = 0
    for bill in bills:
        if bill.bill_date and bill.bill_date.strftime("%Y-%m") not in months:
            unchecked += 1
        for d in have.get(norm_no(bill.bill_no), []) if norm_no(bill.bill_no) else []:
            g = (d.get("gstin") or "").upper()
            same = (g == (bill.vendor_gstin or "").upper()) if g and bill.vendor_gstin else \
                fuzz.token_sort_ratio(party_key(bill.supplier_name), party_key(d.get("party") or "")) >= 85
            if same:
                bill.status = "skipped"
                bill.extracted = {**(bill.extracted or {}), "in_zoho": {"bill_id": d.get("guid"), "bill_number": d.get("number"),
                                                                         "date": d.get("date"), "total": d.get("total"),
                                                                         "vendor": d.get("party"), "where": "Tally"}}
                bill.warnings = (bill.warnings or []) + [
                    f"Already in {org.name}'s Tally as {d.get('voucher_type') or 'voucher'} {d.get('voucher') or ''} "
                    f"({d.get('party')}, {d.get('date')}, bill {d.get('number')}); set aside"]
                n += 1
                break
    note = f"Checked against the purchases read from Tally ({len(months)} month{'s' if len(months) != 1 else ''})"
    if unchecked:
        note += f"; {unchecked} bill{'s' if unchecked != 1 else ''} fall in months not read from Tally yet"
    b.stats = {**b.stats, "zoho_check": note, "in_zoho": n}
    db.flush()


def reverse_charge(bill: Bill) -> bool:
    """Set by a person on the bill, else as the GSTR-2B or the bill's own "Reverse charge: Yes" says."""
    if bill.reverse_charge_set is not None:
        return bool(bill.reverse_charge_set)
    return bool((bill.extracted or {}).get("reverse_charge"))


def _with_history(db: Session, b: BillBatch) -> None:
    """Vendors whose bills got no account: read what Zoho booked their earlier bills to, then suggest again."""
    from app.zoho import history

    drafts = db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft")).all()
    if history.fill_for_bills(db, b.org_id, list(drafts)):
        suggest_all(db, b, only=[x for x in drafts if not x.edited or x.account_id is None])


def own_gstins(db: Session, client_id: int) -> set[str]:
    """The company's own GSTIN, as entered for the client."""
    c = db.get(Client, client_id)
    g = (c.gstin or "").strip().upper() if c else ""
    return {g} if len(g) == 15 else set()


def other_companies(db: Session, client_id: int) -> dict[str, tuple[int, str]]:
    """GSTIN -> (client id, name) of the firm's other clients, to tell where a misplaced bill belongs."""
    out = {}
    for c in db.scalars(select(Client).where(Client.id != client_id)):
        g = (c.gstin or "").strip().upper()
        if len(g) == 15:
            out[g] = (c.id, c.name)
    return out


def buyer_gstins(db: Session, b: BillBatch, exs: list[Extracted]) -> set[str]:
    """The company's own GSTIN, as entered for the client. It is never guessed from uploads: a file of another company
    (a 2B, or bills made out to someone else) would teach the wrong one, and every later bill would look right."""
    own = own_gstins(db, b.client_id)
    b.stats = {**(b.stats or {}), "buyer_gstins": sorted(own)}
    return own


def company_name(name: str | None) -> str:
    """An org's name without the " (Zoho Books)" that Zoho adds."""
    return re.sub(r"\s*\((?:zoho[^)]*|tally[^)]*)\)\s*$", "", name or "", flags=re.I).strip()


def other_company_names(db: Session, client_id: int) -> dict[int, list[str]]:
    """client id -> the names of the firm's other companies (client name and its org names)."""
    out: dict[int, list[str]] = {}
    for c in db.scalars(select(Client).where(Client.id != client_id)):
        out[c.id] = sorted({n for n in [c.name, *[company_name(o.name) for o in c.orgs]] if n})
    return out


_NAME_NOISE = re.compile(r"\b(?:pvt|private|ltd|limited|llp|the|and|co|company|india)\b|[^a-z0-9 ]", re.I)


def _norm_name(s: str) -> str:
    return re.sub(r"\s+", " ", _NAME_NOISE.sub(" ", (s or "").lower())).strip()


def names_on(text: str, names: list[str]) -> bool:
    """Is one of these company names printed on the bill (ignoring Pvt Ltd, LLP and punctuation)?"""
    t = " " + _norm_name(text) + " "
    return any((len(n.split()) >= 2 or len(n) >= 6) and f" {n} " in t for n in (_norm_name(x) for x in names))


def apply_extracted(bill: Bill, ex: Extracted, buyer: set[str], vendors: list[Vendor], others: dict | None = None) -> None:
    if bill.read_method == "ocr" and not ex.found:
        # OCR found no labelled field (handwritten or unclear): a guess would only mislead, so leave it to be typed
        ex = Extracted(gstins=ex.gstins, checks=["Couldn't read this bill clearly (handwritten or blurred); type the details from the preview"])
    bill.warnings = (bill.warnings or []) + ex.checks
    by_gstin = {v.gstin: v for v in vendors if v.gstin}
    others = others or {}
    # the seller: a GSTIN in the vendor list, else the first that is neither ours nor another client's (a bill to them), else the first
    seller = next((g for g in ex.gstins if g in by_gstin and g not in buyer), None) or \
        next((g for g in ex.gstins if g not in buyer and g not in others), None) or \
        next((g for g in ex.gstins if g not in buyer), None)
    bill.vendor_gstin = seller
    bill.supplier_name = ex.supplier_name
    bill.bill_no = (ex.bill_no or "")[:60] or None
    bill.bill_date = date.fromisoformat(ex.bill_date) if ex.bill_date else None
    bill.due_date = date.fromisoformat(ex.due_date) if ex.due_date else None
    bill.inter_state = bool(ex.inter_state)
    if seller and buyer:  # the states decide: same state is CGST+SGST, different states IGST
        by_states = all(seller[:2] != g[:2] for g in buyer)
        if ex.inter_state is not None and ex.inter_state != by_states:
            bill.warnings = (bill.warnings or []) + [
                f"The bill reads as {'IGST' if ex.inter_state else 'CGST+SGST'}, but supplier and buyer GSTINs are "
                f"{'in different states' if by_states else 'in the same state'}; set to {'IGST' if by_states else 'CGST+SGST'}"]
        bill.inter_state = by_states
    bill.cess = to_dec(ex.cess) or Decimal(0)
    bill.adjustment = to_dec(ex.round_off) or Decimal(0)
    bill.discount = to_dec(ex.discount) or Decimal(0)
    bill.discount_percent = to_dec(ex.discount_percent)
    bill.discount_before_tax = not ex.discount_after_tax
    if ex.tcs:  # TCS collected by the supplier is part of what you owe: kept with the round off so the total ties
        bill.adjustment += to_dec(ex.tcs)
        bill.warnings = (bill.warnings or []) + [f"TCS of {ex.tcs} on the bill is added to the adjustment line; "
                                                 "book it to TCS receivable in Zoho if you claim it"]
    bill.total = to_dec(ex.total)
    taxable = to_dec(ex.taxable)
    if ex.items:
        bill.lines = [dict(x) for x in ex.items]
    else:
        bill.lines = [{"taxable": money(taxable), "rate": ex.rate}] if taxable is not None else []
        if ex.items_note:
            bill.warnings = (bill.warnings or []) + [ex.items_note]
    bill.read_quality = quality(ex, bill.read_method or "none")
    bill.extracted = ex.as_dict()


def set_company_check(bill: Bill, own: set[str], others: dict, own_names: list[str] | None = None,
                      others_named: dict[int, list[str]] | None = None, unregistered: bool = False) -> None:
    """Hold a bill that is made out to another company until someone decides:
      - another buyer GSTIN than the company's;
      - for a company not registered under GST (no GSTIN of its own), any buyer GSTIN, unless the bill names this company;
      - with no buyer GSTIN to go by, another of the firm's companies named on it and not this one.
    A company not registered under GST whose name isn't seen on the bill gets a note (not a hold): many receipts carry no buyer."""
    ext = dict(bill.extracted or {})
    kept = bool((ext.get("company_check") or {}).get("kept"))
    ext.pop("company_check", None)
    ext.pop("company_note", None)
    if bill.source == "gstr2b":
        bill.extracted = ext
        return
    gstins = [g for g in ext.get("gstins") or [] if isinstance(g, str)]
    rest = [g for g in gstins if g != bill.vendor_gstin]
    own_g = sorted(own)[0] if own else None
    text = (bill.raw_text or "")[:6000]
    mine_named = bool(text) and names_on(text, own_names or [])
    cc = None
    if own and _own_invoice(bill, gstins, own, text, own_names or []):
        cc = {"own_invoice": True, "buyer_gstin": next((g for g in gstins if g not in own), None), "client_id": None, "client_name": None}
    elif own and rest and not (set(gstins) & own):
        g = next((x for x in rest if x in others), rest[0])
        o = others.get(g)
        cc = {"buyer_gstin": g, "client_id": o[0] if o else None, "client_name": o[1] if o else None}
    elif unregistered and rest and not mine_named:
        g = next((x for x in rest if x in others), rest[0])
        o = others.get(g)
        cc = {"buyer_gstin": g, "client_id": o[0] if o else None, "client_name": o[1] if o else None, "unregistered": True}
    elif not (own and set(gstins) & own) and others_named and text and not mine_named:
        seller = {cid for g, (cid, _) in others.items() if g == bill.vendor_gstin}  # a company of the firm selling to this one
        hit = next((cid for cid, names in others_named.items() if cid not in seller and names_on(text, names)
                    and not names_on(bill.supplier_name or "", names)), None)
        if hit is not None:
            gst = next((g for g, (cid, _) in others.items() if cid == hit and g in rest), None)
            cc = {"buyer_gstin": gst, "client_id": hit, "client_name": others_named[hit][0] if others_named[hit] else None, "by_name": True}
            name = next((n for n in others_named[hit] if names_on(text, [n])), None)
            if name:
                cc["client_name"] = name
    if cc:
        ext["company_check"] = {**cc, "own_gstin": own_g, "kept": kept}
    elif unregistered and text and not mine_named:
        ext["company_note"] = (f"{(own_names or ['This company'])[0]}'s name isn't seen on this bill; check it is made out to "
                               "this company before approving")
    bill.extracted = ext


_BUYER_LABEL = re.compile(r"bill(?:ed)?\s*to|buyer|ship(?:ped)?\s*to|consignee|customer|recipient|billing\s+address|"
                          r"invoice\s+to|sold\s+to|deliver(?:y|ed)\s+to|place\s+of\s+supply", re.I)


def _own_invoice(bill: Bill, gstins: list[str], own: set[str], text: str, own_names: list[str]) -> bool:
    """Is this the company's OWN sales invoice (it is the seller), uploaded as a bill? Either the supplier name read is the
    company's own name, or the company's GSTIN is the first one on the document with no buyer heading ("Bill to", "Buyer",
    "Ship to", ...) above it, and another party's GSTIN follows: the seller's details come first on an Indian tax invoice."""
    if bill.supplier_name and own_names and names_on(bill.supplier_name, own_names):
        return True
    if not gstins or gstins[0] not in own or not any(g not in own for g in gstins[1:]):
        return False
    at = text.upper().find(gstins[0])
    return at >= 0 and not _BUYER_LABEL.search(text[:at])


def company_ctx(db: Session, client_id: int, org: Org | None) -> tuple:
    """(own GSTINs, other companies by GSTIN, own names, other companies' names, not registered under GST) for the company check."""
    c = db.get(Client, client_id)
    names = [n for n in (company_name(org.name) if org else None, c.name if c else None) if n]
    return own_gstins(db, client_id), other_companies(db, client_id), names, other_company_names(db, client_id), \
        bool(c and c.gst_unregistered and not own_gstins(db, client_id))


def recheck_companies(db: Session) -> int:
    """After a company's GSTIN is entered: check every bill under review again (this company's and the others')."""
    n = 0
    for b in db.scalars(select(BillBatch).where(BillBatch.status == "ready", BillBatch.source == "files")):
        own, others, names, named, unreg = company_ctx(db, b.client_id, db.get(Org, b.org_id))
        for bill in db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft")):
            set_company_check(bill, own, others, names, named, unreg)
            n += 1
        b.stats = {**(b.stats or {}), "buyer_gstins": sorted(own)}
        stats(db, b)
    db.flush()
    return n


def company_check(bill: Bill) -> dict | None:
    cc = (bill.extracted or {}).get("company_check")
    return cc if cc and not cc.get("kept") else None


# ---- suggestions ------------------------------------------------------------------
def memory_keys(bill: Bill) -> list[str]:
    keys = []
    if bill.vendor_gstin:
        keys.append(f"gstin:{bill.vendor_gstin}")
    if party_key(bill.supplier_name):
        keys.append(f"name:{party_key(bill.supplier_name).lower()}"[:220])
    return keys


def _accounts_by_name(accounts):
    return {a.name.lower(): a for a in accounts if a.is_active}


def suggest_vendor(bill: Bill, vendors: list[Vendor], mem: BillMemory | None) -> dict | None:
    live = {v.id: v for v in vendors if v.is_active}
    if mem and mem.vendor_id in live:
        return {"id": mem.vendor_id, "score": 95, "reason": f"Approved for this supplier {mem.hits} time{'s' if mem.hits != 1 else ''} before"}
    if bill.vendor_gstin:
        same = [v for v in live.values() if v.gstin == bill.vendor_gstin]
        if len(same) == 1:
            return {"id": same[0].id, "score": 95, "reason": f"GSTIN {bill.vendor_gstin} is {same[0].name} in your vendor list"}
        if same:  # e.g. a proprietor and the trade name: the name on the bill decides
            key = party_key(bill.supplier_name)
            v = max(same, key=lambda v: max(fuzz.token_sort_ratio(key, party_key(v.name)), fuzz.token_sort_ratio(key, party_key(v.company_name or ""))))
            return {"id": v.id, "score": 85, "reason": f"{len(same)} vendors share GSTIN {bill.vendor_gstin}; {v.name} is closest to the name on the bill"}
        pan = bill.vendor_gstin[2:12]
        v = next((v for v in live.values() if v.pan == pan or (v.gstin and v.gstin[2:12] == pan)), None)
        if v:
            return {"id": v.id, "score": 85, "reason": f"Same PAN as {v.name}, but a different GSTIN ({v.gstin or 'none'} in Zoho): check the branch"}
    key = party_key(bill.supplier_name)
    if key:
        best, score = None, 0.0
        for v in live.values():
            s = max(fuzz.token_sort_ratio(key, party_key(v.name)), fuzz.token_sort_ratio(key, party_key(v.company_name or "")))
            if s > score:
                best, score = v, s
        if best and score >= 88:
            return {"id": best.id, "score": 80, "reason": f"Name on the bill is close to {best.name}"}
        if best and score >= 75:
            return {"id": best.id, "score": 60, "reason": f"Name on the bill looks a bit like {best.name}; check"}
    return None


def hsn_codes(bill: Bill) -> list[str]:
    return [c for c in (bill.extracted or {}).get("hsn") or [] if isinstance(c, str)]


def suggest_account(bill: Bill, accounts: list[LedgerAccount], mem: BillMemory | None, hsn_mem: dict | None = None,
                    vendor: Vendor | None = None) -> dict | None:
    """Strongest first: approved before for this supplier 90, approved before for this HSN/SAC 88,
    the vendor's recent bills in Zoho 85, the HSN/SAC map 75, words on the bill 70."""
    live = {a.id: a for a in accounts if a.is_active}
    if mem and mem.account_id in live:
        return {"id": mem.account_id, "score": 90, "reason": f"Used for this supplier {mem.hits} time{'s' if mem.hits != 1 else ''} before"}
    codes = hsn_codes(bill)
    for code in codes:
        for k in (code, code[:4]):
            m = (hsn_mem or {}).get(f"hsn:{k}")
            if m and m.account_id in live:
                return {"id": m.account_id, "score": 88, "reason": f"You used {live[m.account_id].name} for HSN/SAC {k} before"}
    h = (vendor.history or {}) if vendor else {}
    if h.get("account_ext"):
        acc = next((a for a in live.values() if a.external_account_id == h["account_ext"]), None)
        if acc:
            return {"id": acc.id, "score": 85, "reason": f"{vendor.name}'s {h.get('label') or 'last bill'} in Zoho was booked to {acc.name}"}
    hit = hsn.suggest(codes, accounts)
    if hit:
        acc, code = hit
        what = hsn.describe(code)
        return {"id": acc.id, "score": 75, "reason": f"HSN/SAC {code}{f' ({what})' if what else ''} on the bill usually means {acc.name}"}
    text = " ".join(filter(None, [bill.supplier_name, (bill.raw_text or "")[:4000]])).upper()
    by_name = _accounts_by_name(accounts)
    for rx, names in BILL_KEYWORDS:
        if not re.search(rx, text):
            continue
        acc = next((by_name[n.lower()] for n in names if n.lower() in by_name), None)
        if acc:
            return {"id": acc.id, "score": 70, "reason": f"The bill mentions words that usually mean {acc.name}"}
    return None


# ---- per line ----------------------------------------------------------------------
def norm_text(s: str | None) -> str:
    """A line's description for matching: lower case words, no numbers or punctuation."""
    t = re.sub(r"[^a-z ]+", " ", (s or "").lower())
    return re.sub(r"\s+", " ", t).strip()[:150]


def supplier_key(bill: Bill) -> str | None:
    return bill.vendor_gstin or (party_key(bill.supplier_name).lower()[:60] if party_key(bill.supplier_name) else None)


def line_keys(bill: Bill, ln: dict) -> list[str]:
    text, sup = norm_text(ln.get("description")), supplier_key(bill)
    if len(text) < 3:
        return []
    return ([f"line:{sup}|{text}"[:220]] if sup else []) + [f"text:{text}"[:220]]


def _closest(text: str, cands, min_score: int):
    """(item, score) of the candidate (text, item) closest to text, if at least min_score."""
    best, score = None, 0.0
    for t, item in cands:
        sc = fuzz.token_set_ratio(text, t) if t else 0
        if sc > score:
            best, score = item, sc
    return (best, score) if best is not None and score >= min_score else (None, 0)


def line_account(bill: Bill, ln: dict) -> int | None:
    """The account a line goes to: its own, else the bill's."""
    return ln.get("account_id") or bill.account_id


def suggest_line(bill: Bill, ln: dict, live: dict, mems: dict, mem: BillMemory | None, vendor: Vendor | None,
                 accounts: list[LedgerAccount]) -> dict | None:
    """The account for one item line, strongest first (see the module notes)."""
    text, sup, code = norm_text(ln.get("description")), supplier_key(bill), (ln.get("hsn") or "").strip()
    desc = (ln.get("description") or "").strip()[:60]

    def ok(acc_id):
        return acc_id in live

    if text and sup:
        pre = f"line:{sup}|"
        m, sc = _closest(text, ((k[len(pre):], m) for k, m in mems.items() if k.startswith(pre) and ok(m.account_id)), 85)
        if m:
            return {"id": m.account_id, "score": 93, "reason": f"“{desc}” from this supplier went to {live[m.account_id].name} before"}
    h = (vendor.history or {}) if vendor else {}
    if text and h.get("lines"):
        by_ext = {a.external_account_id: a for a in live.values() if a.external_account_id}
        x, sc = _closest(text, ((norm_text(l.get("text")), l) for l in h["lines"] if l.get("account_ext") in by_ext), 80)
        if x:
            acc = by_ext[x["account_ext"]]
            return {"id": acc.id, "score": 91, "reason": f"In Zoho, {vendor.name}'s line “{(x.get('text') or '')[:50]}” is booked to {acc.name}"}
    if mem and ok(mem.account_id):
        return {"id": mem.account_id, "score": 90, "reason": f"Used for this supplier {mem.hits} time{'s' if mem.hits != 1 else ''} before"}
    for k in ([code, code[:4]] if code else []):
        m = mems.get(f"hsn:{k}")
        if m and ok(m.account_id):
            return {"id": m.account_id, "score": 88, "reason": f"You used {live[m.account_id].name} for HSN/SAC {k} before"}
    if h.get("account_ext"):
        acc = next((a for a in live.values() if a.external_account_id == h["account_ext"]), None)
        if acc:
            return {"id": acc.id, "score": 85, "reason": f"{vendor.name}'s {h.get('label') or 'last bill'} in Zoho was booked to {acc.name}"}
    if text:
        m, sc = _closest(text, ((k[5:], m) for k, m in mems.items() if k.startswith("text:") and ok(m.account_id)), 88)
        if m:
            return {"id": m.account_id, "score": 80, "reason": f"A line like “{desc}” went to {live[m.account_id].name} on another bill"}
    if code:
        hit = hsn.suggest([code], accounts)
        if hit:
            acc, c = hit
            what = hsn.describe(c)
            return {"id": acc.id, "score": 75, "reason": f"HSN/SAC {c}{f' ({what})' if what else ''} usually means {acc.name}"}
    if desc:
        by_name = _accounts_by_name(accounts)
        for rx, names in BILL_KEYWORDS:
            if re.search(rx, desc.upper()):
                acc = next((by_name[n.lower()] for n in names if n.lower() in by_name), None)
                if acc:
                    return {"id": acc.id, "score": 70, "reason": f"“{desc}” usually means {acc.name}"}
    return None


# ---- TDS -------------------------------------------------------------------------------
# (words on the bill or its accounts, Zoho section words, the nature in plain words)
TDS_NATURE: list[tuple[str, tuple[str, ...], str]] = [
    (r"PROFESSIONAL|CONSULT|LEGAL|AUDIT\s+FEE|ADVISORY|RECRUIT|RETAINER|DESIGN\s+FEE|ARCHITECT", ("professional",), "professional or consultancy fees (194J)"),
    (r"TECHNICAL\s+SERVICE|TECHNICAL\s+FEE", ("technical", "professional"), "fees for technical services (194J)"),
    (r"COMMISSION|BROKERAGE", ("commission",), "commission or brokerage (194H)"),
    (r"\bRENT\b|LEASE\s+RENT|LICEN[CS]E\s+FEE", ("rent",), "rent (194-I)"),
    (r"CONTRACT|LABOU?R|\bWORKS?\b|INSTALLATION|REPAIR|MAINTENANCE|PRINTING|ADVERTIS|CATERING|TRANSPORT|FREIGHT|MANPOWER|"
     r"SECURITY\s+SERVICE|HOUSEKEEPING|JOB\s+WORK|CIVIL", ("contract",), "a contract or works (194C)"),
]


def tds_amount(bill: Bill, t: TdsTax | None) -> Decimal:
    """TDS on the taxable value (GST shown separately is left out), as Zoho works it out on the bill."""
    if t is None:
        return Decimal(0)
    taxable, _ = computed(bill)
    return (taxable * Decimal(t.rate) / 100).quantize(Decimal("0.01"))


def _tds_by_nature(bill: Bill, vendor: Vendor | None, live: dict[int, TdsTax], accounts: dict) -> dict | None:
    names = " ".join(filter(None, [accounts[a].name for a in {line_account(bill, ln) for ln in bill.lines or []} if a in accounts]))
    text = " ".join(filter(None, [names, *[ln.get("description") or "" for ln in bill.lines or []], (bill.raw_text or "")[:3000]])).upper()
    pan = (vendor.pan if vendor and vendor.pan else (bill.vendor_gstin or "")[2:12]) or ""
    person = len(pan) == 10 and pan[3] in "PH"
    for rx, words, nature in TDS_NATURE:
        if not re.search(rx, text):
            continue
        cands = [t for t in live.values() if any(w in (t.section or t.name or "").lower() for w in words)]
        if words == ("contract",):
            cands = [t for t in cands if ("other" in (t.section or "").lower()) != person] or cands
        if words == ("rent",):
            cands = sorted(cands, key=lambda t: ("building" not in (t.section or "").lower() and "land" not in (t.section or "").lower()))
        if words[0] == "professional":
            cands = sorted(cands, key=lambda t: abs(Decimal(t.rate) - 10))
        if cands:
            t = cands[0]
            return {"id": t.id, "score": 60, "auto": False,
                    "reason": f"Looks like {nature}: {t.name} applies once this year's payments to the vendor cross the TDS limit. Check, then pick it"}
    return None


def suggest_tds(bill: Bill, vendor: Vendor | None, mem: BillMemory | None, tds: list[TdsTax], accounts: dict) -> dict | None:
    live = {t.id: t for t in tds if t.is_active}
    if not live or vendor is None:
        return None
    by_ext = {t.external_id: t for t in live.values()}
    if mem and mem.tds_tax_id in live:
        return {"id": mem.tds_tax_id, "score": 92, "auto": True, "reason": f"{live[mem.tds_tax_id].name} was deducted for this supplier before"}
    h = vendor.history or {}
    if h.get("tds_ext") in by_ext:
        t = by_ext[h["tds_ext"]]
        return {"id": t.id, "score": 90, "auto": True, "reason": f"{vendor.name}'s {h.get('tds_label') or 'last bill'} in Zoho has {t.name}"}
    if vendor.tds_external_id in by_ext:
        t = by_ext[vendor.tds_external_id]
        return {"id": t.id, "score": 88, "auto": True, "reason": f"{t.name} is {vendor.name}'s TDS in Zoho"}
    return _tds_by_nature(bill, vendor, live, accounts)


def suggest_all(db: Session, b: BillBatch, only: list[Bill] | None = None) -> int:
    vendors = db.scalars(select(Vendor).where(Vendor.org_id == b.org_id)).all()
    by_id = {v.id: v for v in vendors}
    accounts = db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == b.org_id)).all()
    acc_by_id = {a.id: a for a in accounts}
    live = {a.id: a for a in accounts if a.is_active}
    tds = db.scalars(select(TdsTax).where(TdsTax.org_id == b.org_id)).all()
    mems = {m.key: m for m in db.scalars(select(BillMemory).where(BillMemory.org_id == b.org_id))}
    org = db.get(Org, b.org_id)
    bills = only if only is not None else db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft")).all()
    for bill in bills:
        mem = next((mems[k] for k in memory_keys(bill) if k in mems), None)
        # until a person saves the bill, its vendor and account are the suggestions' and follow the best one
        sv = suggest_vendor(bill, vendors, mem)
        filled_vendor = False
        if sv and sv["score"] >= 80 and not bill.edited:
            bill.vendor_id = sv["id"]
        elif sv and sv["score"] >= 95 and bill.edited and bill.vendor_id is None and bill.paid_through_id is None:
            # saved without a vendor because there was none yet: a vendor with the bill's GSTIN (or approved before) now exists
            bill.vendor_id = sv["id"]
            filled_vendor = True
        vendor = by_id.get(bill.vendor_id) if bill.vendor_id else None
        sa = suggest_account(bill, accounts, mem, mems, vendor)
        lines = [dict(ln) for ln in bill.lines or []]
        per_line = [suggest_line(bill, ln, live, mems, mem, vendor, accounts) if (ln.get("description") or ln.get("hsn")) else None
                    for ln in lines]
        if len(lines) == 1 and per_line[0] and (not sa or per_line[0]["score"] > sa["score"]):
            sa = per_line[0]  # one line: its own description is the best clue for the bill
        if filled_vendor and sa and bill.account_id is None:
            bill.account_id = sa["id"]
        if not bill.edited:
            if sa:
                bill.account_id = sa["id"]
            if len(lines) > 1:
                for ln, sl in zip(lines, per_line):
                    ln["account_id"] = sl["id"] if sl else None
                bill.lines = lines
        st = suggest_tds(bill, vendor, mem, tds, acc_by_id)
        if not bill.edited or (filled_vendor and bill.tds_tax_id is None):
            bill.tds_tax_id = st["id"] if st and st.get("auto") else None
        bill.suggestion = {"vendor": sv, "account": sa, "lines": per_line if len(lines) > 1 else [], "tds": st}
        if bill.location_id is None and vendor and (vendor.history or {}).get("location_ext"):
            locs = {str(x.get("location_id")) for x in (org.locations or []) if x.get("location_id")} if org else set()
            if vendor.history["location_ext"] in locs:
                bill.location_id = vendor.history["location_ext"]  # the branch of the vendor's latest Zoho bill
        if mem and mem.paid_through_id and bill.paid_through_id is None and bill.vendor_id is None and not bill.edited:
            bill.paid_through_id = mem.paid_through_id
    db.flush()
    return len(bills)


def refresh(db: Session, b: BillBatch) -> int:
    """Suggest again for drafts still missing a vendor or an account (the vendor list or Zoho history may be newer)."""
    if b.status != "ready":
        return 0
    todo = [x for x in db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft"))
            if not x.edited or x.vendor_id is None or x.account_id is None]
    return suggest_all(db, b, only=todo) if todo else 0


def refresh_org(db: Session, org_id: int, with_zoho: bool = False) -> int:
    n = 0
    for b in db.scalars(select(BillBatch).where(BillBatch.org_id == org_id, BillBatch.status == "ready")):
        n += refresh(db, b)
        if with_zoho:
            from app.zoho import history

            drafts = db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft")).all()
            if history.fill_for_bills(db, org_id, list(drafts)):
                refresh(db, b)
    return n


# ---- duplicates -------------------------------------------------------------------
def norm_no(s: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper()).lstrip("0")


def mark_duplicates(db: Session, b: BillBatch) -> int:
    """Same file, or same supplier + bill number, already in this org (any batch, not skipped)."""
    others = db.scalars(select(Bill).where(Bill.org_id == b.org_id, Bill.status != "skipped")).all()
    n = 0
    for bill in [x for x in others if x.batch_id == b.id]:
        bill.duplicate_of = None
        for o in others:
            if o.id >= bill.id:
                continue
            same_file = bill.file_sha256 and o.file_sha256 == bill.file_sha256
            same_party = (bill.vendor_gstin and o.vendor_gstin == bill.vendor_gstin) or (bill.vendor_id and o.vendor_id == bill.vendor_id)
            same_no = norm_no(bill.bill_no) and norm_no(o.bill_no) == norm_no(bill.bill_no)
            if same_file or (same_party and same_no):
                bill.duplicate_of = o.id
                n += 1
                break
    db.flush()
    return n


# ---- validation and approval --------------------------------------------------------
def computed(bill: Bill) -> tuple[Decimal, Decimal]:
    """(taxable, tax) from the lines as Zoho will compute them: after line discounts and a discount before tax."""
    a = amounts(bill)
    return a["taxable"], a["tax"]


def bill_discount(bill: Bill, base: Decimal) -> Decimal:
    """The bill-level discount in rupees: its % of the base when it was given as a %."""
    if bill.discount_percent:
        return (base * Decimal(bill.discount_percent) / 100).quantize(Decimal("0.01"))
    return Decimal(bill.discount or 0)


def amounts(bill: Bill) -> dict[str, Decimal]:
    """The bill's figures as Zoho works them out.
    sub_total     the lines' amounts less their own discounts
    discount      the bill-level discount; before tax it is spread over the lines in proportion and lowers each line's GST
    taxable       what GST is charged on
    tax           GST, line by line at its rate (0 under reverse charge is NOT applied here: see payable)
    total         what the bill should come to: taxable + GST (unless reverse charge) + cess + round off - a discount after tax"""
    nets: list[tuple[Decimal, Decimal]] = []
    line_disc = Decimal(0)
    for ln in bill.lines or []:
        t, r = to_dec(ln.get("taxable")) or Decimal(0), to_dec(ln.get("rate")) or Decimal(0)
        d = to_dec(ln.get("discount")) or Decimal(0)
        line_disc += d
        nets.append((t - d, r))
    sub = sum((n for n, _ in nets), Decimal(0))
    before = bool(bill.discount_before_tax) if bill.discount_before_tax is not None else True
    disc = bill_discount(bill, sub) if before else Decimal(0)
    taxable = tax = Decimal(0)
    left = disc
    for k, (n, r) in enumerate(nets):
        share = left if k == len(nets) - 1 else ((disc * n / sub).quantize(Decimal("0.01")) if sub else Decimal(0))
        left -= share
        taxable += n - share
        tax += ((n - share) * r / 100).quantize(Decimal("0.01"))
    after = Decimal(0) if before else bill_discount(bill, sub + tax)
    gst = Decimal(0) if reverse_charge(bill) else tax
    total = taxable + gst + (bill.cess or 0) + (bill.adjustment or 0) - after
    return {"sub_total": sub, "line_discount": line_disc, "discount": disc + after, "taxable": taxable, "tax": tax,
            "total": total}


UNREGISTERED = ("none", "unregistered", "consumer", "overseas")


def unregistered(v: Vendor | None) -> bool:
    t = (v.gst_treatment or "").lower() if v else ""
    return any(w in t for w in UNREGISTERED)


def buyer_state(db: Session, bill: Bill) -> str | None:
    """GST state code of the client: its GSTIN, else the GSTIN learned from its bills."""
    c = db.get(Client, bill.client_id)
    if c and c.gstin and len(c.gstin) == 15:
        return c.gstin[:2]
    b = db.get(BillBatch, bill.batch_id)
    states = {g[:2] for g in (b.stats or {}).get("buyer_gstins", [])} if b else set()
    return states.pop() if len(states) == 1 else None


def gst_cost(db: Session, bill: Bill) -> bool:
    """The company is not registered under GST: it can't take the input tax, so GST is part of what the bill costs."""
    c = db.get(Client, bill.client_id)
    return bool(c and c.gst_unregistered and not (c.gstin or "").strip())


def gst_problems(db: Session, bill: Bill) -> list[str]:
    """What Zoho would refuse: IGST within one state (or CGST+SGST across states), GST from an unregistered vendor."""
    out = []
    if gst_cost(db, bill):
        return out
    taxed = any((to_dec(ln.get("rate")) or 0) > 0 for ln in bill.lines or [])
    seller, buyer = (bill.vendor_gstin or "")[:2], buyer_state(db, bill)
    if taxed and seller and buyer and bool(bill.inter_state) != (seller != buyer):
        out.append(f"Supplier GSTIN and yours are {'in different states' if seller != buyer else 'in the same state'}: "
                   f"use {'IGST (tick Inter-state)' if seller != buyer else 'CGST+SGST (untick Inter-state)'}")
    v = db.get(Vendor, bill.vendor_id) if bill.vendor_id else None
    if taxed and unregistered(v) and not reverse_charge(bill):  # rent from an unregistered landlord under RCM is fine
        out.append(f"Zoho has {v.name} as an unregistered vendor ({v.gst_treatment}), so it won't take GST on the bill. "
                   "Correct the vendor's GST treatment in Zoho and Sync from Zoho, or set the rate to 0")
    return out


def problems(db: Session, bill: Bill) -> list[str]:
    out = []
    if bill.vendor_id:
        v = db.get(Vendor, bill.vendor_id)
        if not v or v.org_id != bill.org_id or not v.is_active:
            out.append("Pick the vendor from this org's vendor list")
        if not bill.bill_no:
            out.append("Bill number is needed for a Zoho bill")
    else:
        pt = db.get(DepositAccount, bill.paid_through_id) if bill.paid_through_id else None
        if not pt or pt.org_id != bill.org_id or not pt.is_active:
            out.append("No vendor picked, so this goes as an expense: pick Paid Through")
        lines = bill.lines or []
        if len({str(to_dec(ln.get("rate"))) for ln in lines}) > 1 or len({line_account(bill, ln) for ln in lines}) > 1:
            out.append("An expense carries one GST rate and one account; pick a vendor to post a bill with several")
        if reverse_charge(bill):
            out.append("A reverse charge invoice goes to Zoho as a bill: pick the vendor")
        if bill.tds_tax_id:
            out.append("TDS goes on a bill: pick the vendor, or remove the TDS")
    cc = company_check(bill)
    org = db.get(Org, bill.org_id)
    here = company_name(org.name) if org else "this company"
    if cc:
        if cc.get("own_invoice"):
            out.append(f"This looks like {here}'s own sales invoice (it is the seller), not a purchase bill: skip it and upload it "
                       "under Sales, or keep it here if it really is a bill to this company")
        elif cc.get("unregistered"):
            who = f" ({cc['client_name']})" if cc.get("client_name") else ""
            out.append(f"This bill is made out to GSTIN {cc['buyer_gstin']}{who}, but {here} is not registered under GST and its name "
                       "isn't on the bill: move it to the right company, keep it here, or skip it")
        elif cc.get("buyer_gstin"):
            who = f" ({cc['client_name']})" if cc.get("client_name") else ""
            mine = f" (GSTIN {cc['own_gstin']})" if cc.get("own_gstin") else ""
            out.append(f"This bill is made out to GSTIN {cc['buyer_gstin']}{who}, not to {here}{mine}: move it to the right company, "
                       "keep it here, or skip it")
        else:
            out.append(f"This bill names {cc.get('client_name')}, not {here}: move it to the right company, keep it here, or skip it")
    client = db.get(Client, bill.client_id)
    if bill.source != "gstr2b" and not own_gstins(db, bill.client_id) and not (client and client.gst_unregistered):
        out.append(f"{here} has no GSTIN entered, so the app can't tell whether this bill is made out to it. "
                   "Enter the GSTIN at the top of this page")
    accs = {line_account(bill, ln) for ln in bill.lines or []} or {bill.account_id}
    for a in accs:
        acc = db.get(LedgerAccount, a) if a else None
        if not acc or acc.org_id != bill.org_id or not acc.is_active:
            out.append("Pick the account from the Chart of Accounts" + (" for each line" if len(bill.lines or []) > 1 else ""))
            break
    if bill.tds_tax_id:
        t = db.get(TdsTax, bill.tds_tax_id)
        if not t or t.org_id != bill.org_id or not t.is_active:
            out.append("Pick the TDS from this company's Zoho TDS list (Sync from Zoho)")
    if not bill.bill_date:
        out.append("Bill date is missing")
    if not bill.lines:
        out.append("Taxable value is missing")
    for ln in bill.lines or []:
        r = to_dec(ln.get("rate"))
        if r is None or r not in GST_RATES:
            out.append("Each line needs a GST rate (0, 5, 12, 18, 28, 40 ...)")
            break
        if (to_dec(ln.get("taxable")) or 0) <= 0:
            out.append("Taxable value must be more than zero")
            break
    if bill.total is None or bill.total <= 0:
        out.append("Total is missing")
    elif bill.lines:
        a = amounts(bill)  # under reverse charge the GST is paid to the government, not to the supplier
        diff = bill.total - a["total"]
        if abs(diff) > TOLERANCE:
            disc = f" - discount {money(a['discount'])}" if a["discount"] or a["line_discount"] else ""
            gst = "GST under reverse charge (not payable to the supplier)" if reverse_charge(bill) else f"tax {money(a['tax'])}"
            out.append(f"Amounts don't add up: taxable {money(a['taxable'])} + {gst}{disc} + cess + round off is "
                       f"{money(a['total'])}, the bill total is {money(bill.total)}")
    if (bill.discount or bill.discount_percent) and any(to_dec(ln.get("discount")) for ln in bill.lines or []):
        out.append("Zoho takes either a discount on the whole bill or discounts on the lines, not both: keep one")
    if bill.duplicate_of and not bill.duplicate_ok:
        o = db.get(Bill, bill.duplicate_of)
        ob = db.get(BillBatch, o.batch_id) if o else None
        org = db.get(Org, bill.org_id)
        where = f" in batch “{ob.name}”" if ob else ""
        what = "The same file" if o and o.file_sha256 and o.file_sha256 == bill.file_sha256 else f"Bill {bill.bill_no or ''} from this supplier".replace("  ", " ")
        out.append(f"{what} is already entered for {org.name if org else 'this company'}{where}; confirm it is not a duplicate")
    return out + gst_problems(db, bill)


def move_bill(db: Session, bill: Bill, src: BillBatch, org: Org, user_id: int | None) -> BillBatch:
    """Move a draft bill to another company's org, into its "Moved from ..." batch. What was picked for the old
    company (vendor, accounts, TDS, Paid Through) belongs to that company's Zoho, so it is proposed afresh."""
    src_org = db.get(Org, src.org_id)
    name = f"Moved from {src_org.name if src_org else 'another company'}"[:200]
    dest = db.scalar(select(BillBatch).where(BillBatch.org_id == org.id, BillBatch.status == "ready", BillBatch.source == "files",
                                             BillBatch.name == name).order_by(BillBatch.id.desc()).limit(1))
    if dest is None:
        dest = BillBatch(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, name=name, status="ready", source="files",
                         created_by=user_id, stats={})
        db.add(dest)
        db.flush()
    for other in db.scalars(select(Bill).where(Bill.duplicate_of == bill.id)):
        other.duplicate_of = None
    bill.batch_id, bill.org_id, bill.client_id = dest.id, org.id, org.client_id
    up = db.get(Upload, bill.upload_id) if bill.upload_id else None
    if up:
        up.client_id = org.client_id
    bill.vendor_id = bill.account_id = bill.paid_through_id = bill.tds_tax_id = bill.duplicate_of = None
    bill.edited, bill.duplicate_ok, bill.suggestion = False, False, {}
    bill.lines = [{k: v for k, v in ln.items() if k != "account_id"} for ln in bill.lines or []]
    bill.extracted = {**(bill.extracted or {}), "moved_from": {"org_id": src.org_id, "org": src_org.name if src_org else None,
                                                               "batch_id": src.id, "batch": src.name}}
    bill.warnings = [w for w in bill.warnings or [] if "'s Zoho as bill" not in w] + [f"Moved here from {src_org.name if src_org else 'another company'}"]
    own, others, names, named, unreg = company_ctx(db, org.client_id, org)
    set_company_check(bill, own, others, names, named, unreg)
    if bill.vendor_gstin and own:
        bill.inter_state = bill.vendor_gstin[:2] != sorted(own)[0][:2]
    db.flush()
    from app.zoho import history

    history.fill_for_bills(db, org.id, [bill])
    suggest_all(db, dest, only=[bill])
    if bill.bill_no:
        in_zoho_check(db, dest, [bill])
    mark_duplicates(db, dest)
    mark_duplicates(db, src)
    stats(db, dest)
    stats(db, src)
    return dest


def target(bill: Bill) -> str:
    return "bill" if bill.vendor_id else "expense"


def _remember(db: Session, bill: Bill, key: str, account_id: int) -> None:
    m = db.scalar(select(BillMemory).where(BillMemory.org_id == bill.org_id, BillMemory.key == key))
    if m is None:
        m = BillMemory(firm_id=bill.firm_id, org_id=bill.org_id, key=key, hits=0)
        db.add(m)
        db.flush()
    m.hits = (m.hits or 0) + 1 if m.account_id == account_id else 1
    m.account_id = account_id


def learn(db: Session, bill: Bill) -> None:
    lines = bill.lines or []
    by_line = any(ln.get("hsn") for ln in lines)
    for code in ([] if by_line else hsn_codes(bill)[:5]) if bill.account_id else []:  # HSN/SAC -> account only
        _remember(db, bill, f"hsn:{code}", bill.account_id)
    for ln in lines[:30]:  # each line: its description (for this supplier, and for any) and its HSN/SAC
        acc = line_account(bill, ln)
        if not acc:
            continue
        for key in line_keys(bill, ln):
            _remember(db, bill, key, acc)
        if ln.get("hsn"):
            _remember(db, bill, f"hsn:{ln['hsn']}", acc)
    for key in memory_keys(bill):
        m = db.scalar(select(BillMemory).where(BillMemory.org_id == bill.org_id, BillMemory.key == key))
        if m is None:
            m = BillMemory(firm_id=bill.firm_id, org_id=bill.org_id, key=key, hits=0)
            db.add(m)
        same = m.vendor_id == bill.vendor_id and m.account_id == bill.account_id
        m.hits = (m.hits or 0) + 1 if same else 1
        m.vendor_id, m.account_id = bill.vendor_id, bill.account_id
        if bill.paid_through_id and not bill.vendor_id:
            m.paid_through_id = bill.paid_through_id
        if bill.vendor_id:
            m.tds_tax_id = bill.tds_tax_id
    db.flush()


def stats(db: Session, b: BillBatch) -> dict:
    bills = db.scalars(select(Bill).where(Bill.batch_id == b.id)).all()
    st = Counter(x.status for x in bills)
    q = Counter(x.read_quality for x in bills)
    out = {"bills": len(bills), "draft": st["draft"], "approved": st["approved"], "skipped": st["skipped"], "exported": st["exported"], "posted": st["posted"],
           "read_good": q["good"], "read_partial": q["partial"], "unread": q["unread"],
           "duplicates": sum(1 for x in bills if x.duplicate_of and x.status != "skipped"),
           "other_company": sum(1 for x in bills if x.status == "draft" and company_check(x)),
           "total": money(sum(((x.total or Decimal(0)) for x in bills if x.status != "skipped"), Decimal(0)))}
    b.stats = {**(b.stats or {}), **out}
    return out


def now() -> datetime:
    return datetime.now(timezone.utc)
