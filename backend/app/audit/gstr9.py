"""GSTR-9 (annual return) and GSTR-9C (reconciliation statement) worked out from the year's approved reconciliations.

Sources: the GSTR-1, GSTR-3B and GSTR-2B files uploaded for the year, the latest returns-vs-books run (annual ITC statement, books
ITC), the approved ITC review (claimed next year, lapsed, brought forward) and, for GSTR-9C, the financial statements of the year
when they have been prepared in the app. Any figure can be changed by hand with a reason; figures the app cannot know (tax paid in
cash, demands, late fee...) are typed in the same way.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import itc_review as ir
from app.audit.fetch import r2
from app.audit.recon import _t, annual_rows, files_by_month, fy_months, plus
from app.models import Org, ReturnReco

H = ("taxable", "cgst", "sgst", "igst", "cess")  # GSTR-9's column order
TAXH = H[1:]
ZERO = {k: 0.0 for k in H}


def _z(*keys) -> dict:
    return {k: 0.0 for k in keys}


def _sum(*vals: dict | None, sign: list[int] | None = None) -> dict:
    out = dict(ZERO)
    for i, v in enumerate(vals):
        s = sign[i] if sign else 1
        for k in H:
            out[k] = r2(out[k] + s * float((v or {}).get(k) or 0))
    return out


def _nz(v: dict | None) -> bool:
    return any(abs(float((v or {}).get(k) or 0)) > 0.005 for k in ("taxable", "igst", "cgst", "sgst", "cess"))


def _docs(files: dict, kind: str, months: list[str]) -> list[dict]:
    out = []
    for p in months:
        f = files.get((kind, p))
        out += ((f.data or {}).get("docs") or []) if f else []
    return out


# ---- sources -------------------------------------------------------------------------------------------
class Sources:
    def __init__(self, db: Session, org_id: int, fy: str, gstin: str = ""):
        from app.audit import regs
        from app.audit.recon import recos_for
        from app.models import Org

        org = db.get(Org, org_id)
        self.gstin = gstin or regs.main_gstin(db, org)
        self.reg = regs.key(db, org, self.gstin)
        self.db, self.org_id, self.fy = db, org_id, fy
        self.months = fy_months(fy)
        self.files = files_by_month(db, org_id, self.months, self.gstin)
        self.reco = next(iter(recos_for(db, org_id, fy, self.gstin, ("ready", "partial"))), None)
        self.lines = [ln for ln in ir.lines_of(db, org_id, fy, self.reg) if ln.seen]
        self.have = {k: sum(1 for p in self.months if (k, p) in self.files) for k in ("GSTR1", "GSTR3B", "GSTR2B", "GSTR2A")}

    def r1(self, *keys) -> dict:
        return _sum(*(_t(self.files.get(("GSTR1", p)), *keys) for p in self.months))

    def b3(self, *keys) -> dict:
        return _sum(*(_t(self.files.get(("GSTR3B", p)), *keys) for p in self.months))

    def two(self, *keys) -> dict:
        """From each month's GSTR-2B (or 2A where no 2B was uploaded)."""
        return _sum(*(_t(self.files.get(("GSTR2B", p)) or self.files.get(("GSTR2A", p)), *keys) for p in self.months))

    def books9(self, code: str) -> dict | None:
        v = (((self.reco.result or {}).get("gstr9_books") or {}).get(code)) if self.reco else None
        return {**ZERO, **{k: float(v.get(k) or 0) for k in H}} if v else None

    def r1_hsn(self) -> tuple[list[dict], int]:
        """GSTR-1 Table 12 (HSN summary) of the year's months, added up, and how many months had one."""
        from app.audit.returns import hsn_merge

        rows, n = [], 0
        for p in self.months:
            f = self.files.get(("GSTR1", p))
            got = ((f.data or {}).get("hsn") or []) if f else []
            n += 1 if got else 0
            rows += got
        return hsn_merge(rows), n

    def books_hsn(self, side: str) -> list[dict] | None:
        v = ((self.reco.result or {}).get("hsn_books") or {}) if self.reco else {}
        return v.get(side) if side in v else None

    def r1_docs(self, section: str) -> list[dict]:
        return [d for d in _docs(self.files, "GSTR1", self.months) if d.get("section") == section]

    def annual(self) -> dict[str, dict]:
        """The annual ITC statement's lines as shown (hand changes and the approved review applied)."""
        if not self.reco or not self.reco.result:
            return {}
        a = ir.annual_view(self.db, self.db.get(Org, self.org_id), self.fy, self.gstin, self.reco.result.get("annual") or {})
        return {r["key"]: r["value"] for r in annual_rows(a, self.reco.overrides)}

    def books_itc(self) -> dict | None:
        for t in ((self.reco.result or {}).get("tables") or []) if self.reco else []:
            if t["code"] == "itc_books":
                vals = {m["key"]: (t["total"][i][1] or 0.0) for i, m in enumerate(t["measures"])}
                return {"taxable": 0.0, **{k: float(vals.get(k) or 0) for k in TAXH}}
        return None

    def review(self, pick) -> dict:
        out = dict(ZERO)
        for ln in self.lines:
            if pick(ln):
                h = ir.heads_of(ln)
                for k in H:
                    out[k] = r2(out[k] + h[k])
        return out


