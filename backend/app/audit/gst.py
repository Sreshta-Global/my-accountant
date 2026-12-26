"""GST audit checks on an org's Zoho books: Rule 37, import of services under RCM, exports without LUT, blocked and
restricted credit, nil-rated and exempt sales, and Rule 96A export receipts.

Each check reads the documents (app.audit.fetch.normalise) and returns findings; the run keeps them for review and Excel.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.fetch import Reader, day, num, plus, r2
from app.audit.itc_rules import Rule, match_account, match_hsn, rules_for
from app.models import AuditFinding, AuditRun, AuditSetting, Org
from app.zoho.connection import client_for, conn_for

EXPORT = {"overseas", "business_sez"}
COMPOSITION = {"business_registered_composition", "composition"}
INELIGIBLE = {"ineligible_section17", "ineligible_others"}
IGST_GUESS = 18  # the rate used to size IGST where the books carry none (a guess: use the actual rate of the supply)
ARN = re.compile(r"\bAD\s*\d{2}\s*[0-9A-Z]{4}\s*[0-9A-Z]{7}\b")  # LUT ARN: AD, state code, MMYY, 6-digit number, check
LUT_WORD = re.compile(r"\bLUT\b|LETTER OF UNDERTAKING|\bBOND\b")

# (code, sheet/tab title, what it means, columns [(key, label, type)])
CHECKS = [
    ("rule37", "Rule 37 - 180 days",
     "Bills with input tax credit where the vendor was not paid in full within 180 days of the bill date. The credit on the "
     "unpaid part must be reversed (with interest) and can be claimed again once paid. Reverse-charge bills are left out.",
     [("doc_no", "Bill no.", "text"), ("doc_date", "Bill date", "date"), ("party", "Vendor", "text"), ("gstin", "GSTIN", "text"),
      ("day180", "180 days ended", "date"), ("falls_in", "Reversal falls in FY", "text"), ("total", "Bill value", "money"),
      ("paid_by_180", "Paid within 180 days", "money"),
      ("unpaid_at_180", "Unpaid at 180 days", "money"), ("itc", "ITC on the bill", "money"), ("itc_reverse", "ITC to reverse", "money"),
      ("paid_after", "Paid after 180 days", "money"), ("last_paid", "Last paid on", "date"), ("balance", "Balance now", "money"),
      ("status", "Status", "text")]),
    ("rcm_import", "Import of services - RCM",
     "Bills and expenses from overseas vendors (GST treatment Overseas, or billed in a foreign currency) for services, where "
     "reverse charge is not applied. IGST is payable by you under reverse charge.",
     [("doc_type", "Type", "text"), ("doc_no", "Number", "text"), ("doc_date", "Date", "date"), ("party", "Vendor", "text"),
      ("treatment", "GST treatment", "text"), ("currency", "Currency", "text"), ("sac", "SAC", "text"), ("item", "Service", "text"),
      ("account", "Account", "text"), ("taxable", "Value in rupees", "money"), ("igst", f"IGST at {IGST_GUESS}% (estimate)", "money"),
      ("problem", "Problem", "text")]),
    ("lut", "Export without LUT",
     "Invoices to overseas or SEZ customers with no IGST charged (zero-rated under LUT), where the LUT number is missing from the "
     "invoice, is not the LUT for that financial year, or no LUT is recorded for the year.",
     [("doc_no", "Invoice no.", "text"), ("doc_date", "Date", "date"), ("party", "Customer", "text"), ("treatment", "GST treatment", "text"),
      ("currency", "Currency", "text"), ("value", "Value in rupees", "money"), ("fy", "Financial year", "text"),
      ("lut_found", "LUT on the invoice", "text"), ("lut_expected", "LUT for the year", "text"), ("problem", "Problem", "text")]),
    ("blocked", "Blocked & restricted ITC",
     "Bill and expense lines where input tax credit was taken, but the HSN/SAC or the expense account falls under Section 17(5) "
     "(blocked) or needs a look (restricted). Also credit on composition vendors' bills and bills entered after the Section 16(4) limit.",
     [("level", "Blocked or restricted", "text"), ("category", "Category", "text"), ("section", "Section", "text"),
      ("doc_type", "Type", "text"), ("doc_no", "Number", "text"), ("doc_date", "Date", "date"), ("party", "Vendor", "text"),
      ("gstin", "GSTIN", "text"), ("item", "Item", "text"), ("hsn", "HSN/SAC", "text"), ("account", "Account", "text"),
      ("taxable", "Taxable value", "money"), ("itc", "ITC taken", "money"), ("matched_by", "Found by", "text"), ("note", "Note", "text")]),
    ("nil_exempt", "Nil rated & exempt",
     "Sales invoice lines with no GST: nil rated, exempt, non-GST, zero-rated exports, and lines with no tax and no reason given. "
     "Exempt and nil-rated turnover also needs common credit reversed under Rules 42 and 43.",
     [("category", "Category", "text"), ("doc_no", "Invoice no.", "text"), ("doc_date", "Date", "date"), ("party", "Customer", "text"),
      ("gstin", "GSTIN", "text"), ("treatment", "GST treatment", "text"), ("item", "Item", "text"), ("hsn", "HSN/SAC", "text"),
      ("taxable", "Value", "money"), ("reason", "Reason in Zoho", "text")]),
    ("r96a", "Rule 96A - export receipts",
     "Export invoices under LUT where payment was not received within one year of the invoice date (or the longer period the RBI "
     "allows). IGST becomes payable with interest on the amount not received in time.",
     [("doc_no", "Invoice no.", "text"), ("doc_date", "Date", "date"), ("party", "Customer", "text"), ("currency", "Currency", "text"),
      ("value", "Value in rupees", "money"), ("due", "One year ended", "date"), ("received_in_time", "Received within a year", "money"),
      ("unpaid_at_due", "Not received in time", "money"), ("received_late", "Received after a year", "money"),
      ("last_received", "Last received on", "date"), ("days_late", "Days late", "int"), ("balance", "Balance now", "money"),
      ("igst", f"IGST at {IGST_GUESS}% (estimate)", "money"), ("status", "Status", "text")]),
]
CHECK_CODES = [c[0] for c in CHECKS]


def fy_of(s: str) -> str:
    d = date.fromisoformat(s)
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def _in(s: str | None, lo: date, hi: date) -> bool:
    return bool(s) and lo.isoformat() <= s <= hi.isoformat()


def _upto(rows: list[dict], s: str) -> float:
    return sum(p["amount"] for p in rows if p["date"] <= s)


def _f(check, doc, data, key_extra="", amount=None, tax=None, level=None) -> dict:
    return {"check": check, "key": f"{doc['kind']}:{doc['id']}{key_extra}", "level": level, "doc_kind": doc["kind"],
            "zoho_id": doc["id"], "doc_no": doc["number"], "doc_date": doc["date"], "party": doc["party"][:200],
            "amount": r2(amount or 0), "tax": r2(tax or 0), "data": data}


def _gap(doc: dict, what: str) -> bool:
    """True when the document came from an uploaded register that doesn't carry `what` (see app.audit.registers)."""
    return what in (doc.get("gaps") or ())


