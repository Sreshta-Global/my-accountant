"""Suggest a sub-schedule for a ledger from its Zoho account type and its name. Suggestions are shown, never saved:
the user confirms each one (or all of them with one click), and the confirmed mapping is kept for the company.

Order: a mapping already confirmed for another company of the firm with the same ledger name (score 85) >
words in the ledger name (80) > the Zoho account type alone (60).
"""

from __future__ import annotations

import re

from app.fs.catalog import SUBS, subs_for

# (pattern on the ledger name, allowed Zoho types or None for any, sub, why)
WORDS: list[tuple[str, set[str] | None, str, str]] = [
    (r"accumulated depreciation|acc\.? dep|provision for depreciation", None, "ppe_acc_dep", "accumulated depreciation"),
    (r"accumulated amorti[sz]ation", None, "int_amort", "accumulated amortisation"),
    (r"capital work|cwip", None, "cwip", "capital work-in-progress"),
    (r"provision for doubtful|allowance for doubtful|bad debt provision", None, "tr_provision", "provision for doubtful debts"),
    (r"drawing", {"equity", "other current liability", "other current asset", "other liability"}, "@drawings", "drawings"),
    (r"current a/?c|current account", {"equity", "other liability", "other current liability"}, "pc_current", "partner's current account"),
    (r"capital", {"equity"}, "@capital", "capital"),
    (r"securities premium|share premium", {"equity"}, "res_premium", "securities premium"),
    (r"general reserve", {"equity"}, "res_general", "general reserve"),
    (r"retained earnings|surplus|profit and loss|p ?& ?l", {"equity"}, "@surplus", "accumulated profits"),
    (r"\b(od|overdraft|cash credit|cc a/?c|cc account)\b", {"bank", "other current liability", "credit card", "long term liability",
                                                           "non current liability", "other liability"}, "stb_secured_bank", "overdraft / cash credit"),
    (r"term loan|vehicle loan|car loan|machinery loan", None, "ltb_secured_bank", "term loan"),
    (r"loan from (director|partner|proprietor|relative)|director'?s? loan|partner'?s? loan|unsecured loan", None, "ltb_unsecured_related",
     "loan from a related party"),
    (r"security deposit|rent deposit|electricity deposit|deposit", {"other asset", "other current asset", "non current asset",
                                                                    "fixed asset"}, "ltl_deposits", "deposit paid"),
    (r"deposit", {"other current liability", "other liability", "non current liability", "long term liability"}, "oltl_deposits",
     "deposit received"),
    (r"\btds\b|\btcs\b|advance tax|self assessment", {"other current asset", "input tax", "other asset"}, "oca_tds", "TDS / advance tax"),
    (r"\b(tds|tcs)\b.*payable|\btds\b|\btcs\b|\bpf\b|\besi\b|professional tax|\bpt\b|provident fund|gst payable|output|statutory",
     {"other current liability", "output tax", "overseas tax payable"}, "ocl_statutory", "statutory dues"),
    (r"gst|igst|cgst|sgst|utgst|input|itc|cess", {"other current asset", "input tax"}, "oca_gst", "GST input credit"),
    (r"prepaid", {"other current asset", "other asset"}, "oca_prepaid", "prepaid expense"),
    (r"interest accrued|accrued interest", {"other current asset", "other asset"}, "oca_interest", "interest accrued"),
    (r"paytm|razorpay|phonepe|pine ?labs|gateway|payu|cashfree|ccavenue|card settlement|upi|swipe|wallet", {"other current asset",
     "payment clearing", "bank", "cash"}, "oca_gateway", "payment gateway balance"),
    (r"advance to|supplier advance|advance paid|advances? for", {"other current asset", "other asset"}, "stl_suppliers", "advance paid"),
    (r"staff advance|employee advance|salary advance|loan to (staff|employee)", None, "stl_employees", "advance to staff"),
    (r"advance from|customer advance|advance received", {"other current liability", "other liability"}, "ocl_advances", "advance received"),
    (r"salary payable|salaries payable|wages payable|bonus payable|employee", {"other current liability"}, "ocl_employee",
     "employee dues"),
    (r"provision for (income )?tax|income tax payable|tax payable", {"other current liability", "other liability"}, "stp_tax",
     "income tax provision"),
    (r"gratuity|leave encashment", {"other current liability", "other liability", "non current liability", "long term liability"},
     "ltp_employee", "employee benefit provision"),
    (r"provision|outstanding|payable", {"other current liability"}, "ocl_expenses", "expenses payable"),
    (r"fixed deposit|\bfd\b|term deposit", {"bank", "other current asset", "other asset", "cash"}, "cash_other_bank", "bank deposit"),
    (r"investment|mutual fund|shares in", {"other asset", "other current asset", "non current asset"}, "nci", "investment"),
    (r"deferred tax", {"other asset", "non current asset", "deferred tax asset"}, "dta", "deferred tax asset"),
    (r"deferred tax", {"other liability", "non current liability", "long term liability", "deferred tax liability"}, "dtl",
     "deferred tax liability"),
    (r"software|\berp\b|tally|website", {"fixed asset", "intangible asset"}, "int_software", "software"),
    (r"goodwill", {"fixed asset", "intangible asset"}, "int_goodwill", "goodwill"),
    (r"trademark|brand", {"fixed asset", "intangible asset"}, "int_brands", "trademark"),
    (r"copyright|patent|license|licence|franchise", {"fixed asset", "intangible asset"}, "int_gross", "intangible"),
    (r"\bland\b|\bplot\b|\bsite\b", {"fixed asset"}, "ppe_land", "land"),
    (r"building|flat|office premises|factory shed|\bshed\b", {"fixed asset"}, "ppe_building", "building"),
    (r"computer|laptop|desktop|server|\bmac\b|macbook|ipad|tablet|monitor|printer|scanner|ups\b|\bcpu\b|\bdell\b|lenovo|\bhp\b|"
     r"thinkpad|optiplex|latitude|inspiron|vostro|router|\bvpn\b|firewall|switch|network|\bnas\b|hard ?disk|\bssd\b", {"fixed asset"},
     "ppe_computers", "computer"),
    (r"furniture|fixture|chair|table|desk|sofa|cupboard|almirah|cabinet|interior|partition|glass door|workstation|shelf|rack",
     {"fixed asset"}, "ppe_furniture", "furniture"),
    (r"\bcar\b|vehicle|motor|scooter|bike|two wheeler|truck|\bvan\b", {"fixed asset"}, "ppe_vehicles", "vehicle"),
    (r"plant|machine|machinery|generator|\bdg\b|compressor|tools", {"fixed asset"}, "ppe_plant", "plant and machinery"),
    (r"air ?condition|\bac\b|mobile|phone|camera|cctv|refrigerator|fridge|television|\btv\b|projector|cooler|fan|water purifier|"
     r"equipment|electrical|inverter|biometric", {"fixed asset"}, "ppe_office", "office equipment"),
    # income and expenses
    (r"interest", {"income", "other income"}, "oi_interest", "interest received"),
    (r"dividend", {"income", "other income"}, "oi_dividend", "dividend"),
    (r"service|fees|consult|commission|repair|installation|labour|labor|job work|rental income|tuition|training", {"income"},
     "rev_services", "service income"),
    (r"scrap|export incentive|duty drawback|discount received", {"income", "other income"}, "rev_other_operating",
     "other operating revenue"),
    (r"freight inward|carriage inward|inward freight|transport inward|loading", {"cost of goods sold", "expense"}, "dx_freight",
     "freight inward"),
    (r"purchase", {"cost of goods sold", "expense", "other expense"}, "pur_stock", "purchases"),
    (r"opening stock|closing stock|change in (stock|inventor)", None, "inv_change", "change in stock"),
    (r"partner.*(remuneration|salary)|remuneration to partner", {"expense", "other expense"}, "pr_remuneration", "partners' remuneration"),
    (r"interest on (partner|capital)", {"expense", "other expense"}, "pr_interest", "interest on partners' capital"),
    (r"income ?tax|current tax", {"expense", "other expense"}, "tax_current", "income tax"),
    (r"deferred tax", {"expense", "other expense"}, "tax_deferred", "deferred tax"),
    (r"depreciation|amorti[sz]ation", {"expense", "other expense"}, "dep", "depreciation"),
    (r"\bpf\b|provident|\besi\b|gratuity|employer'?s? contribution", {"expense"}, "emp_contribution", "contribution to funds"),
    (r"staff welfare|employee welfare|staff refreshment", {"expense", "other expense"}, "emp_welfare", "staff welfare"),
    (r"salar|wages|bonus|incentive|stipend|payroll", {"expense", "other expense", "cost of goods sold"}, "emp_salaries", "salaries"),
    (r"bank charge|gateway charge|merchant|mdr|card charge|commission paid|transaction charge", {"expense", "other expense"},
     "oe_bank", "bank charges"),
    (r"interest|finance charge|loan processing", {"expense", "other expense"}, "fin_interest", "interest paid"),
    (r"\brent\b|lease rent|rental", {"expense", "other expense"}, "oe_rent", "rent"),
    (r"electric|power|fuel|diesel|generator", {"expense", "other expense"}, "oe_power", "power and fuel"),
    (r"repair|maintenance|\bamc\b", {"expense", "other expense"}, "oe_repairs", "repairs"),
    (r"insurance", {"expense", "other expense"}, "oe_insurance", "insurance"),
    (r"rates|taxes|licen[cs]e fee|trade licen|filing fee|roc|stamp duty|registration", {"expense", "other expense"}, "oe_rates",
     "rates and taxes"),
    (r"travel|conveyance|lodging|boarding|vehicle|petrol|cab|taxi|toll", {"expense", "other expense"}, "oe_travel", "travel"),
    (r"telephone|mobile|internet|broadband|postage|courier|communication", {"expense", "other expense"}, "oe_communication",
     "communication"),
    (r"printing|stationery", {"expense", "other expense"}, "oe_printing", "printing and stationery"),
    (r"audit fee|statutory audit|auditor", {"expense", "other expense"}, "oe_audit", "audit fee"),
    (r"professional|legal|consultan|accounting charges|retainer", {"expense", "other expense"}, "oe_professional",
     "professional fees"),
    (r"advertis|marketing|promotion|branding|social media|hoarding|exhibition", {"expense", "other expense"}, "oe_advertisement",
     "advertisement"),
    (r"freight|carriage|delivery|shipping|courier outward|transport", {"expense", "other expense"}, "oe_freight_out",
     "freight outward"),
    (r"\bcsr\b|corporate social", {"expense", "other expense"}, "oe_csr", "CSR"),
    (r"bad debt|written off|write off", {"expense", "other expense"}, "oe_bad_debts", "bad debts"),
]