def fs_turnover(db: Session, org_id: int, fy: str) -> tuple[float, str] | None:
    """Revenue from operations in the year's financial statements prepared in the app, if a set covers exactly this year."""
    from app.fs import service as fss
    from app.fs.catalog import SUBS, format_of
    from app.models import Client, FsSet

    y = int(fy[:4])
    s = db.scalar(select(FsSet).where(FsSet.org_id == org_id, FsSet.period_from == date(y, 4, 1), FsSet.period_to == date(y + 1, 3, 31))
                  .order_by(FsSet.id.desc()))
    if not s or not fss.active_tb(db, s, "cur"):
        return None
    client = db.get(Client, s.client_id)
    lgs = fss.ledgers(db, s, format_of(client.entity_type), client.entity_type)
    amt = -sum(float(o["cur"]) for o in lgs if o.get("sub") and SUBS.get(o["sub"], ("",))[0] == "revenue")
    unmapped = sum(1 for o in lgs if not o.get("sub"))
    return r2(amt), (f"Financial statements of the year: ledgers mapped to Revenue from operations"
                     + (f" ({unmapped} ledgers are not mapped yet)" if unmapped else "") + ("" if s.status == "final" else ", not finalised"))


# ---- the forms ---------------------------------------------------------------------------------------------
# (code, text, op): op "" = a figure (worked out or typed), "=" a total worked out from others, "in" a figure to type in
GSTR9 = [
    ("P2", "Pt. II  Details of outward and inward supplies made during the financial year", "head"),
    ("4", "4. Outward supplies on which tax is payable, and inward supplies on reverse charge", "head"),
    ("4A", "(A) Supplies made to un-registered persons (B2C)", ""),
    ("4B", "(B) Supplies made to registered persons (B2B)", ""),
    ("4C", "(C) Zero rated supply (Export) on payment of tax (except supplies to SEZs)", ""),
    ("4D", "(D) Supply to SEZs on payment of tax", ""),
    ("4E", "(E) Deemed Exports", "in"),
    ("4F", "(F) Advances on which tax has been paid but invoice has not been issued", "in"),
    ("4G", "(G) Inward supplies on which tax is to be paid on reverse charge basis", ""),
    ("4H", "(H) Sub-total (A to G above)", "="),
    ("4I", "(I) Credit Notes issued in respect of transactions specified in (B) to (E) above (-)", ""),
    ("4J", "(J) Debit Notes issued in respect of transactions specified in (B) to (E) above (+)", ""),
    ("4K", "(K) Supplies / tax declared through Amendments (+)", "in"),
    ("4L", "(L) Supplies / tax reduced through Amendments (-)", "in"),
    ("4M", "(M) Sub-total (I to L above)", "="),
    ("4N", "(N) Supplies and advances on which tax is to be paid (H + M) above", "="),
    ("5", "5. Outward supplies on which tax is not payable", "head"),
    ("5A", "(A) Zero rated supply (Export) without payment of tax", ""),
    ("5B", "(B) Supply to SEZs without payment of tax", ""),
    ("5C", "(C) Supplies on which tax is to be paid by the recipient on reverse charge basis", ""),
    ("5D", "(D) Exempted", ""),
    ("5E", "(E) Nil Rated", ""),
    ("5F", "(F) Non-GST supply", ""),
    ("5G", "(G) Sub-total (A to F above)", "="),
    ("5H", "(H) Credit Notes issued in respect of transactions specified in A to F above (-)", "in"),
    ("5I", "(I) Debit Notes issued in respect of transactions specified in A to F above (+)", "in"),
    ("5J", "(J) Supplies declared through Amendments (+)", "in"),
    ("5K", "(K) Supplies reduced through Amendments (-)", "in"),
    ("5L", "(L) Sub-Total (H to K above)", "="),
    ("5M", "(M) Turnover on which tax is not to be paid (G + L) above", "="),
    ("5N", "(N) Total Turnover (including advances) (4N + 5M - 4G) above", "="),
    ("P3", "Pt. III  Details of ITC for the financial year", "head"),
    ("6", "6. Details of ITC availed during the financial year", "head"),
    ("6A", "(A) Total amount of input tax credit availed through FORM GSTR-3B (sum total of Table 4A of FORM GSTR-3B)", ""),
    ("6B", "(B) Inward supplies (other than imports and inward supplies liable to reverse charge but includes services received from SEZs)", ""),
    ("6C", "(C) Inward supplies received from unregistered persons liable to reverse charge (other than B above) on which tax is paid & ITC availed", "in"),
    ("6D", "(D) Inward supplies received from registered persons liable to reverse charge (other than B above) on which tax is paid and ITC availed", ""),
    ("6E", "(E) Import of goods (including supplies from SEZs)", ""),
    ("6F", "(F) Import of services (excluding inward supplies from SEZs)", ""),
    ("6G", "(G) Input Tax credit received from ISD", ""),
    ("6H", "(H) Amount of ITC reclaimed (other than B above) under the provisions of the Act", ""),
    ("6I", "(I) Sub-total (B to H above)", "="),
    ("6J", "(J) Difference (I - A) above", "="),
    ("6K", "(K) Transition Credit through TRAN-I (including revisions if any)", "in"),
    ("6L", "(L) Transition Credit through TRAN-II", "in"),
    ("6M", "(M) Any other ITC availed but not specified above", "in"),
    ("6N", "(N) Sub-total (K to M above)", "="),
    ("6O", "(O) Total ITC availed (I + N) above", "="),
    ("7", "7. Details of ITC reversed and Ineligible ITC for the financial year", "head"),
    ("7A", "(A) As per Rule 37", ""),
    ("7B", "(B) As per Rule 39", "in"),
    ("7C", "(C) As per Rule 42", ""),
    ("7D", "(D) As per Rule 43", "in"),
    ("7E", "(E) As per section 17(5)", ""),
    ("7F", "(F) Reversal of TRAN-I credit", "in"),
    ("7G", "(G) Reversal of TRAN-II credit", "in"),
    ("7H", "(H) Other reversals", ""),
    ("7I", "(I) Total ITC Reversed (Sum of A to H above)", "="),
    ("7J", "(J) Net ITC Available for Utilization (6O - 7I)", "="),
    ("8", "8. Other ITC related information", "head"),
    ("8A", "(A) ITC as per GSTR-2B (Table 3 & 5 thereof)", ""),
    ("8B", "(B) ITC as per sum total of 6(B) and 6(H) above", "="),
    ("8C", "(C) ITC on inward supplies (other than imports and RCM) received during the year but availed in the next financial year", ""),
    ("8D", "(D) Difference [A - (B + C)]", "="),
    ("8E", "(E) ITC available but not availed", ""),
    ("8F", "(F) ITC available but ineligible", ""),
    ("8G", "(G) IGST paid on import of goods (including supplies from SEZ)", "in"),
    ("8H", "(H) IGST credit availed on import of goods (as per 6(E) above)", "="),
    ("8I", "(I) Difference (G - H)", "="),
    ("8J", "(J) ITC available but not availed on import of goods (Equal to I)", "="),
    ("8K", "(K) Total ITC to be lapsed in current financial year (E + F + J)", "="),
    ("P4", "Pt. IV  Details of tax paid as declared in returns filed during the financial year", "head"),
    ("9T", "9. Tax payable (4N)", "="),
    ("9C", "9. Paid through cash", "in"),
    ("9I", "9. Paid through ITC", "in"),
    ("P5", "Pt. V  Transactions for the financial year declared in returns of April to September of the next year, or upto the annual return", "head"),
    ("10", "10. Supplies / tax declared through Amendments (+) (net of debit notes)", "in"),
    ("11", "11. Supplies / tax reduced through Amendments (-) (net of credit notes)", "in"),
    ("12", "12. Reversal of ITC availed during previous financial year", "in"),
    ("13", "13. ITC availed for the previous financial year", ""),
    ("14", "14. Differential tax paid on account of declaration in 10 & 11 above", "in"),
    ("P6", "Pt. VI  Other information", "head"),
    ("15", "15. Demands and refunds (enter in the portal; total shown here for the record)", "in"),
    ("17", "17. HSN wise summary of outward supplies (enter from the GSTR-1 HSN summary)", "in"),
    ("18", "18. HSN wise summary of inward supplies (enter from the purchase register)", "in"),
    ("19", "19. Late fee payable and paid", "in"),
]

