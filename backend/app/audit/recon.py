"""GST returns vs books for a financial year: month-wise tables, invoice and supplier detail, and the annual ITC statement.

Returns are matched by return period; the books (read from Zoho, see app.audit.fetch) by document date.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import gst
from app.audit.fetch import PURCHASE, Reader, r2
from app.audit.itc_rules import rules_for
from app.bills.service import norm_no
from app.export.zoho_bills import STATES
from app.models import Client, Org, ReturnFile, ReturnReco
from app.zoho.client import ZohoError
from app.zoho.connection import client_for

log = logging.getLogger(__name__)
TAX = ("igst", "cgst", "sgst", "cess")
ALL = ("taxable",) + TAX
MON = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"]


def fy_months(fy: str) -> list[str]:
    y = int(fy[:4])
    return [f"{y + (1 if i >= 9 else 0)}-{(i + 3) % 12 + 1:02d}" for i in range(12)]


def fy_of_period(p: str) -> str:
    y, m = int(p[:4]), int(p[5:7])
    s = y if m >= 4 else y - 1
    return f"{s}-{str(s + 1)[2:]}"


def label(p: str) -> str:
    return f"{MON[(int(p[5:7]) - 4) % 12]}-{p[2:4]}"


def zero() -> dict:
    return {k: 0.0 for k in ALL}


def acc(t: dict, add: dict, sign: int = 1) -> None:
    for k in ALL:
        t[k] = r2(t.get(k, 0.0) + sign * float(add.get(k) or 0))


def plus(*rows) -> dict:
    out = zero()
    for r in rows:
        if r:
            acc(out, r)
    return out


def tax_of(r: dict | None) -> float:
    return r2(sum(float((r or {}).get(k) or 0) for k in TAX))


# ---- the returns ---------------------------------------------------------------------------------
def files_by_month(db: Session, org_id: int, periods: list[str], gstin: str | None = None) -> dict[tuple[str, str], ReturnFile]:
    """The latest file of each kind for each month, for one GSTIN (a file that states no GSTIN counts as the main one's).
    gstin "*" adds every registration's latest files together; None reads all files as one (before registrations)."""
    from app.audit import regs

    org = db.get(Org, org_id)
    main = regs.main_gstin(db, org) if org else ""
    per: dict = {}
    q = select(ReturnFile).where(ReturnFile.org_id == org_id, ReturnFile.period.in_(periods)).order_by(ReturnFile.id)
    for f in db.scalars(q):
        g = regs.clean(f.gstin) or main
        if gstin not in (None, regs.ALL) and g != gstin:
            continue
        per[(f.kind, f.period, g if gstin is not None else "")] = f
    by_g: dict = defaultdict(dict)
    for (kind, period, g), f in per.items():
        by_g[g][(kind, period)] = f
    for files in by_g.values():
        for p in periods:
            a = files.get(("GSTR1A", p))
            if a is None:
                continue
            r1 = files.get(("GSTR1", p))
            if r1 is not None and (r1.data or {}).get("with_1a"):
                continue  # the consolidated GSTR-1 + GSTR-1A summary already holds the 1A
            files[("GSTR1", p)] = _with_1a(r1, a)
    if len(by_g) <= 1:
        return next(iter(by_g.values()), {})
    out: dict = {}
    for files in by_g.values():  # every registration added together
        for k, f in files.items():
            out[k] = _combine(out[k], f) if k in out else f
    return out


def _combine(a, b) -> "_Merged":
    """Two registrations' files of the same return and month as one."""
    tabs: dict = {}
    for f in (a, b):
        for k, v in ((f.data or {}).get("tables") or {}).items():
            if isinstance(v, dict) and set(v) <= set(ALL):
                acc(tabs.setdefault(k, zero()), v)
            else:
                tabs.setdefault(k, v)
    docs = [*((a.data or {}).get("docs") or []), *((b.data or {}).get("docs") or [])]
    return _Merged(a.kind, a.period, "*", a.source if a.source == b.source else "mixed", f"{a.filename} + {b.filename}",
                   {"tables": tabs, "docs": docs})


class _Merged:
    """A month's GSTR-1 with its GSTR-1A added: read like a ReturnFile."""

    def __init__(self, kind, period, gstin, source, filename, data):
        self.kind, self.period, self.gstin, self.source, self.filename, self.data = kind, period, gstin, source, filename, data


def _with_1a(r1: ReturnFile | None, a: ReturnFile) -> _Merged:
    tabs: dict = {}
    for f in (r1, a):
        for k, v in ((f.data or {}).get("tables") or {}).items() if f is not None else ():
            if isinstance(v, dict) and set(v) <= set(ALL):
                acc(tabs.setdefault(k, zero()), v)
            else:
                tabs.setdefault(k, v)
    docs = [*(((r1.data or {}).get("docs") or []) if r1 is not None else []), *((a.data or {}).get("docs") or [])]
    src = "pdf" if "pdf" in (a.source, r1.source if r1 is not None else "") else a.source
    name = f"{r1.filename} + {a.filename}" if r1 is not None else a.filename
    return _Merged("GSTR1", a.period, (r1.gstin if r1 is not None else None) or a.gstin, src, name, {"tables": tabs, "docs": docs})


def _t(f: ReturnFile | None, *keys) -> dict | None:
    if f is None:
        return None
    tabs = (f.data or {}).get("tables") or {}
    return plus(*(tabs.get(k) for k in keys))


def inward(files: dict, p: str) -> tuple[ReturnFile | None, str | None]:
    """The 2B for the month if uploaded, else the 2A."""
    f = files.get(("GSTR2B", p)) or files.get(("GSTR2A", p))
    return f, (f.kind if f else None)


# ---- the books ----------------------------------------------------------------------------------
def _split(doc: dict, ln: dict, amount: float, own: str | None) -> dict:
    """A line's tax over IGST / CGST / SGST: Zoho's own split of the document when it gives one, else the tax name and place."""
    out = {"igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}
    h = doc.get("heads")
    base = sum((h or {}).get(k, 0) for k in ("igst", "cgst", "sgst"))
    if h and base > 0:
        for k in ("igst", "cgst", "sgst"):
            out[k] = r2(amount * h[k] / base)
        return out
    name = (ln.get("tax_name") or "").lower()
    pos = str(doc.get("pos") or "").upper()[:2]
    inter = "igst" in name or (doc["kind"] in ("invoice", "creditnote") and pos and own and pos != own) or doc.get("currency", "INR") != "INR"
    if inter:
        out["igst"] = r2(amount)
    else:
        out["cgst"] = out["sgst"] = r2(amount / 2)
    return out


def _row(taxable: float, heads: dict) -> dict:
    return {"taxable": r2(taxable), **{k: heads.get(k, 0.0) for k in TAX}}


def outward_books(invoices: list[dict], notes: list[dict], customers: dict, own: str | None) -> dict:
    """month -> bucket -> amounts. Buckets: b2b, b2c, exp, sez, b2b_rcm, nil, exempt, nongst; notes_* for credit notes (negative)."""
    out: dict = defaultdict(lambda: defaultdict(zero))
    for docs, sign, pre in ((invoices, 1, ""), (notes, -1, "notes_")):
        for d in docs:
            if not d["date"]:
                continue
            m = d["date"][:7]
            t = d["treatment"] or (customers.get(d["party_id"]) or {}).get("treatment", "")
            for ln in d["lines"]:
                if not ln["taxable"] and not ln["tax"]:
                    continue
                if t in gst.EXPORT:
                    b = "sez" if t == "business_sez" else "exp"
                elif abs(ln["tax"]) < 0.005 and not d["rcm"]:
                    k = gst._nil_kind(ln)
                    b = {"Non-GST": "nongst", "Exempt": "exempt"}.get(k, "nil")
                elif d["rcm"]:
                    b = "b2b_rcm"
                elif d["gstin"] or t in ("business_gst", "business_sez", "deemed_export", "tax_deductor", "tax_collector"):
                    b = "b2b"
                else:
                    b = "b2c"
                acc(out[m][pre + b], _row(ln["taxable"], _split(d, ln, ln["tax"], own)), sign)
    return out


def hsn_books(docs: list[dict], months: list[str], own: str | None, inward: bool) -> list[dict]:
    """GSTR-9 Tables 17 (outward) and 18 (inward): the books' lines by HSN/SAC and rate, notes and vendor credits less.
    Inward counts only lines that carry tax (or reverse charge)."""
    from app.audit.returns import hsn_merge

    rows = []
    want = set(months)
    for d in docs:
        if not d["date"] or d["date"][:7] not in want:
            continue
        sign = -1 if d["kind"] in ("creditnote", "vendorcredit") else 1
        for ln in d["lines"]:
            tax = (ln.get("rcm_tax") or 0) if ln.get("rcm") else (ln.get("tax") or 0)
            if not ln.get("taxable") or (inward and abs(tax) < 0.005):
                continue
            heads = _split(d, ln, tax, own)
            rows.append({"hsn": ln.get("hsn") or "", "desc": (ln.get("name") or "")[:60], "uqc": (ln.get("unit") or "").upper()[:8],
                         "rate": float(ln.get("tax_pct") or 0), "qty": sign * float(ln.get("qty") or 0), "taxable": sign * ln["taxable"],
                         **{k: sign * heads.get(k, 0.0) for k in TAX}})
    return hsn_merge(rows)


def net_itc(ret) -> dict | None:
    """GSTR-3B net ITC by head: 4A (all rows) less 4B(1) and 4B(2), which is how the portal works out 4C."""
    if ret is None:
        return None
    out = _t(ret, "4A1", "4A2", "4A3", "4A4", "4A5")
    acc(out, _t(ret, "4B1", "4B2"), -1)
    return out


CUSTOMS = re.compile(r"custom", re.I)


def customs_doc(d: dict) -> bool:
    """A bill or expense for duty paid at customs on imported goods (e.g. from "Indian Customs EDI System")."""
    return bool(CUSTOMS.search(d.get("party") or "")) or (
        (d.get("treatment") or "") in ("", "business_none") and not d.get("gstin")
        and any(CUSTOMS.search(ln.get("account") or "") for ln in d["lines"]))


def ledger_itc(ln: dict, head) -> str | None:
    """The head of a line booked straight to an input tax ledger with no tax on it (IGST paid at customs, posted to Input IGST):
    its amount is ITC of that head, not an expense."""
    if abs(ln.get("tax") or 0) > 0.005 or ln.get("rcm") or not head:
        return None
    return head(ln.get("account") or "")


def itc_books(purchases: list[dict], vendors: dict, own: str | None, head=None) -> dict:
    """month -> 3B row (4A1 imports of goods, 4A2 imports of services, 4A3 reverse charge, 4A5 all other) -> eligible ITC.
    head (ledger name -> tax head) finds lines booked straight to an ITC ledger: on a customs bill they are 4A1."""
    out: dict = defaultdict(lambda: defaultdict(zero))
    for d in purchases:
        if not d["date"]:
            continue
        sign = -1 if d["kind"] == "vendorcredit" else 1
        m = d["date"][:7]
        overseas = gst._overseas(d, vendors)
        customs = customs_doc(d)
        for ln in d["lines"]:
            h = ledger_itc(ln, head)
            if h:
                amt = ln.get("taxable") or 0
                acc(out[m]["4A1" if customs or overseas else "4A5"], _row(0.0, {**{k: 0.0 for k in TAX}, h: r2(amt)}), sign)
                continue
            itc = gst._itc_line(ln)
            if itc <= 0.005:
                continue
            row = ("4A2" if gst._service(ln) else "4A1") if overseas else ("4A3" if ln["rcm"] else "4A5")
            heads = _split(d, ln, itc, own) if not overseas else {"igst": r2(itc), "cgst": 0.0, "sgst": 0.0, "cess": 0.0}
            acc(out[m][row], _row(ln["taxable"], heads), sign)
            if ln["rcm"]:  # 3.1(d): inward supplies on reverse charge, tax payable
                acc(out[m]["rcm_inward"], _row(ln["taxable"], heads), sign)
                if not overseas and not d.get("gstin"):  # GSTR-9 6C: reverse charge on supplies from unregistered persons
                    acc(out[m]["rcm_unreg"], _row(ln["taxable"], heads), sign)
    return out


# ---- tables -------------------------------------------------------------------------------------
def table(code, title, about, sides, measures, months, getters, notes=None) -> dict:
    """Months down the side; for each measure, a column per side and the difference (first side less second)."""
    two = len(sides) == 2
    rows = []
    totals = [[None] * (len(sides) + (1 if two else 0)) for _ in measures]
    for p in months:
        vals = [g(p) for g in getters]
        cells = []
        for mi, (mk, _) in enumerate(measures):
            cs = [None if v is None else r2(float(v.get(mk) or 0)) for v in vals]
            if two:
                cs.append(None if None in cs[:2] else r2(cs[0] - cs[1]))
            for ci, c in enumerate(cs):
                if c is not None:
                    totals[mi][ci] = r2((totals[mi][ci] or 0) + c)
            cells.append(cs)
        rows.append({"period": p, "month": label(p), "cells": cells, "note": (notes(p) if notes else "") or ""})
    return {"code": code, "title": title, "about": about, "sides": list(sides) + (["Difference"] if two else []),
            "measures": [{"key": k, "label": lb} for k, lb in measures], "rows": rows, "total": totals}


def reg_of(rec) -> str:
    """The GSTIN a returns-vs-books run is for: "" (the main GSTIN) for runs made before registrations, "*" for all."""
    return ((getattr(rec, "stats", None) or {}).get("gstin") or "").upper()


def recos_for(db: Session, org_id: int, fy: str, gstin: str, statuses=None) -> list:
    """The year's returns-vs-books runs for one registration (gstin as app.audit.regs.pick gives it), newest first."""
    from app.audit import regs

    org = db.get(Org, org_id)
    main = regs.main_gstin(db, org) if org else ""
    q = select(ReturnReco).where(ReturnReco.org_id == org_id, ReturnReco.fy == fy)
    if statuses:
        q = q.where(ReturnReco.status.in_(statuses))
    want = gstin or main
    return [r for r in db.scalars(q.order_by(ReturnReco.id.desc())) if (reg_of(r) or main) == want]


def reconcile(db: Session, rec: ReturnReco, progress) -> dict:
    org = db.get(Org, rec.org_id)
    client = db.get(Client, rec.client_id)
    from app.audit import regs

    sel = reg_of(rec)  # the registration this run is for ("*" = all of them)
    own_gstin = regs.main_gstin(db, org) if sel == regs.ALL else (sel or regs.main_gstin(db, org))
    own = STATES.get(own_gstin[:2]) if own_gstin else None
    months = fy_months(rec.fy)
    start, end = date.fromisoformat(months[0] + "-01"), date.fromisoformat(f"{int(rec.fy[:4]) + 1}-03-31")
    nxt = fy_months(f"{int(rec.fy[:4]) + 1}-{str(int(rec.fy[:4]) + 2)[2:]}")[:8]  # April to November of the next year
    files = files_by_month(db, org.id, months + nxt, sel or own_gstin)
    warnings: list[str] = []
    from app.audit import amend as am

    amend = am.work(db, org.id, sel or own_gstin, files, months + nxt, rec.fy)

    # books
    upload = (rec.stats or {}).get("source") == "upload"
    if upload:
        from app.audit import registers as reg

        progress(5, "Reading the uploaded books files")
        bfiles = reg.stored(db, org.id)
        b = reg.assemble(bfiles)
        vendors, customers = b["vendors"], b["customers"]
        books = {k: b[k] for k in reg.DOC_KINDS}
        rd = reg.Offline()
        warnings += reg.coverage_notes(bfiles, {"invoice": (start, end), "creditnote": (start, end),
                                                "bill": (start - timedelta(days=181), end),  # Rule 37
                                                "expense": (start, end), "vendorcredit": (start, end)})
    else:
        z = client_for(db, org.id)
        rd = Reader(db, org, z, progress=progress)
        progress(3, "Reading customers and vendors from Zoho")
        vendors, customers = rd.contacts("vendor"), rd.contacts("customer")
        books = {}
        spans = [("invoice", "invoices", 5, 35), ("creditnote", "credit notes", 35, 45), ("bill", "bills", 45, 75),
                 ("expense", "expenses", 75, 85), ("vendorcredit", "vendor credits", 85, 90)]
        for kind, name, lo, hi in spans:
            try:
                rows = rd.listing(kind, start, end)
            except ZohoError as e:
                books[kind] = []
                warnings.append(f"Couldn't read {name} from Zoho ({e}). If it says not authorised, sign in to Zoho again in Admin.")
                continue
            books[kind] = rd.docs(kind, rows, name, lo, hi)
        # Rule 37: a bill of the 180 days before the year whose 180 days run out in this year is this year's reversal
        try:
            rows = rd.listing("bill", start - timedelta(days=181), start - timedelta(days=1))
            books["bill_r37"] = rd.docs("bill", rows, "bills of the 6 months before the year (Rule 37)", 90, 91)
        except ZohoError as e:
            books["bill_r37"] = []
            warnings.append(f"Couldn't read the bills of the 6 months before the year from Zoho ({e}), so Rule 37 in the annual "
                            "ITC statement leaves out bills whose 180 days ran out in this year.")
    # the books' ITC ledgers: the books' net ITC is what those ledgers moved by, reversals booked by journal included
    from app.audit import itc_ledgers as il

    ledger, seen = None, []
    lmap = il.get_map(org, "" if sel == regs.ALL else regs.key(db, org, sel or own_gstin))
    head = il.head_fn(lmap)
    usable = sel == regs.ALL or len(regs.registrations(db, org)) <= 1 or lmap is not None
    fallback = "so the books side is the ITC on bills, expenses and vendor credits only"
    if not usable:
        warnings.append("ITC: GSTR-3B vs Books: this company has more than one GSTIN and no ITC ledgers are mapped for this one, "
                        f"{fallback}. Map this GSTIN's ITC ledgers (ITC: GSTR-3B vs Books › ITC ledgers) and run again.")
    elif not upload:
        accts = rd.accounts()
        seen = sorted({str(a.get("account_name") or "") for a in accts or [] if il.taxish(str(a.get("account_name") or ""))})
        lgs = itc_ledgers(accts, head) if accts is not None else []
        if accts is not None and not lgs:
            warnings.append(f"ITC: GSTR-3B vs Books: no ITC ledger was found in Zoho's chart of accounts, {fallback}. Map the ITC "
                            "ledgers (ITC: GSTR-3B vs Books › ITC ledgers) and run again.")
        elif lgs:
            progress(91, "Reading the ITC ledgers from Zoho")
            try:
                rows, why = rd.ledger_entries(None, start, end)  # every ledger: a set-off journal is known by its other lines
            except Exception as e:  # noqa: BLE001 - a ledger read never fails the run: the books side falls back to the documents
                log.exception("ITC ledger read failed")
                rows, why = None, f"{type(e).__name__}: {e}"
            ids = {lg["id"] for lg in lgs}
            if rows is not None and not any(str(x.get("account_id")) in ids for x in rows):
                rows, why = None, "Zoho's Account Transactions report gave no entries on them for the year"
            if rows is None:
                warnings.append(f"ITC: GSTR-3B vs Books: the ITC ledgers couldn't be read ({why}), {fallback}. Run again to read them.")
            else:
                by_id = {lg["id"]: lg["head"] for lg in lgs}
                ent = zoho_entries(rows, lambda n: None)
                for e, x in zip(ent, rows):
                    e["head"] = by_id.get(str(x.get("account_id")))
                kept, setoff = il.split_setoff(ent, il.setoff_fn(lmap))
                move, other, entries = ledger_by_month(kept, start, end)
                ledger = {"ledgers": [lg["name"] for lg in lgs], "move": move, "other": other, "entries": entries,
                          "setoff": [e for e in setoff if start.isoformat() <= e["date"] <= end.isoformat()]}
    else:
        got = reg.ledger_entries(bfiles)
        if got is not None:
            seen = sorted({e["ledger"] for e in got})
            mine, setoff = il.split_setoff([{**e, "head": head(e["ledger"])} for e in got], il.setoff_fn(lmap))
            if mine or setoff:
                move, other, entries = ledger_by_month(mine, start, end)
                ledger = {"ledgers": sorted({e["ledger"] for e in mine + setoff}), "move": move, "other": other, "entries": entries,
                          "setoff": [e for e in setoff if start.isoformat() <= e["date"] <= end.isoformat()]}
                warnings += reg.coverage_notes(bfiles, {reg.LEDGER: (start, end)})
            else:
                warnings.append(f"ITC: GSTR-3B vs Books: none of the ledgers in the uploaded ITC ledger files counts as an ITC ledger, "
                                f"{fallback}. Map them (ITC: GSTR-3B vs Books › ITC ledgers) and run again.")
    loose = il.unmapped(seen, head) if usable else []
    if loose and (ledger or lmap):
        warnings.append(f"ITC: GSTR-3B vs Books: {len(loose)} ledger(s) look like ITC but aren't counted: {', '.join(loose[:6])}"
                        f"{' …' if len(loose) > 6 else ''}. Map them under ITC ledgers if they should be.")
    books, notes = regs.split(db, org, books, sel or own_gstin)
    warnings += notes
    for k in books:
        contacts = vendors if k in PURCHASE or k == "bill_r37" else customers
        for d in books[k]:
            c = contacts.get(d["party_id"]) or {}
            d["treatment"] = d["treatment"] or c.get("treatment", "")
            d["gstin"] = d["gstin"] or c.get("gstin", "")
    progress(92, "Working out the reconciliation")
    out = outward_books(books["invoice"], books["creditnote"], customers, own)
    itc = itc_books(books["bill"] + books["expense"] + books["vendorcredit"], vendors, own, head)

    def ob(p, *keys, notes=True):
        rows = [out[p].get(k) for k in keys] + ([out[p].get("notes_" + k) for k in keys] if notes else [])
        return plus(*rows)

    def r1(p, *keys):
        return _t(files.get(("GSTR1", p)), *keys)

    def b3(p, *keys):
        return _t(files.get(("GSTR3B", p)), *keys)

    def miss(*kinds):
        def n(p):
            gone = [k.replace("GSTR", "GSTR-") for k in kinds if (k, p) not in files and not (k == "GSTR2A" and ("GSTR2B", p) in files)]
            return f"{', '.join(gone)} not uploaded" if gone else ""
        return n

    def books_gross(p):
        return plus(*(itc[p].get(k) for k in ("4A1", "4A2", "4A3", "4A5")))

    def books_net(p):
        """The books' net ITC: what the ITC ledgers moved by in the month; without them, the ITC on the month's documents."""
        return plus(ledger["move"].get(p)) if ledger else books_gross(p)

    if ledger:
        books_about = ("the books' net ITC: what the ITC ledgers (" + ", ".join(ledger["ledgers"]) + ") moved by in "
                       "the month, debits less credits, so reversals booked in the books (Rule 37, Rules 42/43 or any other) are in it "
                       "and nothing is worked out by the app.")
    else:
        books_about = ("the ITC on bills, expenses and vendor credits by bill date. " + ("Uploaded books files carry no journals, so "
                       "reversals booked by journal are not in it: upload the ITC ledgers' account transactions under Books files to compare with "
                       "the ledger." if upload else "The ITC ledgers couldn't be used (see the notes)."))

    R1_TAXABLE = ("b2b", "sez", "b2b_rcm", "b2cl", "b2cs", "exp", "notes")
    BK_TAXABLE = ("b2b", "b2c", "exp", "sez", "b2b_rcm")
    tax_m = [("taxable", "Taxable value"), ("igst", "IGST"), ("cgst", "CGST"), ("sgst", "SGST"), ("cess", "Cess")]
    head_m = [("igst", "IGST"), ("cgst", "CGST"), ("sgst", "SGST"), ("cess", "Cess")]
    tables = [
        table("r1_books", "GSTR-1 vs Books", "Outward supplies in GSTR-1 (all tables except nil-rated, exempt and non-GST, credit and debit "
              "notes netted) against the sales invoices less credit notes in Zoho, by month.",
              ["GSTR-1", "Books"], tax_m, months, [lambda p: r1(p, *R1_TAXABLE), lambda p: ob(p, *BK_TAXABLE)], miss("GSTR1")),
        table("r1_sections", "GSTR-1 vs Books by table", "Taxable value table by table: B2B (with SEZ and reverse charge), B2C (large and "
              "others), exports, nil-rated/exempt/non-GST, and credit/debit notes.",
              ["GSTR-1", "Books"], [("b2b", "B2B"), ("b2c", "B2C"), ("exp", "Exports & SEZ"), ("nil", "Nil/exempt/non-GST"), ("notes", "Notes")],
              months, [lambda p: None if ("GSTR1", p) not in files else {
                  "b2b": r1(p, "b2b", "b2b_rcm")["taxable"], "b2c": r1(p, "b2cl", "b2cs")["taxable"],
                  "exp": r1(p, "exp", "sez")["taxable"], "nil": r1(p, "nil", "exempt", "nongst")["taxable"], "notes": r1(p, "notes")["taxable"]},
                  lambda p: {"b2b": ob(p, "b2b", "b2b_rcm", notes=False)["taxable"], "b2c": ob(p, "b2c", notes=False)["taxable"],
                             "exp": ob(p, "exp", "sez", notes=False)["taxable"], "nil": ob(p, "nil", "exempt", "nongst", notes=False)["taxable"],
                             "notes": plus(*(out[p].get("notes_" + k) for k in BK_TAXABLE))["taxable"]}], miss("GSTR1")),
        table("r1_3b", "GSTR-1 vs GSTR-3B", "Tax liability declared in GSTR-1 (without reverse-charge supplies) against GSTR-3B Table 3.1 "
              "(a) and (b).", ["GSTR-1", "GSTR-3B"], tax_m, months,
              [lambda p: r1(p, "b2b", "sez", "b2cl", "b2cs", "exp", "notes"), lambda p: b3(p, "3.1a", "3.1b")], miss("GSTR1", "GSTR3B")),
        table("3b_out", "GSTR-3B (3.1a) vs Books", "Table 3.1(a), outward taxable supplies other than zero-rated, nil-rated and exempt, "
              "against the books.", ["GSTR-3B", "Books"], tax_m, months,
              [lambda p: b3(p, "3.1a"), lambda p: ob(p, "b2b", "b2c")], miss("GSTR3B")),
        table("3b_other", "GSTR-3B (3.1b-e) vs Books", "Zero-rated (b), nil-rated and exempt (c), inward supplies on reverse charge (d) "
              "and non-GST (e), against the books. (d) comes from bills and expenses on reverse charge.", ["GSTR-3B", "Books"],
              [("b_taxable", "(b) Zero rated value"), ("b_igst", "(b) IGST"), ("c", "(c) Nil/exempt"), ("d_taxable", "(d) RCM value"),
               ("d_tax", "(d) RCM tax"), ("e", "(e) Non-GST")], months,
              [lambda p: None if ("GSTR3B", p) not in files else {
                  "b_taxable": b3(p, "3.1b")["taxable"], "b_igst": b3(p, "3.1b")["igst"], "c": b3(p, "3.1c")["taxable"],
                  "d_taxable": b3(p, "3.1d")["taxable"], "d_tax": tax_of(b3(p, "3.1d")), "e": b3(p, "3.1e")["taxable"]},
               lambda p: {"b_taxable": ob(p, "exp", "sez")["taxable"], "b_igst": ob(p, "exp", "sez")["igst"],
                          "c": ob(p, "nil", "exempt")["taxable"], "d_taxable": (itc[p].get("rcm_inward") or zero())["taxable"],
                          "d_tax": tax_of(itc[p].get("rcm_inward")), "e": ob(p, "nongst")["taxable"]}], miss("GSTR3B")),
        table("itc_books", "ITC: GSTR-3B vs Books", "Net ITC: GSTR-3B Table 4C (4A, all rows, less the reversals in 4B(1) and 4B(2)) "
              "against " + books_about + " The next table shows how each side is made up.", ["GSTR-3B 4C (net)", "Books (net)"],
              head_m, months, [lambda p: net_itc(files.get(("GSTR3B", p))), lambda p: books_net(p)], miss("GSTR3B")),
        table("itc_net_parts", "Net ITC: how each side is made up", "Total ITC, all heads. GSTR-3B: 4A less 4B is 4C. Books: the ITC "
              "ledgers' movement, split into entries from bills, expenses and vendor credits and other entries (journals and the like, "
              "listed under ITC ledger entries). Set-off journals (ITC used to pay output tax) are left out and shown on their own. "
              "'ITC on documents (app)' is the ITC the app reads on the month's documents: a gap between "
              "it and the ledger's document entries is a document dated in one month and posted in another, or a credit the app reads "
              "differently.", ["Amount"],
              [("b3_4a", "3B 4A"), ("b3_4b", "3B 4B(1)+(2)"), ("b3_4c", "3B net"), ("bk_docs", "Ledger: documents"),
               ("bk_other", "Ledger: journals & other"), ("bk_net", "Books net"), ("bk_setoff", "Set-off (left out)"),
               ("bk_app", "ITC on documents (app)")], months,
              [lambda p: {**({} if ("GSTR3B", p) not in files else {
                  "b3_4a": tax_of(b3(p, "4A1", "4A2", "4A3", "4A4", "4A5")), "b3_4b": tax_of(b3(p, "4B1", "4B2")),
                  "b3_4c": tax_of(net_itc(files.get(("GSTR3B", p))))}),
                  **({"bk_docs": r2(tax_of(ledger["move"].get(p)) - tax_of(ledger["other"].get(p))),
                      "bk_other": tax_of(ledger["other"].get(p)),
                      "bk_setoff": r2(sum(e["amount"] for e in ledger["setoff"] if e["date"][:7] == p))} if ledger else {}),
                  "bk_net": tax_of(books_net(p)), "bk_app": tax_of(books_gross(p))}], miss("GSTR3B")),
        table("itc_rows", "ITC by GSTR-3B row vs Books", "Total ITC (all heads) row by row of Table 4A.", ["GSTR-3B", "Books"],
              [("4A1", "(1) Import of goods"), ("4A2", "(2) Import of services"), ("4A3", "(3) Reverse charge"), ("4A5", "(5) All other ITC")],
              months, [lambda p: None if ("GSTR3B", p) not in files else {k: tax_of(b3(p, k)) for k in ("4A1", "4A2", "4A3", "4A5")},
                       lambda p: {k: tax_of(itc[p].get(k)) for k in ("4A1", "4A2", "4A3", "4A5")}], miss("GSTR3B")),
        table("itc_3b_only", "GSTR-3B ITC: ISD, reversals and net", "As filed: ISD credit 4A(4), reversals 4B(1) and 4B(2), net ITC 4C, "
              "and ineligible ITC 4D.", ["GSTR-3B"],
              [("4A4", "4A(4) ISD"), ("4B1", "4B(1) Rules 38/42/43, 17(5)"), ("4B2", "4B(2) Others"), ("4C", "4C Net ITC"),
               ("4D1", "4D(1) Reclaimed"), ("4D2", "4D(2) Ineligible")], months,
              [lambda p: None if ("GSTR3B", p) not in files else {k: tax_of(b3(p, k)) for k in ("4A4", "4B1", "4B2", "4C", "4D1", "4D2")}],
              miss("GSTR3B")),
        table("itc_2a", "ITC: GSTR-3B vs GSTR-2A/2B", "All other ITC claimed in GSTR-3B 4A(5), less ITC reclaimed in 4D(1) (shown "
              "within 4A(5) but belonging to earlier months' 2A/2B), against ITC in GSTR-2B (or 2A where no 2B was uploaded) for the same "
              "month: B2B invoices and debit notes less credit notes and the change from amendments, without reverse charge and ITC shown "
              "as not available. A positive difference is ITC claimed beyond 2A/2B.", ["GSTR-3B 4A(5) less 4D(1)", "GSTR-2A/2B"], head_m,
              months, [lambda p: _b3_new(files, p), lambda p: _inward_itc(files, p, amend)],
              lambda p: ", ".join(x for x in [miss("GSTR3B")(p), "" if inward(files, p)[0] else "GSTR-2A/2B not uploaded",
                                               f"from {inward(files, p)[1].replace('GSTR', 'GSTR-')}" if inward(files, p)[0] else "",
                                               _amend_note(amend, inward(files, p)[0])] if x)),
        table("itc_2a_parts", "GSTR-3B vs GSTR-2A/2B by part", "All heads. GSTR-3B: 4A(5) less 4D(1), ITC reclaimed that was "
              "reversed earlier. GSTR-2A/2B (without reverse charge and ITC not available): invoices, debit notes, credit notes and the "
              "change from amendments (B2BA, CDNRA: revised less original).", ["Amount"],
              [("b3_4a5", "GSTR-3B 4A(5)"), ("b3_4d1", "Less: 4D(1) reclaimed"), ("b3_net", "GSTR-3B for 2A/2B"), ("b2b", "2A/2B: B2B invoices"),
               ("dn", "2A/2B: debit notes"), ("cn", "2A/2B: less credit notes"), ("am", "2A/2B: amendments (change)"), ("net", "2A/2B: net ITC"),
               ("diff", "Difference")], months, [lambda p: _parts_2a(files, p, amend)],
              lambda p: ", ".join(x for x in [miss("GSTR3B")(p), "" if inward(files, p)[0] else "GSTR-2A/2B not uploaded"] if x)),
    ]
    details = [invoice_diffs(files, months, books["invoice"], books["creditnote"], customers),
               supplier_diffs(files, months, books["bill"] + books["expense"] + books["vendorcredit"], vendors, amend)]
    if am.detail(amend):
        details.append(am.detail(amend))
    if ledger:
        details.append({"code": "itc_ledger", "title": "ITC ledger entries other than documents",
                        "about": "Entries on the ITC ledgers that don't come from a bill, expense or vendor credit: journals (reversals under "
                                 "Rule 37, Rules 42/43 and the like) and other entries. A credit (reversal) is negative.",
                        "columns": [{"key": k, "label": lb, "type": t} for k, lb, t in [
                            ("date", "Date", "date"), ("type", "Type", "text"), ("number", "Number", "text"), ("ledger", "Ledger", "text"),
                            ("against", "Against", "text"), ("description", "Description", "text"), ("amount", "Amount", "money")]],
                        "rows": ledger["entries"]})
        if ledger["setoff"]:
            details.append({"code": "itc_setoff", "title": "ITC used to pay tax (set-off), left out",
                            "about": "Credits to the ITC ledgers in journals that debit an output tax or GST payable ledger: the ITC "
                                     "used to pay output tax in GSTR-3B. They are not reversals, so the books' "
                                     "net ITC leaves them out. Set-off ledgers are known by name, or by the ITC ledger mapping.",
                            "columns": [{"key": k, "label": lb, "type": t} for k, lb, t in [
                                ("date", "Date", "date"), ("type", "Type", "text"), ("number", "Number", "text"), ("ledger", "Ledger", "text"),
                                ("description", "Description", "text"), ("amount", "Amount", "money")]],
                            "rows": sorted(ledger["setoff"], key=lambda r: (r["date"], r["ledger"]))})
    annual = annual_itc(db, rec, files, months, nxt, books, vendors, customers, own, start, end, amend)
    from app.audit import itc_review

    two = itc_review.two_docs(files, months, nxt, start, end, inward, amend)
    bk = itc_review.books_docs(books["bill"] + books["expense"] + books["vendorcredit"], vendors, own, start, end, _split)
    if sel == regs.ALL:
        review = {"skipped": "The ITC review is kept GSTIN by GSTIN: run returns vs books for one GSTIN to update it"}
    elif rd.stopped and rd.pending:
        review = {"skipped": "Not every document could be read, so the ITC review was left as it was"}
    else:
        review = itc_review.refresh(db, rec, itc_review.match(two, bk))
    coverage = {p: {k: (files[(k, p)].source if (k, p) in files else None) for k in ("GSTR1", "GSTR1A", "GSTR3B", "GSTR2A", "GSTR2B")}
                for p in months + nxt}
    stats = {"read": rd.read, "cached": rd.cached, "pending": rd.pending, "stopped": rd.stopped, "zoho_calls": rd.z.calls,
             "docs": {k: len(v) for k, v in books.items()}, "files": len(files), "source": "upload" if upload else "zoho",
             "itc_review": review, "gstin": sel}
    rcm_unreg = zero()
    for p in months:
        acc(rcm_unreg, itc[p].get("rcm_unreg") or zero())
    return {"months": [{"period": p, "label": label(p)} for p in months], "tables": tables, "details": details, "annual": annual,
            "gstr9_books": {"6C": rcm_unreg},
            "hsn_books": {"outward": hsn_books(books["invoice"] + books["creditnote"], months, own, False),
                          "inward": hsn_books(books["bill"] + books["expense"] + books["vendorcredit"], months, own, True)},
            "coverage": coverage, "warnings": warnings, "stats": stats,
            "itc_ledgers": {"seen": seen, "used": ledger["ledgers"] if ledger else [], "mapped": lmap is not None}}


def _inward_itc(files, p, amend=None) -> dict | None:
    f, _ = inward(files, p)
    if not f:
        return None
    t = (f.data or {}).get("tables") or {}
    from app.audit import amend as am

    return plus(t.get("b2b"), t.get("cdn_debit"), {k: -float((t.get("cdn_credit") or {}).get(k) or 0) for k in ALL},
                am.itc(amend or {}, f))


def _inward_parts(files, p, amend) -> dict | None:
    f, _ = inward(files, p)
    if not f:
        return None
    from app.audit import amend as am

    t = (f.data or {}).get("tables") or {}
    out = {"b2b": tax_of(t.get("b2b")), "dn": tax_of(t.get("cdn_debit")), "cn": -tax_of(t.get("cdn_credit")),
           "am": tax_of(am.itc(amend, f))}
    out["net"] = r2(sum(out.values()))
    return out


RECLAIM_FROM = "2022-07"  # GSTR-3B 4D(1) is "ITC reclaimed" from July 2022; before that it was ITC blocked under 17(5), not part of 4A


def _b3_new(files, p) -> dict | None:
    """GSTR-3B 4A(5) less 4D(1): the ITC of the month's own 2A/2B, without reclaims of ITC reversed in earlier months."""
    f = files.get(("GSTR3B", p))
    if f is None:
        return None
    r = _t(f, "4A5")
    if p >= RECLAIM_FROM:
        d = _t(f, "4D1") or {}
        r = {k: r2(float(r.get(k) or 0) - float(d.get(k) or 0)) for k in r}
    return r


def _parts_2a(files, p, amend) -> dict | None:
    f3 = files.get(("GSTR3B", p))
    two = _inward_parts(files, p, amend)
    if f3 is None and two is None:
        return None
    out = {}
    if f3 is not None:
        out["b3_4a5"] = tax_of(_t(f3, "4A5"))
        out["b3_net"] = tax_of(_b3_new(files, p))
        out["b3_4d1"] = r2(out["b3_net"] - out["b3_4a5"])
    if two:
        out.update(two)
    if f3 is not None and two:
        out["diff"] = r2(out["b3_net"] - two["net"])
    return out


def _amend_note(amend, f) -> str:
    from app.audit import amend as am

    ch = am.itc(amend, f)
    if not ch:
        return ""
    n = len((amend.get((f.kind, f.period)) or {}).get("rows") or [])
    return f"includes {n} amendment{'s' if n != 1 else ''}: {tax_of(ch):+,.2f}"


# ---- detail -------------------------------------------------------------------------------------
def invoice_diffs(files, months, invoices, notes, customers) -> dict:
    """Invoice by invoice for months whose GSTR-1 came as JSON or Excel: only in GSTR-1, only in books, amounts or month differ."""
    r1 = {}
    pdf_months = []
    for p in months:
        f = files.get(("GSTR1", p))
        if not f:
            continue
        if f.source == "pdf":
            pdf_months.append(label(p))
            continue
        for d in (f.data or {}).get("docs") or []:
            note = "note" in d["section"]
            if d["section"].endswith(" amend"):  # an amended document takes the original's place
                r1.pop(("N" if "note" in (d.get("orig_section") or "") else "I", norm_no(d.get("orig_no"))), None)
                d = {**d, "section": d["section"][:-6]}
            r1[("N" if note else "I", norm_no(d["no"]))] = {**d, "period": p}
    covered = {p for p in months if ("GSTR1", p) in files and files[("GSTR1", p)].source != "pdf"}
    bk = {}
    for docs, typ in ((invoices, "I"), (notes, "N")):
        for d in docs:
            if not d["date"]:
                continue
            t = d["treatment"] or (customers.get(d["party_id"]) or {}).get("treatment", "")
            export = t in gst.EXPORT
            # GSTR-1 carries an invoice's nil-rated and exempt lines in Table 8, not with the invoice
            taxable = sum(ln["taxable"] for ln in d["lines"] if export or d["rcm"] or abs(ln["tax"]) >= 0.005)
            large_b2c = not d["gstin"] and d["total"] > 100000 and d["tax_total"] > 0
            if d["gstin"] or t in gst.EXPORT or large_b2c:
                bk[(typ, norm_no(d["number"]))] = {"no": d["number"], "date": d["date"], "taxable": r2(taxable), "tax": d["tax_total"],
                                                   "party": d["party"], "gstin": d["gstin"]}
    rows = []
    for k in sorted(set(r1) | set(bk), key=lambda x: (x[0], x[1])):
        a, b = r1.get(k), bk.get(k)
        if b and not a and b["date"][:7] not in covered:
            continue  # that month's GSTR-1 wasn't uploaded (or came as PDF)
        r1_tax = r2(sum(a[h] for h in TAX)) if a else None
        status = ""
        if a and not b:
            status = "Only in GSTR-1"
        elif b and not a:
            status = "Only in books"
        elif abs(a["taxable"] - b["taxable"]) > 1 or abs((r1_tax or 0) - b["tax"]) > 1:
            status = "Amounts differ"
        elif b["date"][:7] != a["period"]:
            status = f"Filed in {label(a['period'])}, books {label(b['date'][:7])}"
        if not status:
            continue
        rows.append({"status": status, "type": "Note" if k[0] == "N" else "Invoice", "no": (a or b)["no"], "gstin": (b or {}).get("gstin") or (a or {}).get("gstin"),
                     "party": (b or {}).get("party"), "r1_month": label(a["period"]) if a else None, "r1_date": a["date"] if a else None,
                     "r1_taxable": a["taxable"] if a else None, "r1_tax": r1_tax, "books_date": b["date"] if b else None,
                     "books_taxable": b["taxable"] if b else None, "books_tax": b["tax"] if b else None,
                     "diff_taxable": r2((a["taxable"] if a else 0) - (b["taxable"] if b else 0)),
                     "diff_tax": r2((r1_tax or 0) - (b["tax"] if b else 0))})
    return {"code": "r1_invoices", "title": "GSTR-1 invoice differences",
            "about": "Invoices and notes in GSTR-1 (B2B, B2CL, exports, notes) against the books, for months whose GSTR-1 was uploaded as "
                     "JSON or Excel." + (f" Not covered (PDF): {', '.join(pdf_months)}." if pdf_months else ""),
            "columns": [{"key": k, "label": lb, "type": t} for k, lb, t in [
                ("status", "Status", "text"), ("type", "Type", "text"), ("no", "Number", "text"), ("gstin", "GSTIN", "text"), ("party", "Customer", "text"),
                ("r1_month", "GSTR-1 month", "text"), ("r1_date", "GSTR-1 date", "date"), ("r1_taxable", "GSTR-1 taxable", "money"),
                ("r1_tax", "GSTR-1 tax", "money"), ("books_date", "Books date", "date"), ("books_taxable", "Books taxable", "money"),
                ("books_tax", "Books tax", "money"), ("diff_taxable", "Difference taxable", "money"), ("diff_tax", "Difference tax", "money")]],
            "rows": rows}


def supplier_diffs(files, months, purchases, vendors, amend=None) -> dict:
    """For the year: ITC in GSTR-2B/2A against ITC in the books, supplier by supplier."""
    from app.audit import amend as am

    two = defaultdict(lambda: {"name": "", "taxable": 0.0, "tax": 0.0})
    for p in months:
        f, _ = inward(files, p)
        for d in am.docs_of(amend or {}, f):
            if d.get("rcm") or d.get("itc") is False or not d.get("gstin"):
                continue
            s = -1 if d["section"] == "credit note" else 1
            r = two[d["gstin"]]
            r["name"] = r["name"] or d.get("party") or ""
            r["taxable"] = r2(r["taxable"] + s * d["taxable"])
            r["tax"] = r2(r["tax"] + s * sum(d[h] for h in TAX))
    bk = defaultdict(lambda: {"name": "", "taxable": 0.0, "tax": 0.0})
    for d in purchases:
        g = d["gstin"]
        if not g or gst._overseas(d, vendors):
            continue
        s = -1 if d["kind"] == "vendorcredit" else 1
        lines = [ln for ln in d["lines"] if not ln["rcm"] and gst._itc_line(ln) > 0]
        if not lines:
            continue
        r = bk[g]
        r["name"] = r["name"] or d["party"]
        r["taxable"] = r2(r["taxable"] + s * sum(ln["taxable"] for ln in lines))
        r["tax"] = r2(r["tax"] + s * sum(gst._itc_line(ln) for ln in lines))
    rows = []
    for g in sorted(set(two) | set(bk)):
        a, b = two.get(g), bk.get(g)
        diff = r2((a["tax"] if a else 0) - (b["tax"] if b else 0))
        status = "Not in books" if not b else "Not in 2A/2B" if not a else "Matches" if abs(diff) <= 1 else "Differs"
        rows.append({"status": status, "gstin": g, "name": (b or a)["name"], "two_taxable": a["taxable"] if a else None,
                     "two_tax": a["tax"] if a else None, "books_taxable": b["taxable"] if b else None, "books_tax": b["tax"] if b else None,
                     "diff_tax": diff})
    order = {"Not in books": 0, "Not in 2A/2B": 1, "Differs": 2, "Matches": 3}
    rows.sort(key=lambda r: (order[r["status"]], -abs(r["diff_tax"])))
    return {"code": "suppliers", "title": "Supplier-wise 2A/2B vs books",
            "about": "ITC for the year, supplier by supplier: GSTR-2B (or 2A) against eligible ITC on the books' bills, expenses and vendor "
                     "credits. Reverse charge and imports are left out.",
            "columns": [{"key": k, "label": lb, "type": t} for k, lb, t in [
                ("status", "Status", "text"), ("gstin", "GSTIN", "text"), ("name", "Supplier", "text"), ("two_taxable", "2A/2B taxable", "money"),
                ("two_tax", "2A/2B ITC", "money"), ("books_taxable", "Books taxable", "money"), ("books_tax", "Books ITC", "money"),
                ("diff_tax", "Difference ITC", "money")]],
            "rows": rows}


# ---- the annual ITC statement -----------------------------------------------------------------
LINES = [
    ("1", "ITC as per GSTR-2B", ""), ("2", "Add: ITC pertaining to previous financial year", "+"), ("3", "Add: RCM ITC availed", "+"),
    ("4", "Add: Import of goods / services ITC", "+"), ("5", "Add: ISD credit", "+"), ("A", "Total ITC available", "="),
    ("6", "Less: ITC pertaining to subsequent financial year", "-"), ("7", "Less: Credit notes received", "-"),
    ("8", "Less: Blocked credit under Section 17(5)", "-"), ("9", "Less: ITC reversal under Rule 37", "-"),
    ("10", "Less: ITC reversal under Rule 42/43", "-"), ("11", "Less: Other ITC reversals", "-"), ("B", "Net eligible ITC", "="),
    ("12", "ITC availed as per GSTR-3B", ""), ("C", "Excess / (Short) ITC availed", "="),
]
H3 = ("cgst", "sgst", "igst")


def _h(r: dict | None) -> dict:
    return {k: r2(float((r or {}).get(k) or 0)) for k in H3}


# ---- the books' ITC ledgers -----------------------------------------------------------------------
DOC_TXN = {"bill", "bills", "expense", "expenses", "vendor credits", "vendor credit", "vendorcredit", "vendor credit refund",
           "purchase", "purchases", "debit note"}


def itc_ledgers(accounts: list[dict], head=None) -> list[dict]:
    """The input tax ledgers in a chart of accounts, with the head each one is (by name, or by the company's mapping)."""
    from app.audit.registers import itc_head

    head = head or itc_head
    out = []
    for a in accounts or []:
        name = str(a.get("account_name") or a.get("name") or "")
        h = head(name)
        if h and a.get("account_id") and a.get("is_active") is not False:
            out.append({"id": str(a["account_id"]), "name": name, "head": h})
    return out


def _amt(v) -> float:
    try:
        return float(str(v or 0).replace(",", ""))
    except ValueError:
        return 0.0


def zoho_entries(rows: list[dict], head) -> list[dict]:
    """Zoho's account transactions (every ledger), as the entries an uploaded account transactions file gives; head is the
    ITC head of a ledger name, or None."""
    out = []
    for x in rows:
        name = str(x.get("account_name") or "")
        when = str(x.get("transaction_date") or x.get("date") or "")[:10]
        kind = str(x.get("transaction_type") or "").replace("_", " ")
        number = x.get("entry_number") or x.get("transaction_number") or x.get("reference_number") or ""
        out.append({"date": when, "ledger": name, "head": head(name), "type": kind, "number": number,
                    "txn": str(x.get("transaction_id") or "") or (f"{kind.lower()}|{number}|{when}" if number else ""),
                    "against": x.get("offset_account_name") or "",
                    "description": str(x.get("description") or x.get("transaction_details") or "")[:200],
                    "amount": r2(_amt(x.get("debit_amount") or x.get("debit")) - _amt(x.get("credit_amount") or x.get("credit")))})
    return out


def ledger_by_month(entries: list[dict], start: date, end: date) -> tuple[dict, dict, list[dict]]:
    """From the ITC ledgers' entries: month -> movement (debit less credit) by head, month -> the part from entries other than
    bills, expenses and vendor credits, and those other entries one by one."""
    move: dict = defaultdict(zero)
    other: dict = defaultdict(zero)
    rows = []
    for e in entries:
        if not (start.isoformat() <= e["date"] <= end.isoformat()) or not e["amount"]:
            continue
        m, h = e["date"][:7], e["head"]
        move[m][h] = r2(move[m][h] + e["amount"])
        kind = str(e.get("type") or "").lower().strip()
        if kind not in DOC_TXN:
            other[m][h] = r2(other[m][h] + e["amount"])
            rows.append({**e, "type": kind.title() or "Entry"})
    rows.sort(key=lambda r: (r["date"], r["ledger"]))
    return move, other, rows

def _bill_heads(d: dict, amount: float, own: str | None) -> dict:
    """A bill-level ITC amount over IGST / CGST / SGST, in the share of the bill's lines that carry credit."""
    lines = [ln for ln in d["lines"] if not ln["rcm"] and gst._itc_line(ln) > 0]
    tot = sum(gst._itc_line(ln) for ln in lines) or 1
    out = zero()
    for ln in lines:
        acc(out, _split(d, ln, amount * gst._itc_line(ln) / tot, own))
    return out


def rule37_year(bills: list[dict], start: date, as_of: date, own: str | None, items: list | None = None) -> dict:
    """Line 9: the year's Rule 37 reversals, by head. They are the bills whose 180 days ran out in the year, so bills of the
    6 months before it count too; a bill whose 180 days ran out in an earlier year belongs to that year's statement even if
    it is still unpaid (the Checks sheet still lists it, under that year)."""
    by_key = {f"{d['kind']}:{d['id']}": d for d in bills}
    r37 = zero()
    for fnd in gst.rule37(list(by_key.values()), start, as_of):
        d = by_key.get(fnd["key"])
        if not d or fnd["data"]["day180"] < start.isoformat():
            continue
        hd = _bill_heads(d, fnd["tax"], own)
        acc(r37, hd)
        if items is not None:
            items.append({"key": fnd["key"], "tax": r2(fnd["tax"]), "gstin": d.get("gstin") or "", "party": d.get("party") or "",
                          "account": "", "hsn": "", **{h: r2(hd.get(h) or 0) for h in H3}})
    return r37


def annual_itc(db, rec, files, months, nxt, books, vendors, customers, own, start, end, amend=None) -> dict:
    from app.audit import amend as am

    fy_start, fy_end = start.isoformat(), end.isoformat()
    use = "GSTR2B" if any(("GSTR2B", p) in files for p in months) else "GSTR2A"
    comp: dict[str, dict] = {}
    src: dict[str, str] = {}
    l1, l2, l6, l7 = zero(), zero(), zero(), zero()
    for p in months + nxt:
        f = files.get((use, p))
        for d in am.docs_of(amend or {}, f):
            if d.get("rcm") or d.get("itc") is False:
                continue
            dt = d.get("date") or ""
            if d["section"] == "credit note":
                if p in months:
                    acc(l7, d)
                continue
            if fy_start <= dt <= fy_end:
                acc(l1, d)
                if p in nxt:
                    acc(l6, d)
            elif dt < fy_start and p in months:
                acc(l2, d)
    name = use.replace("GSTR", "GSTR-")
    comp["1"], src["1"] = _h(l1), f"{name}: invoices and debit notes dated in the year, from this year's and next year's {name} files"
    comp["2"], src["2"] = _h(l2), f"{name} of this year: invoices dated before the year"
    comp["6"], src["6"] = _h(l6), f"{name} of April to November next year: invoices dated in this year"
    comp["7"], src["7"] = _h(l7), f"{name} of this year: credit notes"

    def b3(*keys):
        tot = zero()
        for p in months:
            r = _t(files.get(("GSTR3B", p)), *keys)
            if r:
                acc(tot, r)
        return _h(tot)

    n3b = sum(1 for p in months if ("GSTR3B", p) in files)
    for no, keys, txt in (("3", ("4A3",), "4A(3)"), ("4", ("4A1", "4A2"), "4A(1) and 4A(2)"), ("5", ("4A4",), "4A(4)"),
                          ("11", ("4B2",), "4B(2)"), ("12", ("4C",), "4C, net ITC")):
        comp[no], src[no] = b3(*keys), f"GSTR-3B {txt} ({n3b} of 12 months uploaded)"

    # blocked credit and Rule 37, worked out on the books
    purchases = books["bill"] + books["expense"]
    by_key = {f"{d['kind']}:{d['id']}": d for d in purchases}
    bl = zero()
    items: dict[str, list] = {"8": [], "9": []}
    for fnd in gst.blocked(purchases, vendors, rules_for(db, rec.firm_id), start, end):
        if fnd["level"] != "blocked":
            continue
        kind_id, idx = fnd["key"].rsplit(":", 1)
        d = by_key.get(kind_id)
        if d and idx.isdigit():
            ln = d["lines"][int(idx)]
            hd = _split(d, ln, fnd["tax"], own)
            acc(bl, hd)
            items["8"].append({"key": fnd["key"], "tax": r2(fnd["tax"]), "gstin": d.get("gstin") or "", "party": d.get("party") or "",
                               "account": ln.get("account") or "", "hsn": ln.get("hsn") or "", **{h: r2(hd.get(h) or 0) for h in H3}})
    comp["8"], src["8"] = _h(bl), "Books: lines under a blocked rule (GST checks › credit rules) with ITC taken"
    as_of = min(end, date.today())
    r37 = rule37_year(books["bill"] + books.get("bill_r37", []), start, as_of, own, items["9"])
    comp["9"], src["9"] = _h(r37), (f"Books: bills not paid in full within 180 days, where the 180 days ran out between {start:%d-%b-%Y} and "
                                f"{as_of:%d-%b-%Y} (bills of the 6 months before the year included)")
    _, turnover = gst.nil_exempt(books["invoice"], customers, start, end)
    share = turnover["exempt"] / turnover["taxable"] if turnover["taxable"] else 0
    pre = {k: comp["1"][k] + comp["2"][k] + comp["3"][k] + comp["4"][k] + comp["5"][k] - comp["6"][k] - comp["7"][k] - comp["8"][k] - comp["9"][k]
           for k in H3}
    comp["10"] = {k: r2(max(0, pre[k]) * share) for k in H3}
    src["10"] = (f"Estimate: exempt, nil-rated and non-GST sales are {share * 100:.2f}% of sales, applied to the ITC after lines 6 to 9. "
                 "Change it to the Rule 42/43 working")
    return {"fy": rec.fy, "source": use, "computed": comp, "sources": src, "share": round(share * 100, 2), "items": items}


def annual_rows(annual: dict, overrides: dict | None) -> list[dict]:
    """The statement in order, with the hand-changed lines applied and the totals worked out."""
    ov = overrides or {}
    vals: dict[str, dict] = {}
    out = []
    for no, text, op in LINES:
        if op == "=":
            if no == "A":
                v = {k: r2(sum(vals[n][k] for n in ("1", "2", "3", "4", "5"))) for k in H3}
            elif no == "B":
                v = {k: r2(vals["A"][k] - sum(vals[n][k] for n in ("6", "7", "8", "9", "10", "11"))) for k in H3}
            else:
                v = {k: r2(vals["12"][k] - vals["B"][k]) for k in H3}
            vals[no] = v
            out.append({"no": "", "key": no, "text": text, "total": True, "value": v})
            continue
        comp = (annual.get("computed") or {}).get(no) or {k: 0.0 for k in H3}
        o = ov.get(no)
        v = {k: r2(float(o[k])) if o and o.get(k) is not None else comp[k] for k in H3}
        vals[no] = v
        out.append({"no": no, "key": no, "text": text, "total": False, "value": v, "computed": comp, "changed": bool(o),
                    "note": (o or {}).get("note") or "", "source": (annual.get("sources") or {}).get(no, "")})
    return out


def run(db: Session, rec: ReturnReco, progress) -> dict:
    res = reconcile(db, rec, progress)
    rec.result = res
    st = res["stats"]
    rec.stats = st
    rec.status = "partial" if st.get("stopped") and st.get("pending") else "ready"
    return st


def fy_bounds(fy: str) -> tuple[date, date]:
    y = int(fy[:4])
    return date(y, 4, 1), date(y + 1, 4, 1) - timedelta(days=1)
