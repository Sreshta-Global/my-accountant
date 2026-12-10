"""Sales workflow: read each invoice (file or GSTR-1), propose customer and income account, check, approve, learn.

Customer proposal, strongest first:
  approved before for this customer (GSTIN, else name)    95
  customer list GSTIN equals the invoice's buyer GSTIN    95
  same PAN, another GSTIN (another branch)                85
  customer list name close to the name on the invoice     80 / 60
Income account: approved before for this customer 90, for this HSN/SAC 88, the org's usual sales account 75,
then an income account whose name fits goods or services 60.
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
from app.bills.extract import ADDRESS, GST_RATES, GSTIN_RE, HEADER_WORDS, Extracted, _clean_name, extract, money, quality, to_dec
from app.bills.reader import read_file, tesseract_cmd
from app.bills.service import norm_no
from app.core.storage import storage
from app.models import BillBatch, Client, Customer, LedgerAccount, Org, SalesBatch, SalesInvoice, SalesMemory, Upload
from app.sales import gstr1

TOLERANCE = Decimal("1.00")
INCOME_TYPES = ("income", "other income")
B2CL_LIMIT = Decimal("100000")  # inter-state B2C invoices above this are B2CL in GSTR-1
STATE_NAMES = {"karnataka": "29", "maharashtra": "27", "tamil nadu": "33", "kerala": "32", "telangana": "36", "andhra pradesh": "37",
               "delhi": "07", "gujarat": "24", "rajasthan": "08", "uttar pradesh": "09", "west bengal": "19", "haryana": "06",
               "punjab": "03", "goa": "30", "madhya pradesh": "23", "bihar": "10", "odisha": "21", "assam": "18", "jharkhand": "20",
               "chhattisgarh": "22", "uttarakhand": "05", "himachal pradesh": "02", "jammu and kashmir": "01", "chandigarh": "04",
               "puducherry": "34", "pondicherry": "34"}
BUYER_LABEL = re.compile(r"\b(?:bill(?:ed)?\s+to|buyer|sold\s+to|customer(?:\s+name)?|recipient|consignee|ship(?:ped)?\s+to|"
                         r"details\s+of\s+(?:receiver|recipient|buyer)|party(?:\s+name)?|invoice\s+to|to)\b\s*(?:\(.*?\))?\s*[:\-]?\s*(.*)$", re.I)


def now() -> datetime:
    return datetime.now(timezone.utc)


# ---- reading ----------------------------------------------------------------------------
def customer_name(lines: list[str], own_words: set[str]) -> str | None:
    """The party after "Bill To" / "Buyer" / "Customer" ..., on the same line or the next one; never our own name."""
    def own(t: str) -> bool:
        w = set(re.findall(r"[a-z]{4,}", t.lower()))
        return bool(own_words) and len(w & own_words) >= 2

    def ok(t: str) -> bool:
        return len(re.sub(r"[^A-Za-z]", "", t)) >= 3 and not HEADER_WORDS.search(t) and not GSTIN_RE.search(t) \
            and not ADDRESS.search(t) and not re.match(r"^\W*\d", t) and not own(t) \
            and not re.search(r"\b(?:invoice|date|gstin|state|place|address|phone|mobile|email|pan)\b", t, re.I)

    for i, line in enumerate(lines[:60]):
        for part in re.split(r"\s{3,}", line):  # two columns side by side: "Bill To: X      Ship To: Y"
            m = BUYER_LABEL.match(part.strip())
            if not m or (m.group(0).lower().startswith("to") and not re.match(r"^\s*to\s*[:\-,]", part, re.I)):
                continue
            first = _clean_name(re.sub(r"^m/s\.?\s*", "", m.group(1), flags=re.I))
            if first and ok(first):
                return first
            for nxt in lines[i + 1:i + 3]:
                cand = _clean_name(re.sub(r"^m/s\.?\s*", "", re.split(r"\s{3,}", nxt.strip())[0], flags=re.I))
                if cand and ok(cand):
                    return cand
    for line in lines[:60]:
        m = re.search(r"\bm/s\.?\s+([A-Za-z0-9&.,'()\- ]{3,80})", line, re.I)
        if m and ok(_clean_name(m.group(1))):
            return _clean_name(m.group(1))
    return None


def pos_from_text(text: str) -> str | None:
    m = re.search(r"place\s+of\s+supply\s*[:\-]?\s*(?:\(?\s*(\d{2})\b|([A-Za-z ]{4,30}))", text or "", re.I)
    if not m:
        return None
    if m.group(1):
        return m.group(1)
    name = re.sub(r"\s+", " ", m.group(2)).strip().lower()
    return next((code for n, code in STATE_NAMES.items() if name.startswith(n)), None)


def own_gstins(db: Session, b: SalesBatch, exs: list[Extracted]) -> set[str]:
    """The client's own GSTINs: its GSTIN, GSTINs learned from its sales and purchase batches, and a GSTIN on most invoices here."""
    known: set[str] = set()
    c = db.get(Client, b.client_id)
    if c and c.gstin and len(c.gstin) == 15:
        known.add(c.gstin)
    for prev in db.scalars(select(SalesBatch).where(SalesBatch.org_id == b.org_id, SalesBatch.id != b.id)):
        known.update((prev.stats or {}).get("own_gstins", []))
    for prev in db.scalars(select(BillBatch).where(BillBatch.org_id == b.org_id)):
        known.update((prev.stats or {}).get("buyer_gstins", []))
    cnt = Counter(g for ex in exs for g in set(ex.gstins))
    with_gstin = sum(1 for ex in exs if ex.gstins)
    if with_gstin >= 3:
        known.update(g for g, n in cnt.items() if n >= max(3, with_gstin * 0.6))
    b.stats = {**(b.stats or {}), "own_gstins": sorted(known)}
    return known