GSTR9C = [
    ("5", "5. Reconciliation of turnover declared in audited Annual Financial Statement with turnover declared in Annual Return (GSTR-9)", "head"),
    ("5A", "(A) Turnover (including exports) as per audited financial statements for the State / UT", ""),
    ("5B", "(B) Unbilled revenue at the beginning of Financial Year (+)", "in"),
    ("5C", "(C) Unadjusted advances at the end of the Financial Year (+)", "in"),
    ("5D", "(D) Deemed Supply under Schedule I (+)", "in"),
    ("5E", "(E) Credit Notes issued after the end of the financial year but reflected in the annual return (+)", "in"),
    ("5F", "(F) Trade Discounts accounted for in the audited Annual Financial Statement but are not permissible under GST (+)", "in"),
    ("5G", "(G) Turnover from April 2017 to June 2017 (-)", "in"),
    ("5H", "(H) Unbilled revenue at the end of Financial Year (-)", "in"),
    ("5I", "(I) Unadjusted Advances at the beginning of the Financial Year (-)", "in"),
    ("5J", "(J) Credit notes accounted for in the audited Annual Financial Statement but are not permissible under GST (-)", "in"),
    ("5K", "(K) Adjustments on account of supply of goods by SEZ units to DTA Units (-)", "in"),
    ("5L", "(L) Turnover for the period under composition scheme (-)", "in"),
    ("5M", "(M) Adjustments in turnover under section 15 and rules thereunder (+/-)", "in"),
    ("5N", "(N) Adjustments in turnover due to foreign exchange fluctuations (+/-)", "in"),
    ("5O", "(O) Adjustments in turnover due to reasons not listed above (+/-)", "in"),
    ("5P", "(P) Annual turnover after adjustments as above", "="),
    ("5Q", "(Q) Turnover as declared in Annual Return (GSTR-9)", "="),
    ("5R", "(R) Un-Reconciled turnover (Q - P)", "="),
    ("7", "7. Reconciliation of Taxable Turnover", "head"),
    ("7A", "(A) Annual turnover after adjustments (from 5P above)", "="),
    ("7B", "(B) Value of Exempted, Nil Rated, Non-GST supplies, No-Supply turnover", "="),
    ("7C", "(C) Zero rated supplies without payment of tax", "="),
    ("7D", "(D) Supplies on which tax is to be paid by the recipient on reverse charge basis", "="),
    ("7E", "(E) Taxable turnover as per adjustments above (A-B-C-D)", "="),
    ("7F", "(F) Taxable turnover as per liability declared in Annual Return (GSTR-9)", "="),
    ("7G", "(G) Unreconciled taxable turnover (F-E)", "="),
    ("9", "9. Reconciliation of rate wise liability and amount payable thereon (totals; the rate-wise rows are entered in the portal)", "head"),
    ("9P", "(P) Total amount to be paid as per tables above", ""),
    ("9Q", "(Q) Total amount paid as declared in Annual Return (GSTR-9)", "="),
    ("9R", "(R) Un-reconciled payment of amount (P - Q)", "="),
    ("12", "12. Reconciliation of Net Input Tax Credit (ITC)", "head"),
    ("12A", "(A) ITC availed as per audited Annual Financial Statement for the State / UT", ""),
    ("12B", "(B) ITC booked in earlier Financial Years claimed in current Financial Year (+)", ""),
    ("12C", "(C) ITC booked in current Financial Year to be claimed in subsequent Financial Years (-)", ""),
    ("12D", "(D) ITC availed as per audited financial statements or books of account (A+B-C)", "="),
    ("12E", "(E) ITC claimed in Annual Return (GSTR-9)", "="),
    ("12F", "(F) Un-reconciled ITC (E - D)", "="),
]
AMOUNT_ROWS = {c for c, *_ in GSTR9C if c[0] in "57"}  # one figure (value of supplies), not tax heads