def _paid(doc: dict) -> tuple[list[dict], list[dict]]:
    """Payments and credits; for a register without payment dates, what was paid counts as paid on the document's date."""
    if not _gap(doc, "payments"):
        return doc["payments"], doc["credits"]
    paid = doc["total"] - doc["balance"]
    return ([{"date": doc["date"], "amount": r2(paid)}] if paid > 0.5 else []), []


def _itc_line(ln: dict) -> float:
    """The credit a bill/expense line carries, if it was taken."""
    if ln["itc"] in INELIGIBLE:
        return 0.0
    return ln["rcm_tax"] if ln["rcm"] else ln["tax"]


def fy_of(iso: str) -> str:
    """The financial year a date falls in, as 2025-26."""
    y, m = int(iso[:4]), int(iso[5:7])
    y = y if m >= 4 else y - 1
    return f"{y}-{str(y + 1)[2:]}"


# ---- the checks --------------------------------------------------------------------------------
def rule37(bills: list[dict], frm: date, as_of: date) -> list[dict]:
    out = []
    for b in bills:
        if not b["date"] or b["rcm"] or b["total"] <= 0:
            continue
        d180 = plus(b["date"], 180)
        if d180 > as_of.isoformat() or (d180 < frm.isoformat() and b["balance"] <= 0.5):
            continue
        itc = sum(_itc_line(ln) for ln in b["lines"] if not ln["rcm"])
        if itc <= 0.5:
            continue
        pays, creds = _paid(b)
        paid_by = _upto(pays, d180) + _upto(creds, d180)
        unpaid = b["total"] - paid_by
        if unpaid <= 1:
            continue
        after = [p for p in pays if d180 < p["date"] <= as_of.isoformat()]
        paid_after = sum(p["amount"] for p in after)
        if b["balance"] <= 0.5 and paid_after >= unpaid - 1:
            status = f"Paid late on {after[-1]['date'] if after else '?'}: reverse, then claim again"
        elif paid_after > 0:
            status = "Part paid after 180 days"
        else:
            status = "Not paid" if paid_by <= 0 else "Part paid within 180 days"
        if _gap(b, "payments"):
            status = ("Not paid" if paid_by <= 0 else "Part paid") + " as per the register's balance (no payment dates)"
        rev = itc * unpaid / b["total"]
        out.append(_f("rule37", b, {
            "doc_no": b["number"], "doc_date": b["date"], "party": b["party"], "gstin": b["gstin"], "day180": d180, "falls_in": fy_of(d180), "total": b["total"],
            "paid_by_180": r2(paid_by), "unpaid_at_180": r2(unpaid), "itc": r2(itc), "itc_reverse": r2(rev), "paid_after": r2(paid_after),
            "last_paid": after[-1]["date"] if after else None, "balance": b["balance"], "status": status}, amount=unpaid, tax=rev))
    return out