def own_state(db: Session, inv: SalesInvoice) -> str | None:
    c = db.get(Client, inv.client_id)
    if c and c.gstin and len(c.gstin) == 15:
        return c.gstin[:2]
    b = db.get(SalesBatch, inv.batch_id)
    states = {g[:2] for g in (b.stats or {}).get("own_gstins", [])} if b else set()
    return states.pop() if len(states) == 1 else None


def _score(ex: Extracted) -> int:
    return (len(set(ex.found)) * 2 + (2 if ex.gstins else 0) + (1 if ex.rate is not None else 0)
            - 3 * sum(1 for c in ex.checks if "add up" in c or "largest amount" in c))


def read_batch(db: Session, b: SalesBatch, progress=lambda p, m: None) -> dict:
    if b.source == "gstr1":
        return read_gstr1(db, b, progress)
    if b.source == "eco":
        return read_eco(db, b, progress)
    if b.source == "payout":
        from app.sales.payout_service import read_payouts

        return read_payouts(db, b, progress)
    invs = db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id).order_by(SalesInvoice.id)).all()
    org, client = db.get(Org, b.org_id), db.get(Client, b.client_id)
    stop = {"private", "limited", "india", "business", "services", "solutions", "trading", "company"}
    own_words = {w for n in (org.name if org else "", client.name if client else "") for w in re.findall(r"[a-z]{4,}", (n or "").lower())} - stop
    results: list[tuple[SalesInvoice, Extracted, list[str]]] = []
    for k, inv in enumerate(invs):
        progress(5 + int(80 * k / max(len(invs), 1)), f"Reading {inv.filename} ({k + 1} of {len(invs)})")
        up = db.get(Upload, inv.upload_id)
        path = storage.path(up.storage_key)
        rr = read_file(path, up.filename)
        ex = extract(rr.text, [])
        if rr.method == "text" and quality(ex, "text") != "good" and tesseract_cmd() and up.filename.lower().endswith(".pdf"):
            rr2 = read_file(path, up.filename, ocr=True)
            ex2 = extract(rr2.text, [])
            if rr2.method == "ocr" and _score(ex2) > _score(ex):
                rr, ex = rr2, ex2
        inv.read_method, inv.raw_text = rr.method, rr.text[:200_000]
        inv.warnings = list(rr.warnings)
        lines = [l.rstrip() for l in (rr.text or "").splitlines() if l.strip()]
        results.append((inv, ex, lines))
        inv.customer_name = customer_name(lines, own_words)
    own = own_gstins(db, b, [ex for _, ex, _ in results])
    for inv, ex, _ in results:
        apply_extracted(db, inv, ex, own)
    progress(90, "Proposing customers and accounts")
    db.flush()
    in_zoho_check(db, b, list(invs))
    suggest_all(db, b)
    mark_duplicates(db, b)
    return stats(db, b)