def _form_rows(spec, worked: dict[str, tuple[dict, str]], totals, overrides: dict, amount_rows=frozenset()) -> list[dict]:
    """The form in order: worked-out figures, typed-in figures and totals, hand changes applied."""
    vals: dict[str, dict] = {}
    out = []
    for code, text, op in spec:
        if op == "head":
            out.append({"code": code, "text": text, "kind": "head"})
            continue
        amount = code in amount_rows
        o = overrides.get(code)
        if op == "=":
            v, src = totals(code, vals)
            comp = v
        else:
            comp, src = worked.get(code, (dict(ZERO), "Type it in" if op == "in" else ""))
            v = comp
        if o and op != "=":
            v = {k: r2(float(o.get(k) or 0)) for k in H}
        v = {k: r2(float(v.get(k) or 0)) for k in H}
        vals[code] = v
        out.append({"code": code, "text": text, "kind": "total" if op == "=" else "entry" if op == "in" else "worked", "amount": amount,
                    "value": v, "computed": {k: r2(float(comp.get(k) or 0)) for k in H}, "changed": bool(o) and op != "=",
                    "note": (o or {}).get("note") or "", "by": (o or {}).get("by"), "source": src})
    return out


def _add(vals, *codes, minus=()):
    return _sum(*(vals.get(c) for c in codes + tuple(minus)), sign=[1] * len(codes) + [-1] * len(minus))


