"""ITC review: every GSTR-2A/2B document against the books' purchase documents for a financial year, with a status per line.

The returns-vs-books run (app.audit.recon) refreshes the lines; the statuses the user sets are kept across runs. A line carried forward
(or to be claimed in the next year) is brought into the next year's review, linked to the line it came from. Approving the year locks
the statuses until a firm admin unlocks it.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import gst
from app.audit.fetch import r2
from app.bills.service import norm_no
from app.models import GstApproval, ItcLine

STATUSES = {
    "claimed": "Claimed",
    "claimed_next": "Claimed in next FY",
    "carried_forward": "Carried forward to next FY",
    "reversed": "Reversed",
    "lapsed": "Lapsed",
}
CARRY = ("carried_forward", "claimed_next")  # these go into the next year's review
GROUPS = {
    "bf": "Brought forward from PY",
    "two_only": "In 2A/2B, not in books",
    "differs": "Amount differs",
    "books_only": "In books, not in 2A/2B",
    "matched": "Matched",
}
HEADS = ("igst", "cgst", "sgst", "cess")
TOL = 1.0  # rupees of ITC within which the return and the books agree


def prev_fy(fy: str) -> str:
    y = int(fy[:4]) - 1
    return f"{y}-{str(y + 1)[2:]}"


def deadline(fy: str) -> date:
    """Section 16(4): ITC of a year can be taken up to 30 November after the year ends (or the annual return, if filed earlier)."""
    return date(int(fy[:4]) + 1, 11, 30)


def _tax(a: dict | None) -> float:
    return r2(sum(float((a or {}).get(k) or 0) for k in HEADS))


def _typ(doc_type: str) -> str:
    return "C" if doc_type == "credit note" else "I"


# ---- the two sides ------------------------------------------------------------------------------
def two_docs(files: dict, months: list[str], nxt: list[str], start: date, end: date, inward, amend: dict | None = None) -> list[dict]:
    """The year's 2A/2B documents with ITC (no reverse charge, no 'ITC not available'), merged by supplier and number. Documents dated
    in the year that suppliers reported only in next year's April to November returns are kept with late=True. An amended document
    (B2BA, CDNRA) takes the original's place, keeping the original number to match the books by."""
    out: dict[str, dict] = {}
    fs, fe = start.isoformat(), end.isoformat()
    for late, periods in ((False, months), (True, nxt)):
        for p in periods:
            f, _ = inward(files, p)
            for d in ((f.data or {}).get("docs") or []) if f else []:
                if d.get("rcm") or d.get("itc") is False or not d.get("gstin") or d.get("section") not in ("b2b", "debit note", "credit note"):
                    continue
                if late and not (fs <= (d.get("date") or "") <= fe):
                    continue
                dt = "credit note" if d["section"] == "credit note" else "debit note" if d["section"] == "debit note" else "invoice"
                n = norm_no(d.get("no"))
                key = f"{d['gstin']}|{_typ(dt)}|{n}"
                r = out.get(key)
                if r is None:
                    r = out[key] = {"key": key, "gstin": d["gstin"], "party": d.get("party") or "", "no": str(d.get("no") or ""), "norm": n,
                                    "date": d.get("date"), "doc_type": dt, "kind": f.kind, "period": p, "late": late, "taxable": 0.0,
                                    **{h: 0.0 for h in HEADS}}
                elif r["late"] != late:
                    continue  # already in this year's own return
                for k in ("taxable",) + HEADS:
                    r[k] = r2(r[k] + float(d.get(k) or 0))
    for late, periods in ((False, months), (True, nxt)):
        for p in periods:
            f, _ = inward(files, p)
            if f is None or not (amend or {}).get((f.kind, p)):
                continue
            found = {(r["gstin"], r["orig_no"]): r["orig_in"] != "Not on file" for r in amend[(f.kind, p)]["rows"]}
            for d in (f.data or {}).get("docs") or []:
                sec = str(d.get("section") or "")
                if not sec.endswith(" amend") or not d.get("gstin"):
                    continue
                base, o_sec = sec[:-6], d.get("orig_section") or sec[:-6]
                ot = "credit note" if o_sec == "credit note" else "debit note" if o_sec == "debit note" else "invoice"
                okey = f"{d['gstin']}|{_typ(ot)}|{norm_no(d.get('orig_no'))}"
                if late and not (fs <= (d.get("date") or "") <= fe):
                    continue
                orig = out.pop(okey, None)
                if orig is None and found.get((d["gstin"], d.get("orig_no") or "")):
                    continue  # the original is in another year's 2A/2B: that year's review has it
                if d.get("rcm") or d.get("itc") is False:
                    continue
                dt = "credit note" if base == "credit note" else "debit note" if base == "debit note" else "invoice"
                n = norm_no(d.get("no"))
                key = f"{d['gstin']}|{_typ(dt)}|{n}"
                out[key] = {"key": key, "gstin": d["gstin"], "party": d.get("party") or (orig or {}).get("party") or "",
                            "no": str(d.get("no") or ""), "norm": n, "date": d.get("date"), "doc_type": dt, "kind": f.kind, "period": p,
                            "late": (orig or {}).get("late", late), "taxable": r2(float(d.get("taxable") or 0)),
                            **{h: r2(float(d.get(h) or 0)) for h in HEADS},
                            "amends": d.get("orig_no") or "", "alt_norm": norm_no(d.get("orig_no"))}
    return list(out.values())