def apply_extracted(db: Session, inv: SalesInvoice, ex: Extracted, own: set[str]) -> None:
    if inv.read_method == "ocr" and not ex.found:
        ex = Extracted(gstins=ex.gstins, checks=["Couldn't read this invoice clearly (handwritten or blurred); type the details from the preview"])
    inv.warnings = (inv.warnings or []) + ex.checks
    others = [g for g in ex.gstins if g not in own]
    if own:
        inv.customer_gstin = others[0] if others else None
    else:  # our GSTIN isn't known yet: on an invoice the seller's GSTIN comes first, the buyer's after it
        inv.customer_gstin = ex.gstins[1] if len(ex.gstins) >= 2 else None
        if len(ex.gstins) >= 2:
            inv.warnings = inv.warnings + [f"Your GSTIN isn't known yet, so {inv.customer_gstin} (the second GSTIN on the invoice) was taken as "
                                           "the customer's; set your GSTIN on the client in Admin to be sure"]
    inv.invoice_no = (ex.bill_no or "")[:60] or None
    inv.invoice_date = date.fromisoformat(ex.bill_date) if ex.bill_date else None
    inv.due_date = date.fromisoformat(ex.due_date) if ex.due_date else None
    inv.cess = to_dec(ex.cess) or Decimal(0)
    inv.adjustment = to_dec(ex.round_off) or Decimal(0)
    inv.total = to_dec(ex.total)
    taxable = to_dec(ex.taxable)
    inv.lines = [{"taxable": money(taxable), "rate": ex.rate}] if taxable is not None else []
    inv.read_quality = quality(ex, inv.read_method or "none")
    inv.extracted = ex.as_dict()
    mine = own_state(db, inv) or (next(iter(own))[:2] if len({g[:2] for g in own}) == 1 else None)
    inv.place_of_supply = (inv.customer_gstin[:2] if inv.customer_gstin else None) or pos_from_text(inv.raw_text or "") or mine
    inv.inter_state = bool(ex.inter_state)
    if inv.place_of_supply and mine:
        by_states = inv.place_of_supply != mine
        if ex.inter_state is not None and ex.inter_state != by_states:
            inv.warnings = inv.warnings + [
                f"The invoice reads as {'IGST' if ex.inter_state else 'CGST+SGST'}, but the place of supply is "
                f"{'another state' if by_states else 'your state'}; set to {'IGST' if by_states else 'CGST+SGST'}"]
        inv.inter_state = by_states
    inv.kind = kind_of(inv)


def kind_of(inv: SalesInvoice) -> str:
    if inv.customer_gstin:
        return "B2B"
    return "B2CL" if inv.inter_state and (inv.total or 0) > B2CL_LIMIT else "B2C"