def _overseas(doc: dict, contacts: dict) -> bool:
    c = contacts.get(doc["party_id"]) or {}
    t = doc["treatment"] or c.get("treatment") or ""
    return t == "overseas" or (doc["currency"] not in ("", "INR") and t in ("", "overseas"))


def _service(ln: dict) -> bool:
    return ln["hsn"].startswith("99") or ln["type"] == "service" or (not ln["hsn"] and ln["type"] != "goods")


def rcm_import(docs: list[dict], vendors: dict, frm: date, to: date) -> list[dict]:
    out = []
    for d in docs:
        if not _in(d["date"], frm, to) or d["rcm"] or not _overseas(d, vendors):
            continue
        lines = [ln for ln in d["lines"] if _service(ln) and not ln["rcm"] and abs(ln["tax"]) < 0.005 and ln["taxable"]]
        unsure = _gap(d, "hsn")  # a register without HSN/SAC can't tell an import of goods from services
        if not lines:
            continue
        taxable = sum(ln["taxable"] for ln in lines)
        out.append(_f("rcm_import", d, {
            "doc_type": d["kind"].title(), "doc_no": d["number"], "doc_date": d["date"], "party": d["party"],
            "treatment": d["treatment"] or (vendors.get(d["party_id"]) or {}).get("treatment", ""), "currency": d["currency"],
            "sac": ", ".join(sorted({ln["hsn"] for ln in lines if ln["hsn"]})), "item": "; ".join(ln["name"] for ln in lines)[:300],
            "account": ", ".join(sorted({ln["account"] for ln in lines if ln["account"]})), "taxable": r2(taxable),
            "igst": r2(taxable * IGST_GUESS / 100),
            "problem": "Check: goods or services? The register has no HSN/SAC. If services, reverse charge was not applied"
            if unsure else "Reverse charge not applied"}, amount=taxable, tax=taxable * IGST_GUESS / 100))
    return out


def _export_zero(inv: dict, customers: dict) -> bool:
    c = customers.get(inv["party_id"]) or {}
    t = inv["treatment"] or c.get("treatment") or ""
    export = t in EXPORT or (not t and inv["currency"] not in ("", "INR"))
    return export and inv["tax_total"] <= 0.5 and all(abs(ln["tax"]) < 0.005 for ln in inv["lines"])