def _r1_amends(s: Sources) -> dict[str, tuple[dict, str]]:
    """4K/4L and 5J/5K: amendments (GSTR-1 tables 9A, 9C) in this year's GSTR-1 of documents dated in the year; 10/11: amendments of
    this year's documents in next year's April to November GSTR-1. Read from GSTR-1 JSON files (PDF and Excel summaries don't list them)."""
    from app.audit import amend

    fy0, fy1 = s.months[0] + "-01", f"{int(s.fy[:4]) + 1}-03-31"
    nxt = fy_months(f"{int(s.fy[:4]) + 1}-{str(int(s.fy[:4]) + 2)[2:]}")[:8]
    later = files_by_month(s.db, s.org_id, nxt, s.gstin)
    this = amend.r1_changes(s.db, s.org_id, s.gstin, {k: f for k, f in s.files.items() if k[0] == "GSTR1"}, s.months[-1])
    then = amend.r1_changes(s.db, s.org_id, s.gstin, {k: f for k, f in later.items() if k[0] == "GSTR1"}, nxt[-1])
    if not this and not then:
        return {}
    acc: dict[str, dict] = {c: dict(ZERO) for c in ("4K", "4L", "5J", "5K", "10", "11")}
    n: dict[str, int] = {c: 0 for c in acc}
    for rows, nextyear in ((this, False), (then, True)):
        for c in rows:
            dated = c.get("orig_date") or ""
            if dated and not (fy0 <= dated <= fy1):
                continue  # an earlier year's document: that year's tables 10 and 11 had it
            size = sum(c[h] for h in TAXH) if c["taxed"] else c["taxable"]
            if abs(size) < 0.005 and abs(c["taxable"]) < 0.005:
                continue
            up = (size if abs(size) >= 0.005 else c["taxable"]) > 0
            code = ("10" if up else "11") if nextyear else (("4K" if up else "4L") if c["taxed"] else ("5J" if up else "5K"))
            for h in H:
                acc[code][h] = r2(acc[code][h] + (c.get(h) or 0) * (1 if up else -1))  # the form takes reductions as positive figures
            n[code] += 1
    lab = {"4K": "amendments that raised taxable supplies", "4L": "amendments that reduced taxable supplies",
           "5J": "amendments that raised supplies without tax", "5K": "amendments that reduced supplies without tax",
           "10": "amendments in next year's April to November GSTR-1 that raised this year's supplies",
           "11": "amendments in next year's April to November GSTR-1 that reduced this year's supplies"}
    out = {}
    for code, v in acc.items():
        if code in ("5J", "5K"):
            v = {**v, **_z(*TAXH)}
        out[code] = (v, f"GSTR-1 JSON, tables 9A and 9C: {n[code]} {lab[code]} (revised less original)" if n[code] else
                     "GSTR-1 JSON: no such amendment (type it in if a PDF or Excel GSTR-1 had one)")
    return out