def read_gstr1(db: Session, b: SalesBatch, progress=lambda p, m: None) -> dict:
    up = db.get(Upload, b.source_upload_id)
    progress(10, f"Reading {up.filename}")
    g = gstr1.parse_gstr1(storage.path(up.storage_key))
    own = {g.gstin} if g.gstin else set()
    b.stats = {**(b.stats or {}), "source": "gstr1", "own_gstins": sorted(own), "period": g.period,
               "b2cs": g.summaries[:500], "notes": g.notes[:500], "exports": g.exports[:500],
               "b2cs_count": len(g.summaries), "notes_count": len(g.notes), "exports_count": len(g.exports),
               "skipped_sheets": g.skipped_sheets}
    made = []
    for d in g.invoices:
        by_rate: dict[str | None, Decimal] = {}
        for ln in d.lines:
            r = None if ln.get("rate") is None else format(Decimal(str(ln["rate"])).normalize(), "f")
            by_rate[r] = by_rate.get(r, Decimal(0)) + Decimal(ln["taxable"])
        inv = SalesInvoice(firm_id=b.firm_id, client_id=b.client_id, org_id=b.org_id, batch_id=b.id, source="gstr1",
                           kind="B2B" if d.gstin else "B2CL", filename=f"GSTR-1 {d.doc_no}"[:255], read_method="gstr1", read_quality="good",
                           customer_name=d.party, customer_gstin=d.gstin, invoice_no=d.doc_no[:60], invoice_date=d.date,
                           place_of_supply=d.pos or (d.gstin[:2] if d.gstin else None),
                           lines=[{"taxable": money(t), "rate": r} for r, t in by_rate.items()], cess=d.cess, adjustment=Decimal(0))
        mine = (g.gstin or "")[:2] or None
        if d.igst:
            inv.inter_state = True
        elif d.cgst or d.sgst:
            inv.inter_state = False
        else:
            inv.inter_state = bool(inv.place_of_supply and mine and inv.place_of_supply != mine)
        taxable, tax = computed(inv)
        warn = []
        value = d.total if d.total is not None else taxable + tax + (d.cess or 0)
        diff = value - (taxable + tax + (d.cess or 0))
        if abs(diff) <= TOLERANCE:
            inv.adjustment = diff
        else:
            warn.append(f"Invoice value in GSTR-1 is {money(value)}, but taxable {money(taxable)} + GST {money(tax)} + cess is "
                        f"{money(taxable + tax + (d.cess or 0))}; check the invoice")
        inv.total = value
        if d.reverse_charge:
            warn.append("GSTR-1 marks this invoice as reverse charge: the customer pays the GST. Check the invoice in Zoho after posting")
        if any(r is None or to_dec(r) not in GST_RATES for r in by_rate):
            warn.append("The GSTR-1 rate isn't a GST slab; pick the rate")
        inv.warnings = warn
        inv.extracted = {"source": "gstr1", "sheet": d.source, "period": g.period, "reverse_charge": d.reverse_charge,
                         "invoice_value": str(d.total) if d.total is not None else None, "taxable": money(d.taxable),
                         "igst": money(d.igst), "cgst": money(d.cgst), "sgst": money(d.sgst), "cess": money(d.cess),
                         "rates": [{"rate": ln.get("rate"), "taxable": ln["taxable"]} for ln in d.lines]}
        db.add(inv)
        made.append(inv)
    db.flush()
    progress(60, "Checking which invoices are already in Zoho")
    in_zoho_check(db, b, made)
    progress(85, "Proposing customers and accounts")
    suggest_all(db, b)
    mark_duplicates(db, b)
    return stats(db, b)


def doc_type(inv: SalesInvoice) -> str:
    """invoice | credit_note (marketplace credit notes live in the same table)."""
    return (inv.extracted or {}).get("doc_type") or "invoice"


