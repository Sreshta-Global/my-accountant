"""Zoho Books import sheets from approved bills, and the bill files to attach.

  bills     bills with a vendor      Purchases > Bills > Import (one row per item line, each with its account;
                                     the bill's TDS, if any, on each of its rows)
  expenses  bills without a vendor   Purchases > Expenses > Import (amount is tax inclusive)
  files     a zip of the bill files renamed by type, number and vendor, with an index,
            to attach each file to its entry. Zoho's import sheet cannot carry files;
            once Zoho is connected the app attaches them itself.

Column headers and tax names (GST18 for CGST+SGST, IGST18 for inter-state) follow Zoho's
India defaults and must be confirmed with one test import per org.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from decimal import Decimal
from pathlib import Path

from app.bills.extract import money, to_dec

COLUMNS = {
    "bills": ["Bill Date", "Due Date", "Bill Number", "Vendor Name", "GST Treatment", "GST Identification Number (GSTIN)",
              "Source of Supply", "Is Inclusive Tax", "Account", "Description", "Quantity", "Rate", "Tax Name", "Tax Percentage",
              "HSN/SAC", "Discount", "ITC Eligibility", "Is Reverse Charge Applied", "Discount Type", "Is Discount Before Tax",
              "Entity Discount Percent", "Entity Discount Amount", "Order Number", "Branch Name",
              "Adjustment", "TDS Name", "TDS Percentage", "Notes"],
    "expenses": ["Expense Date", "Expense Account", "Paid Through", "Amount", "Is Inclusive Tax", "Tax Name", "Tax Percentage",
                 "GST Identification Number (GSTIN)", "Source of Supply", "Reference#", "Description"],
}
TITLES = {"bills": "Bills", "expenses": "Expenses", "files": "Bill files"}
# Zoho Books' own state codes: Andhra Pradesh is AD and Odisha OD (not AP / OR), Telangana TS.
STATES = {"01": "JK", "02": "HP", "03": "PB", "04": "CH", "05": "UK", "06": "HR", "07": "DL", "08": "RJ", "09": "UP", "10": "BR",
          "11": "SK", "12": "AR", "13": "NL", "14": "MN", "15": "MZ", "16": "TR", "17": "ML", "18": "AS", "19": "WB", "20": "JH",
          "21": "OD", "22": "CG", "23": "MP", "24": "GJ", "26": "DN", "27": "MH", "29": "KA", "30": "GA", "31": "LD", "32": "KL",
          "33": "TN", "34": "PY", "35": "AN", "36": "TS", "37": "AD", "38": "LA", "97": "OT"}


def tax_name(rate: Decimal, inter_state: bool) -> str:
    if rate is None:
        return ""
    r = format(rate.normalize(), "f")
    return f"{'IGST' if inter_state else 'GST'}{r}"


def _desc(bill) -> str:
    return " ".join(filter(None, [bill.supplier_name, f"({bill.filename})" if bill.filename else None]))[:200]


ITC_LABELS = {"eligible": "Eligible For ITC", "ineligible_section17": "Ineligible - As per Section 17(5)",
              "ineligible_others": "Ineligible Others"}


def bill_rows(bills, vendors: dict, accounts: dict, fmt="%Y-%m-%d", tds: dict | None = None, gst_cost: bool = False,
              locations: dict | None = None) -> list[dict]:
    """gst_cost: the company is not registered under GST, so each line carries its GST in the amount and no tax.
    locations: Zoho location id -> name, for the Branch column."""
    rows = []
    for b in bills:
        rc = bool(getattr(b, "reverse_charge_set", None)) if getattr(b, "reverse_charge_set", None) is not None \
            else bool((getattr(b, "extracted", None) or {}).get("reverse_charge"))
        item_disc = any(ln.get("discount") for ln in b.lines or [])
        ent = not item_disc and bool(getattr(b, "discount", 0) or getattr(b, "discount_percent", None))
        t = (tds or {}).get(b.tds_tax_id) if getattr(b, "tds_tax_id", None) else None
        v = vendors[b.vendor_id]
        treatment = v.gst_treatment or ("Registered Business - Regular" if (v.gstin or b.vendor_gstin) else "Unregistered Business")
        gstin = v.gstin or b.vendor_gstin or ""
        for k, ln in enumerate(b.lines):
            rate = to_dec(ln.get("rate"))
            taxable, qty, unit = to_dec(ln["taxable"]), to_dec(ln.get("qty")), to_dec(ln.get("unit_rate"))
            if gst_cost:
                taxable += (taxable * (rate or 0) / 100).quantize(Decimal("0.01")) + ((b.cess or Decimal(0)) if k == len(b.lines) - 1 else 0)
            if gst_cost or not (qty and unit and abs(qty * unit - taxable) <= Decimal("0.05")):
                qty, unit = Decimal(1), taxable
            rows.append({
                "Bill Date": b.bill_date.strftime(fmt), "Due Date": (b.due_date or b.bill_date).strftime(fmt), "Bill Number": b.bill_no,
                "Vendor Name": v.name, "GST Treatment": treatment, "GST Identification Number (GSTIN)": gstin,
                "Source of Supply": STATES.get(gstin[:2], "") if gstin else "", "Is Inclusive Tax": "false",
                "Account": accounts[ln.get("account_id") or b.account_id].name, "Description": (ln.get("description") or _desc(b))[:2000],
                "Quantity": 1 if qty == 1 else format(qty.normalize(), "f"), "Rate": money(unit),
                "Tax Name": "" if gst_cost else tax_name(rate, b.inter_state), "Tax Percentage": "" if gst_cost else format(rate.normalize(), "f"),
                "HSN/SAC": ln.get("hsn") or "",
                "Discount": money(to_dec(ln["discount"])) if ln.get("discount") and not gst_cost else "",
                "ITC Eligibility": ITC_LABELS.get(ln.get("itc") or "eligible", "") if not gst_cost else "",
                "Is Reverse Charge Applied": "true" if rc else "false",
                "Discount Type": "item_level" if item_disc else "entity_level" if ent else "",
                "Is Discount Before Tax": ("false" if getattr(b, "discount_before_tax", True) is False else "true") if item_disc or ent else "",
                "Entity Discount Percent": format(Decimal(b.discount_percent).normalize(), "f") if ent and b.discount_percent else "",
                "Entity Discount Amount": money(b.discount) if ent and not getattr(b, "discount_percent", None) else "",
                "Order Number": getattr(b, "reference_no", None) or "",
                "Branch Name": (locations or {}).get(getattr(b, "location_id", None), "") if getattr(b, "location_id", None) else "",
                "Adjustment": money(b.adjustment or Decimal(0)), "TDS Name": t.name if t else "",
                "TDS Percentage": format(Decimal(t.rate).normalize(), "f") if t else "", "Notes": b.notes or "",
            })
    return rows


def expense_rows(bills, accounts: dict, paid: dict, fmt="%Y-%m-%d", gst_cost: bool = False) -> list[dict]:
    rows = []
    for b in bills:
        rate = None if gst_cost else to_dec((b.lines or [{}])[0].get("rate"))
        rows.append({
            "Expense Date": b.bill_date.strftime(fmt), "Expense Account": accounts[(b.lines or [{}])[0].get("account_id") or b.account_id].name,
            "Paid Through": paid[b.paid_through_id].name, "Amount": money(b.total), "Is Inclusive Tax": "true",
            "Tax Name": tax_name(rate, b.inter_state) if rate else "", "Tax Percentage": format(rate.normalize(), "f") if rate else "",
            "GST Identification Number (GSTIN)": b.vendor_gstin or "",
            "Source of Supply": STATES.get((b.vendor_gstin or "")[:2], ""), "Reference#": b.bill_no or "",
            "Description": _desc(b),
        })
    return rows


def to_csv(kind: str, rows: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS[kind])
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(kind: str, rows: list[dict]) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = TITLES[kind]
    ws.append(COLUMNS[kind])
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="E8EEF7")
    for r in rows:
        ws.append([r.get(c, "") for c in COLUMNS[kind]])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(40, max(12, *(len(str(c.value or "")) + 2 for c in col)))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s or "").strip("-")[:60] or "bill"


def files_zip(entries: list[tuple], read_bytes) -> bytes:
    """entries: (bill, kind 'Bill'|'Expense', party name, storage_key). read_bytes(key) -> bytes."""
    buf = io.BytesIO()
    index = io.StringIO()
    w = csv.writer(index)
    w.writerow(["Zoho entry", "Number", "Date", "Vendor / Paid Through", "Total", "File to attach", "Original file"])
    used: set[str] = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for b, kind, party, key in entries:
            ext = Path(b.filename or key).suffix.lower()
            name = f"{kind}_{_safe(b.bill_no or f'id{b.id}')}_{_safe(party)}{ext}"
            k = 2
            while name in used:
                name = f"{kind}_{_safe(b.bill_no or f'id{b.id}')}_{_safe(party)}_{k}{ext}"
                k += 1
            used.add(name)
            z.writestr(name, read_bytes(key))
            w.writerow([kind, b.bill_no or "", b.bill_date.isoformat() if b.bill_date else "", party, money(b.total or 0), name, b.filename])
        z.writestr("index.csv", index.getvalue().encode("utf-8-sig"))
    return buf.getvalue()
