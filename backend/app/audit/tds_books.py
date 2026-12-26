"""The books as the TDS check reads them: every entry (voucher) with its ledger lines, from Zoho or from Tally.

  {"id", "kind": bill | expense | journal | ..., "number", "date", "party", "text", "sections": [TDS sections named on the bill],
   "lines": [{"ledger", "group", "amount" (debit positive), "party"}]}

Zoho: the Account Transactions report, which lists every account's entries 200 to a call, put back together by transaction. The
bill and expense lists add the vendor, and a bill that carries TDS is opened once for the section it was deducted under.
Tally: the vouchers kept by Read vouchers (books file of kind "voucher").
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import tds_rules as tr
from app.audit.fetch import OutOfCalls, Reader, _d
from app.audit.registers import VOUCHER, Offline
from app.audit.tds_setup import norm_type
from app.models import BooksFile, Org, TdsTax, Vendor, ZohoDoc

SALES = ("invoice", "customer_payment", "creditnote", "credit_note", "sales_receipt", "retainer", "refund", "transfer", "deposit")


def _kind(t: str) -> str:
    k = re.sub(r"[\s-]+", "_", (t or "").strip().lower())
    return {"bills": "bill", "expenses": "expense", "vendorpayment": "vendor_payment", "payments_made": "vendor_payment",
            "bill_payment": "vendor_payment", "vendorcredit": "vendor_credit", "vendor_credits": "vendor_credit",
            "manual_journal": "journal", "journals": "journal"}.get(k, k)


def parties(db: Session, org: Org) -> dict[str, dict]:
    """The company's vendors by name (lower case): PAN, GSTIN, GST treatment."""
    return {v.name.strip().lower(): {"name": v.name, "pan": (v.pan or "").upper(), "gstin": (v.gstin or "").upper(), "id": v.external_contact_id or "",
                                     "overseas": "overseas" in (v.gst_treatment or "").lower()}
            for v in db.scalars(select(Vendor).where(Vendor.org_id == org.id))}


# ---- Zoho --------------------------------------------------------------------------------------------------------
def group_rows(rows: list[dict], groups: dict[str, str], docs: dict[str, dict], by_no: dict[tuple, dict]) -> list[dict]:
    """The report's rows as entries. docs: the bills, expenses and vendor credits listed, by Zoho id; by_no: by (kind, number, date)."""
    out: dict[tuple, dict] = {}
    for r in rows:
        kind = _kind(r.get("transaction_type") or "")
        if kind.startswith(SALES):
            continue
        tid, no, when = str(r.get("transaction_id") or ""), str(r.get("entry_number") or ""), r["date"]
        key = (kind, tid) if tid else (kind, no, when)
        v = out.get(key)
        if v is None:
            d = docs.get(tid) or by_no.get((kind, no, when)) or {}
            v = out[key] = {"id": tid or str(d.get("id") or "") or f"{kind}|{no}|{when}", "kind": kind, "number": no or d.get("number") or "",
                            "date": when, "party": d.get("party") or "", "text": "", "sections": [], "modified": d.get("modified") or "", "lines": []}
        amt = float(r.get("debit_amount") or 0) - float(r.get("credit_amount") or 0)
        aid = str(r.get("account_id") or "")
        v["lines"].append({"ledger": r.get("account_name") or "", "group": groups.get(aid, ""), "amount": round(amt, 2), "party": r.get("payee") or ""})
        if not v["text"] and r.get("description"):
            v["text"] = str(r["description"])[:300]
    return list(out.values())