def read_eco(db: Session, b: SalesBatch, progress=lambda p, m: None) -> dict:
    """Marketplace reports (Amazon / Flipkart / Myntra / a mapped layout) -> invoices and credit notes."""
    from app.sales import marketplace as mp

    client = db.get(Client, b.client_id)
    own = client.gstin[:2] if client and client.gstin and len(client.gstin) == 15 else None
    choice = (b.stats or {}).get("b2c") or mp.settings(db, b.client_id)["b2c"]
    layouts = mp.layouts_for(db, b.client_id)
    known = mp.known_items(db, b.org_id)
    files = (b.stats or {}).get("files") or []
    made: list[SalesInvoice] = []
    report = []
    for k, f in enumerate(files):
        up = db.get(Upload, f["upload_id"])
        progress(5 + int(50 * k / max(len(files), 1)), f"Reading {up.filename}")
        r = mp.detect(storage.path(up.storage_key), layouts)
        if r is None:
            report.append({"file": up.filename, "fits": False})
            continue
        s = mp.summary(r)
        eco = s["eco"] or "Marketplace"
        docs = mp.documents(r, eco, known)
        report.append({"file": up.filename, "fits": True, **s, "documents": len(docs)})
        for d in docs:
            warn = list(d.warnings)
            if d.buyer_gstin:
                name = d.buyer_name or d.buyer_gstin
            else:
                name, w = mp.b2c_customer(eco, choice, d.buyer_name)
                if w and w not in report[-1].setdefault("notes", []):
                    report[-1]["notes"].append(w)
            lines = [{"taxable": money(t), "rate": None if r_ is None else format(r_.normalize(), "f")} for r_, t in d.by_rate.items()]
            inv = SalesInvoice(firm_id=b.firm_id, client_id=b.client_id, org_id=b.org_id, batch_id=b.id, source="eco",
                               filename=f"{eco} {'credit note' if d.doc_type == 'credit_note' else 'invoice'} {d.number or ''}".strip()[:300],
                               read_method="eco", read_quality="good", customer_name=name[:200], customer_gstin=d.buyer_gstin,
                               invoice_no=(d.number or "")[:60] or None, invoice_date=d.date, place_of_supply=d.state or own,
                               lines=lines, cess=d.cess, adjustment=Decimal(0), total=d.total, extracted=d.as_extracted(s["layout_key"]))
            if d.inter_state is not None:
                inv.inter_state = d.inter_state
            else:
                inv.inter_state = bool(inv.place_of_supply and own and inv.place_of_supply != own)
            if not d.state:
                warn.append("The report gives no ship-to state; the place of supply was set to your state. Check it")
            taxable, tax = computed(inv)
            diff = d.total - (taxable + tax + d.cess)
            if abs(diff) <= TOLERANCE:
                inv.adjustment = diff
            else:
                warn.append(f"{eco} shows {money(d.total)}, but taxable {money(taxable)} + GST {money(tax)} is {money(taxable + tax + d.cess)}; check")
            inv.warnings = warn
            inv.kind = kind_of(inv)
            db.add(inv)
            made.append(inv)
            if d.doc_type == "invoice" and d.number:
                for key in d.item_ids + d.order_ids:
                    known.setdefault(key, d.number)
    b.stats = {**(b.stats or {}), "source": "eco", "b2c": choice, "reports": report, "own_gstins": [client.gstin] if own else []}
    db.flush()
    progress(60, "Checking which invoices and credit notes are already in Zoho")
    in_zoho_check(db, b, made)
    progress(85, "Proposing customers and accounts")
    suggest_all(db, b)
    mark_duplicates(db, b)
    return stats(db, b)


def in_zoho_check(db: Session, b: SalesBatch, invs: list[SalesInvoice]) -> None:
    """Set aside invoices Zoho already has (same invoice number). They can be brought back."""
    from app.zoho.client import ZohoError
    from app.zoho.connection import client_for

    notes = [x for x in invs if x.invoice_no and doc_type(x) == "credit_note"]
    invs = [x for x in invs if x.invoice_no and doc_type(x) == "invoice"]
    if not invs and not notes:
        return
    try:
        zc = client_for(db, b.org_id)
    except ZohoError:
        b.stats = {**(b.stats or {}), "zoho_check": "This org isn't linked to Zoho, so the invoices weren't checked against Zoho"}
        return
    dates = [x.invoice_date for x in invs + notes if x.invoice_date]
    params = {"date_start": min(dates).isoformat(), "date_end": max(dates).isoformat()} if dates else {}
    try:
        zinv = zc.get_all("/invoices", "invoices", **params) if invs else []
    except Exception as e:  # noqa: BLE001 - the check is a nicety; the invoices still read
        b.stats = {**(b.stats or {}), "zoho_check": f"Couldn't read Zoho's invoices: {e}"}
        return
    cn_found = 0
    if notes:
        try:
            zcn = zc.get_all("/creditnotes", "creditnotes", **params)
        except Exception as e:  # noqa: BLE001
            zcn = []
            b.stats = {**(b.stats or {}), "zoho_check_cn": f"Couldn't read Zoho's credit notes: {e}"}
        cn_by_no = {norm_no(z.get("creditnote_number")): z for z in zcn if str(z.get("status") or "").lower() != "void"}
        for inv in notes:
            z = cn_by_no.get(norm_no(inv.invoice_no))
            if z and inv.status == "draft":
                inv.status = "skipped"
                inv.extracted = {**(inv.extracted or {}), "in_zoho": {"creditnote_id": z.get("creditnote_id"), "number": z.get("creditnote_number"),
                                                                       "date": z.get("date"), "total": z.get("total"), "customer": z.get("customer_name")}}
                inv.warnings = (inv.warnings or []) + [f"Already in Zoho as credit note {z.get('creditnote_number')} ({z.get('customer_name')}, "
                                                       f"{z.get('date')}); set aside"]
                cn_found += 1
    by_no = {norm_no(z.get("invoice_number")): z for z in zinv if str(z.get("status") or "").lower() != "void"}
    n = 0
    for inv in invs:
        z = by_no.get(norm_no(inv.invoice_no))
        if z and inv.status == "draft":
            inv.status = "skipped"
            inv.extracted = {**(inv.extracted or {}), "in_zoho": {"invoice_id": z.get("invoice_id"), "invoice_number": z.get("invoice_number"),
                                                                   "date": z.get("date"), "total": z.get("total"), "customer": z.get("customer_name")}}
            inv.warnings = (inv.warnings or []) + [f"Already in Zoho as invoice {z.get('invoice_number')} ({z.get('customer_name')}, "
                                                   f"{z.get('date')}); set aside"]
            n += 1
    b.stats = {**(b.stats or {}), "zoho_check": f"Checked against {len(zinv)} invoices in Zoho" + (" and its credit notes" if notes else ""),
               "in_zoho": n + cn_found}
    db.flush()