def gstr9(src: Sources, overrides: dict | None) -> list[dict]:
    s = src
    w: dict[str, tuple[dict, str]] = {}
    n1, n3 = s.have["GSTR1"], s.have["GSTR3B"]
    g1, g3 = f"GSTR-1 ({n1} of 12 months)", f"GSTR-3B ({n3} of 12 months)"
    w["4A"] = (s.r1("b2cl", "b2cs"), f"{g1}: B2C large and B2C others")
    w["4B"] = (s.r1("b2b"), f"{g1}: B2B, other than reverse charge and SEZ")
    exp, sez = s.r1_docs("exp"), s.r1_docs("sez")
    paid = lambda d: (d.get("igst") or 0) > 0  # noqa: E731
    w["4C"] = (_sum(*[d for d in exp if paid(d)]), f"{g1}: export invoices with IGST")
    w["4D"] = (_sum(*[d for d in sez if paid(d)]), f"{g1}: SEZ invoices with IGST")
    w["4G"] = (s.b3("3.1d"), f"{g3}: Table 3.1(d), inward supplies on reverse charge")
    notes = _docs(s.files, "GSTR1", s.months)
    w["4I"] = (_sum(*[d for d in notes if d.get("section") == "credit note"]), f"{g1}: credit notes (CDNR and CDNUR)")
    w["4J"] = (_sum(*[d for d in notes if d.get("section") == "debit note"]), f"{g1}: debit notes (CDNR and CDNUR)")
    for code, (v, src) in _r1_amends(s).items():
        w[code] = (v, src)
    w["5A"] = ({**_sum(*[d for d in exp if not paid(d)]), **_z(*TAXH)}, f"{g1}: export invoices without IGST (under LUT)")
    w["5B"] = ({**_sum(*[d for d in sez if not paid(d)]), **_z(*TAXH)}, f"{g1}: SEZ invoices without IGST")
    w["5C"] = ({**s.r1("b2b_rcm"), **_z(*TAXH)}, f"{g1}: B2B supplies where the recipient pays tax")
    w["5D"] = (s.r1("exempt"), f"{g1}: Table 8, exempted")
    w["5E"] = (s.r1("nil"), f"{g1}: Table 8, nil rated")
    w["5F"] = (s.r1("nongst"), f"{g1}: Table 8, non-GST")
    w["6A"] = (s.b3("4A1", "4A2", "4A3", "4A4", "4A5"), f"{g3}: Table 4A, all rows")
    w["6B"] = (s.b3("4A5"), f"{g3}: Table 4A(5). Split it between inputs, capital goods and input services in the portal")
    unreg = s.books9("6C")
    if unreg is not None and _nz(unreg):
        w["6C"] = (unreg, "Books: reverse charge on bills and expenses from suppliers without a GSTIN (as in Returns vs books)")
        w["6D"] = (_sum(s.b3("4A3"), unreg, sign=[1, -1]), f"{g3}: Table 4A(3) less 6C (reverse charge from unregistered persons)")
    else:
        w["6D"] = (s.b3("4A3"), f"{g3}: Table 4A(3). Move to 6C what was paid on supplies from unregistered persons")
    w["6E"] = (s.b3("4A1"), f"{g3}: Table 4A(1)")
    w["6F"] = (s.b3("4A2"), f"{g3}: Table 4A(2)")
    w["6G"] = (s.b3("4A4"), f"{g3}: Table 4A(4)")
    w["6H"] = (s.b3("4D1"), f"{g3}: Table 4D(1), ITC reclaimed")
    an = s.annual()
    ann = lambda k: {"taxable": 0.0, **{h: float((an.get(k) or {}).get(h) or 0) for h in ("cgst", "sgst", "igst")}, "cess": 0.0}  # noqa: E731
    w["7A"] = (ann("9"), "Annual ITC statement, line 9 (Rule 37, worked out on the books)")
    w["7C"] = (ann("10"), "Annual ITC statement, line 10 (Rule 42/43)")
    w["7E"] = (ann("8"), "Annual ITC statement, line 8 (blocked credit under section 17(5))")
    rev3b = s.b3("4B1", "4B2")
    rest = _sum(rev3b, w["7A"][0], w["7C"][0], w["7E"][0], sign=[1, -1, -1, -1])
    w["7H"] = ({k: max(0.0, v) for k, v in rest.items()}, f"{g3}: Table 4B reversals, less 7A, 7C and 7E")
    w["8A"] = (_sum(ann("1"), ann("7"), sign=[1, -1]), "Annual ITC statement: line 1 (GSTR-2B) less line 7 (credit notes)")
    impg = s.two("impg")
    if _nz(impg):
        w["8G"] = (impg, "GSTR-2B: IMPG and IMPGSEZ, bills of entry of the year")
    w["8C"] = (s.review(lambda ln: ln.status == "claimed_next"), "ITC review: lines marked Claimed in next FY")
    w["8E"] = (s.review(lambda ln: ln.status in ("lapsed", "carried_forward") and ln.group != "bf"),
               "ITC review: lines of this year marked Lapsed or Carried forward")
    w["8F"] = (s.b3("4D2"), f"{g3}: Table 4D(2), ineligible ITC")
    cash, used, fee = s.b3("6.1_cash"), s.b3("6.1_itc"), s.b3("6.1_fee")
    if _nz(cash) or _nz(used):
        w["9C"] = ({**cash, "taxable": 0.0}, f"{g3}: Table 6.1, tax paid in cash")
        w["9I"] = ({**used, "taxable": 0.0}, f"{g3}: Table 6.1, tax paid through ITC, by the tax it paid")
    if _nz(fee):
        w["19"] = ({**fee, "taxable": 0.0}, f"{g3}: Table 6.1, late fee paid in cash")
    w["13"] = (s.review(lambda ln: ln.status == "claimed_next"), "ITC review: lines marked Claimed in next FY (as 8C)")

    def totals(code, v):
        t = {
            "4H": (_add(v, "4A", "4B", "4C", "4D", "4E", "4F", "4G"), "4A to 4G"),
            "4M": (_add(v, "4J", "4K", minus=("4I", "4L")), "4J + 4K - 4I - 4L"),
            "4N": (_add(v, "4H", "4M"), "4H + 4M"),
            "5G": (_add(v, "5A", "5B", "5C", "5D", "5E", "5F"), "5A to 5F"),
            "5L": (_add(v, "5I", "5J", minus=("5H", "5K")), "5I + 5J - 5H - 5K"),
            "5M": (_add(v, "5G", "5L"), "5G + 5L"),
            "5N": ({**_add(v, "4N", "5M", minus=("4G",)), **_z(*TAXH)}, "4N + 5M - 4G (value)"),
            "6I": (_add(v, "6B", "6C", "6D", "6E", "6F", "6G", "6H"), "6B to 6H"),
            "6J": (_add(v, "6I", minus=("6A",)), "6I - 6A: should be nil"),
            "6N": (_add(v, "6K", "6L", "6M"), "6K to 6M"),
            "6O": (_add(v, "6I", "6N"), "6I + 6N"),
            "7I": (_add(v, "7A", "7B", "7C", "7D", "7E", "7F", "7G", "7H"), "7A to 7H"),
            "7J": (_add(v, "6O", minus=("7I",)), "6O - 7I"),
            "8B": (_add(v, "6B", "6H"), "6B + 6H"),
            "8D": (_add(v, "8A", minus=("8B", "8C")), "8A - (8B + 8C)"),
            "8H": (_add(v, "6E"), "as 6E"),
            "8I": (_add(v, "8G", minus=("8H",)), "8G - 8H"),
            "8J": (_add(v, "8I"), "as 8I"),
            "8K": (_add(v, "8E", "8F", "8J"), "8E + 8F + 8J"),
            "9T": ({**_add(v, "4N"), "taxable": 0.0}, "tax on 4N"),
        }
        return t[code]
    return _form_rows(GSTR9, w, totals, overrides or {})