# Zoho account type -> sub-schedule when no word matched
TYPES: dict[str, str] = {
    "bank": "cash_bank", "cash": "cash_on_hand", "payment clearing": "oca_gateway", "accounts receivable": "tr_unsecured",
    "accounts payable": "tp_others", "stock": "inv_stock", "inventory": "inv_stock", "fixed asset": "ppe_gross",
    "intangible asset": "int_gross", "input tax": "oca_gst", "other current asset": "oca_other", "other asset": "onca_other",
    "non current asset": "onca_other", "deferred tax asset": "dta", "deferred tax liability": "dtl",
    "other current liability": "ocl_other", "credit card": "ocl_other", "output tax": "ocl_statutory",
    "overseas tax payable": "ocl_statutory", "non current liability": "ltb_unsecured_other", "long term liability": "ltb_unsecured_other",
    "other liability": "ltb_unsecured_other", "equity": "res_other", "income": "rev_products", "other income": "oi_other",
    "expense": "oe_misc", "other expense": "oe_misc", "cost of goods sold": "cogs",
}

# group headings in Zoho's export -> a type, for ledgers the synced Chart of Accounts doesn't know
GROUP_TYPES = {
    "current assets": "other current asset", "other current assets": "other current asset", "fixed assets": "fixed asset",
    "other assets": "other asset", "non current assets": "non current asset", "current liabilities": "other current liability",
    "other current liabilities": "other current liability", "long term liabilities": "long term liability",
    "non current liabilities": "non current liability", "other liabilities": "other liability", "equities": "equity",
    "equity": "equity", "income": "income", "operating income": "income", "other income": "other income", "expense": "expense",
    "expenses": "expense", "operating expense": "expense", "other expense": "other expense", "other expenses": "other expense",
    "cost of goods sold": "cost of goods sold", "accounts receivable": "accounts receivable", "accounts payable": "accounts payable",
    "bank": "bank", "cash": "cash", "stock": "stock", "input tax": "input tax", "output tax": "output tax",
    "payment clearing": "payment clearing",
}