# ---- suggestions -------------------------------------------------------------------------
def memory_keys(inv: SalesInvoice) -> list[str]:
    keys = []
    if inv.customer_gstin:
        keys.append(f"gstin:{inv.customer_gstin}")
    if party_key(inv.customer_name):
        keys.append(f"name:{party_key(inv.customer_name).lower()}"[:220])
    return keys


def suggest_customer(inv: SalesInvoice, customers: list[Customer], mem: SalesMemory | None) -> dict | None:
    live = {c.id: c for c in customers if c.is_active}
    if mem and mem.customer_id in live:
        return {"id": mem.customer_id, "score": 95, "reason": f"Approved for this customer {mem.hits} time{'s' if mem.hits != 1 else ''} before"}
    key = party_key(inv.customer_name)

    def close(c: Customer) -> float:
        return max(fuzz.token_sort_ratio(key, party_key(c.name)), fuzz.token_sort_ratio(key, party_key(c.company_name or ""))) if key else 0

    if inv.customer_gstin:
        same = [c for c in live.values() if c.gstin == inv.customer_gstin]
        if len(same) == 1:
            return {"id": same[0].id, "score": 95, "reason": f"GSTIN {inv.customer_gstin} is {same[0].name} in your customer list"}
        if same:
            c = max(same, key=close)
            return {"id": c.id, "score": 85, "reason": f"{len(same)} customers share GSTIN {inv.customer_gstin}; {c.name} is closest to the name on the invoice"}
        pan = inv.customer_gstin[2:12]
        c = next((c for c in live.values() if c.pan == pan or (c.gstin and c.gstin[2:12] == pan)), None)
        if c:
            return {"id": c.id, "score": 85, "reason": f"Same PAN as {c.name}, but a different GSTIN ({c.gstin or 'none'} in Zoho): check the branch"}
    if key:
        best = max(live.values(), key=close, default=None)
        s = close(best) if best else 0
        if best and s >= 88:
            return {"id": best.id, "score": 80, "reason": f"Name on the invoice is close to {best.name}"}
        if best and s >= 75:
            return {"id": best.id, "score": 60, "reason": f"Name on the invoice looks a bit like {best.name}; check"}
    return None


def hsn_codes(inv: SalesInvoice) -> list[str]:
    return [c for c in (inv.extracted or {}).get("hsn") or [] if isinstance(c, str)]


def income_accounts(accounts) -> list[LedgerAccount]:
    return [a for a in accounts if a.is_active and (a.account_type or "").lower() in INCOME_TYPES]


