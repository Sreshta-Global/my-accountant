"""Clients whose books are not connected to Zoho or Tally: their vendors, customers and accounts live in the app only.

If the client is connected later, the sync recognises them by name and fills in the rest.
"""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bills.service import buyer_state
from app.export.zoho_bills import STATES
from app.ingest.vendors import clean_gstin
from app.models import Bill, BillBatch, Customer, Org, SalesBatch, SalesInvoice, Vendor
from app.zoho.connection import conn_for

# A usual starting list. The types are the ones the uploads and the ledger pickers already understand.
ACCOUNTS = [
    ("Cash", "Cash"), ("Bank account (rename)", "Bank"), ("Undeposited Funds", "Cash"),
    ("GST input credit", "Other Current Asset"), ("TDS receivable", "Other Current Asset"), ("Advance tax", "Other Current Asset"),
    ("Deposits given", "Other Current Asset"), ("Prepaid expenses", "Other Current Asset"),
    ("Computers", "Fixed Asset"), ("Furniture and fittings", "Fixed Asset"), ("Office equipment", "Fixed Asset"), ("Vehicles", "Fixed Asset"),
    ("GST payable", "Other Current Liability"), ("TDS payable", "Other Current Liability"), ("Salary payable", "Other Current Liability"),
    ("Loans", "Long Term Liability"), ("Capital", "Equity"), ("Drawings", "Equity"),
    ("Sales", "Income"), ("Service income", "Income"), ("Interest received", "Other Income"), ("Discount received", "Other Income"),
    ("Purchases", "Cost Of Goods Sold"), ("Freight inward", "Cost Of Goods Sold"),
    ("Salaries", "Expense"), ("Staff welfare", "Expense"), ("Rent", "Expense"), ("Electricity", "Expense"), ("Telephone and internet", "Expense"),
    ("Printing and stationery", "Expense"), ("Repairs and maintenance", "Expense"), ("Travelling and conveyance", "Expense"),
    ("Professional fees", "Expense"), ("Audit fees", "Expense"), ("Advertisement", "Expense"), ("Software and subscriptions", "Expense"),
    ("Freight and courier", "Expense"), ("Insurance", "Expense"), ("Office expenses", "Expense"), ("Rates and taxes", "Expense"),
    ("Bank charges", "Expense"), ("Interest paid", "Expense"), ("Commission", "Expense"), ("Depreciation", "Expense"),
]


def unconnected(db: Session, org: Org | None) -> bool:
    return org is not None and org.provider != "tally" and conn_for(db, org.id) is None


def accounts_template() -> bytes:
    """The Chart of Accounts as an Excel sheet to fill in, with a usual list to start from."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Chart of Accounts"
    ws.append(["Account Name", "Account Type", "Account Code"])
    for name, kind in ACCOUNTS:
        ws.append([name, kind, None])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E8EEF7")
    for col, w in zip("ABC", (38, 26, 16)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _add(db: Session, model, org_id: int, firm_id: int, asks: list[dict], targets_of, field: str, word: str, docs: str, extra) -> list[dict]:
    have = db.scalars(select(model).where(model.org_id == org_id)).all()
    by_gstin = {x.gstin: x for x in have if x.gstin and x.is_active}
    by_name = {x.name.strip().lower(): x for x in have}  # inactive ones too: a name is used once per company
    out = []
    for a in asks:
        g, name = clean_gstin(a.get("gstin")), (a.get("name") or "").strip()[:200]
        targets = targets_of(g, a)
        res = {"gstin": g, "name": name}
        x, how = by_gstin.get(g) if g else None, "found"
        if x is None:
            if not name:
                out.append({**res, "result": "skipped", "message": f"Type the {word}'s name"})
                continue
            if name.lower() in by_name:
                y = by_name[name.lower()]
                out.append({**res, "result": "skipped", f"{word}_id": y.id,
                            "message": f"The list already has {y.name} ({y.gstin or 'no GSTIN'}). Pick it on the {docs}, "
                                       f"or change the name if it's a different {word}"})
                continue
            x, how = model(firm_id=firm_id, org_id=org_id, name=name, gstin=g, pan=g[2:12] if g else None, is_active=True,
                           **extra(g, name, targets)), "created"
            db.add(x)
            db.flush()
            by_name[name.lower()] = x
            if g:
                by_gstin[g] = x
        for t in targets:
            setattr(t, field, x.id)
        db.flush()
        n = f"{len(targets)} {docs}{'' if len(targets) == 1 else 's'}"
        out.append({**res, "result": how, f"{word}_id": x.id, f"{docs}s": len(targets),
                    "message": f"Added to the list; picked on {n}" if how == "created" else f"Already in the list as {x.name}; picked on {n}"})
    return out


def add_vendors(db: Session, b: BillBatch, asks: list[dict]) -> list[dict]:
    drafts = db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft", Bill.vendor_id.is_(None))).all()

    def targets(g, a):
        ids = set(a.get("bill_ids") or [])
        return [x for x in drafts if x.vendor_id is None and ((g and clean_gstin(x.vendor_gstin) == g) or x.id in ids)]

    def extra(g, name, ts):
        return {"company_name": name, "gst_treatment": "business_gst" if g else "business_none",
                "place": STATES.get(g[:2]) if g else STATES.get(buyer_state(db, ts[0]) or "") if ts else None}

    return _add(db, Vendor, b.org_id, b.firm_id, asks, targets, "vendor_id", "vendor", "bill", extra)


def add_customers(db: Session, b: SalesBatch, asks: list[dict]) -> list[dict]:
    drafts = db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status == "draft",
                                                   SalesInvoice.customer_id.is_(None))).all()

    def targets(g, a):
        ids = set(a.get("invoice_ids") or [])
        return [x for x in drafts if x.customer_id is None and ((g and clean_gstin(x.customer_gstin) == g) or x.id in ids)]

    def extra(g, name, ts):
        return {"company_name": name if g else None, "gst_treatment": "business_gst" if g else "consumer",
                "place": STATES.get(g[:2]) if g else STATES.get(ts[0].place_of_supply or "") if ts else None}

    return _add(db, Customer, b.org_id, b.firm_id, asks, targets, "customer_id", "customer", "invoice", extra)
