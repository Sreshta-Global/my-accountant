"""Read GSTR-1 (the GST portal's JSON, or its Excel / the offline tool's Excel) into sales documents.

  B2B / B2CL           one invoice per document number, rate-wise rows folded into lines
  B2CS                 rate x place-of-supply summaries (no invoices): listed, not posted
  CDNR / CDNUR         credit and debit notes: listed, not posted
  EXP                  export invoices: listed, not posted

The offline tool's sheets have no tax amounts, only the rate; Zoho works the tax out from the rate anyway.
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl

from app.bills.gstr2b import Doc, _finish, _fold, _hnorm, _line, _yes, clean_gstin
from app.ingest.parser import ProfileError, _clean_str, parse_amount, parse_date


@dataclass
class Gstr1:
    gstin: str | None = None
    period: str | None = None
    invoices: list[Doc] = field(default_factory=list)  # B2B and B2CL
    summaries: list[dict] = field(default_factory=list)  # B2CS rows
    notes: list[dict] = field(default_factory=list)  # CDNR / CDNUR
    exports: list[dict] = field(default_factory=list)  # EXP
    skipped_sheets: list[str] = field(default_factory=list)


def pos_code(v: Any) -> str | None:
    """'29-Karnataka', '29', 29 -> '29'."""
    s = str(v or "").strip()
    if isinstance(v, float) and v.is_integer():
        s = str(int(v))
    m = re.match(r"^(\d{1,2})\b", s)
    return m.group(1).zfill(2) if m else None


def _dec(v) -> Decimal:
    return parse_amount(v) or Decimal("0.00")


def _rate(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


# ---- JSON ----------------------------------------------------------------------------------
def _items(inv: dict) -> list[dict]:
    out = []
    for it in inv.get("itms") or []:
        d = it.get("itm_det") or it
        out.append(_line(_dec(d.get("txval")), _dec(d.get("iamt")), _dec(d.get("camt")), _dec(d.get("samt")), _dec(d.get("csamt")),
                         rate=_rate(d.get("rt"))))
    return out


def _parse_json(path: Path) -> Gstr1:
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except ValueError as e:
        raise ProfileError("This JSON file could not be read") from e
    data = data.get("data") or data
    g = Gstr1(gstin=clean_gstin(data.get("gstin")), period=_clean_str(data.get("fp") or data.get("ret_period")))
    docs: OrderedDict = OrderedDict()
    for party in data.get("b2b") or []:
        ctin = clean_gstin(party.get("ctin"))
        for inv in party.get("inv") or []:
            d = Doc("R1", "INV", ctin, _clean_str(party.get("trdnm") or party.get("cname")), str(inv.get("inum")), parse_date(inv.get("idt")),
                    total=parse_amount(inv.get("val")), pos=pos_code(inv.get("pos")), reverse_charge=_yes(inv.get("rchrg")),
                    filing_period=g.period, source="B2B")
            for ln in _items(inv):
                _fold(docs, d, ln)
    for grp in data.get("b2cl") or []:
        for inv in grp.get("inv") or []:
            d = Doc("R1", "INV", None, None, str(inv.get("inum")), parse_date(inv.get("idt")), total=parse_amount(inv.get("val")),
                    pos=pos_code(grp.get("pos") or inv.get("pos")), filing_period=g.period, source="B2CL")
            for ln in _items(inv):
                _fold(docs, d, ln)
    g.invoices = _finish(docs)
    for r in data.get("b2cs") or []:
        g.summaries.append({"pos": pos_code(r.get("pos")), "rate": _rate(r.get("rt")), "taxable": str(_dec(r.get("txval"))),
                            "type": r.get("sply_ty") or r.get("typ")})
    for key in ("cdnr", "cdnur"):
        for party in data.get(key) or []:
            notes = party.get("nt") or ([party] if key == "cdnur" else [])
            for nt in notes:
                kind = str(nt.get("ntty") or "C").upper()
                nd = parse_date(nt.get("nt_dt"))
                g.notes.append({"type": "Debit note" if kind.startswith("D") else "Credit note", "gstin": clean_gstin(party.get("ctin")),
                                "no": str(nt.get("nt_num")), "date": nd.isoformat() if nd else None,
                                "total": str(_dec(nt.get("val")))})
    for grp in data.get("exp") or []:
        for inv in grp.get("inv") or []:
            dd = parse_date(inv.get("idt"))
            g.exports.append({"no": str(inv.get("inum")), "date": dd.isoformat() if dd else None, "total": str(_dec(inv.get("val"))),
                              "type": grp.get("exp_typ")})
    return g


# ---- Excel ---------------------------------------------------------------------------------
FIELDS = {
    "gstin": ("gstin/uin of recipient", "gstin of recipient", "recipient gstin", "gstin/uin", "ctin"),
    "party": ("receiver name", "recipient name", "trade/legal name", "name of recipient", "customer name"),
    "doc_no": ("invoice number", "invoice no", "note number", "note/refund voucher number", "debit note/credit note number"),
    "date": ("invoice date", "note date", "note/refund voucher date"),
    "value": ("invoice value", "note value", "note/refund voucher value"),
    "pos": ("place of supply",),
    "rcm": ("reverse charge",),
    "rate": ("rate", "tax rate", "rate %"),
    "taxable": ("taxable value",),
    "igst": ("integrated tax", "igst"),
    "cgst": ("central tax", "cgst"),
    "sgst": ("state/ut tax", "state tax", "sgst"),
    "cess": ("cess amount", "cess"),
    "note_type": ("document type", "note type", "type of note"),
    "type": ("type", "export type"),
}


def _kind(title: str) -> str | None:
    t = re.sub(r"[^a-z0-9]", "", title.lower())
    if t.startswith(("b2ba", "b2cla", "b2csa", "cdnra", "cdnura", "expa")):
        return None  # amendments
    for k in ("cdnur", "cdnr", "b2cl", "b2cs", "b2b", "exp"):
        if t.startswith(k):
            return k
    return None


def _header(rows: list[list[Any]]) -> tuple[int, dict[str, int]] | None:
    for i, r in enumerate(rows[:15]):
        cells = [_hnorm(c) for c in r]
        if not (any("taxable value" in c for c in cells) and any("rate" in c for c in cells)):
            continue
        nxt = [_hnorm(c) for c in rows[i + 1]] if i + 1 < len(rows) else []
        # a two-row header: the group row (e.g. "Tax Amount") above the detail row ("Integrated Tax")
        two = bool(nxt) and any(nxt) and not any(isinstance(c, (int, float)) for c in rows[i + 1]) \
            and not any(clean_gstin(c) for c in rows[i + 1])
        width = max(len(cells), len(nxt))
        names = [(nxt[j] if two and j < len(nxt) and nxt[j] else (cells[j] if j < len(cells) else "")) for j in range(width)]
        cols: dict[str, int] = {}
        for f, aliases in FIELDS.items():
            for a in aliases:  # exact names first, then names that start with one
                j = next((j for j, n in enumerate(names) if n == a), None)
                if j is None:
                    j = next((j for j, n in enumerate(names) if n.startswith(a + " ") or n.startswith(a + "/")), None)
                if j is not None and j not in cols.values():
                    cols[f] = j
                    break
        return (i + 2 if two else i + 1), cols
    return None


def _parse_excel(path: Path) -> Gstr1:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    g = Gstr1()
    docs: OrderedDict = OrderedDict()
    try:
        for ws in wb.worksheets:
            kind = _kind(ws.title)
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            if g.gstin is None:
                for r in rows[:12]:
                    for j, c in enumerate(r):
                        if _hnorm(c) in ("gstin", "gstin of the taxpayer", "gstin of taxpayer"):
                            g.gstin = next((clean_gstin(x) for x in r[j + 1:] if clean_gstin(x)), None)
            if kind is None:
                if rows and _hnorm(ws.title) not in ("read me", "readme", "help instruction", "master", "hsn", "docs", "doc"):
                    g.skipped_sheets.append(ws.title)
                continue
            h = _header(rows)
            if not h:
                continue
            start, cols = h

            def c(r, f):
                j = cols.get(f)
                return r[j] if j is not None and j < len(r) else None

            for r in rows[start:]:
                if not any(x not in (None, "") for x in r):
                    continue
                taxable = parse_amount(c(r, "taxable"))
                if kind == "b2cs":
                    if taxable is None:
                        continue
                    g.summaries.append({"pos": pos_code(c(r, "pos")), "rate": _rate(c(r, "rate")), "taxable": str(taxable),
                                        "type": _clean_str(c(r, "type"))})
                    continue
                no = _clean_str(c(r, "doc_no"))
                if not no or no.lower().startswith(("total", "summary")):
                    continue
                dd = parse_date(c(r, "date"))
                if kind in ("cdnr", "cdnur"):
                    t = str(c(r, "note_type") or "C").upper()
                    g.notes.append({"type": "Debit note" if t.startswith("D") else "Credit note", "gstin": clean_gstin(c(r, "gstin")),
                                    "party": _clean_str(c(r, "party")), "no": no, "date": dd.isoformat() if dd else None,
                                    "total": str(parse_amount(c(r, "value")) or taxable or 0)})
                    continue
                if kind == "exp":
                    g.exports.append({"no": no, "date": dd.isoformat() if dd else None, "total": str(parse_amount(c(r, "value")) or taxable or 0),
                                      "type": _clean_str(c(r, "type"))})
                    continue
                gstin = clean_gstin(c(r, "gstin")) if kind == "b2b" else None
                if kind == "b2b" and not gstin:
                    continue
                d = Doc("R1", "INV", gstin, _clean_str(c(r, "party")), no, dd, total=parse_amount(c(r, "value")), pos=pos_code(c(r, "pos")),
                        reverse_charge=_yes(c(r, "rcm")), source=ws.title)
                _fold(docs, d, _line(taxable, parse_amount(c(r, "igst")), parse_amount(c(r, "cgst")), parse_amount(c(r, "sgst")),
                                     parse_amount(c(r, "cess")), rate=_rate(c(r, "rate"))))
    finally:
        wb.close()
    g.invoices = _finish(docs)
    return g


def parse_gstr1(path: Path) -> Gstr1:
    suffix = path.suffix.lower()
    if suffix == ".json":
        g = _parse_json(path)
    elif suffix in (".xlsx", ".xlsm"):
        g = _parse_excel(path)
    else:
        raise ProfileError("Upload the GSTR-1 as downloaded from the GST portal (JSON or Excel), or the offline tool's Excel")
    if not (g.invoices or g.summaries or g.notes or g.exports):
        raise ProfileError("No invoices found in this GSTR-1 (B2B, B2CL, B2CS, CDNR and EXP are empty)")
    return g
