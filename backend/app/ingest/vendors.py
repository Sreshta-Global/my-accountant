"""Read Zoho Books' Vendors export (Purchases > Vendors > Export) into the org's vendor list.

Bills pick a vendor from this list, never from free text, so the import sheet always
carries a name Zoho already knows. GSTIN is kept to recognise the vendor on a bill.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from app.ingest.parser import ProfileError, _norm, list_columns, read_table

COLUMNS = {
    "name": ["display name", "contact name", "vendor name", "vendor display name", "name"],
    "company": ["company name"],
    "gstin": ["gst identification number (gstin)", "gstin", "gst number", "gstin/uin", "gst no"],
    "pan": ["pan number", "pan"],
    "treatment": ["gst treatment"],
    "place": ["place of contact", "place of supply", "source of supply", "billing state"],
    "id": ["contact id", "vendor id"],
    "status": ["status", "contact status"],
    "type": ["contact type"],
}
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")


@dataclass
class VendorRow:
    name: str
    company_name: str | None
    gstin: str | None
    pan: str | None
    gst_treatment: str | None
    place: str | None
    external_contact_id: str | None
    active: bool


def clean_gstin(v: str | None) -> str | None:
    g = re.sub(r"[^0-9A-Za-z]", "", v or "").upper()
    return g if GSTIN_RE.match(g) else None


def parse_vendors(path: Path) -> list[VendorRow]:
    header_idx, header, _ = list_columns(path)
    norm = [_norm(h) for h in header]
    col = {f: next((norm.index(n) for n in names if n in norm), None) for f, names in COLUMNS.items()}
    if col["name"] is None:
        raise ProfileError("This doesn't look like Zoho's Vendors export: it needs a 'Display Name' or 'Contact Name' column.")

    def cell(r, f):
        i = col[f]
        if i is None or i >= len(r) or r[i] is None:
            return None
        v = str(r[i]).strip()
        return (v[:-2] if f == "id" and v.endswith(".0") else v) or None

    out, seen = [], set()
    for r in read_table(path)[header_idx + 1 :]:
        name = cell(r, "name")
        if not name or name in seen:
            continue
        if (cell(r, "type") or "vendor").lower() not in ("vendor", "vendors"):
            continue  # a contacts export may mix customers in
        seen.add(name)
        gstin = clean_gstin(cell(r, "gstin"))
        pan = (cell(r, "pan") or (gstin[2:12] if gstin else None) or "").upper() or None
        out.append(VendorRow(name, cell(r, "company"), gstin, pan, cell(r, "treatment"), cell(r, "place"), cell(r, "id"),
                             (cell(r, "status") or "active").lower() != "inactive"))
    return out
