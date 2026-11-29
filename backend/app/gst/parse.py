"""Read GSTR-2B (portal Excel or JSON) and purchase registers into GST documents.

A document is one invoice or credit/debit note per supplier GSTIN, with its
rate-wise rows folded into `lines`. The GSTR-2B format is fixed by the GST
portal, so it is read directly. Purchase registers vary (Zoho Bills export,
Zoho Vendor Credits export, Tally or Excel registers), so they are read through
a source profile (see `PURCHASE_PROFILES` in app/ingest/builtins.py).
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl

from app.ingest.parser import ProfileError, _clean_str, parse_amount, parse_date, read_table

ZERO = Decimal("0.00")
STANDARD_RATES = (0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40)
GSTIN_RE = re.compile(r"^\d{2}[A-Z0-9]{10}[A-Z0-9]{3}$")


@dataclass
class Doc:
    side: str  # 2B | PR
    doc_type: str  # INV | CN | DN
    gstin: str | None
    party: str | None
    doc_no: str
    date: date | None
    taxable: Decimal = ZERO
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    total: Decimal | None = None
    pos: str | None = None
    reverse_charge: bool = False
    itc_available: str | None = None
    filing_period: str | None = None
    source: str | None = None
    lines: list[dict] = field(default_factory=list)

    @property
    def tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess

    def add_line(self, line: dict) -> None:
        for k in ("taxable", "igst", "cgst", "sgst", "cess"):
            setattr(self, k, getattr(self, k) + (line.get(k) or ZERO))
        self.lines.append(line)


def clean_gstin(v: Any) -> str | None:
    s = re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
    return s if GSTIN_RE.match(s) else None


def snap_rate(taxable: Decimal, tax: Decimal) -> float | None:
    """Rate worked out from the tax amount, snapped to a GST slab when close."""
    if not taxable:
        return None
    r = float(tax / taxable * 100)
    best = min(STANDARD_RATES, key=lambda x: abs(x - r))
    return best if abs(best - r) <= max(0.2, best * 0.02) else round(r, 2)


def _yes(v: Any) -> bool:
    return str(v or "").strip().lower() in ("y", "yes", "true", "1")


def _fold(docs: "OrderedDict[tuple, Doc]", d: Doc, line: dict) -> None:
    key = (d.gstin or d.party or "", d.doc_type, d.doc_no.upper())
    if key not in docs:
        docs[key] = d
    docs[key].add_line(line)


def _finish(docs) -> list[Doc]:
    out = []
    for d in docs.values():
        for ln in d.lines:
            if ln.get("rate") is None:
                ln["rate"] = snap_rate(ln["taxable"], ln["igst"] + ln["cgst"] + ln["sgst"])
            for k in ("taxable", "igst", "cgst", "sgst", "cess"):
                ln[k] = str(ln[k])
        out.append(d)
    return out


def _line(taxable, igst, cgst, sgst, cess, rate=None, **extra) -> dict:
    return {"taxable": taxable or ZERO, "igst": igst or ZERO, "cgst": cgst or ZERO, "sgst": sgst or ZERO,
            "cess": cess or ZERO, "rate": rate, **{k: v for k, v in extra.items() if v not in (None, "")}}


# ---- GSTR-2B ----------------------------------------------------------------------
def _hnorm(s: Any) -> str:
    s = str(s or "").lower().replace("₹", "").replace("(rs.)", "").replace("(rs)", "")
    s = re.sub(r"[()]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


TWOB_FIELDS = {
    "gstin": ("gstin of supplier", "gstin of the supplier", "supplier gstin", "ctin"),
    "party": ("trade/legal name", "trade/legal name of the supplier", "trade name", "legal name"),
    "doc_no": ("invoice number", "note number", "credit note/debit note number", "document number"),
    "doc_kind": ("invoice type", "note type"),
    "date": ("invoice date", "note date", "document date"),
    "value": ("invoice value", "note value"),
    "pos": ("place of supply",),
    "rcm": ("supply attract reverse charge", "reverse charge"),
    "rate": ("rate %", "rate", "tax rate %"),
    "taxable": ("taxable value",),
    "igst": ("integrated tax",),
    "cgst": ("central tax",),
    "sgst": ("state/ut tax", "state tax"),
    "cess": ("cess",),
    "period": ("gstr-1/iff/gstr-5 period", "gstr-1/5 period", "gstr-1/iff/gstr-1a/5 period"),
    "itc": ("itc availability",),
    "reason": ("reason",),
}
TWOB_SHEETS = {"b2b": "INV", "b2b-cdnr": "NOTE"}


def _twob_header(rows: list[list[Any]]) -> tuple[int, dict[str, int]] | None:
    """Find the header (two rows on the portal file: a group row and a detail row) and map fields to columns."""
    for i, r in enumerate(rows[:15]):
        cells = [_hnorm(c) for c in r]
        if not any(c.startswith("gstin of supplier") for c in cells):
            continue
        nxt = [_hnorm(c) for c in rows[i + 1]] if i + 1 < len(rows) else []
        two_rows = bool(nxt) and not clean_gstin(rows[i + 1][0] if rows[i + 1] else None) and any(nxt)
        width = max(len(cells), len(nxt))
        names = []
        for j in range(width):
            sub = nxt[j] if two_rows and j < len(nxt) else ""
            names.append(sub or (cells[j] if j < len(cells) else ""))
        cols = {}
        for f, aliases in TWOB_FIELDS.items():
            for j, n in enumerate(names):
                if any(n == a or n.startswith(a + " ") or n.startswith(a) and f in ("igst", "cgst", "sgst", "cess", "taxable") for a in aliases):
                    cols.setdefault(f, j)
        return (i + 2 if two_rows else i + 1), cols
    return None


def parse_gstr2b(path: Path) -> list[Doc]:
    if path.suffix.lower() == ".json":
        return _parse_gstr2b_json(path)
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        raise ProfileError("Upload the GSTR-2B as downloaded from the GST portal (Excel or JSON)")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = {ws.title.strip().lower(): ws for ws in wb.worksheets}
        found = [k for k in TWOB_SHEETS if k in sheets]
        if not found:
            raise ProfileError("No B2B sheet found. Upload the GSTR-2B Excel downloaded from the GST portal.")
        docs: OrderedDict = OrderedDict()
        for key in found:
            rows = [list(r) for r in sheets[key].iter_rows(values_only=True)]
            h = _twob_header(rows)
            if not h:
                continue
            start, cols = h
            if "doc_no" not in cols or "gstin" not in cols:
                raise ProfileError(f"Could not read the {sheets[key].title} sheet header")

            def c(r, f):
                j = cols.get(f)
                return r[j] if j is not None and j < len(r) else None

            for r in rows[start:]:
                gstin = clean_gstin(c(r, "gstin"))
                no = _clean_str(c(r, "doc_no"))
                if not gstin or not no:
                    continue
                if TWOB_SHEETS[key] == "INV":
                    dtype = "INV"
                else:
                    kind = str(c(r, "doc_kind") or "").lower()
                    dtype = "DN" if kind.startswith("d") else "CN"
                rate = c(r, "rate")
                d = Doc("2B", dtype, gstin, _clean_str(c(r, "party")), no, parse_date(c(r, "date")),
                        total=parse_amount(c(r, "value")), pos=_clean_str(c(r, "pos")), reverse_charge=_yes(c(r, "rcm")),
                        itc_available=_clean_str(c(r, "itc")), filing_period=_clean_str(c(r, "period")), source=sheets[key].title)
                _fold(docs, d, _line(parse_amount(c(r, "taxable")), parse_amount(c(r, "igst")), parse_amount(c(r, "cgst")),
                                     parse_amount(c(r, "sgst")), parse_amount(c(r, "cess")),
                                     rate=float(rate) if isinstance(rate, (int, float)) else None,
                                     reason=_clean_str(c(r, "reason"))))
        return _finish(docs)
    finally:
        wb.close()


def _parse_gstr2b_json(path: Path) -> list[Doc]:
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except ValueError as e:
        raise ProfileError("This JSON file could not be read") from e
    dd = (data.get("data") or data).get("docdata") or {}
    docs: OrderedDict = OrderedDict()
    for sup in dd.get("b2b") or []:
        for inv in sup.get("inv") or []:
            d = Doc("2B", "INV", clean_gstin(sup.get("ctin")), sup.get("trdnm"), str(inv.get("inum")), parse_date(inv.get("dt")),
                    total=parse_amount(inv.get("val")), pos=str(inv.get("pos") or "") or None, reverse_charge=_yes(inv.get("rev")),
                    itc_available=inv.get("itcavl"), filing_period=sup.get("supprd"), source="B2B")
            items = inv.get("items") or [inv]
            for it in items:
                _fold(docs, d, _line(*(parse_amount(it.get(k)) for k in ("txval", "igst", "cgst", "sgst", "cess")), rate=it.get("rt")))
    for sup in dd.get("cdnr") or []:
        for nt in sup.get("nt") or []:
            dtype = "DN" if str(nt.get("typ", "C")).upper().startswith("D") else "CN"
            d = Doc("2B", dtype, clean_gstin(sup.get("ctin")), sup.get("trdnm"), str(nt.get("ntnum")), parse_date(nt.get("dt")),
                    total=parse_amount(nt.get("val")), pos=str(nt.get("pos") or "") or None, reverse_charge=_yes(nt.get("rev")),
                    itc_available=nt.get("itcavl"), filing_period=sup.get("supprd"), source="B2B-CDNR")
            for it in nt.get("items") or [nt]:
                _fold(docs, d, _line(*(parse_amount(it.get(k)) for k in ("txval", "igst", "cgst", "sgst", "cess")), rate=it.get("rt")))
    return _finish(docs)


# ---- purchase register --------------------------------------------------------------
def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def parse_purchase_register(path: Path, config: dict) -> list[Doc]:
    """config:
      columns: field -> column name or list of alternatives. Fields: date, doc_no, gstin, party, taxable,
               igst, cgst, sgst, cess, total, doc_type, status, account, hsn, description, tax_amount,
               tax_name, rate, group_id, source_state, destination_state, inclusive
      layout: "docs" (one row per invoice or per rate) or "lines" (Zoho exports: one row per item,
              tax given as one amount plus a tax name such as GST18 / IGST18)
      doc_type: fixed INV / CN / DN when the file has no type column
      exclude_status: regex of statuses to skip (void, draft)
    """
    rows = read_table(path, config.get("sheet"))
    cols: dict = config.get("columns", {})

    def alts(f) -> list[str]:
        v = cols.get(f)
        return [v] if isinstance(v, str) else list(v or [])

    required = ["doc_no", "date"]
    hdr = None
    for i, r in enumerate(rows[:30]):
        cells = {_norm(c) for c in r}
        if all(any(_norm(a) in cells for a in alts(f)) for f in required):
            hdr = i
            break
    if hdr is None:
        raise ProfileError("Could not find the header row. Expected columns: " + ", ".join(" / ".join(alts(f)) for f in required))
    header = [_norm(c) for c in rows[hdr]]
    pos = {}
    for f in cols:
        for a in alts(f):
            if _norm(a) in header:
                pos[f] = header.index(_norm(a))
                break
    if config.get("layout") != "lines" and not any(f in pos for f in ("igst", "cgst", "sgst")):
        raise ProfileError("No tax columns found (IGST / CGST / SGST)")
    exclude = re.compile(config["exclude_status"], re.I) if config.get("exclude_status") else None
    const_type = config.get("doc_type", "INV")
    lines_layout = config.get("layout") == "lines"
    docs: OrderedDict = OrderedDict()
    name = path.name

    for r in rows[hdr + 1:]:
        r = list(r)

        def c(f):
            j = pos.get(f)
            return r[j] if j is not None and j < len(r) else None

        no = _clean_str(c("doc_no"))
        dte = parse_date(c("date"))
        if not no or dte is None:
            continue
        if exclude and exclude.search(str(c("status") or "")):
            continue
        dtype = const_type
        if "doc_type" in pos:
            t = _norm(c("doc_type"))
            dtype = "CN" if "credit" in t else "DN" if "debit" in t else "INV"
        gstin = clean_gstin(c("gstin"))
        extra = {"account": _clean_str(c("account")), "hsn": _clean_str(c("hsn")), "description": _clean_str(c("description"))}
        if lines_layout:
            amt = parse_amount(c("taxable")) or ZERO
            tax = parse_amount(c("tax_amount")) or ZERO
            if _yes(c("inclusive")):
                amt -= tax
            tname = str(c("tax_name") or "").upper()
            src, dst = _norm(c("source_state")), _norm(c("destination_state"))
            inter = "IGST" in tname or (src and dst and src != dst)
            rate = parse_amount(c("rate"))
            half = (tax / 2).quantize(Decimal("0.01"))
            line = _line(amt, tax if inter else ZERO, ZERO if inter else half, ZERO if inter else tax - half, ZERO,
                         rate=float(rate) if rate is not None else None, **extra)
        else:
            line = _line(parse_amount(c("taxable")), parse_amount(c("igst")), parse_amount(c("cgst")),
                         parse_amount(c("sgst")), parse_amount(c("cess")),
                         rate=float(parse_amount(c("rate"))) if parse_amount(c("rate")) is not None else None, **extra)
        d = Doc("PR", dtype, gstin, _clean_str(c("party")), no, dte, total=parse_amount(c("total")), source=name,
                pos=_clean_str(c("destination_state")))
        key_no = f"{_clean_str(c('group_id')) or ''}|{no}" if "group_id" in pos else no
        key = (gstin or d.party or "", dtype, key_no.upper())
        if key not in docs:
            docs[key] = d
        docs[key].add_line(line)
    return _finish(docs)
