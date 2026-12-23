"""Tally vouchers turned into the same books the GST audit reads from uploaded files (app.audit.registers).

A month of vouchers read through the connector becomes, per kind, what an uploaded export of that month would have given:
bills (Purchase), invoices (Sales), credit notes, vendor credits (Debit Note), expenses (Payment or Journal vouchers that book
GST input tax without a supplier), payments made and received (bill-wise allocations "Agst Ref" on the party), and the entries
on the input tax ledgers. They are kept as books files marked as read from Tally, so Checks, Returns vs books, the ITC review
and GSTR-9 take them with "Books from: uploaded files", exactly as they take a Zoho export.

Which ledger is the party, a tax or a line is told by its primary group in Tally (from the last Sync from Tally) and, for tax,
by its name: Tally keeps GST in Duties & Taxes ledgers named for their head.
"""

from __future__ import annotations

import re

from app.audit.registers import HEADS, itc_head

SLABS = (0.0, 0.1, 0.25, 1.0, 1.5, 3.0, 5.0, 6.0, 7.5, 12.0, 18.0, 28.0)
KIND_OF_BASE = {"purchase": "bill", "sales": "invoice", "credit note": "creditnote", "debit note": "vendorcredit"}
# the sign that makes a line's amount positive: Tally gives debits as negative amounts
SIGN = {"bill": -1, "expense": -1, "creditnote": -1, "invoice": 1, "vendorcredit": 1}
LINE_TYPES = ("purchase accounts", "direct expenses", "indirect expenses", "fixed assets", "sales accounts", "direct incomes",
              "indirect incomes", "current assets", "stock-in-hand", "misc. expenses (asset)", "loans & advances (asset)")


def r2(v: float) -> float:
    return round(v + 0.0, 2)


def gst_head(ledger: str, primary: str) -> str | None:
    """The GST head a ledger books (output or input), or None. Only Duties & Taxes ledgers, or ones named for GST, count."""
    low = ledger.lower()
    if primary not in ("duties & taxes", "current liabilities", "current assets", "") and "gst" not in low:
        return None
    if re.search(r"\btds\b|\btcs\b|tax deducted|tax collected", low):
        return None
    return ("igst" if "igst" in low else "cgst" if "cgst" in low else "sgst" if ("sgst" in low or "utgst" in low)
            else "cess" if "cess" in low and "gst" in low else None)


def treatment(gst_type: str | None, gstin: str, sales: bool) -> str:
    t = (gst_type or "").lower()
    if "composition" in t:
        return "business_registered_composition"
    if "sez" in t:
        return "business_sez"
    if "overseas" in t or "import" in t or "export" in t:
        return "overseas"
    if "consumer" in t:
        return "consumer"
    if gstin and len(gstin) == 15:
        return "business_gst"
    return "consumer" if sales else "business_none"


def _slab(pct: float) -> float:
    return min(SLABS, key=lambda s: abs(s - pct)) if pct else 0.0


def kind_of(v: dict, primary: dict[str, str]) -> str | None:
    base = (v["base"] or v["type"]).strip().lower()
    if base in KIND_OF_BASE:
        return KIND_OF_BASE[base]
    if base in ("payment", "journal"):
        prim = [primary.get(e["ledger"], "") for e in v["entries"]]
        has_tax = any(gst_head(e["ledger"], p) and e["amount"] < 0 for e, p in zip(v["entries"], prim))
        has_party = any(p in ("sundry creditors", "sundry debtors") for p in prim)
        if has_tax and not has_party:
            return "expense"
    return None


