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


PARTY_GROUPS = ("sundry creditors", "sundry debtors")
MONEY_GROUPS = ("bank accounts", "cash-in-hand", "bank od a/c", "bank occ a/c")
EXPENSE_GROUPS = ("purchase accounts", "direct expenses", "indirect expenses", "fixed assets", "misc. expenses (asset)")
INCOME_GROUPS = ("sales accounts", "direct incomes", "indirect incomes")


def _base(v: dict) -> str:
    return (v["base"] or v["type"]).strip().lower()


def kind_of(v: dict, primary: dict[str, str]) -> str | None:
    """What a voucher is for the books. By its base type first (renamed voucher types keep it); a Journal or Payment that
    books a purchase or sale (as many offices do) by its ledgers: a supplier credited against expense or asset ledgers is a
    bill, a customer debited against income ledgers an invoice, input GST on expenses with no party an expense."""
    base = _base(v)
    if base in KIND_OF_BASE:
        return KIND_OF_BASE[base]
    if base not in ("payment", "journal", "receipt"):
        return None
    ents = [(e, primary.get(e["ledger"], "")) for e in v["entries"]]
    in_tax = any(gst_head(e["ledger"], p) and e["amount"] < 0 for e, p in ents)
    out_tax = any(gst_head(e["ledger"], p) and e["amount"] > 0 for e, p in ents)
    cred_cr = any(p == "sundry creditors" and e["amount"] > 0 for e, p in ents)   # supplier credited
    debt_dr = any(p == "sundry debtors" and e["amount"] < 0 for e, p in ents)     # customer debited
    exp_dr = any(p in EXPENSE_GROUPS and e["amount"] < 0 for e, p in ents)
    inc_cr = any(p in INCOME_GROUPS and e["amount"] > 0 for e, p in ents)
    money = any(p in MONEY_GROUPS for e, p in ents)
    if base == "journal" and cred_cr and exp_dr:
        return "bill"
    if base == "journal" and debt_dr and inc_cr:
        return "invoice"
    has_party = any(p in PARTY_GROUPS for e, p in ents)
    if in_tax and exp_dr and not has_party:
        return "expense"
    if base == "journal" and exp_dr and not has_party and not money and in_tax:
        return "expense"
    if out_tax and inc_cr and not has_party:
        return "invoice"  # a cash or bank sale booked in a Receipt or Journal without a customer
    return None


def to_doc(v: dict, kind: str, primary: dict[str, str], parties: dict[str, dict]) -> dict:
    sign = SIGN[kind]
    want = "sundry creditors" if kind in ("bill", "vendorcredit") else "sundry debtors" if kind in ("invoice", "creditnote") else None
    party_name = v["party"] or next((e["ledger"] for e in v["entries"] if e["party"]), "") or (
        next((e["ledger"] for e in v["entries"] if want and primary.get(e["ledger"], "") == want), ""))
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
        base = _base(v)
        for e in v["entries"]:
            p = primary.get(e["ledger"], "")
            if itc_head(e["ledger"]):
                entries.append({"date": v["date"], "ledger": e["ledger"], "head": itc_head(e["ledger"]), "type": v["type"],
                                "txn": f"{v['type'].lower()}|{v['number']}|{v['date']}", "number": v["number"],
                                "against": v["party"], "description": v["narration"][:200], "amount": r2(-e["amount"])})
            # settlement of a bill or invoice: an "Agst Ref" allocation on the party in any voucher but the bill itself
            if p in PARTY_GROUPS and base not in ("purchase", "sales") and kind not in ("bill", "invoice"):
                side = "vendorpayment" if p == "sundry creditors" else "customerpayment"
                for b in e["bills"]:
                    if b["type"].lower() == "agst ref" and b["name"] and b["amount"]:
                        if base in ("credit note", "debit note"):
                            continue  # credit and debit notes are put on their bill or invoice as credits instead
                        pays[side].append({"date": v["date"], "paid_on": v["date"], "amount": r2(abs(b["amount"])),
                                           "doc_id": b["name"], "doc_no": b["name"]})
    return {**docs, **pays, "itcledger": entries}


def ledger_lines(vouchers: list[dict], primary: dict[str, str]) -> list[dict]:
    """Every voucher that isn't a sale or receipt with its ledger lines (debits positive) and each ledger's primary group, for the
    TDS check: it needs the TDS ledgers and the payments with no supplier, which build() leaves out."""
    out = []
    for v in vouchers:
        base = _base(v)
        if not v["date"] or base in ("sales", "credit note", "receipt", "contra"):
            continue
        entries = [(e["ledger"], e["amount"]) for e in v["entries"]]
        if v["items"]:  # an item invoice: the purchase ledgers are on the items
            entries = [(n, a) for n, a in entries if primary.get(n, "") != "purchase accounts"] + [(it["ledger"], it["amount"]) for it in v["items"] if it["ledger"]]
        lines = [{"ledger": n, "group": primary.get(n, ""), "amount": r2(-a)} for n, a in entries if a]
        if lines:
            out.append({"id": v["guid"], "kind": base, "type": v["type"], "number": v["number"], "reference": v["reference"], "date": v["date"],
                        "party": v["party"], "text": v["narration"][:300], "lines": lines})
    return out


def describe(vouchers: list[dict], primary: dict[str, str]) -> dict:
    """Counts by voucher type and base type, and the first vouchers not taken as any document, to see why."""
    from collections import Counter

    by_type, by_base, odd = Counter(), Counter(), []
    for v in vouchers:
        by_type[v["type"]] += 1
        by_base[_base(v)] += 1
        settles = any(primary.get(e["ledger"], "") in PARTY_GROUPS and any(b["type"].lower() == "agst ref" for b in e["bills"])
                      for e in v["entries"])
        if not kind_of(v, primary) and not settles and len(odd) < 6:
            odd.append({"type": v["type"], "base": v["base"], "number": v["number"], "date": v["date"], "party": v["party"],
                        "entries": [{"ledger": e["ledger"], "group": primary.get(e["ledger"], "?"), "amount": e["amount"]}
                                    for e in v["entries"][:8]], "items": len(v["items"])})
    return {"by_type": dict(by_type), "by_base": dict(by_base), "not_taken": odd}