def books_docs(purchases: list[dict], vendors: dict, own: str | None, start: date, end: date, split) -> list[dict]:
    """Bills, expenses and vendor credits of the year from registered suppliers in India, with the ITC taken on them."""
    out = []
    fs, fe = start.isoformat(), end.isoformat()
    for d in purchases:
        dd = str(d.get("date") or "")
        if not d.get("gstin") or gst._overseas(d, vendors) or not (fs <= dd <= fe):
            continue
        lines = [ln for ln in d["lines"] if not ln["rcm"] and gst._itc_line(ln) > 0]
        if not lines:
            continue
        heads = {h: 0.0 for h in HEADS}
        for ln in lines:
            for k, v in split(d, ln, gst._itc_line(ln), own).items():
                heads[k] = r2(heads[k] + v)
        dt = "credit note" if d["kind"] == "vendorcredit" else "invoice"
        n = norm_no(d.get("number"))
        out.append({"key": f"{d['gstin']}|{_typ(dt)}|{n or '#' + d['kind'] + str(d['id'])}", "gstin": d["gstin"], "party": d.get("party") or "",
                    "no": d.get("number") or "", "norm": n, "date": dd, "doc_type": dt, "kind": d["kind"], "id": d["id"],
                    "taxable": r2(sum(ln["taxable"] for ln in lines)), **heads})
    return out


def match(two: list[dict], books: list[dict]) -> list[dict]:
    """Pairs on supplier and number; then, within a supplier, a number that ends with the other's (4 characters or more) or the same
    date, with ITC within a rupee. Returns rows {key, two, books}."""
    left = {b["key"]: b for b in books}
    by_gstin: dict[str, list[dict]] = defaultdict(list)
    for b in books:
        by_gstin[b["gstin"]].append(b)
    rows = []
    for t in sorted(two, key=lambda x: x["key"]):
        b = left.pop(t["key"], None) if t["norm"] else None
        if b is None and t.get("alt_norm"):  # an amended document: the books may still carry the original number
            b = left.pop(f"{t['gstin']}|{_typ(t['doc_type'])}|{t['alt_norm']}", None)
        if b is None:
            for c in by_gstin[t["gstin"]]:
                if c["key"] not in left or _typ(c["doc_type"]) != _typ(t["doc_type"]) or abs(_tax(c) - _tax(t)) > TOL:
                    continue
                a, z = t["norm"], c["norm"]
                if (len(a) >= 4 and len(z) >= 4 and (a.endswith(z) or z.endswith(a))) or (c["date"] and c["date"] == t["date"]):
                    b = left.pop(c["key"])
                    break
        rows.append({"key": t["key"], "two": t, "books": b})
    rows += [{"key": b["key"], "two": None, "books": b} for b in left.values()]
    return rows