def _bill_sections(db: Session, org: Org, rd: Reader, bills: list[dict], progress) -> None:
    """The section each bill's TDS was deducted under (the bill's TDS rate in Zoho). Kept, so each bill is opened once."""
    taxes = {t.external_id: t for t in db.scalars(select(TdsTax).where(TdsTax.org_id == org.id))}
    for i, v in enumerate(bills):
        if i % 25 == 0:
            progress(78 + 10 * i // max(1, len(bills)), f"Reading the TDS section on bills ({i} of {len(bills)})")
        have = rd.cache.get(("billtds", v["id"]))
        if have is None or (v["modified"] and have.modified != v["modified"]):
            if rd.stopped:
                rd.pending += 1
                continue
            try:
                d = (rd._call(rd.z.get, f"/bills/{v['id']}") or {}).get("bill") or {}
            except OutOfCalls as e:
                rd.stopped, rd.pending = str(e), rd.pending + 1
                continue
            except Exception:  # noqa: BLE001 - the section stays unknown; the amounts are still checked
                continue
            ids = {str(d.get("tds_tax_id") or "")} | {str(li.get("tds_tax_id") or "") for li in d.get("line_items") or []}
            data = {"tds": sorted(ids - {""}), "names": sorted({str(d.get("tds_tax_name") or "")} - {""})}
            if have is None:
                have = ZohoDoc(firm_id=org.firm_id, org_id=org.id, kind="billtds", zoho_id=v["id"], number=v["number"][:80], date=_d(v["date"]),
                               modified=v["modified"][:40], data=data)
                db.add(have)
                rd.cache[("billtds", v["id"])] = have
            else:
                have.data, have.modified, have.read_at = data, v["modified"][:40], datetime.now(timezone.utc)
            rd.read += 1
        else:
            rd.cached += 1
        got = [taxes[x] for x in (have.data or {}).get("tds") or [] if x in taxes]
        named = [tr.tds_family(t.section or "") or tr.tds_family(t.name) for t in got] or [tr.tds_family(n) for n in (have.data or {}).get("names") or []]
        v["sections"] = sorted({f for f in named if f})


def read_zoho(db: Session, org: Org, z, frm: date, to: date, is_tds, progress) -> tuple[list[dict], object, list[str]]:
    from app.tally.service import months

    rd = Reader(db, org, z, progress=progress)
    notes: list[str] = []
    progress(2, "Reading the chart of accounts from Zoho")
    groups = {str(a.get("account_id")): norm_type(a.get("account_type")) for a in rd.accounts() or []}
    docs, by_no = {}, {}
    for kind, id_key, k in (("bill", "bill_id", "bill"), ("expense", "expense_id", "expense"), ("vendorcredit", "vendor_credit_id", "vendor_credit")):
        progress(4, "Listing bills and expenses in Zoho")
        for r in rd.listing(kind, frm, to):
            d = {"id": str(r.get(id_key) or ""), "party": r.get("vendor_name") or "", "modified": str(r.get("last_modified_time") or ""),
                 "number": r.get("bill_number") or r.get("vendor_credit_number") or r.get("reference_number") or ""}
            docs[d["id"]] = d
            by_no[(k, str(d["number"]), str(r.get("date") or "")[:10])] = d
    vs: list[dict] = []
    ms = months(frm, to)
    for i, (a, b) in enumerate(ms):
        progress(8 + 68 * i // len(ms), f"Reading the ledgers from Zoho: {a:%b %Y}")
        rows, why = rd.ledger_entries(None, a, b)
        if rows is None:
            notes.append(f"{a:%b %Y}: the ledgers couldn't be read ({why}), so yearly limits may look uncrossed. Run again.")
            if not rd.stopped:
                rd.stopped, rd.pending = why, rd.pending + 1
            continue
        vs += group_rows([r for r in rows if a.isoformat() <= r["date"] <= b.isoformat()], groups, docs, by_no)
    with_tds = [v for v in vs if v["kind"] == "bill" and any(is_tds(ln["ledger"], ln["group"]) for ln in v["lines"]) and "|" not in v["id"]]
    _bill_sections(db, org, rd, with_tds, progress)
    rd.keep_count()
    return vs, rd, notes


# ---- Tally -------------------------------------------------------------------------------------------------------
def tally_months(db: Session, org: Org) -> list[BooksFile]:
    return list(db.scalars(select(BooksFile).where(BooksFile.org_id == org.id, BooksFile.kind == VOUCHER).order_by(BooksFile.date_from, BooksFile.id)))


def read_tally(db: Session, org: Org, frm: date, to: date) -> tuple[list[dict], object, list[str]]:
    from app.tally.service import months

    seen: dict[str, dict] = {}
    spans = []
    for f in tally_months(db, org):
        if f.date_to < frm or f.date_from > to:
            continue
        spans.append((f.date_from, f.date_to))
        for v in (f.data or {}).get("vouchers") or []:
            if frm.isoformat() <= v["date"] <= to.isoformat():
                lines = [{**ln, "party": ""} for ln in v["lines"]]
                seen[v["id"] or f"{v['type']}|{v['number']}|{v['date']}"] = {
                    **v, "number": v["reference"] if v["kind"] in ("purchase", "journal") and v.get("reference") else v["number"], "sections": [], "lines": lines}
    gaps = [f"{a:%b %Y}" for a, b in months(frm, to) if not any(x <= a and y >= b for x, y in spans)]
    notes = [f"No vouchers read from Tally for {', '.join(gaps)}, so yearly limits may look uncrossed. Read them under "
             "Audit › GST › Books files, then run again."] if gaps else []
    return list(seen.values()), Offline(), notes