def gstr9c(src: Sources, nine: list[dict], overrides: dict | None, fs: tuple[float, str] | None) -> list[dict]:
    g = {r["code"]: r["value"] for r in nine if r.get("value")}
    w: dict[str, tuple[dict, str]] = {}
    w["5A"] = ({**ZERO, "taxable": fs[0]}, fs[1]) if fs else (dict(ZERO), "Prepare the year's financial statements in the app, or type it in")
    bi = src.books_itc()
    w["12A"] = (bi, "Books: ITC on bills, expenses and vendor credits of the year (as in Returns vs books)") if bi else \
        (dict(ZERO), "Run Returns vs books for the year, or type it in")
    w["12B"] = (src.review(lambda ln: ln.group == "bf" and ln.status == "claimed"), "ITC review: lines brought forward from the PY and claimed")
    w["12C"] = (src.review(lambda ln: ln.books is not None and ln.group != "bf" and ln.status in ("claimed_next", "carried_forward")),
                "ITC review: lines in this year's books marked Claimed in next FY or Carried forward")
    w["9P"] = ({**g.get("9T", ZERO)}, "As the tax payable in GSTR-9 (4N); change it to the rate-wise working")

    def val(x):
        return {**ZERO, "taxable": x}

    def totals(code, v):
        a = lambda c: v.get(c, ZERO)["taxable"]  # noqa: E731
        t = {
            "5P": (val(a("5A") + sum(a(c) for c in "5B 5C 5D 5E 5F".split()) - sum(a(c) for c in "5G 5H 5I 5J 5K 5L".split())
                       + a("5M") + a("5N") + a("5O")), "5A + 5B to 5F - 5G to 5L +/- 5M to 5O"),
            "5Q": (val(g.get("5N", ZERO)["taxable"]), "GSTR-9 table 5N"),
            "5R": (val(a("5Q") - a("5P")), "5Q - 5P"),
            "7A": (val(a("5P")), "5P"),
            "7B": (val(sum(g.get(c, ZERO)["taxable"] for c in ("5D", "5E", "5F"))), "GSTR-9 5D + 5E + 5F"),
            "7C": (val(sum(g.get(c, ZERO)["taxable"] for c in ("5A", "5B"))), "GSTR-9 5A + 5B"),
            "7D": (val(g.get("5C", ZERO)["taxable"]), "GSTR-9 5C"),
            "7E": (val(a("7A") - a("7B") - a("7C") - a("7D")), "7A - 7B - 7C - 7D"),
            "7F": (val(g.get("4N", ZERO)["taxable"] - g.get("4G", ZERO)["taxable"]), "GSTR-9 4N - 4G (value)"),
            "7G": (val(a("7F") - a("7E")), "7F - 7E"),
            "9Q": (_sum(g.get("9C"), g.get("9I")), "GSTR-9 table 9, paid through cash and ITC"),
            "9R": (_add(v, "9P", minus=("9Q",)), "9P - 9Q"),
            "12D": (_add(v, "12A", "12B", minus=("12C",)), "12A + 12B - 12C"),
            "12E": ({**g.get("7J", ZERO), "taxable": 0.0}, "GSTR-9 7J"),
            "12F": (_add(v, "12E", minus=("12D",)), "12E - 12D"),
        }
        return t[code]
    return _form_rows(GSTR9C, w, totals, overrides or {}, AMOUNT_ROWS)