def type_key(t: str | None) -> str:
    k = re.sub(r"\s+", " ", (t or "").replace("_", " ")).strip().lower()
    return k[:-8] if k.endswith(" account") else k


def _special(code: str, fmt: str, entity_type: str | None) -> str:
    if code == "@capital":
        if fmt == "schedule3":
            return "cap_equity"
        return "cap_proprietor" if entity_type == "proprietorship" else "cap_partner"
    if code == "@drawings":
        return "cap_drawings" if (fmt == "firm" and entity_type == "proprietorship") else "pc_drawings" if fmt != "schedule3" else "res_other"
    if code == "@surplus":
        return "res_surplus" if fmt == "schedule3" else "pc_current" if entity_type != "proprietorship" else "cap_proprietor"
    return code


def suggest(name: str, zoho_type: str | None, group: str | None, fmt: str, entity_type: str | None,
            firm_memory: dict[str, str] | None = None) -> dict | None:
    """-> {"sub", "score", "why"} or None."""
    allowed = set(subs_for(fmt))
    t = type_key(zoho_type) or GROUP_TYPES.get(type_key(group), "")
    lname = (name or "").lower()
    mem = (firm_memory or {}).get(re.sub(r"\s+", " ", lname).strip())
    if mem and mem in allowed:
        return {"sub": mem, "score": 85, "why": "same ledger name mapped this way for another company"}
    for pat, types, code, why in WORDS:
        if types is not None and t and t not in types:
            continue
        if re.search(pat, lname):
            sub = _special(code, fmt, entity_type)
            if sub in allowed:
                if t or types is None:
                    return {"sub": sub, "score": 80, "why": f"name looks like {why}"}
                return {"sub": sub, "score": 65, "why": f"name looks like {why} (Zoho account type not known)"}
    sub = TYPES.get(t)
    if sub == "res_other" and fmt != "schedule3" and "opening balance" not in lname:
        sub = _special("@capital", fmt, entity_type)
    if sub and sub in allowed:
        return {"sub": sub, "score": 60, "why": f"Zoho account type {zoho_type or group}"}
    return None


def label(sub: str) -> str:
    return SUBS[sub][1]
