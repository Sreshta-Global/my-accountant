"""Built-in mappings for the marketplace reports. These are starting points only: a client's own mapping (saved
from the Map columns screen) is tried first, so a renamed column is fixed on screen, not here.

Sales fields: doc_no, doc_date, original_no (a credit note's invoice), order_id, item_id, customer_name, buyer_gstin,
state (ship-to), hsn, qty, taxable, tax, igst, cgst, sgst, cess, rate (added up over the columns; 0.18 or 18), total,
tcs, tds, eco_gstin, seller_gstin, warehouse, sku and item_name (the Zoho item of each line).

Settlement fields: payout_ref (UTR / NEFT id), payout_date, group (Amazon's settlement id), line_type, order_id, doc_no,
value (the sale value settled: + a sale, - a refund), tcs and tds (+ deducted), net (+ paid to the seller).
Charges (commission, fees, shipping, ads ...) are never mapped: they are what is left, value - tcs - tds - net.
"""

from __future__ import annotations

import copy

AMAZON = "Amazon"
FLIPKART = "Flipkart"
MYNTRA = "Myntra"
SHOPIFY = "Shopify"
MARKETPLACES = [AMAZON, FLIPKART, MYNTRA, SHOPIFY]
OWN_SITES = {SHOPIFY}  # the firm's own website: no e-commerce operator, no TCS / TDS

# ---- sales reports ---------------------------------------------------------------------------------------
_FK_SALES_COMMON = {
    "doc_date": ["Buyer Invoice Date", "Invoice Date"],
    "order_id": "Order ID", "item_id": "Order Item ID", "state": ["Customer's Delivery State", "Customer's Billing State"],
    "taxable": "Taxable Value", "igst": "IGST Amount", "cgst": "CGST Amount", "sgst": "SGST Amount",
    "rate": ["IGST Rate", "CGST Rate", "SGST Rate"], "tcs": "Total TCS Deducted", "tds": "TDS Amount",
    "buyer_gstin": "Business GST Number", "seller_gstin": "Seller GSTIN", "sku": "SKU", "item_name": "Product Title/Description",
}

SALES_FORMATS: dict[str, dict] = {
    "amazon_mtr": {
        "marketplace": AMAZON, "name": "Amazon MTR (B2C / B2B tax report)",
        "parts": [{
            "label": "Amazon MTR",
            "required": ["doc_no", "taxable", "total"],
            "fields": {
                "doc_no": "Invoice Number", "doc_date": "Invoice Date", "order_id": "Order Id", "item_id": "Shipment Item Id",
                "state": "Ship To State", "hsn": "Hsn/sac", "qty": "Quantity", "taxable": "Tax Exclusive Gross",
                "tax": "Total Tax Amount", "igst": ["Igst Tax", "Shipping Igst Tax", "Gift Wrap Igst Tax"],
                "cgst": ["Cgst Tax", "Shipping Cgst Tax", "Gift Wrap Cgst Tax"],
                "rate": ["Igst Rate", "Cgst Rate", "Sgst Rate", "Utgst Rate"], "total": "Invoice Amount",
                "tcs": ["Tcs Cgst Amount", "Tcs Sgst Amount", "Tcs Utgst Amount", "Tcs Igst Amount"],
                "buyer_gstin": ["Customer Bill To Gstid", "Buyer Gstin"], "customer_name": ["Buyer Name", "Customer Name"],
                "seller_gstin": "Seller Gstin", "sku": "Sku", "item_name": "Item Description", "warehouse": "Warehouse Id",
                "discount": ["Item Promo Discount", "Shipping Promo Discount", "Gift Wrap Promo Discount"],
                "shipping": ["Shipping Amount", "Gift Wrap Amount"],
            },
            "cn_fields": {"doc_no": "Credit Note No", "doc_date": "Credit Note Date", "original_no": "Invoice Number"},
            "doc_type": {"column": "Transaction Type",
                         "map": {"Shipment": "invoice", "Refund": "credit_note", "Cancel": "skip", "FreeReplacement": "skip"}},
        }],
    },
    "flipkart_sales": {
        "marketplace": FLIPKART, "name": "Flipkart Sales Report (with Cash Back)",
        "parts": [
            {"label": "Sales Report", "sheet": "Sales Report", "required": ["doc_no", "taxable"],
             "fields": {**_FK_SALES_COMMON, "doc_no": "Buyer Invoice ID", "hsn": "HSN Code", "qty": "Item Quantity",
                        "total": "Final Invoice Amount", "discount": "Total Discount", "shipping": "Shipping Charges",
                        "customer_name": ["Business Name", "Beneficiary Name"]},
             "doc_type": {"column": "Event Type",
                          "map": {"Sale": "invoice", "Return": "credit_note", "Cancellation": "cancel", "Return Cancellation": "skip"}}},
            {"label": "Cash Back Report", "sheet": "Cash Back Report", "optional": True, "required": ["doc_no", "taxable"],
             "fields": {**_FK_SALES_COMMON, "doc_no": "Credit Note ID/ Debit Note ID", "total": "Invoice Amount",
                        "customer_name": "Business Name"},
             "doc_type": {"column": "Document Type",
                          "map": {"Credit Note": "credit_note", "Debit Note": "debit_note"}}},
        ],
    },
    "myntra_sales": {
        "marketplace": MYNTRA, "name": "Myntra sales (seller invoice report)",
        "parts": [{
            "label": "Myntra sales", "required": ["doc_no", "taxable", "total"],
            "fields": {
                "doc_no": "Invoice_Number", "doc_date": ["Packing_Date", "Order_Created_Date"], "order_id": "Seller_Order_Id",
                "item_id": "Order_Code", "state": "Customer_State", "hsn": "Hsn", "taxable": "Taxable_Amount",
                "igst": "Igst_Amount", "cgst": "Cgst_Amount", "sgst": "Sgst_Amount", "rate": "Tax_Rate", "cess": "Cess_Amount",
                "total": "Total_Amount", "tcs": ["Tcs_Igst_Amount", "Tcs_Cgst_Amount", "Tcs_Sgst_Amount"], "tds": "tds_amount",
                "eco_gstin": "Myntra_GSTN", "customer_name": "Customer_Name", "seller_gstin": "Seller_Gstn",
                "sku": "SKU_Code", "item_name": "Article_Type", "discount": "Discount_Amount", "shipping": "Shipping_Amount",
            },
            "doc_type": {"fixed": "invoice"},
        }],
    },
}

