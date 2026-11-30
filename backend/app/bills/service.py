"""Bills workflow: read each file, propose vendor and account, check duplicates, validate, learn.

Vendor proposal, strongest first:
  approved before for this supplier (GSTIN, else name)   95
  vendor list GSTIN equals the seller's GSTIN            95
  vendor list PAN equals the seller's PAN (other state)  85
  vendor list name close to the name on the bill         80 / 60
Account proposal: approved before for this supplier 90, else keywords in the bill text 70.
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
from app.models import Bill, BillBatch, BillMemory, Client, DepositAccount, LedgerAccount, Org, Upload, Vendor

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
    buyer_names = [n for n in (org.name if org else None, client.name if client else None) if n]
    for k, bill in enumerate(bills):
        progress(5 + int(80 * k / max(len(bills), 1)), f"Reading {bill.filename} ({k + 1} of {len(bills)})")
        up = db.get(Upload, bill.upload_id)
        path = storage.path(up.storage_key)
        rr = read_file(path, up.filename)
        ex = extract(rr.text, buyer_names)
        if rr.method == "text" and quality(ex, "text") != "good" and tesseract_cmd():
            # the text layer may be partial (images inside) or a scanner's poor OCR: read the pages ourselves too
            rr2 = read_file(path, up.filename, ocr=True)
            ex2 = extract(rr2.text, buyer_names)
            if rr2.method == "ocr" and _score(ex2) > _score(ex):
                rr, ex = rr2, ex2
        bill.read_method, bill.raw_text = rr.method, rr.text[:200_000]
        bill.warnings = list(rr.warnings)
        results.append((bill, ex))
    buyer = buyer_gstins(db, b, [ex for _, ex in results])
    vendors = db.scalars(select(Vendor).where(Vendor.org_id == b.org_id, Vendor.is_active)).all()
    for bill, ex in results:
        apply_extracted(bill, ex, buyer, vendors)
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
    known = set()
    for prev in db.scalars(select(BillBatch).where(BillBatch.org_id == b.org_id, BillBatch.id != b.id)):
        known.update((prev.stats or {}).get("buyer_gstins", []))
    if own:
        known = {own}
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
                bill.warnings = (bill.warnings or []) + [f"Already in Zoho as bill {z.get('bill_number')} ({z.get('vendor_name')}, {z.get('date')}); set aside"]
                n += 1
                break
    b.stats = {**b.stats, "zoho_check": f"Checked against {len(zbills)} bills in Zoho", "in_zoho": n}
    db.flush()


def reverse_charge(bill: Bill) -> bool:
    return bool((bill.extracted or {}).get("reverse_charge")) and bill.source == "gstr2b"


def _with_history(db: Session, b: BillBatch) -> None:
    """Vendors whose bills got no account: read what Zoho booked their earlier bills to, then suggest again."""
    from app.zoho import history

    drafts = db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft")).all()
    if history.fill_for_bills(db, b.org_id, list(drafts)):
        suggest_all(db, b, only=[x for x in drafts if not x.edited or x.account_id is None])


def buyer_gstins(db: Session, b: BillBatch, exs: list[Extracted]) -> set[str]:
    """The client's own GSTINs: learned from earlier batches, plus any GSTIN printed on most bills of this batch."""
    known = set()
    for prev in db.scalars(select(BillBatch).where(BillBatch.org_id == b.org_id, BillBatch.id != b.id)):
        known.update((prev.stats or {}).get("buyer_gstins", []))
    c = Counter(g for ex in exs for g in set(ex.gstins))
    with_gstin = sum(1 for ex in exs if ex.gstins)
    if with_gstin >= 3:
        known.update(g for g, n in c.items() if n >= max(3, with_gstin * 0.6))
    b.stats = {**(b.stats or {}), "buyer_gstins": sorted(known)}
    return known


def apply_extracted(bill: Bill, ex: Extracted, buyer: set[str], vendors: list[Vendor]) -> None:
    if bill.read_method == "ocr" and not ex.found:
        # OCR found no labelled field (handwritten or unclear): a guess would only mislead, so leave it to be typed
        ex = Extracted(gstins=ex.gstins, checks=["Couldn't read this bill clearly (handwritten or blurred); type the details from the preview"])
    bill.warnings = (bill.warnings or []) + ex.checks
    by_gstin = {v.gstin: v for v in vendors if v.gstin}
    seller = next((g for g in ex.gstins if g in by_gstin and g not in buyer), None) or \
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
    bill.total = to_dec(ex.total)
    taxable = to_dec(ex.taxable)
    bill.lines = [{"taxable": money(taxable), "rate": ex.rate}] if taxable is not None else []
    bill.read_quality = quality(ex, bill.read_method or "none")
    bill.extracted = ex.as_dict()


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


