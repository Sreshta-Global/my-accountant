"""Propose a category and ledger for bank lines that no invoice or bill explains.

Three layers, strongest first:
  1. the client's saved rules ("narration contains SALARY -> Salaries")      score 95
  2. what was approved before for the same party in this org                score 80-90
  3. built-in keywords (bank charges, interest, GST/TDS challans, ...)      score 70-80

A keyword only proposes an account that exists in the org's chart of accounts.
Nothing is approved here; scores of 90 and above can be bulk approved by a user.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from app.banking.narration import party_key

# category -> allowed direction and which Zoho sheet it ends up in
CATEGORIES = {
    "expense": {"dir": "DR", "label": "Expense", "sheet": "expenses"},
    "other_income": {"dir": "CR", "label": "Other income", "sheet": "journals"},
    "transfer_out": {"dir": "DR", "label": "Transfer to another account", "sheet": "journals"},
    "transfer_in": {"dir": "CR", "label": "Transfer from another account", "sheet": "journals"},
    "owner_drawings": {"dir": "DR", "label": "Owner's drawings", "sheet": "journals"},
    "owner_contribution": {"dir": "CR", "label": "Owner's contribution", "sheet": "journals"},
    "tax_payment": {"dir": "DR", "label": "Tax payment (GST / TDS / income tax)", "sheet": "journals"},
    "journal": {"dir": "ANY", "label": "Other (journal)", "sheet": "journals"},
}

# (pattern, direction, category, account names to look for, in order)
KEYWORDS: list[tuple[str, str, str, list[str]]] = [
    (r"\bCHGS?\b|\bCHRGS?\b|\bCHARGES?\b|\bCOMMISSION\b|SMS ALERT|\bAMC\b|ANNUAL FEE|GST ON (CHG|CHARGES)|\bFEE\b", "DR", "expense",
     ["Bank Fees and Charges", "Bank Charges"]),
    (r"\bINT\.?\s*(PD|CR|CREDIT|PAID)\b|CREDIT INTEREST|\bSB INT|INTEREST (PAID|CREDIT|CAPITALI[SZ]ED)|\bINTEREST\b", "CR", "other_income",
     ["Interest Income", "Interest Received"]),
    (r"SALARY|\bSAL\b|PAYROLL|WAGES|STIPEND", "DR", "expense", ["Salaries and Employee Wages", "Salaries", "Salary"]),
    (r"\bRENT\b|\bRENTAL", "DR", "expense", ["Rent Expense", "Rent"]),
    (r"ELECTRICITY|BESCOM|MSEDCL|MSEB|TNEB|TANGEDCO|BSES|TATA POWER|ADANI ELEC|CESC|KSEB|APSPDCL|TSSPDCL|\bPOWER BILL",
     "DR", "expense", ["Electricity Expense", "Electricity", "Power and Fuel", "Utility Expense"]),
    (r"AIRTEL|\bJIO\b|VODAFONE|\bVI\b|BSNL|TELEPHONE|MOBILE BILL|BROADBAND|ACT FIBERNET", "DR", "expense",
     ["Telephone Expense", "IT and Internet Expenses", "Internet Expense"]),
    (r"PETROL|\bFUEL\b|HPCL|IOCL|BPCL|INDIAN OIL|HINDUSTAN PETRO|BHARAT PETRO|\bSHELL\b", "DR", "expense",
     ["Fuel/Mileage Expenses", "Fuel Expense", "Fuel"]),
    (r"INSURANCE|\bLIC\b|PREMIUM", "DR", "expense", ["Insurance Expense", "Insurance"]),
    (r"\bGSTN?\b.*(PMT|PAYMENT|CHALLAN)|\bCPIN\b|GST PAYMENT|\bGSTN\b|^GST/", "DR", "tax_payment", ["GST Payable", "GST Payment"]),
    (r"ZOHO|GSUITE|GOOGLE ?WORKSPACE|GOOGLE ?CLOUD|MICROSOFT|\bAWS\b|AMAZON WEB|GODADDY|ADOBE|TALLY ?SOLUTIONS|HOSTINGER", "DR", "expense",
     ["IT and Internet Expenses", "Software Subscription", "Software Expenses"]),
    (r"ITNS\s*281|\bTDS\b|CBDT.*281|\b281\b", "DR", "tax_payment", ["TDS Payable", "TDS Payable - Others"]),
    (r"ITNS\s*280|ADVANCE TAX|SELF ASSESSMENT|\b280\b", "DR", "tax_payment", ["Advance Tax", "Income Tax", "Income Tax Paid"]),
    (r"\bATW\b|\bATM\b|\bNWD\b|CASH WDL|CASH WITHDRAWAL|\bSELF\b", "DR", "transfer_out", ["Petty Cash", "Cash in Hand", "Cash"]),
    (r"CASH DEP|BY CASH|CASH DEPOSIT|\bCDM\b", "CR", "transfer_in", ["Undeposited Funds", "Petty Cash", "Cash in Hand"]),
]
# Payment gateways and wallets that settle into the bank: a credit is a transfer from that clearing account.
GATEWAYS = r"PAYTM|ONE97|RAZORPAY|PHONEPE|PINE ?LABS|CCAVENUE|CASHFREE|BHARATPE|PAYU|MSWIPE|EZETAP|INSTAMOJO|STRIPE|BILLDESK"


@dataclass
class Suggestion:
    category: str
    account_id: int | None
    contact: str | None
    score: int
    source: str  # rule | history | keyword | gateway
    reason: str
    rule_id: int | None = None

    def as_dict(self) -> dict:
        return {"category": self.category, "account_id": self.account_id, "contact": self.contact, "score": self.score,
                "confidence": "high" if self.score >= 90 else "medium" if self.score >= 70 else "low",
                "source": self.source, "reason": self.reason, "rule_id": self.rule_id}


def rule_matches(rule, narration: str, direction: str) -> bool:
    return rule.is_active and rule.direction in ("ANY", direction) and rule.pattern.strip().upper() in (narration or "").upper()


def suggest(line, *, rules, history: dict, accounts: list) -> Suggestion | None:
    """line: has narration, direction, party. rules: BankRule rows (longest pattern wins).
    history: party_key -> Counter of (category, account_id, contact). accounts: LedgerAccount rows."""
    text = (line.narration or "").upper()
    for r in sorted(rules, key=lambda r: -len(r.pattern)):
        if rule_matches(r, text, line.direction):
            return Suggestion(r.category, r.account_id, r.contact, 95, "rule", f"Your rule: narration contains \"{r.pattern}\"", r.id)

    key = party_key(line.party)
    if key and key in history:
        (cat, acc, contact), n = history[key].most_common(1)[0]
        total = sum(history[key].values())
        if CATEGORIES.get(cat, {}).get("dir") in ("ANY", line.direction):
            score = 90 if n >= 2 and n == total else 82 if n >= 2 else 78
            return Suggestion(cat, acc, contact, score, "history", f"{line.party}: mapped this way {n} of {total} time{'s' if total > 1 else ''} before")

    by_name = {a.name.lower(): a for a in accounts if a.is_active}
    if line.direction == "CR" and re.search(GATEWAYS, text):
        gw = re.search(GATEWAYS, text).group(0).replace(" ", "").lower()
        acc = next((a for a in accounts if a.is_active and gw in a.name.lower().replace(" ", "")), None)
        if acc:
            return Suggestion("transfer_in", acc.id, None, 80, "gateway", f"{gw.title()} settlement: transfer from {acc.name}")
    for rx, direction, cat, names in KEYWORDS:
        if direction != line.direction or not re.search(rx, text):
            continue
        acc = next((by_name[n.lower()] for n in names if n.lower() in by_name), None)
        if acc:
            return Suggestion(cat, acc.id, None, 75, "keyword", f"Narration looks like {CATEGORIES[cat]['label'].lower()} ({acc.name})")
        return Suggestion(cat, None, None, 50, "keyword", f"Narration looks like {CATEGORIES[cat]['label'].lower()}; pick the account")
    return None


def history_from(lines) -> dict:
    h: dict[str, Counter] = {}
    for l in lines:
        k = party_key(l.party)
        if k and l.category:
            h.setdefault(k, Counter())[(l.category, l.account_id, l.contact)] += 1
    return h