def lut(invoices: list[dict], customers: dict, settings: AuditSetting | None, frm: date, to: date) -> list[dict]:
    luts = {str(x.get("fy")): x for x in (settings.luts or [])} if settings else {}
    on_template = bool(settings and settings.lut_on_template)
    out = []
    for inv in invoices:
        if not _in(inv["date"], frm, to) or not _export_zero(inv, customers):
            continue
        fy = fy_of(inv["date"])
        rec = luts.get(fy) or {}
        expected = re.sub(r"\s", "", str(rec.get("lut") or "")).upper()
        text = (inv["text"] or "").upper()
        found = sorted({re.sub(r"\s", "", m) for m in ARN.findall(text)})
        problem = None
        if not expected:
            problem = f"No LUT recorded in the app for FY {fy}"
        elif rec.get("filed_on") and inv["date"] < str(rec["filed_on"]):
            problem = f"Invoice dated before the LUT was filed on {rec['filed_on']}"
        elif on_template or _gap(inv, "notes"):
            problem = None  # the template prints the year's LUT, or the register can't show what the invoice says
        elif not found:
            problem = "Invoice mentions an LUT but no ARN number" if LUT_WORD.search(text) else "No LUT number on the invoice"
        elif expected not in found:
            problem = f"LUT on the invoice is not the LUT for FY {fy}"
        if problem:
            t = inv["treatment"] or (customers.get(inv["party_id"]) or {}).get("treatment", "")
            out.append(_f("lut", inv, {
                "doc_no": inv["number"], "doc_date": inv["date"], "party": inv["party"], "treatment": t, "currency": inv["currency"],
                "value": inv["total"], "fy": fy, "lut_found": ", ".join(found), "lut_expected": expected, "problem": problem}, amount=inv["total"]))
    return out


def _deadline_16_4(s: str) -> str:
    y = int(fy_of(s)[:4]) + 1
    return f"{y}-11-30"


def blocked(docs: list[dict], vendors: dict, rules: list[Rule], frm: date, to: date) -> list[dict]:
    out = []
    for d in docs:
        if not _in(d["date"], frm, to):
            continue
        base = {"doc_type": d["kind"].title(), "doc_no": d["number"], "doc_date": d["date"], "party": d["party"], "gstin": d["gstin"]}
        t = d["treatment"] or (vendors.get(d["party_id"]) or {}).get("treatment", "")
        taken = [(i, ln, _itc_line(ln)) for i, ln in enumerate(d["lines"])]
        taken = [x for x in taken if x[2] > 0.5]
        if not taken:
            continue
        for i, ln, itc in taken:
            r = match_hsn(rules, ln["hsn"])
            by = f"HSN/SAC {ln['hsn']}" if r else None
            if not r:
                r = match_account(rules, ln["account"])
                by = f"Account “{ln['account']}”" if r else None
            if not r and t in COMPOSITION:
                r, by = Rule("composition", "", "", "Tax charged by a composition vendor", "blocked", "17(5)(e)",
                             "A composition vendor can't charge GST; no credit is available."), "Vendor's GST treatment"
            if r:
                out.append(_f("blocked", d, {**base, "level": r.level.title(), "category": r.category, "section": r.section,
                                             "item": ln["name"], "hsn": ln["hsn"], "account": ln["account"], "taxable": ln["taxable"],
                                             "itc": r2(itc), "matched_by": by, "note": r.note, "rule": r.code},
                              key_extra=f":{i}", amount=ln["taxable"], tax=itc, level=r.level))
        limit = _deadline_16_4(d["date"])
        if d["created"] and d["created"] > limit:
            itc = sum(x[2] for x in taken)
            out.append(_f("blocked", d, {**base, "level": "Restricted", "category": "Credit after the time limit", "section": "16(4)",
                                         "item": "", "hsn": "", "account": "", "taxable": r2(sum(x[1]["taxable"] for x in taken)),
                                         "itc": r2(itc), "matched_by": f"Entered in Zoho on {d['created']}",
                                         "note": f"Credit for FY {fy_of(d['date'])} had to be claimed by {limit}.", "rule": "16(4)"},
                          key_extra=":t", amount=sum(x[1]["taxable"] for x in taken), tax=itc, level="restricted"))
    return out


