"""Blank upload templates for reconciliation, and saved column mappings ("layouts") built from a client's own file.

The templates use column names the built-in layouts already read (billing_sheet_modes and payment_statement in
builtins.py), so a filled-in template uploads with no setup and nothing in the parser changes.

A mapping says which column of a client's file is the date, invoice number, amount and so on (and, for a billing
sheet, which columns are payment modes). It becomes an ordinary source-profile config saved under that client only.
"""

import io
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.ingest.builtins import PAYMENT_MODE_COLUMNS

# Modes a mapped payment column can stand for (the names the matching rules and the Cash screen know).
MODES = sorted(set(PAYMENT_MODE_COLUMNS.values()) | {"Other"}, key=lambda m: (m != "UPI", m != "Card", m != "Cash", m))

# (column, required, kind of value, what to enter, example)
BILLING_COLUMNS = [
    ("Date", True, "date", "Date of the invoice or of the receipt, as DD-MM-YYYY", "01-04-2026"),
    ("Invoice No", True, "text", "Invoice number exactly as in Zoho Books", "INV-0001"),
    ("Customer Name", False, "text", "Customer as in Zoho Books (helps when Zoho renumbered an invoice)", "Ravi Kumar"),
    ("Invoice Amount", True, "amount", "Invoice total including GST", 11800),
    ("UPI", False, "amount", "Amount received by UPI (GPay, PhonePe, Paytm, BHIM…)", 10000),
    ("Card", False, "amount", "Amount received by debit or credit card", None),
    ("Cash", False, "amount", "Amount received in cash (no statement; you tick these after matching)", 1800),
    ("Bank Transfer", False, "amount", "NEFT, RTGS or IMPS received", None),
    ("Cheque", False, "amount", "Cheque received", None),
    ("Payment Gateway", False, "amount", "Razorpay, PayU, Cashfree and similar", None),
    ("EMI", False, "amount", "Finance or EMI partner (Bajaj and similar)", None),
    ("Payment Reference", False, "text", "UPI transaction ID or the card's last 4 to 6 digits, if noted", "412345678901"),
    ("Remarks", False, "text", "Anything else", None),
]

# Names only the payment-statement layout reads ("Date" and "Amount" alone would also fit the Zoho invoice export).
STATEMENT_COLUMNS = [
    ("Transaction Date", True, "date", "Date of the payment or settlement, as DD-MM-YYYY", "02-04-2026"),
    ("Amount Received", True, "amount", "Amount of the payment (the sale amount, before any bank charges)", 10000),
    ("Transaction ID", True, "text", "UTR, RRN or transaction ID of the payment", "412345678901"),
    ("Payer Name", False, "text", "Payer's name, UPI ID, or the masked card number (XXXX1234)", "ravi@okaxis"),
    ("Description", False, "text", "Narration or remarks", None),
]

# Razorpay's own Payments export, as it comes: upload it unchanged (only these columns are read)
RAZORPAY_COLUMNS = [
    ("id", True, "text", "Razorpay payment ID (pay_…)", "pay_ABC123XYZ"),
    ("amount", True, "amount", "Payment amount in rupees", 650),
    ("status", True, "text", "captured, refunded or failed (failed rows are left out)", "captured"),
    ("order_id", False, "text", "Razorpay order ID", "order_ABC123"),
    ("method", False, "text", "upi, card, wallet or netbanking", "upi"),
    ("amount_refunded", False, "amount", "Amount refunded, if any", 0),
    ("description", False, "text", "Description", None),
    ("vpa", False, "text", "Payer's UPI ID", "someone@okaxis"),
    ("email", False, "text", "Payer's email", "buyer@example.com"),
    ("fee", False, "amount", "Razorpay fee including GST (not matched; for your records)", 15.34),
    ("tax", False, "amount", "GST in the fee", 2.34),
    ("created_at", True, "date", "Payment date, as DD-MM-YYYY", "01-04-2026"),
    ("shopify_order_id", False, "text", "The website's reference to the payment (Shopify payment session)", None),
]

TEMPLATES = {
    "billing": ("Billing sheet", BILLING_COLUMNS,
                "One row per invoice. Put the amount received by each mode in its own column; leave a mode blank when "
                "nothing came that way. A row's mode amounts should add up to its invoice amount. Delete mode columns "
                "the client never uses; keep the column names as they are."),
    "statement": ("Payment statement", STATEMENT_COLUMNS,
                  "One row per payment received, from the UPI, card terminal, payment gateway or bank statement. Use one "
                  "file per mode and per account (for example one for UPI and one for card); you choose the mode and the "
                  "Deposit To account when you upload it."),
    "razorpay": ("Razorpay payments", RAZORPAY_COLUMNS,
                 "Razorpay Dashboard > Transactions > Payments > Export (CSV). Upload the file as it is: the app reads "
                 "captured and refunded payments, leaves out failed ones, and matches each payment to an invoice by amount "
                 "and date (and by the payment reference where the billing sheet has it). Fees are not deducted."),
}

_REQ = PatternFill("solid", fgColor="FDE68A")
_OPT = PatternFill("solid", fgColor="E5E7EB")


