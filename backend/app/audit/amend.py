"""Amendments in GSTR-2A/2B (B2BA, B2B-CDNRA / CDNRA): the supplier changed an invoice or note reported in an earlier month.

The return file holds the revised document in full. Its effect on the month of the amendment is the revised document less the original
one, so the original is looked up by supplier GSTIN and original number in every 2A/2B file of the company (any year). Each amendment
becomes two "change" documents for that month: the revised document (+) and the original one taken back (-). When the original isn't on
file, only the revised document is taken, and the row says so."""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.gst import fy_of
from app.bills.service import norm_no
from app.models import ReturnFile

KINDS = ("GSTR2B", "GSTR2A")
HEADS = ("taxable", "igst", "cgst", "sgst", "cess")
TAX = ("igst", "cgst", "sgst", "cess")
SIGN = {"b2b": 1, "debit note": 1, "credit note": -1}


def label(p: str) -> str:
    from app.audit.recon import label as _l

    return _l(p)


def pool(db: Session, org_id: int, gstin: str | None, upto: str, kinds=KINDS) -> dict:
    """Every month's 2A/2B (or GSTR-1) of the company up to the given month, for the registration a run is for."""
    from app.audit.recon import files_by_month

    q = select(ReturnFile.period).where(ReturnFile.org_id == org_id, ReturnFile.kind.in_(kinds)).distinct()
    periods = sorted(p for p in db.scalars(q) if p and p <= upto)
    if not periods:
        return {}
    return {k: f for k, f in files_by_month(db, org_id, periods, gstin).items() if k[0] in kinds}


def _index(files: dict, sign=SIGN, need_gstin=True) -> dict:
    idx: dict = defaultdict(list)
    for (kind, p), f in files.items():
        for d in (f.data or {}).get("docs") or []:
            sec = d.get("section") or ""
            base = sec[:-6] if sec.endswith(" amend") else sec
            if base in sign and (d.get("gstin") or not need_gstin):
                idx[(kind, base, d.get("gstin") or "", norm_no(d.get("no")))].append((p, d))
    for v in idx.values():
        v.sort(key=lambda x: x[0])
    return idx


def _counts(d: dict | None) -> bool:
    return d is not None and not d.get("rcm") and d.get("itc") is not False


def _itc(d: dict | None) -> float:
    return round(sum(float(d.get(h) or 0) for h in TAX), 2) if _counts(d) else 0.0


def work(db: Session, org_id: int, gstin: str | None, files: dict, periods: list[str], fy: str) -> dict:
    """For each 2A/2B of the run's months: {(kind, p): {"docs": change documents, "itc": signed ITC change by head, "rows": [...]}}."""
    if not any(((f.data or {}).get("tables") or {}).keys() & {"amend_b2b", "amend_b2b_rcm", "amend_cdn_debit", "amend_cdn_credit",
                                                              "amend_itc_not_available"}
               for (k, p), f in files.items() if k in KINDS and p in periods):
        return {}
    allf = pool(db, org_id, gstin, max(periods))
    for k, f in files.items():
        if k[0] in KINDS:
            allf.setdefault(k, f)
    idx = _index(allf)
    out: dict = {}
    for p in periods:
        for kind in KINDS:
            f = files.get((kind, p))
            if not f:
                continue
            res = {"docs": [], "itc": {h: 0.0 for h in HEADS}, "rows": []}
            for d in (f.data or {}).get("docs") or []:
                sec = d.get("section") or ""
                if not sec.endswith(" amend"):
                    continue
                new_sec, o_sec = sec[:-6], d.get("orig_section") or sec[:-6]
                orig, where = None, None
                for k2 in (kind,) + tuple(x for x in KINDS if x != kind):
                    hits = [(op, od) for op, od in idx.get((k2, o_sec, d.get("gstin"), norm_no(d.get("orig_no"))), []) if op < p]
                    if hits:
                        where, orig = hits[-1]
                        break
                rev = {**d, "section": new_sec, "amend": True, "period": p}
                res["docs"].append(rev)
                if orig is not None:
                    res["docs"].append({**orig, "section": o_sec, "amend": True, "period": p, "rcm": orig.get("rcm"), "itc": orig.get("itc"),
                                        **{h: -round(float(orig.get(h) or 0), 2) for h in HEADS}})
                for x in res["docs"][-2 if orig is not None else -1:]:
                    if _counts(x):
                        s = SIGN[x["section"]]
                        for h in HEADS:
                            res["itc"][h] = round(res["itc"][h] + s * float(x.get(h) or 0), 2)
                o_itc, r_itc = SIGN[o_sec] * _itc(orig), SIGN[new_sec] * _itc(d)
                notes = []
                if orig is None:
                    notes.append("Original not in any uploaded 2A/2B: the revised document is taken in full")
                odate = (orig or {}).get("date") or d.get("orig_date")
                if odate and fy_of(odate) != fy:
                    notes.append(f"Amends an FY {fy_of(odate)} document")
                if d.get("rcm"):
                    notes.append("Reverse charge: not in the 2A/2B ITC")
                elif d.get("itc") is False:
                    notes.append("ITC not available on the revised document")
                res["rows"].append({
                    "period": p, "month": label(p), "kind": kind.replace("GSTR", "GSTR-"), "gstin": d.get("gstin") or "",
                    "party": d.get("party") or (orig or {}).get("party") or "", "doc_type": new_sec,
                    "orig_no": d.get("orig_no") or "", "orig_date": odate, "orig_in": label(where) if where else "Not on file",
                    "no": d.get("no") or "", "date": d.get("date"), "orig_itc": o_itc, "rev_itc": r_itc, "change": round(r_itc - (o_itc if orig else 0), 2),
                    "note": "; ".join(notes)})
            if res["rows"]:
                out[(kind, p)] = res
    return out