def _nil_kind(ln: dict) -> str:
    t = f"{ln['exemption']} {ln['tax_name']}".lower().replace("-", " ").replace("_", " ")
    if "non gst" in t or "nongst" in t or "out of scope" in t or "non taxable" in t:
        return "Non-GST"
    if "nil" in t:
        return "Nil rated"
    if "exempt" in t:
        return "Exempt"
    if ln["tax_id"] and ln["tax_pct"] == 0:
        return "Nil rated"
    return "No tax and no reason given"


def nil_exempt(invoices: list[dict], customers: dict, frm: date, to: date) -> tuple[list[dict], dict]:
    out, totals = [], {"taxable": 0.0, "exempt": 0.0}
    for inv in invoices:
        if not _in(inv["date"], frm, to) or inv["rcm"]:
            continue
        export = _export_zero(inv, customers)
        t = inv["treatment"] or (customers.get(inv["party_id"]) or {}).get("treatment", "")
        for i, ln in enumerate(inv["lines"]):
            totals["taxable"] += ln["taxable"]
            if abs(ln["tax"]) >= 0.005 or not ln["taxable"]:
                continue
            kind = "Zero rated (export/SEZ)" if export else _nil_kind(ln)
            if kind in ("Nil rated", "Exempt", "Non-GST"):
                totals["exempt"] += ln["taxable"]
            out.append(_f("nil_exempt", inv, {
                "category": kind, "doc_no": inv["number"], "doc_date": inv["date"], "party": inv["party"], "gstin": inv["gstin"],
                "treatment": t, "item": ln["name"], "hsn": ln["hsn"], "taxable": ln["taxable"], "reason": ln["exemption"] or ln["tax_name"]},
                key_extra=f":{i}", amount=ln["taxable"]))
    order = {"Nil rated": 0, "Exempt": 1, "Non-GST": 2, "No tax and no reason given": 3, "Zero rated (export/SEZ)": 4}
    out.sort(key=lambda f: (order.get(f["data"]["category"], 9), f["doc_date"] or "", f["doc_no"] or ""))
    return out, {k: r2(v) for k, v in totals.items()}


def r96a(invoices: list[dict], customers: dict, frm: date, as_of: date) -> list[dict]:
    out = []
    for inv in invoices:
        if not inv["date"] or inv["total"] <= 0 or not _export_zero(inv, customers):
            continue
        due = plus(inv["date"], 365)
        if due > as_of.isoformat() or (due < frm.isoformat() and inv["balance"] <= 0.5):
            continue
        pays, creds = _paid(inv)
        in_time = _upto(pays, due) + _upto(creds, due)
        unpaid = inv["total"] - in_time
        if unpaid <= 1:
            continue
        late = [p for p in pays if due < p["date"] <= as_of.isoformat()]
        got_late = sum(p["amount"] for p in late)
        settled = inv["balance"] <= 0.5 and got_late >= unpaid - 1
        end = late[-1]["date"] if settled and late else as_of.isoformat()
        days = (date.fromisoformat(end) - date.fromisoformat(due)).days
        status = f"Received late on {late[-1]['date']}" if settled and late else ("Part received late" if got_late else "Not received")
        if _gap(inv, "payments"):
            status += " as per the register's balance (no receipt dates)"
        out.append(_f("r96a", inv, {
            "doc_no": inv["number"], "doc_date": inv["date"], "party": inv["party"], "currency": inv["currency"], "value": inv["total"],
            "due": due, "received_in_time": r2(in_time), "unpaid_at_due": r2(unpaid), "received_late": r2(got_late),
            "last_received": late[-1]["date"] if late else None, "days_late": days, "balance": inv["balance"],
            "igst": r2(unpaid * IGST_GUESS / 100), "status": status}, amount=unpaid, tax=unpaid * IGST_GUESS / 100))
    return out


# ---- a run ----------------------------------------------------------------------------------
def books_url(db: Session, org_id: int) -> str | None:
    """Zoho Books' web address for the org, to open a document there."""
    conn = conn_for(db, org_id)
    if not conn:
        return None
    from app.zoho.connection import login_of

    login = login_of(db, conn)
    api = (login.api_domain if login else "") or "https://www.zohoapis.in"
    host = api.replace("https://www.zohoapis.", "https://books.zoho.")
    return f"{host}/app/{conn.zoho_org_id}#"


