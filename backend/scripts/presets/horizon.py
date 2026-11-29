"""Settings for the pilot client, Horizon Tech Trading LLP.

These are saved under the Horizon client only (seed.py), so they never show up
for other clients or firms. They are the generic built-ins with Horizon's own
column names and the rules learned from the manual Paytm work.
"""

import copy

from app.ingest.builtins import CARD_MASK, PROFILES, RULE_SETS

_billing = copy.deepcopy(next(p for p in PROFILES if p["key"] == "billing_sheet_modes"))
_billing["config"]["amount_columns"] = {"UPI TBDS": "UPI", "Card": "Card", "UPI": "UPI", "Bank Transfer": "Bank Transfer", "Cash": "Cash", "Bajaj": "Bajaj Finance"}

_paytm = copy.deepcopy(next(p for p in PROFILES if p["key"] == "payment_statement"))

_rules = copy.deepcopy(next(r for r in RULE_SETS if r["key"] == "collections_vs_statement"))
_rules["config"].update(
    {
        "right_label": "Paytm receipt",
        # Card swipes on the TBDS machine settle through Paytm as well as UPI.
        "left_modes": ["UPI", "Card"],
        "mode_hints": {"Card": CARD_MASK},
    }
)

PROFILES_HORIZON = [
    {**_billing, "key": "horizon_daily_billing", "name": "Daily Billing (UPI TBDS, Card, Cash, Bajaj columns)"},
    {**_paytm, "key": "horizon_paytm", "name": "Paytm settlement (TBDS / YMS-B)"},
]
RULE_SETS_HORIZON = [{**_rules, "key": "horizon_paytm", "name": "Daily Billing vs Paytm (T+1, UPI and card)"}]
DEPOSIT_ACCOUNTS_HORIZON = [("Paytm - TBDS", "horizon_paytm"), ("Paytm - YMS-B", None)]
