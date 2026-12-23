"""Reading GST returns for the returns-vs-books reconciliation: GSTR-1, GSTR-3B, GSTR-2A and GSTR-2B.

Accepted: the portal JSON, the portal/offline-tool Excel, and the portal PDF (GSTR-1 and GSTR-3B; table totals only).
Each file comes back as {kind, gstin, period "YYYY-MM", source, tables, docs, warnings}:
  tables: section -> {"taxable", "igst", "cgst", "sgst", "cess"} (GSTR-1 sections, GSTR-3B rows such as "3.1a", "4A5", or the
          2A/2B "b2b", "cdn_credit", ...)
  docs:   invoice-level rows where the file has them (GSTR-1 JSON/Excel, GSTR-2A/2B), for the detail sheets.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import openpyxl

from app.bills.gstr2b import _hnorm, _twob_header, amend_header, clean_gstin
from app.ingest.parser import ProfileError, _clean_str, parse_amount, parse_date

HEADS = ("taxable", "igst", "cgst", "sgst", "cess")
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september",
                                      "october", "november", "december"], start=1)}
MON3 = {k[:3]: v for k, v in MONTHS.items()}
AMT = re.compile(r"\(?-?[\d,]*\d\.\d{2}\)?")


def zero() -> dict:
    return {h: 0.0 for h in HEADS}


def f(v: Any) -> float:
    d = parse_amount(v)
    return float(d) if d is not None else 0.0


def add(t: dict, key: str, taxable=0.0, igst=0.0, cgst=0.0, sgst=0.0, cess=0.0, sign: int = 1) -> None:
    row = t.setdefault(key, zero())
    for h, v in zip(HEADS, (taxable, igst, cgst, sgst, cess)):
        row[h] = round(row[h] + sign * float(v or 0), 2)


def _period_fp(fp: Any) -> str | None:
    """'042025' (GST portal's return period) -> '2025-04'."""
    s = re.sub(r"\D", "", str(fp or ""))
    if len(s) == 6 and 1 <= int(s[:2]) <= 12:
        return f"{s[2:]}-{s[:2]}"
    return None


def period_from_text(text: str) -> str | None:
    """A month and year (or month and financial year) in a return's own words."""
    t = text.lower()
    m = re.search(r"(?:tax|return)\s*period\s*[:\-]?\s*([a-z]+)[\s,\-]*(\d{4})", t)
    if m and m.group(1)[:3] in MON3:
        return f"{m.group(2)}-{MON3[m.group(1)[:3]]:02d}"
    fy = re.search(r"(?:financial\s*year|year)\s*[:\-]?\s*(20\d{2})\s*-\s*(\d{2,4})", t)
    mon = re.search(r"(?:tax\s*period|period|month)\s*[:\-]?\s*(january|february|march|april|may|june|july|august|september|october|"
                    r"november|december)", t)
    if fy and mon:
        mm = MONTHS[mon.group(1)]
        y = int(fy.group(1)) + (1 if mm <= 3 else 0)
        return f"{y}-{mm:02d}"
    m = re.search(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)[\s,\-]+(20\d{2})\b", t)
    if m:
        return f"{m.group(2)}-{MONTHS[m.group(1)]:02d}"
    return None


def period_from_name(name: str) -> str | None:
    n = name.lower()
    for m in re.finditer(r"(?<!\d)(0[1-9]|1[0-2])[\-_ ]?(20\d{2})(?!\d)", n):
        return f"{m.group(2)}-{m.group(1)}"
    m = re.search(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\-_ ]?'?(20\d{2}|\d{2})(?!\d)", n)
    if m:
        y = m.group(2) if len(m.group(2)) == 4 else "20" + m.group(2)
        return f"{y}-{MON3[m.group(1)]:02d}"
    return None


def _out(kind, gstin, period, source, tables, docs=None, warnings=None) -> dict:
    return {"kind": kind, "gstin": gstin, "period": period, "source": source, "tables": tables, "docs": docs or [],
            "warnings": warnings or []}


def _hsn_row(code, desc, uqc, qty, rate, taxable, igst, cgst, sgst, cess, kind="") -> dict:
    return {"hsn": re.sub(r"\s", "", str(code or "")),
            "desc": str(desc or "").strip()[:120], "uqc": str(uqc or "").strip().upper().split("-")[0], "qty": round(f(qty), 3),
            "rate": round(f(rate), 2), "taxable": round(f(taxable), 2), "igst": round(f(igst), 2), "cgst": round(f(cgst), 2),
            "sgst": round(f(sgst), 2), "cess": round(f(cess), 2), **({"kind": kind} if kind else {})}


def hsn_merge(rows: list[dict]) -> list[dict]:
    """One row per HSN, UQC and rate (B2B and B2C rows, and months, added together)."""
    out: dict = {}
    for r in rows:
        if not r.get("hsn") and not (r.get("taxable") or 0):
            continue
        k = (r["hsn"], r.get("uqc") or "", float(r.get("rate") or 0))
        o = out.setdefault(k, {"hsn": r["hsn"], "desc": r.get("desc") or "", "uqc": r.get("uqc") or "", "rate": float(r.get("rate") or 0),
                               "qty": 0.0, "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0})
        o["desc"] = o["desc"] or r.get("desc") or ""
        for h in ("qty", "taxable", "igst", "cgst", "sgst", "cess"):
            o[h] = round(o[h] + float(r.get(h) or 0), 3 if h == "qty" else 2)
    return sorted(out.values(), key=lambda r: (r["hsn"], r["rate"], r["uqc"]))


def _hsn_json(data: dict) -> list[dict]:
    h = data.get("hsn") or {}
    rows = []
    for kind, lst in (("", h.get("data")), ("b2b", h.get("hsn_b2b")), ("b2c", h.get("hsn_b2c"))) if isinstance(h, dict) else (("", h),):
        for it in lst or []:
            rows.append(_hsn_row(it.get("hsn_sc"), it.get("desc") or it.get("user_desc"), it.get("uqc"), it.get("qty"), it.get("rt"),
                                 it.get("txval"), it.get("iamt"), it.get("camt"), it.get("samt"), it.get("csamt"), kind))
    return rows


HSN_FIELDS = {"hsn": ("hsn",), "desc": ("description",), "uqc": ("uqc",), "qty": ("total quantity", "quantity"), "rate": ("rate",),
              "taxable": ("taxable value",), "igst": ("integrated tax", "igst"), "cgst": ("central tax", "cgst"),
              "sgst": ("state/ut tax", "state tax", "sgst"), "cess": ("cess",)}


def _hsn_excel(sheets: dict) -> list[dict]:
    """The offline tool's / portal's hsn sheet(s): hsn, or hsn(b2b) and hsn(b2c)."""
    rows = []
    for name, ws in sheets.items():
        if not re.match(r"hsn(\b|\s|\(|_|$)", name):
            continue
        kind = "b2b" if "b2b" in name else "b2c" if "b2c" in name else ""
        data = [list(r) for r in ws.iter_rows(values_only=True)]
        for i, r in enumerate(data[:15]):
            cells = [_hnorm(c) for c in r]
            if not any(c.startswith("hsn") for c in cells) or not any("taxable value" in c for c in cells):
                continue
            c = {}
            for fld, aliases in HSN_FIELDS.items():
                j = next((j for j, n in enumerate(cells) if any(n == a or n.startswith(a) for a in aliases)
                          and not (fld == "rate" and "taxable" in n)), None)
                if j is not None:
                    c[fld] = j
            for r2_ in data[i + 1:]:
                def g(k):
                    j = c.get(k)
                    return r2_[j] if j is not None and j < len(r2_) else None
                code = g("hsn")
                if code in (None, "") or "total" in str(code).lower():
                    continue
                if isinstance(code, float) and code.is_integer():
                    code = int(code)
                rows.append(_hsn_row(code, g("desc"), g("uqc"), g("qty"), g("rate"), g("taxable"), g("igst"), g("cgst"), g("sgst"), g("cess"), kind))
            break
    return rows


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def _doc(section, gstin, party, no, d, taxable, igst, cgst, sgst, cess, **kw) -> dict:
    return {"section": section, "gstin": gstin, "party": party, "no": str(no or ""), "date": d.isoformat() if d else None,
            "taxable": round(taxable, 2), "igst": round(igst, 2), "cgst": round(cgst, 2), "sgst": round(sgst, 2), "cess": round(cess, 2), **kw}


# ---- JSON -------------------------------------------------------------------------------------
def _itm(it: dict) -> tuple[float, float, float, float, float]:
    d = it.get("itm_det") or it
    return f(d.get("txval")), f(d.get("iamt", d.get("igst"))), f(d.get("camt", d.get("cgst"))), f(d.get("samt", d.get("sgst"))), \
        f(d.get("csamt", d.get("cess")))


def _sum_items(items) -> tuple[float, ...]:
    tot = [0.0] * 5
    for it in items or []:
        for i, v in enumerate(_itm(it)):
            tot[i] += v
    return tuple(tot)


def _r1_json(data: dict) -> dict:
    gstin, period = clean_gstin(data.get("gstin")), _period_fp(data.get("fp") or data.get("ret_period"))
    t: dict = {}
    docs = []
    for party in data.get("b2b") or []:
        ctin = clean_gstin(party.get("ctin"))
        for inv in party.get("inv") or []:
            v = _sum_items(inv.get("itms"))
            sez = str(inv.get("inv_typ") or "R").upper() in ("SEWP", "SEWOP")
            sec = "sez" if sez else ("b2b_rcm" if str(inv.get("rchrg") or "N").upper() == "Y" else "b2b")
            add(t, sec, *v)
            docs.append(_doc(sec, ctin, None, inv.get("inum"), parse_date(inv.get("idt")), *v))
    for grp in data.get("b2cl") or []:
        for inv in grp.get("inv") or []:
            v = _sum_items(inv.get("itms"))
            add(t, "b2cl", *v)
            docs.append(_doc("b2cl", None, None, inv.get("inum"), parse_date(inv.get("idt")), *v))
    for r in data.get("b2cs") or []:
        add(t, "b2cs", *_itm(r))
    for grp in data.get("exp") or []:
        for inv in grp.get("inv") or []:
            v = _sum_items(inv.get("itms"))
            add(t, "exp", *v)
            docs.append(_doc("exp", None, None, inv.get("inum"), parse_date(inv.get("idt")), *v))
    for key in ("cdnr", "cdnur"):
        for party in data.get(key) or []:
            for nt in party.get("nt") or ([party] if key == "cdnur" else []):
                v = _sum_items(nt.get("itms"))
                debit = str(nt.get("ntty") or "C").upper().startswith("D")
                add(t, "notes", *v, sign=1 if debit else -1)
                docs.append(_doc("debit note" if debit else "credit note", clean_gstin(party.get("ctin")), None, nt.get("nt_num"),
                                 parse_date(nt.get("nt_dt")), *v))
    nil = data.get("nil") or {}
    for r in nil.get("inv") or (nil if isinstance(nil, list) else []):
        add(t, "nil", f(r.get("nil_amt")))
        add(t, "exempt", f(r.get("expt_amt")))
        add(t, "nongst", f(r.get("ngsup_amt")))
    # amendments (tables 9A and 9C): the revised document in full, with the original's number; app.audit.amend works out the change
    for party in data.get("b2ba") or []:
        ctin = clean_gstin(party.get("ctin"))
        for inv in party.get("inv") or []:
            v = _sum_items(inv.get("itms"))
            sez = str(inv.get("inv_typ") or "R").upper() in ("SEWP", "SEWOP")
            sec = "sez" if sez else ("b2b_rcm" if str(inv.get("rchrg") or "N").upper() == "Y" else "b2b")
            docs.append(_doc(sec + " amend", ctin, None, inv.get("inum"), parse_date(inv.get("idt")), *v, orig_no=str(inv.get("oinum") or ""),
                             orig_date=_iso(parse_date(inv.get("oidt"))), orig_section=sec))
    for key, sec in (("b2cla", "b2cl"), ("expa", "exp")):
        for grp in data.get(key) or []:
            for inv in grp.get("inv") or []:
                v = _sum_items(inv.get("itms"))
                docs.append(_doc(sec + " amend", None, None, inv.get("inum"), parse_date(inv.get("idt")), *v,
                                 orig_no=str(inv.get("oinum") or ""), orig_date=_iso(parse_date(inv.get("oidt"))), orig_section=sec))
    for key in ("cdnra", "cdnura"):
        for party in data.get(key) or []:
            for nt in party.get("nt") or ([party] if key == "cdnura" else []):
                v = _sum_items(nt.get("itms"))
                debit = str(nt.get("ntty") or "C").upper().startswith("D")
                odebit = str(nt.get("ont_ty") or nt.get("ntty") or "C").upper().startswith("D")
                docs.append(_doc(("debit note" if debit else "credit note") + " amend", clean_gstin(party.get("ctin")), None, nt.get("nt_num"),
                                 parse_date(nt.get("nt_dt")), *v, orig_no=str(nt.get("ont_num") or ""),
                                 orig_date=_iso(parse_date(nt.get("ont_dt"))), orig_section="debit note" if odebit else "credit note"))
    for key in ("b2ba", "b2cla", "b2csa", "cdnra", "cdnura", "expa"):
        if data.get(key):
            t.setdefault("amendments_listed", zero())
    return {**_out("GSTR1", gstin, period, "json", t, docs), "hsn": _hsn_json(data)}


def _3b_json(data: dict) -> dict:
    gstin, period = clean_gstin(data.get("gstin")), _period_fp(data.get("ret_period") or data.get("fp"))
    t: dict = {}
    sup = data.get("sup_details") or {}
    for key, row in (("osup_det", "3.1a"), ("osup_zero", "3.1b"), ("osup_nil_exmp", "3.1c"), ("isup_rev", "3.1d"), ("osup_nongst", "3.1e")):
        if key in sup:
            add(t, row, *_itm(sup[key]))
    itc = data.get("itc_elg") or {}
    for r in itc.get("itc_avl") or []:
        row = {"IMPG": "4A1", "IMPS": "4A2", "ISRC": "4A3", "ISD": "4A4", "OTH": "4A5"}.get(str(r.get("ty")).upper())
        if row:
            add(t, row, 0, *_itm(r)[1:])
    for r in itc.get("itc_rev") or []:
        row = {"RUL": "4B1", "OTH": "4B2"}.get(str(r.get("ty")).upper())
        if row:
            add(t, row, 0, *_itm(r)[1:])
    if itc.get("itc_net"):
        add(t, "4C", 0, *_itm(itc["itc_net"])[1:])
    for r in itc.get("itc_inelg") or []:
        row = {"RUL": "4D1", "OTH": "4D2"}.get(str(r.get("ty")).upper())
        if row:
            add(t, row, 0, *_itm(r)[1:])
    pm = data.get("tx_pmt") or {}
    cash = pm.get("pdcash") or []
    for r in cash if isinstance(cash, list) else [cash]:
        for h, k, ki, kf in (("igst", "ipd", "i_intrpd", "i_lfeepd"), ("cgst", "cpd", "c_intrpd", "c_lfeepd"), ("sgst", "spd", "s_intrpd", "s_lfeepd"),
                             ("cess", "cspd", "cs_intrpd", "cs_lfeepd")):
            for key, fld in (("6.1_cash", k), ("6.1_interest", ki), ("6.1_fee", kf)):
                if r.get(fld):
                    row = t.setdefault(key, zero())
                    row[h] = round(row[h] + f(r.get(fld)), 2)
    used = pm.get("pditc") or []
    for r in used if isinstance(used, list) else [used]:
        for h, flds in (("igst", ("i_pdi", "i_pdc", "i_pds")), ("cgst", ("c_pdi", "c_pdc")), ("sgst", ("s_pdi", "s_pds")), ("cess", ("cs_pdcs",))):
            v = sum(f(r.get(x)) for x in flds)
            if v:
                row = t.setdefault("6.1_itc", zero())
                row[h] = round(row[h] + v, 2)
    return _out("GSTR3B", gstin, period, "json", t)


def _2a_json(data: dict) -> dict:
    gstin, period = clean_gstin(data.get("gstin")), _period_fp(data.get("fp") or data.get("ret_period"))
    t: dict = {}
    docs = []
    for sup in data.get("b2b") or []:
        ctin = clean_gstin(sup.get("ctin"))
        for inv in sup.get("inv") or []:
            v = _sum_items(inv.get("itms"))
            rcm = str(inv.get("rchrg") or "N").upper() == "Y"
            add(t, "b2b_rcm" if rcm else "b2b", *v)
            docs.append(_doc("b2b", ctin, sup.get("trdnm"), inv.get("inum"), parse_date(inv.get("idt")), *v, rcm=rcm, itc=True))
    for sup in data.get("cdn") or data.get("cdnr") or []:
        ctin = clean_gstin(sup.get("ctin"))
        for nt in sup.get("nt") or []:
            v = _sum_items(nt.get("itms"))
            debit = str(nt.get("ntty") or "C").upper().startswith("D")
            add(t, "cdn_debit" if debit else "cdn_credit", *v)
            docs.append(_doc("debit note" if debit else "credit note", ctin, sup.get("trdnm"), nt.get("nt_num"), parse_date(nt.get("nt_dt")),
                             *v, rcm=False, itc=True))
    for sup in data.get("b2ba") or []:
        ctin = clean_gstin(sup.get("ctin"))
        for inv in sup.get("inv") or []:
            v = _sum_items(inv.get("itms"))
            rcm = str(inv.get("rchrg") or "N").upper() == "Y"
            add(t, "amend_" + ("b2b_rcm" if rcm else "b2b"), *v)
            docs.append(_doc("b2b amend", ctin, sup.get("trdnm"), inv.get("inum"), parse_date(inv.get("idt")), *v, rcm=rcm, itc=True,
                             orig_no=str(inv.get("oinum") or ""), orig_date=_iso(parse_date(inv.get("oidt"))), orig_section="b2b"))
    for sup in data.get("cdna") or data.get("cdnra") or []:
        ctin = clean_gstin(sup.get("ctin"))
        for nt in sup.get("nt") or []:
            v = _sum_items(nt.get("itms"))
            debit = str(nt.get("ntty") or "C").upper().startswith("D")
            okind = str(nt.get("ont_ty") or nt.get("ntty") or "C").upper()
            add(t, "amend_" + ("cdn_debit" if debit else "cdn_credit"), *v)
            docs.append(_doc(("debit note" if debit else "credit note") + " amend", ctin, sup.get("trdnm"), nt.get("nt_num"),
                             parse_date(nt.get("nt_dt")), *v, rcm=False, itc=True, orig_no=str(nt.get("ont_num") or ""),
                             orig_date=_iso(parse_date(nt.get("ont_dt"))),
                             orig_section="debit note" if okind.startswith("D") else "credit note"))
    return _out("GSTR2A", gstin, period, "json", t, docs)


def _2b_json(data: dict) -> dict:
    d = data.get("data") or data
    gstin, period = clean_gstin(d.get("gstin")), _period_fp(d.get("rtnprd"))
    dd = d.get("docdata") or {}
    t: dict = {}
    docs = []
    for sup in dd.get("b2b") or []:
        for inv in sup.get("inv") or []:
            v = _sum_items(inv.get("items") or [inv])
            rcm, avail = str(inv.get("rev") or "N").upper() == "Y", str(inv.get("itcavl") or "Y").upper() != "N"
            add(t, "b2b_rcm" if rcm else ("b2b" if avail else "itc_not_available"), *v)
            docs.append(_doc("b2b", clean_gstin(sup.get("ctin")), sup.get("trdnm"), inv.get("inum"), parse_date(inv.get("dt")), *v,
                             rcm=rcm, itc=avail))
    for sup in dd.get("cdnr") or []:
        for nt in sup.get("nt") or []:
            v = _sum_items(nt.get("items") or [nt])
            debit = str(nt.get("typ") or "C").upper().startswith("D")
            avail = str(nt.get("itcavl") or "Y").upper() != "N"
            add(t, ("cdn_debit" if debit else "cdn_credit") if avail else "itc_not_available", *v)
            docs.append(_doc("debit note" if debit else "credit note", clean_gstin(sup.get("ctin")), sup.get("trdnm"), nt.get("ntnum"),
                             parse_date(nt.get("dt")), *v, rcm=False, itc=avail))
    for sup in dd.get("b2ba") or []:
        for inv in sup.get("inv") or []:
            v = _sum_items(inv.get("items") or [inv])
            rcm, avail = str(inv.get("rev") or "N").upper() == "Y", str(inv.get("itcavl") or "Y").upper() != "N"
            add(t, "amend_" + ("b2b_rcm" if rcm else ("b2b" if avail else "itc_not_available")), *v)
            docs.append(_doc("b2b amend", clean_gstin(sup.get("ctin")), sup.get("trdnm"), inv.get("inum"), parse_date(inv.get("dt")), *v,
                             rcm=rcm, itc=avail, orig_no=str(inv.get("oinum") or ""), orig_date=_iso(parse_date(inv.get("oidt"))),
                             orig_section="b2b"))
    for sup in dd.get("cdnra") or []:
        for nt in sup.get("nt") or []:
            v = _sum_items(nt.get("items") or [nt])
            debit = str(nt.get("typ") or "C").upper().startswith("D")
            avail = str(nt.get("itcavl") or "Y").upper() != "N"
            okind = str(nt.get("onttyp") or nt.get("typ") or "C").upper()
            add(t, "amend_" + (("cdn_debit" if debit else "cdn_credit") if avail else "itc_not_available"), *v)
            docs.append(_doc(("debit note" if debit else "credit note") + " amend", clean_gstin(sup.get("ctin")), sup.get("trdnm"),
                             nt.get("ntnum"), parse_date(nt.get("dt")), *v, rcm=False, itc=avail, orig_no=str(nt.get("ontnum") or ""),
                             orig_date=_iso(parse_date(nt.get("ontdt"))),
                             orig_section="debit note" if okind.startswith("D") else "credit note"))
    for key, sec in (("isd", "isd"), ("impg", "impg"), ("impgsez", "impg")):
        for r in dd.get(key) or []:
            for it in r.get("doclist") or [r]:
                add(t, sec, *_itm(it))
    return _out("GSTR2B", gstin, period, "json", t, docs)


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except ValueError as e:
        raise ProfileError("This JSON file could not be read") from e
    if not isinstance(data, dict):
        raise ProfileError("This JSON file is not a GST return")
    inner = data.get("data") if isinstance(data.get("data"), dict) else data
    if "docdata" in inner:
        return _2b_json(data)
    if "sup_details" in data or "itc_elg" in data:
        return _3b_json(data)
    b2b = data.get("b2b") or []
    if any("cfs" in s for s in b2b) or "cdn" in data or data.get("type") == "2A":
        return _2a_json(data)
    if {"b2b", "b2cl", "b2cs", "exp", "cdnr", "cdnur", "nil", "hsn", "doc_issue"} & set(data):
        return _r1_json(data)
    raise ProfileError("This JSON doesn't look like a GSTR-1, GSTR-3B, GSTR-2A or GSTR-2B from the GST portal")


# ---- Excel ------------------------------------------------------------------------------------
R1_SHEETS = (("b2ba", None), ("b2cla", None), ("b2csa", None), ("cdnra", None), ("cdnura", None), ("expa", None),
             ("b2b", "b2b"), ("b2cl", "b2cl"), ("b2cs", "b2cs"), ("cdnr", "notes"), ("cdnur", "notes"), ("exp", "exp"), ("exemp", "nilx"))
R1_FIELDS = {
    "gstin": ("gstin/uin of recipient", "gstin of recipient", "recipient gstin", "gstin/uin"),
    "doc_no": ("invoice number", "invoice no", "note number", "note/refund voucher number", "debit note/credit note number"),
    "date": ("invoice date", "note date", "note/refund voucher date"),
    "pos": ("place of supply",),
    "rcm": ("reverse charge",),
    "inv_type": ("invoice type",),
    "rate": ("rate", "tax rate", "rate %"),
    "taxable": ("taxable value",),
    "igst": ("integrated tax", "igst"),
    "cgst": ("central tax", "cgst"),
    "sgst": ("state/ut tax", "state tax", "sgst"),
    "cess": ("cess amount", "cess"),
    "note_type": ("document type", "note type", "type of note", "note/refund voucher type"),
    "description": ("description",),
    "nil": ("nil rated supplies", "nil rated"),
    "exempt": ("exempted", "exempted (other than nil rated/non gst supply)"),
    "nongst": ("non-gst supplies", "non gst supplies"),
}


def _header(rows: list[list[Any]], need: str) -> tuple[int, dict[str, int]] | None:
    for i, r in enumerate(rows[:15]):
        cells = [_hnorm(c) for c in r]
        if not any(need in c for c in cells):
            continue
        cols: dict[str, int] = {}
        for fld, aliases in R1_FIELDS.items():
            for j, n in enumerate(cells):
                if any(n == a or n.startswith(a) for a in aliases):
                    cols.setdefault(fld, j)
                    break
        return i + 1, cols
    return None


def _state(v: Any) -> str | None:
    m = re.match(r"\s*(\d{2})", str(v or ""))
    return m.group(1) if m else None


def _taxes(r, c, own_state: str | None, taxable: float) -> tuple[float, float, float, float]:
    """Tax heads from the row, or worked out from the rate and place of supply (the offline tool's sheets carry no tax)."""
    if any(k in c for k in ("igst", "cgst", "sgst")):
        return tuple(f(r[c[k]]) if k in c and c[k] < len(r) else 0.0 for k in ("igst", "cgst", "sgst", "cess"))  # type: ignore[return-value]
    rate = f(r[c["rate"]]) if "rate" in c and c["rate"] < len(r) else 0.0
    cess = f(r[c["cess"]]) if "cess" in c and c["cess"] < len(r) else 0.0
    tax = taxable * rate / 100
    pos = _state(r[c["pos"]]) if "pos" in c and c["pos"] < len(r) else None
    if pos and own_state and pos == own_state:
        return 0.0, round(tax / 2, 2), round(tax / 2, 2), cess
    return round(tax, 2), 0.0, 0.0, cess


def _first_gstin(rows) -> str | None:
    for r in rows[:12]:
        for j, cell in enumerate(r):
            h = _hnorm(cell)
            if "gstin" in h and not any(w in h for w in ("recipient", "supplier", "uin", "e-commerce")):
                g = next((clean_gstin(x) for x in r[j + 1:] if clean_gstin(x)), None)
                if g:
                    return g
            m = re.search(r"gstin\s*[:\-]?\s*(\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d])", str(cell or ""), re.I)
            if m:
                return clean_gstin(m.group(1))
    return None


def _text_of(rows, n=12) -> str:
    return " ".join(str(c) for r in rows[:n] for c in r if c not in (None, ""))


def _r1_excel(wb, name: str) -> dict:
    t: dict = {}
    docs = []
    gstin = period = None
    sheets = {ws.title.strip().lower(): ws for ws in wb.worksheets}
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(max_row=12, values_only=True)]
        gstin = gstin or _first_gstin(rows)
        period = period or period_from_text(_text_of(rows))
    own_state = gstin[:2] if gstin else None
    for key, sec in R1_SHEETS:
        ws = next((s for k, s in sheets.items() if k == key or re.match(re.escape(key) + r"[\s,\-_(]", k)), None)
        if ws is None or sec is None:
            if ws is not None:
                t.setdefault("amendments_listed", zero())
            continue
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        h = _header(rows, "nil rated" if sec == "nilx" else "taxable value")
        if not h:
            continue
        start, c = h

        def g(r, k):
            j = c.get(k)
            return r[j] if j is not None and j < len(r) else None

        for r in rows[start:]:
            if sec == "nilx":
                if any(g(r, k) not in (None, "") for k in ("nil", "exempt", "nongst")):
                    add(t, "nil", f(g(r, "nil")))
                    add(t, "exempt", f(g(r, "exempt")))
                    add(t, "nongst", f(g(r, "nongst")))
                continue
            taxable = f(g(r, "taxable"))
            no = _clean_str(g(r, "doc_no"))
            if not taxable and not no:
                continue
            if sec in ("b2b", "b2cl", "exp", "notes") and not no:
                continue  # a total row
            igst, cgst, sgst, cess = _taxes(r, c, own_state, taxable)
            s = sec
            if sec == "b2b":
                if "sez" in str(g(r, "inv_type") or "").lower():
                    s = "sez"
                elif str(g(r, "rcm") or "").strip().upper() in ("Y", "YES"):
                    s = "b2b_rcm"
            sign = 1
            label = s
            if sec == "notes":
                debit = str(g(r, "note_type") or "C").strip().upper().startswith("D")
                sign, label = (1, "debit note") if debit else (-1, "credit note")
            add(t, s, taxable, igst, cgst, sgst, cess, sign=sign)
            if sec != "b2cs":
                docs.append(_doc(label, clean_gstin(g(r, "gstin")), None, no, parse_date(g(r, "date")), taxable, igst, cgst, sgst, cess))
    if not t:
        raise ProfileError("No GSTR-1 sheets (b2b, b2cl, b2cs, cdnr, exp...) found in this Excel")
    return {**_out("GSTR1", gstin, period or period_from_name(name), "excel", t, _merge_docs(docs)), "hsn": _hsn_excel(sheets)}


def _merge_docs(docs: list[dict]) -> list[dict]:
    """The Excel has a row per rate: one row per document."""
    out: dict = {}
    for d in docs:
        k = (d["section"], d["gstin"], d["no"])
        if k in out:
            for h in HEADS:
                out[k][h] = round(out[k][h] + d[h], 2)
        else:
            out[k] = dict(d)
    return list(out.values())


def _impg(ws, t: dict) -> None:
    """GSTR-2B IMPG / IMPGSEZ sheet: IGST and cess paid on imports, bill of entry by bill of entry."""
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    i = next((k for k, r in enumerate(rows[:15])
              if any("bill of entry" in _hnorm(c) for c in r) and sum(1 for c in r if c not in (None, "")) >= 3), None)
    if i is None:
        return
    nxt = rows[i + 1] if i + 1 < len(rows) else []
    width = max(len(rows[i]), len(nxt))
    names = [(_hnorm(nxt[j]) if j < len(nxt) else "") or (_hnorm(rows[i][j]) if j < len(rows[i]) else "") for j in range(width)]

    def col(*starts):
        return next((j for j, n in enumerate(names) if any(n.startswith(s) for s in starts)), None)

    c_no, c_tx, c_ig, c_cs = col("bill of entry number", "number"), col("taxable value"), col("integrated tax"), col("cess")
    if c_ig is None:
        return
    start = i + 2 if nxt and not any(isinstance(x, (int, float)) for x in nxt) else i + 1
    for r in rows[start:]:
        no = r[c_no] if c_no is not None and c_no < len(r) else "x"
        if no in (None, "") or str(no).strip().lower().startswith("total"):
            continue
        g = lambda j: f(r[j]) if j is not None and j < len(r) else 0.0  # noqa: E731
        if g(c_ig) or g(c_tx):
            add(t, "impg", g(c_tx), g(c_ig), 0, 0, g(c_cs))


def _2ab_excel(wb, name: str) -> dict:
    sheets = {ws.title.strip().lower(): ws for ws in wb.worksheets}
    first = [list(r) for r in wb.worksheets[0].iter_rows(max_row=15, values_only=True)]
    head = _text_of(first, 15).lower()
    kind = "GSTR2B" if "2b" in head.replace(" ", "") and "2a" not in head.replace(" ", "") else "GSTR2A"
    gstin, period = None, None
    for ws in wb.worksheets[:2]:
        rows = [list(r) for r in ws.iter_rows(max_row=15, values_only=True)]
        gstin = gstin or _first_gstin(rows)
        period = period or period_from_text(_text_of(rows, 15))
    t: dict = {}
    docs = []
    for key in sheets:
        base = key.replace(" ", "")
        if base in ("b2b",):
            sec = "b2b"
        elif base in ("cdnr", "b2b-cdnr", "cdn"):
            sec = "cdn"
        elif base == "b2ba":
            sec = "b2ba"
        elif base in ("b2b-cdnra", "cdnra", "cdna"):
            sec = "cdna"
        elif base in ("impg", "impgsez"):
            _impg(sheets[key], t)
            continue
        else:
            continue
        amend = sec in ("b2ba", "cdna")
        ws = sheets[key]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        h = amend_header(rows) if amend else _twob_header(rows)
        if not h:
            continue
        start, c = h
        if "itc" in c:
            kind = "GSTR2B"

        def g(r, k):
            j = c.get(k)
            return r[j] if j is not None and j < len(r) else None

        for r in rows[start:]:
            gst, no = clean_gstin(g(r, "gstin")), _clean_str(g(r, "doc_no"))
            if not gst or not no:
                continue
            v = (f(g(r, "taxable")), f(g(r, "igst")), f(g(r, "cgst")), f(g(r, "sgst")), f(g(r, "cess")))
            rcm = str(g(r, "rcm") or "").strip().upper() in ("Y", "YES")
            avail = str(g(r, "itc") or "Yes").strip().upper() not in ("NO", "N")
            if sec in ("cdn", "cdna"):
                debit = str(g(r, "doc_kind") or "C").strip().upper().startswith("D")
                label, tkey = ("debit note", "cdn_debit") if debit else ("credit note", "cdn_credit")
            else:
                label, tkey = "b2b", "b2b_rcm" if rcm else "b2b"
            if amend:
                # the revised document in full; the change against the original is worked out in recon.amendments
                okind = str(g(r, "orig_kind") or g(r, "doc_kind") or "").strip().upper()
                orig = ("debit note" if okind.startswith("D") else "credit note") if sec == "cdna" else "b2b"
                add(t, "amend_" + (tkey if avail else "itc_not_available"), *v)
                docs.append(_doc(label + " amend", gst, _clean_str(g(r, "party")), no, parse_date(g(r, "date")), *v, rcm=rcm, itc=avail,
                                 orig_no=_clean_str(g(r, "orig_no")) or "", orig_date=_iso(parse_date(g(r, "orig_date"))),
                                 orig_section=orig))
                continue
            add(t, tkey if avail else "itc_not_available", *v)
            docs.append(_doc(label, gst, _clean_str(g(r, "party")), no, parse_date(g(r, "date")), *v, rcm=rcm, itc=avail))
    if not t:
        raise ProfileError("No B2B or credit note sheet found in this GSTR-2A/2B Excel")
    return _out(kind, gstin, period or period_from_name(name), "excel", t, _merge_docs(docs))


def _excel(path: Path) -> dict:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            for r in ws.iter_rows(max_row=15, values_only=True):
                cells = [_hnorm(c) for c in r]
                if any(c.startswith("gstin of supplier") for c in cells):
                    return _2ab_excel(wb, path.name)
                if any(c.startswith("gstin/uin of recipient") or c.startswith("gstin of recipient") for c in cells):
                    return _r1_excel(wb, path.name)
        titles = {ws.title.strip().lower() for ws in wb.worksheets}
        if titles & {"b2b", "b2cl", "b2cs", "exp", "cdnr"}:
            return _r1_excel(wb, path.name)
        raise ProfileError("This Excel doesn't look like a GSTR-1, GSTR-2A or GSTR-2B from the GST portal")
    finally:
        wb.close()


# ---- PDF (table totals) -----------------------------------------------------------------------
def _amounts(line: str) -> list[float]:
    out = []
    for m in AMT.findall(line):
        neg = m.startswith("(") or m.startswith("-")
        out.append(-f(m.strip("()-")) if neg else f(m.strip("()")))
    return out


_DASH = re.compile(r"(?<!\S)[-–](?!\S)")


def _amounts_3b(line: str) -> list[float]:
    """Amounts of a GSTR-3B row, a lone "-" (a head that doesn't apply) counted as 0, in order."""
    out = []
    for m in re.finditer(AMT.pattern + r"|" + _DASH.pattern, line):
        tok = m.group(0)
        out.append(0.0 if tok in ("-", "–") else _amounts(tok)[0])
    return out


def _find(lines: list[str], i: int, need: int) -> list[float] | None:
    """Amounts on the line, or on one of the next lines when the label wraps (never from the next labelled row)."""
    for j in range(i, min(i + 4, len(lines))):
        if j > i and re.match(r"^\(\s*[a-z0-9]\s*\)", lines[j].lower()):
            return None
        a = _amounts_3b(lines[j])
        if len(a) >= need and AMT.search(lines[j]):
            return a
    return None


THREEB_31 = [("3.1a", r"^\(?a\)?\s*outward taxable supplies \(other than zero"), ("3.1b", r"^\(?b\)?\s*outward taxable supplies \(zero"),
             ("3.1c", r"^\(?c\)?\s*other outward supplies"), ("3.1d", r"^\(?d\)?\s*inward supplies \(liable to reverse"),
             ("3.1e", r"^\(?e\)?\s*non-?\s*gst outward")]
THREEB_4 = [("1", r"^\(?1\)?\s*import of goods"), ("2", r"^\(?2\)?\s*import of services"), ("3", r"^\(?3\)?\s*inward supplies liable"),
            ("4", r"^\(?4\)?\s*inward supplies from isd"), ("5", r"^\(?5\)?\s*all other itc")]


def _pay(t: dict, head: str, a: list[float]) -> None:
    """A row of Table 6.1 (payment of tax): the last seven columns are paid through ITC (integrated, central, state/UT, cess),
    tax paid in cash, interest and late fee paid in cash. Kept by the head the row is for."""
    itc, cash, intr, fee = sum(a[:4]), a[4], a[5], a[6]
    for key, v in (("6.1_itc", itc), ("6.1_cash", cash), ("6.1_interest", intr), ("6.1_fee", fee)):
        row = t.setdefault(key, zero())
        row[head] = round(row[head] + v, 2)


def _3b_pdf(text: str) -> dict:
    lines = [re.sub(r"^\(\s*([A-Za-z0-9])\s*\)", r"(\1)", re.sub(r"\s+", " ", ln).strip()) for ln in text.splitlines() if ln.strip()]
    low = [ln.lower() for ln in lines]
    t: dict = {}
    block = None
    for i, ln in enumerate(low):
        if re.match(r"^\(?a\)?\.?\s*itc available", ln):
            block = "4A"
        elif re.match(r"^\(?b\)?\.?\s*itc reversed", ln):
            block = "4B"
        elif re.match(r"^\(?c\)?\.?\s*net itc available", ln):
            a = _find(lines, i, 4)
            if a:
                add(t, "4C", 0, *a[-4:])
            block = None
        elif re.match(r"^\(?d\)?\.?\s*(other details|ineligible itc)", ln):
            block = "4D"
        elif re.match(r"^6\.1\b", ln) or ln.startswith("payment of tax"):
            block = "6.1"
        elif ln.startswith("5 ") or ln.startswith("5.") or "values of exempt, nil" in ln or re.match(r"^(7|breakup of tax|verification)\b", ln):
            block = None
        if block == "6.1":
            m6 = re.match(r"^(integrated tax|central tax|state/ut tax|state tax|cess)\b", ln)
            if m6:
                a = _amounts_3b(lines[i])  # on the row itself: the column headings carry the same words
                if len(a) >= 7 and AMT.search(lines[i]):
                    _pay(t, {"integrated tax": "igst", "central tax": "cgst", "state/ut tax": "sgst", "state tax": "sgst",
                             "cess": "cess"}[m6.group(1)], a[-7:])
            continue
        for key, rx in THREEB_31:
            if re.match(rx, ln):
                a = _find(lines, i, 5)
                if a:
                    add(t, key, *a[-5:])
        if block == "4A":
            for key, rx in THREEB_4:
                if re.match(rx, ln):
                    a = _find(lines, i, 4)
                    if a:
                        add(t, f"4A{key}", 0, *a[-4:])
        m = re.match(r"^\(?([12])\)?\s", ln)
        if block in ("4B", "4D") and m:
            a = _find(lines, i, 4)
            if a:
                add(t, block + m.group(1), 0, *a[-4:])
    if not t:
        raise ProfileError("Couldn't find Tables 3.1 and 4 in this GSTR-3B PDF. Upload the PDF downloaded from the portal, or the JSON.")
    return t


# GSTR-1 / GSTR-1A PDF from the portal: "4A - Taxable outward supplies ... - B2B Regular" and so on, each followed by its
# total row(s). Table number -> our section.
R1_SECTIONS = {"4a": "b2b", "4b": "b2b_rcm", "5": "b2cl", "5a": "b2cl", "6a": "exp", "6b": "sez", "6c": "b2b", "7": "b2cs", "8": "nil",
               "9b": "notes", "9b_u": "notes"}  # 9B registered and 9B unregistered (CDNUR, export notes included)
_R1_HEAD = re.compile(r"^(\d{1,2}[a-c]?)\s*(?:\([\w ]+\))?(?:\s*,\s*\d{1,2}[a-c]?\s*(?:\([\w ]+\))?)*\s*[-–]")
_PAGE_BREAK = re.compile(r"^(ip address\b|description no\. of records|(filed|final|submitted|not filed|saved)$|page \d+ of \d+$)")
_ROW_TAIL = re.compile(r"(?:\s+\d+)?(?:\s+(?:invoice|note|net value|na|document(?:/net)?(?: value)?|all documents|value))?\s*$", re.I)


def _r1_rows(text: str):
    """(section number, label, amounts) for every row with amounts, page-break headers skipped and wrapped labels joined."""
    sec, pending = None, []
    for raw in text.splitlines():
        ln = re.sub(r"\s+", " ", raw).strip()
        low = ln.lower()
        if not ln or _PAGE_BREAK.match(low):
            continue
        a = _amounts(ln)
        m = _R1_HEAD.match(low)
        if m and not a:
            sec, pending = m.group(1) + ("_u" if m.group(1) == "9b" and "unregistered" in low else ""), []
            yield sec, "", None  # a new table starts
            continue
        if not a:
            pending = (pending + [ln])[-3:]
            continue
        prefix = ln[: AMT.search(ln).start()]
        own = _ROW_TAIL.sub("", prefix).strip(" -–")
        label = own if re.search(r"[A-Za-z]{2}", own) else " ".join(pending + [prefix]).strip()
        pending = []
        yield sec, label, a


def _heads(a: list[float]) -> tuple[float, ...]:
    if len(a) >= 5:
        return tuple(a[-5:])
    if len(a) >= 3:  # B2CL, exports, SEZ: value, IGST, cess
        return a[-3], a[-2], 0.0, 0.0, a[-1]
    return a[0], 0.0, 0.0, 0.0, 0.0


def _r1_pdf(text: str) -> tuple[dict, list[str]]:
    """Each table's total. In the consolidated GSTR-1 + GSTR-1A summary the "Total (GSTR-1+GSTR-1A)" row is used; otherwise the
    table's first "Total" row. Amendments (9A, 9C, 10), advances and HSN are not read."""
    rows: dict[str, list] = {}
    order: list[str] = []
    liability = None
    for sec, label, a in _r1_rows(text):
        nl = re.sub(r"\s", "", label.lower())
        if a and nl.startswith("totalliability") and liability is None:
            liability = _heads(a)
            continue
        if sec not in R1_SECTIONS or a is None:
            if sec in R1_SECTIONS and sec not in rows:
                rows[sec] = []
                order.append(sec)
            continue
        rows.setdefault(sec, []).append((nl, a))
    t: dict = {}
    for sec in order:
        rs = rows[sec]
        if not rs:
            continue
        both = [i for i, (nl, _) in enumerate(rs) if nl.startswith("total") and "(gstr-1+gstr-1a)" in nl
                and "amended" not in nl and "differential" not in nl]
        plain = [i for i, (nl, _) in enumerate(rs) if (nl.startswith("total") or nl.startswith("nettotal")) and "gstr-1" not in nl]
        i = both[0] if both else (plain[0] if plain else None)
        if i is None:
            continue
        key = R1_SECTIONS[sec]
        if key == "nil":
            sub = {"nil": 0.0, "exempt": 0.0, "nongst": 0.0}
            for nl, a in rs[i + 1:]:
                if nl.startswith("total"):
                    break
                k = "nongst" if "non-gst" in nl or "nongst" in nl else "exempt" if "exempt" in nl else "nil" if "nil" in nl else None
                if k:
                    sub[k] += a[0]
            if not any(sub.values()) and rs[i][1][0]:
                sub["nil"] = rs[i][1][0]
            for k, v in sub.items():
                if v:
                    add(t, k, v)
            t.setdefault("nil", zero())
            continue
        add(t, key, *_heads(rs[i][1]))
    if not t:
        raise ProfileError("Couldn't find the GSTR-1 table totals in this PDF. Upload the JSON or Excel from the portal instead.")
    warn = []
    if liability is not None:
        got = [sum(t.get(k, {}).get(h, 0.0) for k in ("b2b", "b2cl", "exp", "sez", "b2cs", "notes")) for h in HEADS]
        free = sum(t.get(k, {}).get("taxable", 0.0) for k in ("nil", "exempt", "nongst"))
        with_free = [got[0] + free, *got[1:]]
        if all(any(abs(g - x) > 1 for g, x in zip(v, liability)) for v in (got, with_free)):
            warn.append("The tables read don't add up to the return's Total Liability line (amendments or advances?); check this month")
    return t, warn


def _pdf(path: Path) -> dict:
    from pypdf import PdfReader

    try:
        text = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
    except Exception as e:  # noqa: BLE001
        raise ProfileError("This PDF could not be read") from e
    if len(text.strip()) < 50:
        raise ProfileError("This PDF has no text layer (a scan?). Download the return from the portal again, or upload the JSON.")
    low = text.lower()
    gm = re.search(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]\b", text)
    gstin = clean_gstin(gm.group(0)) if gm else None
    period = period_from_text(text) or period_from_name(path.name)
    compact = low.replace(" ", "").replace("-", "")
    if "gstr3b" in compact:
        return _out("GSTR3B", gstin, period, "pdf", _3b_pdf(text))
    if "gstr1" in compact:
        t, warn = _r1_pdf(text)
        head = compact[:400]
        if "consolidatedsummary" in head and "gstr1a" in head:
            return {**_out("GSTR1", gstin, period, "pdf", t, warnings=warn), "with_1a": True}
        kind = "GSTR1A" if "formgstr1a" in head else "GSTR1"
        return _out(kind, gstin, period, "pdf", t, warnings=warn)
    raise ProfileError("This PDF doesn't look like a GSTR-1 or GSTR-3B from the GST portal")


def read_return(path: Path, name: str | None = None) -> dict:
    """name: the file's name as uploaded (the stored file has a random one); its month is the fallback and is checked against."""
    name = name or path.name
    s = path.suffix.lower()
    if s == ".json":
        r = _json(path)
    elif s in (".xlsx", ".xlsm"):
        r = _excel(path)
    elif s == ".pdf":
        r = _pdf(path)
    else:
        raise ProfileError("Upload the returns as JSON, Excel or PDF from the GST portal")
    r["name_period"] = period_from_name(name)
    if not r["period"]:
        r["period"] = r["name_period"]
    if not r["period"]:
        r["warnings"].append("Couldn't tell which month this return is for; put the month in the file name, e.g. GSTR3B_042025.pdf")
    return r
