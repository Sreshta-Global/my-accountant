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
    "Bajaj": "Bajaj Finance",
    "EMI": "EMI",
}

PROFILES: list[dict] = [
    {
        "key": "billing_sheet_modes",
        "name": "Billing sheet: amount collected per payment mode (input type A)",
        "kind": "ledger",
        "config": {
            "columns": {
                # the receipt date first: a sheet can also carry a "Date" column for something else (cash deposits)
                "date": ["Date of Receipt", "Receipt Date", "Date", "Invoice Date", "Bill Date"],
                "reference": ["Invoice No", "Invoice Number", "Bill No", "Invoice No.", "Invoice Number / Sales Order No"],
                "counterparty": ["Customer Name", "Customer", "Name"],
                "description": ["Remarks", "Comment", "Comments", "Narration"],
                "invoice_total": ["Invoice Amt", "Invoice Amount", "Bill Amount", "Invoice Amount / Sales Order Amount", "Total"],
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
                # The usual names in UPI, card (POS terminal) and payment-gateway settlement reports. A sale amount
                # (gross, before the bank's charges) is what the billing sheet shows, so it is read rather than the net.
                "date": ["Settlement Date", "Settled Date", "Settled_Date", "Transaction Date", "Txn Date", "TXN DT",
                         "Transaction Date Time", "Txn Date Time", "Date"],
                "amount": ["Amount Received", "Amount", "Settled Amount", "Settled_Amount", "Transaction Amount", "Txn Amount",
                           "Transaction Amt", "Gross Amount", "Sale Amount", "Credit"],
                "counterparty": ["Payer Name", "Customer Name", "Customer_Name", "Payer", "Card Number", "Card No", "Masked Card Number",
                                 "Description"],
                "reference": ["Transaction ID", "Transaction_ID", "UTR", "RRN", "Order ID", "Order_ID", "Payment ID",
                              "PhonePe Reference Id", "Merchant Reference Id", "Approval Code", "AUTHCODE"],
                "description": ["Narration", "Remarks", "Description", "Bank Reference No", "UTR Transaction Reference No"],
            },
            # Card reports carry subtotal / total rows (no transaction date, so they are skipped) and may carry refunds.
            "exclude_if": [{"column": "Payer Name", "regex": "EDI Rental"},
                           {"column": "Transaction Type", "regex": "refund|void|reversal|chargeback"}],
            "dayfirst": True,
        },
    },
    {
        "key": "razorpay_payments",
        "name": "Razorpay payments export (Payments > Export: id, amount, status, method, created_at…)",
        "kind": "statement",
        "config": {
            "columns": {
                "date": ["created_at"],
                "amount": ["amount"],
                "reference": ["id"],  # pay_…
                "counterparty": ["email", "vpa"],
                "description": ["method"],  # upi, card, wallet, netbanking
                # the website's own reference to the payment (Shopify's payment session), when the billing side has it
                "payment_ref": ["shopify_order_id"],
                "status": ["status"],
            },
            # only money received: failed attempts are left out; a refunded payment was received (its refund is a
            # credit note on the sales side)
            "include_if": [{"column": "status", "regex": "^(captured|refunded)$"}],
            "dayfirst": True,
            "skip_zero": True,
        },
    },
    {
        "key": "razorpay_settlements",
        "name": "Razorpay settlements report (setl_…, amount credited to the bank, UTR)",
        "kind": "bank",
        "config": {
            # what reached the bank, by UTR: to tick against the bank statement or the transfers in Zoho. It has no
            # payment-level detail, so it never clears invoices (the Razorpay payments export does that)
            "columns": {
                "date": ["created_at"],
                "credit": ["amount"],
                "reference": ["utr"],
                "description": ["id"],
                "payment_ref": ["additional_utr"],
                "status": ["status"],
            },
            "include_if": [{"column": "status", "regex": "^processed$"}],
            "dayfirst": True,
            "skip_zero": True,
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
        "key": "zoho_bank_transactions",
        "name": "Zoho Banking: uncategorized transactions (export from the bank account in Zoho)",
        "kind": "bank",
        "config": {
            "columns": {
                "date": ["Date", "Transaction Date", "Bank date", "Statement date"],
                "description": ["Description", "Narration", "Payee", "Particulars"],
                "reference": ["Reference Number", "Reference#", "Reference No", "Reference", "Cheque Number"],
                "debit": ["Withdrawals", "Withdrawal", "Debit", "Debits", "Money Out"],
                "credit": ["Deposits", "Deposit", "Credit", "Credits", "Money In"],
                "status": ["Status", "Transaction Status"],
                "payment_ref": ["Transaction ID", "Bank Transaction ID", "Statement ID"],
            },
            # Zoho's export puts each transaction over several rows inside "Statement Details".
            "multiline": {"column": ["Statement Details", "Details"], "strip_regex": r"\s*Ref Num:.*$"},
            # Only what still needs categorising.
            "exclude_if": [{"column": "Status", "regex": "^(categori[sz]ed|matched|manually added|excluded|reconciled)$"}],
            "dayfirst": True,
            "skip_zero": True,
        },
    },
    {
        "key": "bank_statement",
        "name": "Bank statement: debit and credit columns (HDFC, ICICI, SBI, Axis, Kotak and similar)",
        "kind": "bank",
        "config": {
            "columns": {
                "date": ["Date", "Txn Date", "Transaction Date", "Tran Date", "Value Date", "Value Dt", "Posting Date"],
                "description": ["Narration", "Description", "Transaction Remarks", "Particulars", "Remarks",
                                "Transaction Details", "Details", "Transaction Description"],
                "reference": ["Chq./Ref.No.", "Chq / Ref No.", "Chq/Ref No", "Ref No./Cheque No.", "Cheque Number",
                              "Cheque No.", "Cheque No", "CHQNO", "Reference No", "Ref No", "Ref No.", "UTR"],
                "debit": ["Withdrawal Amt.", "Withdrawal Amount (INR )", "Withdrawal Amount (INR)", "Withdrawal Amount",
                          "Withdrawal (Dr)", "Withdrawals", "Debit", "Debit Amount", "DR", "Dr Amount", "Debit (INR)"],
                "credit": ["Deposit Amt.", "Deposit Amount (INR )", "Deposit Amount (INR)", "Deposit Amount",
                           "Deposit (Cr)", "Deposits", "Credit", "Credit Amount", "CR", "Cr Amount", "Credit (INR)"],
                "balance": ["Closing Balance", "Balance", "Balance (INR )", "Balance (INR)", "BAL", "Available Balance"],
            },
            "dayfirst": True,
            "skip_zero": True,
        },
    },
    {
        "key": "zoho_open_bills",
        "name": "Zoho open bills (Purchases > Bills > Export)",
        "kind": "zoho_bills",
        "config": {
            "columns": {
                "date": ["Bill Date", "Date"],
                "reference": ["Bill Number", "Bill#", "Bill No"],
                "counterparty": ["Vendor Name", "Vendor"],
                "amount": ["Balance", "Balance Due", "Amount Due"],
                "invoice_total": ["Total", "Bill Total"],
                "status": ["Bill Status", "Status"],
            },
            "exclude_if": [{"column": "Bill Status", "regex": "^(paid|void|draft)$"}],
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
        "key": "bank_vs_open_items",
        "name": "Bank statement vs open invoices and bills (paid up to 60 days after the invoice)",
        "config": {
            "left_label": "Open item",
            "right_label": "Bank line",
            "left_modes": None,
            "date_offset": {"preferred": 0, "min": -3, "max": 60, "extended_min": -10, "extended_max": 180},
            "reference_match": {"enabled": True, "min_length": 4, "card_digits": 4},
            "amount_tolerance": {"abs": 1, "pct": 0},
            "splits": {"enabled": True, "max_parts": 3, "max_spread_days": 5},
            "combined": {"enabled": True, "max_parts": 3},
            "name_match": {"enabled": True, "strong": 80, "weak": 35},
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