def suggest_all(db: Session, b: BillBatch, only: list[Bill] | None = None) -> int:
    vendors = db.scalars(select(Vendor).where(Vendor.org_id == b.org_id)).all()
    by_id = {v.id: v for v in vendors}
    accounts = db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == b.org_id)).all()
    mems = {m.key: m for m in db.scalars(select(BillMemory).where(BillMemory.org_id == b.org_id))}
    bills = only if only is not None else db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft")).all()
    for bill in bills:
        mem = next((mems[k] for k in memory_keys(bill) if k in mems), None)
        # until a person saves the bill, its vendor and account are the suggestions' and follow the best one
        sv = suggest_vendor(bill, vendors, mem)
        if sv and sv["score"] >= 80 and not bill.edited:
            bill.vendor_id = sv["id"]
        sa = suggest_account(bill, accounts, mem, mems, by_id.get(bill.vendor_id) if bill.vendor_id else None)
        bill.suggestion = {"vendor": sv, "account": sa}
        if sa and not bill.edited:
            bill.account_id = sa["id"]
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
    """(taxable, tax) from the lines as Zoho will compute them."""
    taxable = tax = Decimal(0)
    for ln in bill.lines or []:
        t, r = to_dec(ln.get("taxable")) or Decimal(0), to_dec(ln.get("rate")) or Decimal(0)
        taxable += t
        tax += (t * r / 100).quantize(Decimal("0.01"))
    return taxable, tax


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


def gst_problems(db: Session, bill: Bill) -> list[str]:
    """What Zoho would refuse: IGST within one state (or CGST+SGST across states), GST from an unregistered vendor."""
    out = []
    taxed = any((to_dec(ln.get("rate")) or 0) > 0 for ln in bill.lines or [])
    seller, buyer = (bill.vendor_gstin or "")[:2], buyer_state(db, bill)
    if taxed and seller and buyer and bool(bill.inter_state) != (seller != buyer):
        out.append(f"Supplier GSTIN and yours are {'in different states' if seller != buyer else 'in the same state'}: "
                   f"use {'IGST (tick Inter-state)' if seller != buyer else 'CGST+SGST (untick Inter-state)'}")
    v = db.get(Vendor, bill.vendor_id) if bill.vendor_id else None
    if taxed and unregistered(v):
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
        if len(bill.lines or []) > 1:
            out.append("An expense carries one GST rate; pick a vendor to post a bill with several rates")
        if reverse_charge(bill):
            out.append("A reverse charge invoice goes to Zoho as a bill: pick the vendor")
    acc = db.get(LedgerAccount, bill.account_id) if bill.account_id else None
    if not acc or acc.org_id != bill.org_id or not acc.is_active:
        out.append("Pick the account from the Chart of Accounts")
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
        taxable, tax = computed(bill)
        if reverse_charge(bill):
            tax = Decimal(0)  # under reverse charge the GST is paid to the government, not to the supplier
        diff = bill.total - (taxable + tax + (bill.cess or 0) + (bill.adjustment or 0))
        if abs(diff) > TOLERANCE:
            out.append(f"Amounts don't add up: taxable {money(taxable)} + tax {money(tax)} + cess + round off is "
                       f"{money(taxable + tax + (bill.cess or 0) + (bill.adjustment or 0))}, the bill total is {money(bill.total)}")
    if bill.duplicate_of and not bill.duplicate_ok:
        out.append("Looks like a bill already entered; confirm it is not a duplicate")
    return out + gst_problems(db, bill)


def target(bill: Bill) -> str:
    return "bill" if bill.vendor_id else "expense"


def learn(db: Session, bill: Bill) -> None:
    for code in hsn_codes(bill)[:5] if bill.account_id else []:  # HSN/SAC -> account only
        key = f"hsn:{code}"
        m = db.scalar(select(BillMemory).where(BillMemory.org_id == bill.org_id, BillMemory.key == key))
        if m is None:
            m = BillMemory(firm_id=bill.firm_id, org_id=bill.org_id, key=key, hits=0)
            db.add(m)
        m.hits = (m.hits or 0) + 1 if m.account_id == bill.account_id else 1
        m.account_id = bill.account_id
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
    db.flush()


def stats(db: Session, b: BillBatch) -> dict:
    bills = db.scalars(select(Bill).where(Bill.batch_id == b.id)).all()
    st = Counter(x.status for x in bills)
    q = Counter(x.read_quality for x in bills)
    out = {"bills": len(bills), "draft": st["draft"], "approved": st["approved"], "skipped": st["skipped"], "exported": st["exported"], "posted": st["posted"],
           "read_good": q["good"], "read_partial": q["partial"], "unread": q["unread"],
           "duplicates": sum(1 for x in bills if x.duplicate_of and x.status != "skipped"),
           "total": money(sum(((x.total or Decimal(0)) for x in bills if x.status != "skipped"), Decimal(0)))}
    b.stats = {**(b.stats or {}), **out}
    return out


def now() -> datetime:
    return datetime.now(timezone.utc)