def docs_of(amend: dict, f) -> list[dict]:
    """A 2A/2B file's documents, its amendments replaced by their change documents."""
    if f is None:
        return []
    own = [d for d in (f.data or {}).get("docs") or [] if not str(d.get("section") or "").endswith(" amend")]
    return own + (amend.get((f.kind, f.period)) or {}).get("docs", [])


def itc(amend: dict, f) -> dict | None:
    return (amend.get((f.kind, f.period)) or {}).get("itc") if f is not None else None


def detail(amend: dict) -> dict | None:
    rows = [r for v in amend.values() for r in v["rows"]]
    if not rows:
        return None
    rows.sort(key=lambda r: (r["period"], r["gstin"], r["no"]))
    return {"code": "amendments", "title": "Amendments in GSTR-2A/2B",
            "about": "Invoices and notes the supplier amended (B2BA, CDNRA). In the month of the amendment the 2A/2B ITC takes the revised "
                     "document less the original, found by supplier GSTIN and original number in the uploaded 2A/2B files of any month. "
                     "In the ITC review the revised document takes the original's place.",
            "columns": [{"key": k, "label": lb, "type": t} for k, lb, t in [
                ("month", "Month", "text"), ("kind", "Return", "text"), ("gstin", "GSTIN", "text"), ("party", "Supplier", "text"),
                ("doc_type", "Type", "text"), ("orig_no", "Original number", "text"), ("orig_date", "Original date", "date"),
                ("orig_in", "Original in", "text"), ("no", "Revised number", "text"), ("date", "Revised date", "date"),
                ("orig_itc", "Original ITC", "money"), ("rev_itc", "Revised ITC", "money"), ("change", "Change", "money"),
                ("note", "Note", "text")]],
            "rows": rows}


# ---- GSTR-1: amendments of outward supplies (tables 9A and 9C), for GSTR-9 tables 4K/4L, 5J/5K, 10 and 11 -----------------
R1_SIGN = {"b2b": 1, "b2b_rcm": 1, "sez": 1, "b2cl": 1, "exp": 1, "debit note": 1, "credit note": -1}


def r1_changes(db: Session, org_id: int, gstin: str | None, files: dict, upto: str) -> list[dict]:
    """Each amendment in the given GSTR-1 files: revised less original (signed: a larger credit note is a reduction), the original found
    by recipient GSTIN and original number in any GSTR-1 of the company."""
    mine = {k: f for k, f in files.items() if k[0] == "GSTR1"}
    if not any(str(d.get("section") or "").endswith(" amend") for f in mine.values() for d in (f.data or {}).get("docs") or []):
        return []
    allf = pool(db, org_id, gstin, upto, ("GSTR1",))
    for k, f in mine.items():
        allf.setdefault(k, f)
    idx = _index(allf, R1_SIGN, need_gstin=False)
    out = []
    for (_, p), f in sorted(mine.items(), key=lambda x: x[0][1]):
        for d in (f.data or {}).get("docs") or []:
            sec = str(d.get("section") or "")
            if not sec.endswith(" amend"):
                continue
            new, o_sec = sec[:-6], d.get("orig_section") or sec[:-6]
            if new not in R1_SIGN or o_sec not in R1_SIGN:
                continue
            hits = [(op, od) for op, od in idx.get(("GSTR1", o_sec, d.get("gstin") or "", norm_no(d.get("orig_no"))), []) if op < p]
            orig = hits[-1][1] if hits else None
            ch = {h: round(R1_SIGN[new] * float(d.get(h) or 0) - (R1_SIGN[o_sec] * float(orig.get(h) or 0) if orig else 0), 2)
                  for h in HEADS}
            taxed = any(float(x.get(h) or 0) for x in (d, orig or {}) for h in TAX)
            out.append({"period": p, "section": new, "no": d.get("no"), "orig_no": d.get("orig_no"),
                        "orig_date": (orig or {}).get("date") or d.get("orig_date"), "found": orig is not None,
                        "taxed": taxed and new != "b2b_rcm", **ch})
    return out
