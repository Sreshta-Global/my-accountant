"""Pre-built source profiles and rule sets.

Column names list several alternatives, so small header differences between
months still parse. Firms can copy any of these and edit the mapping in the
profile builder.
"""

PROFILES: list[dict] = [
    {
        "key": "horizon_daily_billing",
        "name": "Horizon Daily Billing (UPI TBDS + Card legs)",
        "kind": "ledger",
        "config": {
            "columns": {
                "date": ["Date", "Invoice Date", "Bill Date"],
                "reference": ["Invoice No", "Invoice Number", "Bill No", "Invoice No."],
                "counterparty": ["Customer Name", "Customer", "Name"],
                "description": ["Remarks", "Comment", "Comments"],
                "invoice_total": ["Invoice Amt", "Invoice Amount", "Bill Amount"],
            },
            "amount_columns": {"UPI TBDS": "UPI TBDS", "Card": "Card"},
            "dayfirst": True,
            "skip_zero": True,
        },
    },
    {
        "key": "paytm_settlement",
        "name": "Paytm settlement statement (TBDS / YMS-B)",
        "kind": "statement",
        "config": {
            "columns": {
                "date": ["Settlement Date", "Settled Date", "Settled_Date", "Date"],
                "amount": ["Amount Received", "Amount", "Settled Amount", "Settled_Amount"],
                "counterparty": ["Payer Name", "Customer Name", "Customer_Name", "Payer", "Description"],
                "reference": ["Transaction ID", "Transaction_ID", "Order ID", "Order_ID", "UTR", "RRN"],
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
                "counterparty": ["Description", "Paytm description", "Payee"],
                "reference": ["Reference Number", "Reference", "Reference#"],
            },
            "dayfirst": True,
        },
    },
    {
        "key": "generic_ledger",
        "name": "Generic invoice list (one amount column)",
        "kind": "ledger",
        "config": {
            "columns": {
                "date": ["Date", "Invoice Date"],
                "amount": ["Amount", "Total", "Balance"],
                "reference": ["Invoice Number", "Invoice No", "Reference"],
                "counterparty": ["Customer Name", "Customer", "Name"],
                "mode": ["Mode", "Payment Mode"],
            },
            "dayfirst": True,
        },
    },
    {
        "key": "zoho_invoice_export",
        "name": "Zoho Books invoice export",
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

RULE_SETS: list[dict] = [
    {
        "key": "horizon_paytm",
        "name": "Horizon: Daily Billing vs Paytm (T+1, card and UPI via Paytm)",
        "config": {
            "left_label": "Invoice leg",
            "right_label": "Paytm receipt",
            "left_modes": ["UPI TBDS", "Card"],
            "date_offset": {"preferred": 1, "min": 0, "max": 2, "extended_min": -1, "extended_max": 5},
            "reference_match": {"enabled": True, "min_length": 6},
            "amount_tolerance": {"abs": 15, "pct": 0},
            "splits": {"enabled": True, "max_parts": 3, "max_spread_days": 1},
            "combined": {"enabled": True, "max_parts": 2},
            "name_match": {"enabled": True, "strong": 80, "weak": 35},
            "mode_hints": {"Card": r"^\*{4,}\d+$|DEBIT_CARD|CREDIT_CARD"},
            "confidence": {"high": 90, "medium": 70},
            # Zoho enrichment: legs of invoices already paid are skipped; re-numbered
            # invoices are found by customer name + amount within a few days.
            "zoho": {"renumber_window_days": 7, "renumber_min_name_score": 80},
        },
    },
    {
        "key": "generic",
        "name": "Generic: exact amount within 3 days",
        "config": {
            "date_offset": {"preferred": 0, "min": -3, "max": 3, "extended_min": -7, "extended_max": 7},
            "amount_tolerance": {"abs": 1, "pct": 0},
        },
    },
]