def hsn_tables(s: Sources) -> dict:
    """GSTR-9 Table 17 (outward, from GSTR-1 Table 12; the books where no GSTR-1 HSN summary is on file) and
    Table 18 (inward, from the books' bills and expenses), with the books' outward summary beside 17 to compare."""
    r1, n = s.r1_hsn()
    out_books, in_books = s.books_hsn("outward"), s.books_hsn("inward")
    if r1:
        t17 = {"rows": r1, "source": f"GSTR-1 Table 12, HSN summary ({n} of 12 months)", "books": out_books or []}
    else:
        t17 = {"rows": out_books or [], "books": [],
               "source": "Books: sales invoices less credit notes by HSN/SAC (no GSTR-1 HSN summary on file: upload the GSTR-1 JSON or Excel"
                         " and press Read GST returns again)" if out_books is not None else "Nothing on file: run Returns vs books again"}
    t18 = {"rows": in_books or [], "books": [],
           "source": "Books: bills and expenses with tax, less vendor credits, by HSN/SAC" if in_books is not None
           else "Nothing on file: run Returns vs books again"}
    return {"17": t17, "18": t18, "months_with_hsn": n}


def gate(db: Session, org_id: int, fy: str, reg: str = "") -> list[str]:
    """What is still missing before GSTR-9 can be prepared."""
    out = []
    if not ir.approval(db, org_id, fy, "gstr1", reg):
        out.append("GSTR-1 vs books is not approved yet")
    if not ir.approval(db, org_id, fy, "itc", reg):
        out.append("The ITC review is not approved yet")
    return out


def prepare(db: Session, org_id: int, fy: str, overrides: dict | None, gstin: str = "") -> dict:
    src = Sources(db, org_id, fy, gstin)
    ov = overrides or {}
    nine = gstr9(src, ov.get("gstr9"))
    fs = fs_turnover(db, org_id, fy)
    several = False
    if fs:
        from app.audit import regs
        from app.models import Org

        several = len(regs.registrations(db, db.get(Org, org_id))) > 1
    c = gstr9c(src, nine, ov.get("gstr9c"), None if several else fs)
    warnings = ["The financial statements' turnover is the whole company's, across its GSTINs: enter this GSTIN's share of it in "
                "GSTR-9C by hand"] if several else []
    warnings += [f"{k.replace('GSTR', 'GSTR-')} is uploaded for {n} of 12 months" for k, n in src.have.items() if k != "GSTR2A" and 0 < n < 12]
    if not src.reco:
        warnings.append("No Returns vs books run for the year: lines from the annual ITC statement and the books are nil")
    for r in nine:
        if r["code"] in ("6J", "8D") and any(abs(r["value"][k]) > 1 for k in TAXH):
            warnings.append(f"GSTR-9 {r['code']} is not nil: {r['source']}")
    hsn = hsn_tables(src)
    if 0 < hsn["months_with_hsn"] < src.have["GSTR1"]:
        warnings.append(f"GSTR-1 HSN summary is on file for {hsn['months_with_hsn']} of {src.have['GSTR1']} GSTR-1 months: Table 17 is short "
                        "(PDFs carry no HSN; upload the JSON or Excel for those months)")
    return {"fy": fy, "gstr9": nine, "gstr9c": c, "hsn": hsn, "have": src.have, "warnings": warnings,
            "reco_id": src.reco.id if src.reco else None, "gstin": src.gstin}