SALES_FORMATS["shopify_orders"] = {
    "marketplace": SHOPIFY, "name": "Shopify orders export (Orders › Export, CSV)",
    "parts": [{
        "label": "Shopify orders", "prepare": "shopify_orders", "required": ["doc_no", "total"],
        "fields": {
            "doc_no": "Order", "doc_date": "Order Date", "original_no": "Original Order", "order_id": "Order Id",
            "state": "Ship To State", "customer_name": "Customer", "sku": "SKU", "item_name": "Item", "qty": "Qty",
            "taxable": "Line Taxable", "tax": "Line Tax", "rate": "Line Rate", "total": "Line Total", "note": "Note",
            "discount": "Line Discount", "shipping": "Line Shipping",
        },
        "doc_type": {"column": "Doc Type",
                     "map": {"Sale": "invoice", "Refund": "credit_note", "Cancelled": "skip", "Unfulfilled": "pending"}},
    }],
}

# ---- settlement / payment reports -------------------------------------------------------------------------
def _fk_other(sheet: str, net: str = "Settlement Value") -> dict:
    return {"label": sheet, "sheet": sheet, "optional": True, "required": ["payout_ref", "net"], "need": ["payout_ref"],
            "fields": {"payout_ref": "NEFT ID", "payout_date": "Payment Date", "net": net, "order_id": "Order ID"}}


def _myntra(sheet: str, half: str, reverse: bool) -> dict:
    s = -1 if reverse else 1
    return {"label": f"{sheet} ({half.lower()})", "sheet": sheet, "optional": reverse, "required": ["payout_ref", "net"],
            "need": ["payout_ref"],
            "fields": {"payout_ref": f"UTR_Number_{half}", "payout_date": f"settlement_date_{half.lower()}_payment",
                       "doc_no": "invoice_number", "order_id": "seller_order_id", "value": f"Seller_Product_Amount_{half}",
                       "net": f"Settled_Amount_{half}", "tcs": f"tcs_amount_{half}", "tds": f"tds_amount_{half}"},
            "signs": {"value": s, "tcs": s, "tds": s}}


