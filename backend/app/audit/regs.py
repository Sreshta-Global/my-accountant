"""A company's GST registrations (one GSTIN per state) for the GST audit, and which registration each document belongs to.

The audit runs for one GSTIN at a time: returns are kept per GSTIN (each return file states its own), and the books are
split by the Zoho Location a document is booked under (Admin › Zoho Books › Sync reads the locations and their GSTINs;
Sales › Marketplaces › GST registrations ties a GSTIN to a location by hand). A document with no location, or one under a
location that has no GSTIN of its own, belongs to the company's main GSTIN (the head office).

Stored per-registration records (ITC review lines, approvals, GSTR-9 figures) keep the main GSTIN as "" so that records made
before registrations existed stay the main GSTIN's.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Client, Org

ALL = "*"  # every registration added together (returns vs books and the checks only)


def clean(g: str | None) -> str:
    return (g or "").strip().upper()


def main_gstin(db: Session, org: Org) -> str:
    c = db.get(Client, org.client_id)
    return clean(c.gstin) if c and c.gstin and len(clean(c.gstin)) == 15 else ""


def registrations(db: Session, org: Org) -> list[dict]:
    """[{gstin, state, location_id, location, main}] main GSTIN first."""
    from app.export.zoho_bills import STATES
    from app.sales.eco_service import location_of
    from app.sales.eco_service import registrations as sales_regs

    main = main_gstin(db, org)
    gs = sales_regs(db, org.id)
    if main and main not in gs:
        gs.insert(0, main)
    for g in (org.gst_locations or {}):  # a GSTIN tied to a Zoho Location by hand
        g = clean(g)
        if len(g) == 15 and (not main or g[2:12] == main[2:12]) and g not in gs:
            gs.append(g)
    names = {str(x.get("location_id")): x.get("name") or "" for x in org.locations or []}
    out = []
    for g in gs:
        lid = location_of(db, org, g)
        out.append({"gstin": g, "state": STATES.get(g[:2], g[:2]), "location_id": lid, "location": names.get(str(lid), "") if lid else "",
                    "main": g == main})
    return out


def pick(db: Session, org: Org, gstin: str | None, allow_all: bool = False) -> str:
    """The GSTIN asked for, checked against the company's registrations: the main GSTIN when none is given."""
    g = clean(gstin)
    if not g:
        return main_gstin(db, org)
    if g == ALL:
        if not allow_all:
            raise ValueError("Pick one GSTIN: this is prepared registration by registration")
        return ALL
    if g not in {r["gstin"] for r in registrations(db, org)}:
        raise ValueError(f"GSTIN {g} isn't one of this company's registrations. Add it in Sales › Marketplaces › GST registrations, "
                         "or run Sync from Zoho if it is a Zoho Location")
    return g


def key(db: Session, org: Org, gstin: str | None) -> str:
    """How a registration is stored: "" for the main GSTIN, else the GSTIN."""
    g = clean(gstin)
    return "" if not g or g == main_gstin(db, org) else g


def location_map(db: Session, org: Org) -> dict[str, str]:
    """Zoho location_id -> the GSTIN its documents count under."""
    out: dict[str, str] = {}
    for x in org.locations or []:
        if x.get("location_id") and len(clean(x.get("gstin"))) == 15:
            out[str(x["location_id"])] = clean(x["gstin"])
    for g, lid in (org.gst_locations or {}).items():  # a tie made by hand wins
        if lid:
            out[str(lid)] = clean(g)
    return out


def name_map(org: Org, locs: dict[str, str]) -> dict[str, str]:
    """Location name (lower case) -> GSTIN, for uploaded exports that carry the location's name only."""
    return {(x.get("name") or "").strip().lower(): locs[str(x["location_id"])] for x in org.locations or []
            if x.get("location_id") and str(x["location_id"]) in locs and (x.get("name") or "").strip()}


def doc_gstin(d: dict, locs: dict[str, str], names: dict[str, str], main: str) -> str:
    lid = str(d.get("location_id") or "")
    if lid and lid in locs:
        return locs[lid]
    nm = (d.get("location_name") or "").strip().lower()
    if nm and nm in names:
        return names[nm]
    return main


def split(db: Session, org: Org, books: dict[str, list[dict]], gstin: str) -> tuple[dict[str, list[dict]], list[str]]:
    """The books of one registration (all of them for ALL), and notes on what the split rests on."""
    if gstin == ALL:
        return books, []
    main = main_gstin(db, org)
    locs = location_map(db, org)
    names = name_map(org, locs)
    regs = registrations(db, org)
    out, notes = {}, []
    if len(regs) > 1 and not locs:
        notes.append("This company has more than one GSTIN but the app knows no Zoho Location for them, so every document counts "
                     "under the main GSTIN. Run Sync from Zoho (Admin › Zoho Books), or tie each GSTIN to its location in "
                     "Sales › Marketplaces › GST registrations.")
    unknown = 0
    for k, docs in books.items():
        if not isinstance(docs, list):
            out[k] = docs
            continue
        keep = []
        for d in docs:
            if not isinstance(d, dict):
                continue
            lid = str(d.get("location_id") or "")
            if lid and lid not in locs:
                unknown += 1
            if doc_gstin(d, locs, names, main) == gstin:
                keep.append(d)
        out[k] = keep
    if unknown:
        notes.append(f"{unknown} document(s) are under a Zoho Location with no GSTIN of its own: they count under the main GSTIN "
                     f"{main}. Tie that location to its GSTIN in Sales › Marketplaces › GST registrations if that's wrong.")
    return out, notes
