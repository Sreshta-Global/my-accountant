"""The common sales template: for direct (non-marketplace) sales and for any channel without its own format.

One workbook, three tabs:
  Invoices        one row per invoice line (rows with the same number make one invoice)
  Credit notes    one row per credit-note line, with the invoice it reduces
  Payments        optional: one row per invoice settled by a payment (UTR), with any TCS / TDS kept and the amount received
The built-in formats "template_sales" and "template_payments" read it like any marketplace report.
"""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

TEMPLATE_NAME = "Sales upload template.xlsx"

DOC_COLUMNS = [
    ("Invoice Number", "INV-001", 16), ("Invoice Date", "01-04-2026", 13), ("Customer Name", "Ravi Traders", 24),
    ("Customer GSTIN", "", 18), ("Ship-to State", "Karnataka", 16), ("Order ID", "", 16), ("HSN", "33051090", 11),
    ("Quantity", 1, 9), ("Taxable Value", 1000, 13), ("GST Rate %", 18, 10), ("IGST", 0, 10), ("CGST", 90, 10), ("SGST", 90, 10),
    ("Cess", 0, 8), ("Invoice Value", 1180, 13), ("TCS", 0, 9), ("TDS", 0, 9), ("Seller GSTIN", "", 18),
]
CN_COLUMNS = [("Credit Note Number", "CN-001", 18), ("Credit Note Date", "05-04-2026", 15), ("Original Invoice Number", "INV-001", 20)] + \
    [c for c in DOC_COLUMNS if c[0] not in ("Invoice Number", "Invoice Date")]
PAY_COLUMNS = [
    ("Payment Reference (UTR)", "AXISCN1299281072", 22), ("Payment Date", "10-04-2026", 13), ("Invoice Number", "INV-001", 16),
    ("Order ID", "", 16), ("Amount Settled Against Invoice", 1180, 18), ("TCS Deducted", 0, 12), ("TDS Deducted", 0, 12),
    ("Amount Received in Bank", 1100, 16),
]
NOTES = [
    "How to fill this template",
    "",
    "Invoices: one row per invoice line. Rows with the same Invoice Number become one invoice, with a line per GST rate.",
    "Credit notes: one row per credit-note line; Original Invoice Number is the invoice it reduces.",
    "Payments (optional): one row per invoice a payment settles. Rows with the same Payment Reference are one receipt.",
    "   Amount Settled Against Invoice: the part of the invoice this payment clears (negative for a refund).",
    "   Amount Received in Bank: what reached the bank for that row. Whatever the channel kept (commission, fees)",
    "   is worked out as Settled - TCS - TDS - Received, and recorded as a payment to the channel from the same bank.",
    "Dates as DD-MM-YYYY. Amounts in rupees, without commas. Ship-to State as a name (Karnataka) or code (29).",
    "Seller GSTIN: your own GSTIN the sale was made under; needed only when the company has more than one registration.",
    "Leave Customer Name blank for marketplace / B2C sales: the B2C customer set in Sales › Marketplaces is used.",
]


def _sheet(wb: Workbook, title: str, cols: list[tuple]) -> None:
    ws = wb.create_sheet(title)
    head = PatternFill("solid", fgColor="E8EEF7")
    for i, (name, example, width) in enumerate(cols, 1):
        c = ws.cell(row=1, column=i, value=name)
        c.font, c.fill, c.alignment = Font(bold=True), head, Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[c.column_letter].width = width
    ws.freeze_panes = "A2"
    if title != "Payments":
        rate_col = [i for i, c in enumerate(cols, 1) if c[0] == "GST Rate %"][0]
        dv = DataValidation(type="list", formula1='"0,0.25,3,5,12,18,28,40"', allow_blank=True)
        ws.add_data_validation(dv)
        from openpyxl.utils import get_column_letter

        dv.add(f"{get_column_letter(rate_col)}2:{get_column_letter(rate_col)}5000")


def build_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Read me"
    for i, line in enumerate(NOTES, 1):
        ws.cell(row=i, column=1, value=line).font = Font(bold=(i == 1), size=13 if i == 1 else 11)
    r = len(NOTES) + 2
    ws.cell(row=r, column=1, value="An example invoice row:").font = Font(bold=True)
    ws.cell(row=r + 1, column=1, value=" | ".join(f"{n}: {e}" for n, e, _ in DOC_COLUMNS if e != ""))
    ws.cell(row=r + 2, column=1, value="An example payment row:").font = Font(bold=True)
    ws.cell(row=r + 3, column=1, value=" | ".join(f"{n}: {e}" for n, e, _ in PAY_COLUMNS if e != ""))
    ws.column_dimensions["A"].width = 110
    _sheet(wb, "Invoices", DOC_COLUMNS)
    _sheet(wb, "Credit notes", CN_COLUMNS)
    _sheet(wb, "Payments", PAY_COLUMNS)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_DOC_FIELDS = {"customer_name": "Customer Name", "buyer_gstin": "Customer GSTIN", "state": "Ship-to State", "order_id": "Order ID",
               "hsn": "HSN", "qty": "Quantity", "taxable": "Taxable Value", "rate": "GST Rate %", "igst": "IGST", "cgst": "CGST",
               "sgst": "SGST", "cess": "Cess", "total": "Invoice Value", "tcs": "TCS", "tds": "TDS",
               "seller_gstin": "Seller GSTIN"}

TEMPLATE_SALES = {
    "marketplace": "Direct", "name": "Sales upload template", "own_customers": True,
    "parts": [
        {"label": "Invoices", "sheet": "Invoices", "required": ["doc_no", "taxable", "total"],
         "fields": {**_DOC_FIELDS, "doc_no": "Invoice Number", "doc_date": "Invoice Date"}, "doc_type": {"fixed": "invoice"}},
        {"label": "Credit notes", "sheet": "Credit notes", "optional": True, "required": ["doc_no", "taxable", "total"],
         "fields": {**_DOC_FIELDS, "doc_no": "Credit Note Number", "doc_date": "Credit Note Date", "original_no": "Original Invoice Number"},
         "doc_type": {"fixed": "credit_note"}},
    ],
}
TEMPLATE_PAYMENTS = {
    "marketplace": "Direct", "name": "Sales upload template: payments",
    "parts": [{"label": "Payments", "sheet": "Payments", "required": ["payout_ref", "net"], "need": ["payout_ref"],
               "fields": {"payout_ref": "Payment Reference (UTR)", "payout_date": "Payment Date", "doc_no": "Invoice Number",
                          "order_id": "Order ID", "value": "Amount Settled Against Invoice", "tcs": "TCS Deducted", "tds": "TDS Deducted",
                          "net": "Amount Received in Bank"}}],
}