def uploaded(run) -> bool:
    """Whether the run reads the books from uploaded files (Audit › GST › Books files) instead of Zoho."""
    return (run.stats or {}).get("source") == "upload"


def upload_books(db: Session, run: AuditRun, progress) -> tuple[dict, object]:
    from app.audit import registers as reg

    progress(5, "Reading the uploaded books files")
    files = reg.stored(db, run.org_id)
    b = reg.assemble(files)
    frm, to = run.period_from, run.period_to
    notes = reg.coverage_notes(files, {"invoice": (frm, to), "bill": (frm - timedelta(days=180), to)})
    books = {"bills": b["bill"], "expenses": b["expense"], "invoices": b["invoice"], "vendors": b["vendors"], "customers": b["customers"],
             "listed": {"bills": len(b["bill"]), "expenses": len(b["expense"]), "invoices": len(b["invoice"])},
             "upload": {"files": len(files), "gaps": [reg.GAP_NOTES[g] for g in b["gaps"] if g in reg.GAP_NOTES], "coverage": notes}}
    return books, reg.Offline()


def read_books(db: Session, run: AuditRun, progress) -> tuple[dict, Reader]:
    if uploaded(run):
        return upload_books(db, run, progress)
    org = db.get(Org, run.org_id)
    z = client_for(db, org.id)
    rd = Reader(db, org, z, progress=progress)
    progress(2, "Reading vendors and customers from Zoho")
    vendors, customers = rd.contacts("vendor"), rd.contacts("customer")
    frm, to, as_of = run.period_from, run.period_to, run.as_of
    progress(4, "Listing bills, expenses and invoices in Zoho")
    brows = rd.listing("bill", frm - timedelta(days=180 + 365), to)
    erows = rd.listing("expense", frm, to)
    irows = rd.listing("invoice", frm - timedelta(days=365 * 2), to)

    def bill_needed(r) -> bool:
        s = day(r.get("date"))
        if not s:
            return False
        if _in(s, frm, to):
            return True
        d180 = plus(s, 180)
        bal = num(r.get("balance"))
        return d180 <= as_of.isoformat() and (d180 >= frm.isoformat() or bal > 0.5)

    def inv_needed(r) -> bool:
        s = day(r.get("date"))
        if not s:
            return False
        if _in(s, frm, to):
            return True
        c = customers.get(str(r.get("customer_id"))) or {}
        export = c.get("treatment") in EXPORT or str(r.get("currency_code") or "INR").upper() != "INR"
        due = plus(s, 365)
        return export and due <= as_of.isoformat() and (due >= frm.isoformat() or num(r.get("balance")) > 0.5)

    bills = rd.docs("bill", [r for r in brows if bill_needed(r)], "bills", 6, 45)
    expenses = rd.docs("expense", erows, "expenses", 45, 60)
    invoices = rd.docs("invoice", [r for r in irows if inv_needed(r)], "invoices", 60, 90)
    for d in bills + expenses:
        d["treatment"] = d["treatment"] or (vendors.get(d["party_id"]) or {}).get("treatment", "")
        d["gstin"] = d["gstin"] or (vendors.get(d["party_id"]) or {}).get("gstin", "")
    for d in invoices:
        d["treatment"] = d["treatment"] or (customers.get(d["party_id"]) or {}).get("treatment", "")
        d["gstin"] = d["gstin"] or (customers.get(d["party_id"]) or {}).get("gstin", "")
    return {"bills": bills, "expenses": expenses, "invoices": invoices, "vendors": vendors, "customers": customers,
            "listed": {"bills": len(brows), "expenses": len(erows), "invoices": len(irows)}}, rd


def check_all(db: Session, run: AuditRun, books: dict) -> tuple[list[dict], dict]:
    frm, to, as_of = run.period_from, run.period_to, run.as_of
    settings = db.scalar(select(AuditSetting).where(AuditSetting.org_id == run.org_id))
    rules = rules_for(db, run.firm_id)
    purchases = books["bills"] + books["expenses"]
    nil, turnover = nil_exempt(books["invoices"], books["customers"], frm, to)
    found = (rule37(books["bills"], frm, as_of) + rcm_import(purchases, books["vendors"], frm, to)
             + lut(books["invoices"], books["customers"], settings, frm, to) + blocked(purchases, books["vendors"], rules, frm, to)
             + nil + r96a(books["invoices"], books["customers"], frm, as_of))
    share = turnover["exempt"] / turnover["taxable"] * 100 if turnover["taxable"] else 0
    return found, {"turnover": turnover["taxable"], "exempt_turnover": turnover["exempt"], "exempt_share": round(share, 2)}