def suggest_account(inv: SalesInvoice, accounts: list[LedgerAccount], mem: SalesMemory | None, mems: dict) -> dict | None:
    live = {a.id: a for a in accounts if a.is_active}
    if mem and mem.account_id in live:
        return {"id": mem.account_id, "score": 90, "reason": f"Used for this customer {mem.hits} time{'s' if mem.hits != 1 else ''} before"}
    codes = hsn_codes(inv)
    for code in codes:
        for k in (code, code[:4]):
            m = mems.get(f"hsn:{k}")
            if m and m.account_id in live:
                return {"id": m.account_id, "score": 88, "reason": f"You used {live[m.account_id].name} for HSN/SAC {k} before"}
    usual = mems.get("org:usual")
    if usual and usual.account_id in live:
        return {"id": usual.account_id, "score": 75, "reason": f"{live[usual.account_id].name} is the account your last sales went to"}
    income = income_accounts(accounts)
    service = any(c.startswith("99") for c in codes)
    words = (r"service|fee|consult|professional|commission" if service else r"\bsales?\b|goods|trading")
    by_name = {a.name.lower(): a for a in income}
    for n in (["Service Income", "Income from Services", "Sales"] if service else ["Sales", "Sales Account", "Sale of Goods"]):
        if n.lower() in by_name:
            return {"id": by_name[n.lower()].id, "score": 60, "reason": f"{by_name[n.lower()].name} is your {'services' if service else 'sales'} income account"}
    a = next((a for a in income if re.search(words, a.name, re.I)), None)
    if a:
        return {"id": a.id, "score": 60, "reason": f"{a.name} looks like your {'services' if service else 'sales'} income account"}
    return None


def suggest_all(db: Session, b: SalesBatch, only: list[SalesInvoice] | None = None) -> int:
    customers = db.scalars(select(Customer).where(Customer.org_id == b.org_id)).all()
    accounts = db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == b.org_id)).all()
    mems = {m.key: m for m in db.scalars(select(SalesMemory).where(SalesMemory.org_id == b.org_id))}
    invs = only if only is not None else db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status == "draft")).all()
    for inv in invs:
        mem = next((mems[k] for k in memory_keys(inv) if k in mems), None)
        sc = suggest_customer(inv, customers, mem)
        if sc and sc["score"] >= 80 and not inv.edited:
            inv.customer_id = sc["id"]
        sa = suggest_account(inv, accounts, mem, mems)
        inv.suggestion = {"customer": sc, "account": sa}
        if sa and not inv.edited:
            inv.account_id = sa["id"]
    db.flush()
    return len(invs)


def refresh(db: Session, b: SalesBatch) -> int:
    if b.status != "ready":
        return 0
    todo = [x for x in db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status == "draft"))
            if not x.edited or x.customer_id is None or x.account_id is None]
    return suggest_all(db, b, only=todo) if todo else 0


def refresh_org(db: Session, org_id: int) -> int:
    return sum(refresh(db, b) for b in db.scalars(select(SalesBatch).where(SalesBatch.org_id == org_id, SalesBatch.status == "ready")))


# ---- duplicates --------------------------------------------------------------------------
def mark_duplicates(db: Session, b: SalesBatch) -> int:
    """Same file, or the same invoice number, already in this org (any batch, not skipped). Our invoice numbers are unique."""
    others = db.scalars(select(SalesInvoice).where(SalesInvoice.org_id == b.org_id, SalesInvoice.status != "skipped")).all()
    n = 0
    for inv in [x for x in others if x.batch_id == b.id]:
        inv.duplicate_of = None
        for o in others:
            if o.id >= inv.id:
                continue
            if (inv.file_sha256 and o.file_sha256 == inv.file_sha256) or (norm_no(inv.invoice_no) and norm_no(o.invoice_no) == norm_no(inv.invoice_no)
                                                                          and doc_type(o) == doc_type(inv)):
                inv.duplicate_of = o.id
                n += 1
                break
    db.flush()
    return n


# ---- validation and approval ---------------------------------------------------------------
def computed(inv: SalesInvoice) -> tuple[Decimal, Decimal]:
    taxable = tax = Decimal(0)
    for ln in inv.lines or []:
        t, r = to_dec(ln.get("taxable")) or Decimal(0), to_dec(ln.get("rate")) or Decimal(0)
        taxable += t
        tax += (t * r / 100).quantize(Decimal("0.01"))
    return taxable, tax