def _amounts(x: dict | None, *extra: str) -> dict | None:
    if not x:
        return None
    return {k: x.get(k) for k in ("taxable",) + HEADS + extra}


# ---- refresh ------------------------------------------------------------------------------------
def approval(db: Session, org_id: int, fy: str, area: str = "itc", reg: str = "") -> GstApproval | None:
    """reg: the registration (app.audit.regs.key), "" for the main GSTIN."""
    return db.scalar(select(GstApproval).where(GstApproval.org_id == org_id, GstApproval.reg == reg, GstApproval.fy == fy,
                                               GstApproval.area == area))


def effective(ln: ItcLine) -> str | None:
    return ln.status or ln.suggested


def _suggest(group: str, two: dict | None, books: dict | None, fy: str, today: date) -> tuple[str | None, str]:
    if group in ("matched",):
        if two and two.get("late"):
            return "claimed_next", f"The supplier reported it only in the {two['period']} return of the next year"
        return "claimed", "In GSTR-2A/2B and in the books"
    if group == "differs":
        return None, f"ITC differs by {r2(_tax(two) - _tax(books)):,.2f}: pick a status"
    if group == "two_only":
        if two and two["doc_type"] == "credit note":
            return "reversed", "The supplier's credit note: ITC to be reduced"
        if today > deadline(fy):
            return "lapsed", f"Not in the books and the Section 16(4) time limit passed on {deadline(fy):%d-%b-%Y}"
        return "carried_forward", "In GSTR-2A/2B, not in the books"
    return None, "In the books, not in GSTR-2A/2B: pick a status"