def to_doc(v: dict, kind: str, primary: dict[str, str], parties: dict[str, dict]) -> dict:
    sign = SIGN[kind]
    party_name = v["party"] or next((e["ledger"] for e in v["entries"] if e["party"]), "")
    heads = {h: 0.0 for h in HEADS}
    lines, party_entry, rcm_tax = [], None, 0.0
    for e in v["entries"]:
        p = primary.get(e["ledger"], "")
        if e["ledger"] == party_name or e["party"] or p in ("sundry creditors", "sundry debtors", "bank accounts", "cash-in-hand",
                                                             "bank od a/c", "bank occ a/c"):
            if e["ledger"] == party_name:
                party_entry = e
            continue
        h = gst_head(e["ledger"], p)
        if h:
            heads[h] = r2(heads[h] + sign * e["amount"])
            continue
        if p in ("duties & taxes",):  # TDS, TCS and other duties: not a line of the supply
            continue
        if v["items"] and p in ("purchase accounts", "sales accounts"):
            continue  # booked through the inventory entries below
        lines.append({"name": e["ledger"], "hsn": "", "account": e["ledger"], "taxable": r2(sign * e["amount"])})
    for it in v["items"]:
        lines.append({"name": it["item"], "hsn": re.sub(r"\s", "", it["hsn"]), "account": it["ledger"],
                      "taxable": r2(sign * it["amount"]), "qty": it["qty"], "unit": it["unit"]})
    if kind == "expense":  # the expense lines are the debits; credits are the bank or cash it was paid from
        lines = [ln for ln in lines if ln["taxable"] > 0]
    taxable = sum(ln["taxable"] for ln in lines)
    tax = sum(heads.values())
    pct = _slab(tax / taxable * 100) if taxable and tax else 0.0
    info = parties.get(party_name, {})
    gstin = v["gstin"] or info.get("gstin") or ""
    out_lines = []
    for ln in lines:
        share = ln["taxable"] / taxable if taxable else 0.0
        out_lines.append({"name": ln["name"][:200], "hsn": ln["hsn"], "account_id": "", "account": ln["account"],
                          "taxable": ln["taxable"], "tax": r2(tax * share), "tax_pct": pct, "tax_name": "", "tax_id": "",
                          "itc": None, "exemption": "" if tax else ("Exempt or nil-rated" if kind in ("invoice", "creditnote") else ""),
                          "type": "goods" if ln.get("qty") else "", "rcm": v["rcm"], "rcm_tax": r2(tax * share) if v["rcm"] else 0.0,
                          "qty": ln.get("qty", 0.0), "unit": ln.get("unit", "")})
    total = abs(party_entry["amount"]) if party_entry else r2(taxable + (0 if v["rcm"] else tax))
    new_ref = next((b["name"] for b in (party_entry or {}).get("bills", []) if b["type"].lower() == "new ref" and b["name"]), "")
    number = (v["reference"] or v["number"]) if kind in ("bill", "vendorcredit", "expense") else v["number"]
    applied = next((b["name"] for b in (party_entry or {}).get("bills", []) if b["type"].lower() == "agst ref"), "")
    return {
        "kind": kind, "id": new_ref or v["guid"], "number": number or v["number"], "date": v["date"], "due_date": None,
        "status": "open", "party": party_name, "party_id": party_name.lower(), "gstin": gstin,
        "treatment": treatment(info.get("gst_type"), gstin, kind in ("invoice", "creditnote")), "pos": v["pos"] or info.get("state") or "",
        "currency": "INR", "fx": 1.0, "total": r2(total), "balance": r2(total), "tax_total": r2(tax), "rcm": v["rcm"],
        "lines": out_lines, "payments": [], "credits": [], "text": v["narration"][:500], "created": None, "modified": "",
        "heads": heads if any(heads.values()) else None, "applied_to": applied, "source": "tally", "voucher": v["number"],
        "voucher_type": v["type"], "guid": v["guid"], "location_id": "", "location_name": "",
    }


def build(vouchers: list[dict], primary: dict[str, str], parties: dict[str, dict]) -> dict:
    """{kind: docs} for the document kinds, {vendorpayment | customerpayment: payments}, and itcledger entries."""
    docs: dict[str, list[dict]] = {k: [] for k in SIGN}
    pays: dict[str, list[dict]] = {"vendorpayment": [], "customerpayment": []}
    entries: list[dict] = []
    for v in vouchers:
        if not v["date"]:
            continue
        kind = kind_of(v, primary)
        if kind:
            docs[kind].append(to_doc(v, kind, primary, parties))
        base = (v["base"] or v["type"]).strip().lower()
        for e in v["entries"]:
            p = primary.get(e["ledger"], "")
            if itc_head(e["ledger"]):
                entries.append({"date": v["date"], "ledger": e["ledger"], "head": itc_head(e["ledger"]), "type": v["type"],
                                "txn": f"{v['type'].lower()}|{v['number']}|{v['date']}", "number": v["number"],
                                "against": v["party"], "description": v["narration"][:200], "amount": r2(-e["amount"])})
            # settlement of a bill or invoice: an "Agst Ref" allocation on the party in any voucher but the bill itself
            if p in ("sundry creditors", "sundry debtors") and base not in ("purchase", "sales"):
                side = "vendorpayment" if p == "sundry creditors" else "customerpayment"
                for b in e["bills"]:
                    if b["type"].lower() == "agst ref" and b["name"] and b["amount"]:
                        if base in ("credit note", "debit note"):
                            continue  # credit and debit notes are put on their bill or invoice as credits instead
                        pays[side].append({"date": v["date"], "paid_on": v["date"], "amount": r2(abs(b["amount"])),
                                           "doc_id": b["name"], "doc_no": b["name"]})
    return {**docs, **pays, "itcledger": entries}