def build_template(kind: str) -> bytes:
    title, cols, how = TEMPLATES[kind]
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for j, (name, req, typ, _what, _ex) in enumerate(cols, start=1):
        c = ws.cell(row=1, column=j, value=name)
        c.font = Font(bold=True)
        c.fill = _REQ if req else _OPT
        letter = get_column_letter(j)
        ws.column_dimensions[letter].width = max(14, len(name) + 4)
        rng = f"{letter}2:{letter}5000"
        if typ == "date":
            dv = DataValidation(type="date", operator="greaterThan", formula1="DATE(2000,1,1)", allow_blank=True,
                                error="Enter a date, as DD-MM-YYYY", errorTitle="Date")
            dv.add(rng)
            ws.add_data_validation(dv)
            for r in range(2, 5001):
                ws.cell(row=r, column=j).number_format = "DD-MM-YYYY"
        elif typ == "amount":
            dv = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True,
                                error="Enter an amount (a number, without ₹ or commas)", errorTitle="Amount")
            dv.add(rng)
            ws.add_data_validation(dv)
    ws.freeze_panes = "A2"

    # Instructions: one row per column, laid out top to bottom so this sheet is never read as data.
    ins = wb.create_sheet("Instructions")
    ins.column_dimensions["A"].width = 22
    ins.column_dimensions["B"].width = 12
    ins.column_dimensions["C"].width = 70
    ins.column_dimensions["D"].width = 18
    ins["A1"] = f"{title} template for reconciliation"
    ins["A1"].font = Font(bold=True, size=13)
    ins["A2"] = how
    ins["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    ins.merge_cells("A2:D2")
    ins.row_dimensions[2].height = 48
    ins["A3"] = (f"Fill in the '{title}' sheet: the header must stay in row 1. Yellow columns are required, grey ones "
                 "optional. Save as .xlsx (or .csv) and upload it on New reconciliation.")
    ins["A3"].alignment = Alignment(wrap_text=True, vertical="top")
    ins.merge_cells("A3:D3")
    ins.row_dimensions[3].height = 32
    for j, h in enumerate(("Column", "Required", "What to enter", "Example"), start=1):
        c = ins.cell(row=5, column=j, value=h)
        c.font = Font(bold=True)
    for i, (name, req, _typ, what, ex) in enumerate(cols, start=6):
        ins.cell(row=i, column=1, value=name).fill = _REQ if req else _OPT
        ins.cell(row=i, column=2, value="Yes" if req else "No")
        ins.cell(row=i, column=3, value=what).alignment = Alignment(wrap_text=True)
        ins.cell(row=i, column=4, value=ex)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- column mappings -----------------------------------------------------------------------------------------
# Fields a mapping can fill, per kind: (field, required)
MAP_FIELDS = {
    "billing": [("date", True), ("reference", True), ("invoice_total", False), ("counterparty", False),
                ("payment_ref", False), ("description", False)],
    "statement": [("date", True), ("amount", True), ("reference", False), ("counterparty", False), ("description", False)],
}
KIND_OF = {"billing": "ledger", "statement": "statement", "razorpay": "statement"}


class MappingError(ValueError):
    pass


def mapping_config(kind: str, columns: dict[str, str | None], mode_columns: dict[str, str] | None = None,
                   skip: dict | None = None) -> dict:
    """The source-profile config for a mapping. The mapping itself is kept in the config so it can be reopened."""
    if kind not in MAP_FIELDS:
        raise MappingError("kind must be billing or statement")
    cols = {f: (columns.get(f) or "").strip() for f, _ in MAP_FIELDS[kind]}
    missing = [f for f, req in MAP_FIELDS[kind] if req and not cols[f]]
    if missing:
        raise MappingError("Choose the column for: " + ", ".join(FIELD_LABELS[kind][f] for f in missing))
    modes = {k.strip(): v for k, v in (mode_columns or {}).items() if k and k.strip() and v}
    if kind == "billing" and not modes:
        raise MappingError("Tick at least one column as a payment mode (UPI, Card, Cash…)")
    if kind == "statement":
        modes = {}
    bad = [m for m in modes.values() if m not in MODES]
    if bad:
        raise MappingError("Unknown payment mode: " + ", ".join(bad))
    used = [c for c in cols.values() if c] + list(modes)
    dup = {c for c in used if used.count(c) > 1}
    if dup:
        raise MappingError("A column can be used once only: " + ", ".join(sorted(dup)))
    cfg: dict = {"columns": {f: c for f, c in cols.items() if c}, "dayfirst": True, "skip_zero": True}
    if modes:
        cfg["amount_columns"] = modes
    if skip and (skip.get("column") or "").strip() and (skip.get("contains") or "").strip():
        cfg["exclude_if"] = [{"column": skip["column"].strip(), "regex": re.escape(skip["contains"].strip())}]
    cfg["mapping"] = {"kind": kind, "columns": {f: c for f, c in cols.items() if c}, "mode_columns": modes,
                      "skip": {"column": skip["column"].strip(), "contains": skip["contains"].strip()} if "exclude_if" in cfg else None}
    return cfg


FIELD_LABELS = {
    "billing": {"date": "Date", "reference": "Invoice No", "invoice_total": "Invoice amount", "counterparty": "Customer name",
                "payment_ref": "Payment reference", "description": "Remarks"},
    "statement": {"date": "Date", "amount": "Amount", "reference": "Transaction ID / UTR / RRN", "counterparty": "Payer / card",
                  "description": "Description"},
}