def refresh(db: Session, rec, rows: list[dict], today: date | None = None) -> dict:
    """Store the matched rows as the year's review lines, keeping each line's status and note. Does nothing once the year is approved."""
    today = today or date.today()
    from app.audit import regs
    from app.audit.recon import reg_of
    from app.models import Org

    fy, org_id = rec.fy, rec.org_id
    reg = regs.key(db, db.get(Org, org_id), reg_of(rec))
    if approval(db, org_id, fy, reg=reg):
        return {"locked": True}
    py = prev_fy(fy)
    py_lines = list(db.scalars(select(ItcLine).where(ItcLine.org_id == org_id, ItcLine.reg == reg, ItcLine.fy == py, ItcLine.seen.is_(True))))
    carry = {ln.key: ln for ln in py_lines if effective(ln) in CARRY}
    done = {ln.key: ln for ln in py_lines if ln.two and effective(ln) not in CARRY and effective(ln)}
    want: dict[str, dict] = {}
    skipped = 0
    for r in rows:
        t, b = r["two"], r["books"]
        if r["key"] in carry:
            p = carry.pop(r["key"])
            origin = p.origin_fy or p.fy
            want[r["key"]] = {"group": "bf", "two": _amounts(t, "kind", "period", "late") or p.two, "books": _amounts(b, "kind", "id", "no", "date") or p.books,
                              "suggested": "claimed", "why": "In this year's books" if b else f"Marked in FY {p.fy} to be claimed this year"
                              if effective(p) == "claimed_next" else "Reported in this year's GSTR-2A/2B",
                              "bf_from_id": p.id, "origin_fy": origin, "src": t or b}
            continue
        if t and t.get("late") and not b:
            continue  # dated this year but reported next year, and not in this year's books: next year's review takes it
        if t and not b and r["key"] in done:
            skipped += 1  # already dealt with in last year's review
            continue
        if t and b:
            group = "matched" if abs(_tax(t) - _tax(b)) <= TOL else "differs"
        else:
            group = "two_only" if t else "books_only"
        s, why = _suggest(group, t, b, fy, today)
        if t and t.get("amends"):
            why = f"{why}. The supplier amended {t['amends']} to {t['no']} in the {t['period']} return"
        want[r["key"]] = {"group": group, "two": _amounts(t, "kind", "period", "late"), "books": _amounts(b, "kind", "id", "no", "date"),
                          "suggested": s, "why": why, "bf_from_id": None, "origin_fy": None, "src": t or b}
    for key, p in carry.items():  # carried forward and still not in this year's books
        origin = p.origin_fy or p.fy
        if effective(p) == "claimed_next":
            s, why = "claimed", f"Marked in FY {p.fy} to be claimed this year"
        elif today > deadline(origin):
            s, why = "lapsed", f"Section 16(4) time limit for FY {origin} passed on {deadline(origin):%d-%b-%Y}"
        else:
            s, why = "carried_forward", f"Carried forward from FY {p.fy}; claim by {deadline(origin):%d-%b-%Y}"
        want[key] = {"group": "bf", "two": p.two, "books": p.books, "suggested": s, "why": why, "bf_from_id": p.id, "origin_fy": origin,
                     "src": {"gstin": p.gstin, "party": p.party, "no": p.doc_no, "date": p.doc_date.isoformat() if p.doc_date else None,
                             "doc_type": p.doc_type}}

    have = {ln.key: ln for ln in db.scalars(select(ItcLine).where(ItcLine.org_id == org_id, ItcLine.reg == reg, ItcLine.fy == fy))}
    for key, w in want.items():
        src = w.pop("src")
        ln = have.pop(key, None)
        if ln is None:
            ln = ItcLine(firm_id=rec.firm_id, client_id=rec.client_id, org_id=org_id, reg=reg, fy=fy, key=key)
            db.add(ln)
        ln.gstin, ln.party, ln.doc_no = src.get("gstin") or "", (src.get("party") or "")[:255], str(src.get("no") or "")[:80]
        ln.doc_type = src.get("doc_type") or "invoice"
        ln.doc_date = date.fromisoformat(src["date"][:10]) if src.get("date") else None
        for k, v in w.items():
            setattr(ln, k, v)
        ln.seen = True
    gone = 0
    for ln in have.values():  # no longer found: keep a line the user has worked on, drop the rest
        if ln.status:
            ln.seen = False
            gone += 1
        else:
            db.delete(ln)
    db.flush()
    return {"lines": len(want), "skipped_py": skipped, "gone": gone}


# ---- reading it back ------------------------------------------------------------------------------
def heads_of(ln: ItcLine) -> dict:
    """The ITC a line stands for: as the return shows it, else as the books do. Credit notes count negative."""
    a = ln.two or ln.books or {}
    s = -1 if ln.doc_type == "credit note" else 1
    return {k: r2(s * float(a.get(k) or 0)) for k in ("taxable",) + HEADS}


def totals(lines: list[ItcLine]) -> dict:
    out: dict[str, dict] = {}
    for ln in lines:
        st = effective(ln) or "open"
        t = out.setdefault(st, {"count": 0, "taxable": 0.0, **{h: 0.0 for h in HEADS}})
        t["count"] += 1
        for k, v in heads_of(ln).items():
            t[k] = r2(t[k] + v)
    return out


def line_out(ln: ItcLine, users: dict[int, str]) -> dict:
    return {"id": ln.id, "key": ln.key, "group": ln.group, "doc_type": ln.doc_type, "gstin": ln.gstin, "party": ln.party, "no": ln.doc_no,
            "date": ln.doc_date.isoformat() if ln.doc_date else None, "two": ln.two, "books": ln.books,
            "two_tax": _tax(ln.two) if ln.two else None, "books_tax": _tax(ln.books) if ln.books else None,
            "suggested": ln.suggested, "why": ln.why, "status": ln.status, "effective": effective(ln), "note": ln.note,
            "set_by": users.get(ln.set_by) if ln.set_by else None, "set_at": ln.set_at.isoformat() if ln.set_at else None,
            "bf_from_id": ln.bf_from_id, "origin_fy": ln.origin_fy, "seen": ln.seen}