SETTLEMENT_FORMATS: dict[str, dict] = {
    "amazon_transactions": {
        "marketplace": AMAZON, "name": "Amazon transaction report (Payments › Reports)", "payouts": "transfers",
        "transfer_types": ["Transfer"],
        "parts": [{
            "label": "Amazon transactions", "required": ["group", "line_type", "net"],
            "fields": {"group": "settlement id", "line_type": "type", "payout_date": "date/time", "order_id": "order id",
                       "value": ["product sales", "shipping credits", "gift wrap credits", "promotional rebates", "Total sales tax liable"],
                       "tcs": ["TCS-CGST", "TCS-SGST", "TCS-IGST"], "tds": "TDS (Section 194-O)", "net": "total",
                       "note": "description"},
            "signs": {"tcs": -1, "tds": -1},
        }],
    },
    "flipkart_settlement": {
        "marketplace": FLIPKART, "name": "Flipkart settlement report (Payments › Settled transactions)",
        "parts": [
            {"label": "Orders", "sheet": "Orders", "required": ["payout_ref", "net", "order_id"], "need": ["payout_ref"],
             "fields": {"payout_ref": "NEFT ID", "payout_date": "Payment Date", "order_id": "Order ID", "item_id": "Order item ID",
                        "doc_no": "Invoice ID", "value": ["Sale Amount (Rs.)", "Refund (Rs.)"], "tcs": "TCS (Rs.)", "tds": "TDS (Rs.)",
                        "net": "Bank Settlement Value"},
             "signs": {"tcs": -1, "tds": -1}},
            _fk_other("MP Fee Rebate"), _fk_other("Non_Order_SPF"), _fk_other("Storage_Recall"), _fk_other("Ads"),
            _fk_other("Value Added Services"), _fk_other("TDS"), _fk_other("TCS_Recovery"),
        ],
    },
    "myntra_settlement": {
        "marketplace": MYNTRA, "name": "Myntra settlement report",
        "parts": [
            _myntra("forward_settled", "Prepaid", False), _myntra("forward_settled", "Postpaid", False),
            _myntra("reverse_settled", "Prepaid", True), _myntra("reverse_settled", "Postpaid", True),
            {"label": "Non-order deductions", "sheet": "settled_non_order_deduction", "optional": True,
             "required": ["payout_ref", "net"], "need": ["payout_ref"],
             "fields": {"payout_ref": "UTR", "payout_date": "Settlement_Date", "net": "Settlement_Amount", "note": "Settlement_Description"}},
        ],
    },
}

SETTLEMENT_FORMATS["shopify_transactions"] = {
    "marketplace": SHOPIFY, "name": "Shopify transactions export (how each order was paid)", "web_payments": True,
    "parts": [{
        "label": "Shopify transactions", "prepare": "web_payments", "required": ["payout_ref", "net"], "need": ["payout_ref"],
        "fields": {"payout_ref": "Payout Ref", "payout_date": "Payout Date", "doc_no": "Order", "order_id": "Order",
                   "value": "Value", "net": "Net"},
    }],
}

# The fields the Map columns screen offers, with labels, per kind.
SALES_FIELDS = [
    ("doc_no", "Invoice / credit note number", True), ("doc_date", "Date", True), ("original_no", "Credit note: original invoice", False),
    ("order_id", "Order ID", False), ("item_id", "Order item / shipment ID", False), ("state", "Ship-to state", True),
    ("hsn", "HSN", False), ("qty", "Quantity", False), ("taxable", "Taxable value", True), ("rate", "GST rate (%)", False),
    ("igst", "IGST amount", False), ("cgst", "CGST amount", False), ("sgst", "SGST amount", False), ("cess", "Cess", False),
    ("tax", "Total tax", False), ("total", "Invoice value", True), ("tcs", "TCS", False), ("tds", "TDS (194-O)", False),
    ("buyer_gstin", "Buyer GSTIN (B2B)", False), ("customer_name", "Buyer name", False), ("eco_gstin", "Marketplace GSTIN", False),
    ("seller_gstin", "Seller GSTIN (yours)", False), ("warehouse", "Warehouse / fulfilment centre code", False), ("sku", "SKU (for the Zoho item)", False),
    ("item_name", "Item description", False), ("discount", "Discount (information only)", False),
    ("shipping", "Shipping charged (information only)", False),
]
SETTLEMENT_FIELDS = [
    ("payout_ref", "Payout reference (UTR / NEFT id)", True), ("payout_date", "Payout date", True), ("group", "Settlement id", False),
    ("line_type", "Line type", False), ("order_id", "Order ID", False), ("doc_no", "Invoice number", False),
    ("value", "Sale value settled", False), ("tcs", "TCS deducted", False), ("tds", "TDS deducted", False),
    ("net", "Amount paid (net)", True), ("note", "Description", False),
]


from app.sales.eco_template import TEMPLATE_PAYMENTS, TEMPLATE_SALES  # noqa: E402

SALES_FORMATS["template_sales"] = TEMPLATE_SALES
SETTLEMENT_FORMATS["template_payments"] = TEMPLATE_PAYMENTS


def preset(kind: str, key: str) -> dict:
    src = SALES_FORMATS if kind == "sales" else SETTLEMENT_FORMATS
    return copy.deepcopy(src[key])
