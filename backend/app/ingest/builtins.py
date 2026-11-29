"""Built-in source profiles and rule sets, shared by every firm.

These are deliberately generic. Anything specific to one client (its column
names, its settlement lag, its card-number masking) is saved as that client's
own profile or rule set (see scripts/presets/ for the pilot client).

Column names list several alternatives, so small header differences still parse.

Invoice side, two input types:
  A  billing sheet: one row per invoice with the amount collected in each payment mode
  B  Zoho open invoices: the invoice carries the payment reference (UPI transaction ID, card digits)
"""

PAYMENT_MODE_COLUMNS = {
    "UPI": "UPI",
    "Card": "Card",
    "Payment Gateway": "Payment Gateway",
    "Gateway": "Payment Gateway",
    "Bank Transfer": "Bank Transfer",
    "NEFT": "Bank Transfer",
    "Cheque": "Cheque",
    "Cash": "Cash",
}

PROFILES: list[dict] = [
    {
        "key": "billing_sheet_modes",
        "name": "Billing sheet: amount collected per payment mode (input type A)",
        "kind": "ledger",
        "config": {
            "columns": {
                "date": ["Date", "Invoice Date", "Bill Date"],
                "reference": ["Invoice No", "Invoice Number", "Bill No", "Invoice No."],
                "counterparty": ["Customer Name", "Customer", "Name"],
                "description": ["Remarks", "Comment", "Comments", "Narration"],
                "invoice_total": ["Invoice Amt", "Invoice Amount", "Bill Amount", "Total"],
                "payment_ref": ["Payment Reference", "Transaction ID", "UPI Ref", "Card Last Digits"],
            },
            "amount_columns": PAYMENT_MODE_COLUMNS,
            "mode_from_ref": {"card_max_digits": 6, "card": "Card", "other": "UPI"},
            "dayfirst": True,
            "skip_zero": True,
        },
    },
    {
        "key": "zoho_open_invoices",
        "name": "Zoho open invoices with payment reference (input type B)",
        "kind": "ledger",
        "config": {
            "columns": {
                "date": ["Invoice Date", "Date"],
                "reference": ["Invoice Number", "Invoice#", "Invoice No"],
                "counterparty": ["Customer Name", "Customer"],
                # What is still owed, so part-paid invoices match on the remainder.
                "amount": ["Balance", "Balance Due", "Amount Due"],
                "invoice_total": ["Total", "Invoice Total"],
                "payment_ref": ["Reference#", "Reference Number", "Reference No", "CF.Payment Reference", "Payment Reference"],
                "mode": ["Payment Mode", "CF.Payment Mode"],
                "status": ["Invoice Status", "Status"],
            },
            "exclude_if": [{"column": "Invoice Status", "regex": "^(paid|void|draft)$"}],
            "mode_from_ref": {"card_max_digits": 6, "card": "Card", "other": "UPI"},
            "dayfirst": True,
        },
    },
    {
        "key": "payment_statement",
        "name": "Payment statement: UPI / card / payment gateway settlement",
        "kind": "statement",
        "config": {
            "columns": {
                "date": ["Settlement Date", "Settled Date", "Settled_Date", "Transaction Date", "Date"],
                "amount": ["Amount Received", "Amount", "Settled Amount", "Settled_Amount", "Credit"],
                "counterparty": ["Payer Name", "Customer Name", "Customer_Name", "Payer", "Card Number", "Description"],
                "reference": ["Transaction ID", "Transaction_ID", "UTR", "RRN", "Order ID", "Order_ID", "Payment ID"],
                "description": ["Narration", "Remarks", "Description"],
            },
            "exclude_if": [{"column": "Payer Name", "regex": "EDI Rental"}],
            "dayfirst": True,
        },
    },
    {
        "key": "zoho_bank_uncategorized",
        "name": "Zoho Books bank account statement (uncategorized lines)",
        "kind": "statement",
        "config": {
            "columns": {
                "date": ["Date", "Bank date", "Statement date"],
                "amount": ["Deposits", "Amount", "Credit"],
                "counterparty": ["Description", "Payee"],
                "reference": ["Reference Number", "Reference", "Reference#"],
            },
            "dayfirst": True,
        },
    },
    {
        "key": "zoho_invoice_export",
        "name": "Zoho Books invoice export (to skip paid invoices in type A)",
        "kind": "zoho_invoices",
        "config": {
            "columns": {
                "date": ["Invoice Date", "Date"],
                "reference": ["Invoice Number", "Invoice#", "Invoice No"],
                "counterparty": ["Customer Name", "Customer"],
                "amount": ["Total", "Invoice Total", "Amount"],
                "balance": ["Balance", "Balance Due", "Amount Due"],
                "status": ["Invoice Status", "Status"],
            },
            "dayfirst": True,
            "skip_zero": False,
        },
    },
]

CARD_MASK = r"^[\*Xx]{4,}\s*\d{4}$|DEBIT_CARD|CREDIT_CARD"

RULE_SETS: list[dict] = [
    {
        "key": "collections_vs_statement",
        "name": "Collections vs settlement statement (T+0 to T+2)",
        "config": {
            "left_label": "Invoice leg",
            "right_label": "Receipt",
            "left_modes": ["UPI", "Card", "Payment Gateway"],
            "date_offset": {"preferred": 1, "min": 0, "max": 2, "extended_min": -1, "extended_max": 5},
            "reference_match": {"enabled": True, "min_length": 6, "card_digits": 4},
            "amount_tolerance": {"abs": 15, "pct": 0},
            "splits": {"enabled": True, "max_parts": 3, "max_spread_days": 1},
            "combined": {"enabled": True, "max_parts": 2},
            "mode_hints": {"Card": CARD_MASK},
            "zoho": {"renumber_window_days": 7, "renumber_min_name_score": 80},
        },
    },
    {
        "key": "open_invoices_by_reference",
        "name": "Open invoices by payment reference, then amount (type B)",
        "config": {
            "left_label": "Open invoice",
            "right_label": "Receipt",
            "left_modes": None,
            "date_offset": {"preferred": 1, "min": 0, "max": 3, "extended_min": -1, "extended_max": 10},
            "reference_match": {"enabled": True, "min_length": 6, "card_digits": 4},
            "amount_tolerance": {"abs": 1, "pct": 0},
            "splits": {"enabled": True, "max_parts": 3, "max_spread_days": 2},
            "combined": {"enabled": True, "max_parts": 2},
            "mode_hints": {"Card": CARD_MASK},
        },
    },
    {
        "key": "generic",
        "name": "Any two lists: exact amount within 3 days",
        "config": {
            "date_offset": {"preferred": 0, "min": -3, "max": 3, "extended_min": -7, "extended_max": 7},
            "amount_tolerance": {"abs": 1, "pct": 0},
        },
    },
]

# Keys retired when the built-ins became generic; the seed removes them if unused.
RETIRED_KEYS = {"profiles": ["horizon_daily_billing", "paytm_settlement", "generic_ledger"], "rule_sets": ["horizon_paytm"]}