def lines_of(db: Session, org_id: int, fy: str, reg: str = "") -> list[ItcLine]:
    order = {g: i for i, g in enumerate(GROUPS)}
    rows = list(db.scalars(select(ItcLine).where(ItcLine.org_id == org_id, ItcLine.reg == reg, ItcLine.fy == fy)))
    rows.sort(key=lambda ln: (not ln.seen, order.get(ln.group, 9), ln.party.lower(), ln.doc_date or date.min, ln.doc_no))
    return rows


def set_status(lines: list[ItcLine], status: str | None, note: str | None, user_id: int) -> None:
    now = datetime.now(timezone.utc)
    for ln in lines:
        ln.status = status
        if note is not None:
            ln.note = note.strip()[:500] or None
        ln.set_by, ln.set_at = user_id, now


def approve(db: Session, firm_id: int, client_id: int, org_id: int, fy: str, user_id: int, reg: str = "") -> GstApproval:
    """Every line still found must have a status (its suggestion is taken where none was set). Stores the totals as approved."""
    lines = [ln for ln in lines_of(db, org_id, fy, reg) if ln.seen]
    open_ = [ln for ln in lines if not effective(ln)]
    if open_:
        raise ValueError(f"{len(open_)} line{'s' if len(open_) != 1 else ''} still need{'s' if len(open_) == 1 else ''} a status")
    now = datetime.now(timezone.utc)
    for ln in lines:
        if not ln.status:
            ln.status, ln.set_by, ln.set_at = ln.suggested, user_id, now
    a = GstApproval(firm_id=firm_id, client_id=client_id, org_id=org_id, reg=reg, fy=fy, area="itc",
                    totals=totals(lines), approved_by=user_id)
    db.add(a)
    db.flush()
    return a


def annual_patch(db: Session, org_id: int, fy: str, reg: str = "") -> dict | None:
    """Once the review is approved, the annual ITC statement takes line 2 (ITC of the previous year claimed this year) and line 6
    (ITC of this year claimed next year) from it."""
    if not approval(db, org_id, fy, reg=reg):
        return None
    lines = [ln for ln in lines_of(db, org_id, fy, reg) if ln.seen]
    l2 = {k: 0.0 for k in ("cgst", "sgst", "igst")}
    l6 = dict(l2)
    for ln in lines:
        h = heads_of(ln)
        tgt = l2 if ln.group == "bf" and ln.status == "claimed" else l6 if ln.status == "claimed_next" else None
        if tgt is not None:
            for k in tgt:
                tgt[k] = r2(tgt[k] + h[k])
    return {"2": (l2, "ITC review (approved): lines brought forward from the previous year and marked Claimed"),
            "6": (l6, "ITC review (approved): lines marked Claimed in next FY")}


def with_patch(annual: dict, patch: dict | None) -> dict:
    if not patch:
        return annual
    comp, src = dict(annual.get("computed") or {}), dict(annual.get("sources") or {})
    for no, (v, s) in patch.items():
        comp[no], src[no] = v, s
    return {**annual, "computed": comp, "sources": src}


def annual_view(db: Session, org, fy: str, gstin: str, annual: dict) -> dict:
    """The annual ITC statement as shown: lines 2 and 6 from the approved review, lines 8 and 9 after the treatments under Checks."""
    from app.audit import regs, treat

    if not annual or gstin == regs.ALL:
        return annual
    out = with_patch(annual, annual_patch(db, org.id, fy, regs.key(db, org, gstin)))
    return with_patch(out, treat.patch(db, org, fy, gstin, out))