def gst_problems(db: Session, inv: SalesInvoice) -> list[str]:
    out = []
    taxed = any((to_dec(ln.get("rate")) or 0) > 0 for ln in inv.lines or [])
    mine = own_state(db, inv)
    if taxed and inv.place_of_supply and mine and bool(inv.inter_state) != (inv.place_of_supply != mine):
        out.append(f"The place of supply is {'another state' if inv.place_of_supply != mine else 'your state'}: "
                   f"use {'IGST (tick Inter-state)' if inv.place_of_supply != mine else 'CGST+SGST (untick Inter-state)'}")
    return out


def problems(db: Session, inv: SalesInvoice) -> list[str]:
    out = []
    c = db.get(Customer, inv.customer_id) if inv.customer_id else None
    if not c or c.org_id != inv.org_id or not c.is_active:
        out.append("Pick the customer from this org's customer list (or create it in Zoho)")
    acc = db.get(LedgerAccount, inv.account_id) if inv.account_id else None
    if not acc or acc.org_id != inv.org_id or not acc.is_active:
        out.append("Pick the income account from the Chart of Accounts")
    if not inv.invoice_no:
        out.append("Invoice number is missing")
    if not inv.invoice_date:
        out.append("Invoice date is missing")
    if not inv.place_of_supply:
        out.append("Pick the place of supply")
    if not inv.lines:
        out.append("Taxable value is missing")
    for ln in inv.lines or []:
        r = to_dec(ln.get("rate"))
        if r is None or r not in GST_RATES:
            out.append("Each line needs a GST rate (0, 5, 12, 18, 28, 40 ...)")
            break
        if (to_dec(ln.get("taxable")) or 0) <= 0:
            out.append("Taxable value must be more than zero")
            break
    if inv.total is None or inv.total <= 0:
        out.append("Total is missing")
    elif inv.lines:
        taxable, tax = computed(inv)
        diff = inv.total - (taxable + tax + (inv.cess or 0) + (inv.adjustment or 0))
        if abs(diff) > TOLERANCE:
            out.append(f"Amounts don't add up: taxable {money(taxable)} + tax {money(tax)} + cess + round off is "
                       f"{money(taxable + tax + (inv.cess or 0) + (inv.adjustment or 0))}, the invoice total is {money(inv.total)}")
    if inv.duplicate_of and not inv.duplicate_ok:
        out.append("Looks like an invoice already entered; confirm it is not a duplicate")
    return out + gst_problems(db, inv)


def learn(db: Session, inv: SalesInvoice) -> None:
    def mem(key: str) -> SalesMemory:
        m = db.scalar(select(SalesMemory).where(SalesMemory.org_id == inv.org_id, SalesMemory.key == key))
        if m is None:
            m = SalesMemory(firm_id=inv.firm_id, org_id=inv.org_id, key=key, hits=0)
            db.add(m)
        return m

    if inv.account_id:
        for code in hsn_codes(inv)[:5]:
            m = mem(f"hsn:{code}")
            m.hits = (m.hits or 0) + 1 if m.account_id == inv.account_id else 1
            m.account_id = inv.account_id
        m = mem("org:usual")
        m.hits = (m.hits or 0) + 1 if m.account_id == inv.account_id else 1
        m.account_id = inv.account_id
    for key in memory_keys(inv):
        m = mem(key)
        same = m.customer_id == inv.customer_id and m.account_id == inv.account_id
        m.hits = (m.hits or 0) + 1 if same else 1
        m.customer_id, m.account_id = inv.customer_id, inv.account_id
    db.flush()


def stats(db: Session, b: SalesBatch) -> dict:
    invs = db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id)).all()
    st = Counter(x.status for x in invs)
    q = Counter(x.read_quality for x in invs)
    out = {"invoices": len(invs), "draft": st["draft"], "approved": st["approved"], "skipped": st["skipped"], "posted": st["posted"],
           "read_good": q["good"], "read_partial": q["partial"], "unread": q["unread"],
           "duplicates": sum(1 for x in invs if x.duplicate_of and x.status != "skipped"),
           "total": money(sum(((x.total or Decimal(0)) * (-1 if doc_type(x) == "credit_note" else 1) for x in invs if x.status != "skipped"),
                              Decimal(0))),
           "credit_notes": sum(1 for x in invs if doc_type(x) == "credit_note")}
    b.stats = {**(b.stats or {}), **out}
    return out