def run_reg(db: Session, run) -> str:
    """The GSTIN a run of the checks is for ("*" = all registrations); runs made before registrations: the main GSTIN."""
    from app.audit import regs

    g = ((run.stats or {}).get("gstin") or "").upper()
    return g or regs.main_gstin(db, db.get(Org, run.org_id))


def _split_books(db: Session, run, books: dict) -> dict:
    from app.audit import regs

    g = run_reg(db, run)
    part, notes = regs.split(db, db.get(Org, run.org_id), {k: books[k] for k in ("bills", "expenses", "invoices")}, g)
    return {**books, **part, "reg_notes": notes}


def save_findings(db: Session, run: AuditRun, found: list[dict], same) -> int:
    """Keep a run's exceptions. Ticks, remarks and treatments come over from the last finished run of the area that `same` accepts;
    returns how many exceptions had one."""
    prev = next((r for r in db.scalars(select(AuditRun).where(AuditRun.org_id == run.org_id, AuditRun.area == run.area, AuditRun.id != run.id,
                                                              AuditRun.status.in_(("ready", "partial"))).order_by(AuditRun.id.desc())) if same(r)), None)
    carry = {}
    if prev:
        for f in db.scalars(select(AuditFinding).where(AuditFinding.run_id == prev.id)):
            if f.reviewed or f.remark or (f.data or {}).get("treat"):
                carry[(f.check, f.key)] = f
    for f in found:
        old = carry.get((f["check"], f["key"]))
        db.add(AuditFinding(firm_id=run.firm_id, client_id=run.client_id, run_id=run.id, check=f["check"], key=f["key"][:160],
                            level=f["level"], doc_kind=f["doc_kind"], zoho_id=f["zoho_id"], doc_no=(f["doc_no"] or "")[:80] or None,
                            doc_date=date.fromisoformat(f["doc_date"]) if f["doc_date"] else None, party=f["party"] or None,
                            amount=f["amount"], tax=f["tax"],
                            data={**f["data"], **({"treat": old.data["treat"]} if old and (old.data or {}).get("treat") else {})},
                            reviewed=bool(old and old.reviewed), remark=old.remark if old else None,
                            reviewed_by=old.reviewed_by if old else None, reviewed_at=old.reviewed_at if old else None))
    return sum(1 for f in found if (f["check"], f["key"]) in carry)


def run_gst(db: Session, run: AuditRun, progress) -> dict:
    books, rd = read_books(db, run, progress)
    books = _split_books(db, run, books)
    progress(92, "Running the GST checks")
    found, rule42 = check_all(db, run, books)
    mine = run_reg(db, run)
    carried = save_findings(db, run, found, lambda r: run_reg(db, r) == mine)
    checks = {c: {"count": 0, "amount": 0.0, "tax": 0.0} for c in CHECK_CODES}
    for f in found:
        k = checks[f["check"]]
        k["count"] += 1
        k["amount"] = r2(k["amount"] + f["amount"])
        k["tax"] = r2(k["tax"] + f["tax"])
    stats = {"checks": checks, "rule42": rule42, "listed": books["listed"],
             "docs": {"bills": len(books["bills"]), "expenses": len(books["expenses"]), "invoices": len(books["invoices"])},
             "read": rd.read, "cached": rd.cached, "pending": rd.pending, "zoho_calls": rd.z.calls, "stopped": rd.stopped,
             "carried": carried,
             "zoho_url": None if uploaded(run) else books_url(db, run.org_id),
             "source": "upload" if uploaded(run) else "zoho", **({"upload": books["upload"]} if "upload" in books else {}),
             "gstin": mine, "reg_notes": books.get("reg_notes") or [],
             "finished_at": datetime.now(timezone.utc).isoformat()}
    run.stats = stats
    run.status = "partial" if rd.stopped and rd.pending else "ready"
    return stats
