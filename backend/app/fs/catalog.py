"""What a ledger can be mapped to, and how each kind of entity lays its statements out.

Three layers, as an auditor's file has them:
  ledger (from Zoho's trial balance)  ->  sub-schedule (SUBS: e.g. "Balances with banks")
  sub-schedule                         ->  head (HEADS: e.g. "Cash and cash equivalents")
  heads                                ->  a schedule / note (FORMATS[...]["schedules"]) shown on the face of the statements.

A ledger is mapped once per company to a sub-schedule. The same mapping serves every format, so changing the
nature of the entity (say a firm converted to an LLP) only changes the layout, never the mapping.

Formats:
  schedule3  private / public limited companies and OPCs: Schedule III, Division I (Indian GAAP), with notes
  llp        LLPs: the same vertical layout with Partners' funds, as Form 8 and the ICAI technical guide set it out, with notes
  firm       partnership firms and proprietorships: Trading and Profit & Loss Account and Balance Sheet in the usual Indian
             form, horizontal (T-form) or vertical, with schedules and no notes to accounts
"""

from __future__ import annotations

ENTITY_TYPES = {
    "private_company": ("Private limited company", "schedule3"),
    "public_company": ("Public limited company", "schedule3"),
    "opc": ("One person company", "schedule3"),
    "llp": ("Limited liability partnership (LLP)", "llp"),
    "partnership": ("Partnership firm", "firm"),
    "proprietorship": ("Proprietorship", "firm"),
}


def format_of(entity_type: str | None) -> str | None:
    return ENTITY_TYPES[entity_type][1] if entity_type in ENTITY_TYPES else None


# head -> (nature, default title). nature: asset | liability | equity | income | expense
# The sign each head is shown with: assets and expenses as debits, the rest as credits.
HEADS: dict[str, tuple[str, str]] = {
    # equity
    "capital": ("equity", "Share capital"),
    "partner_current": ("equity", "Partners' current accounts"),
    "reserves": ("equity", "Reserves and surplus"),
    "warrants": ("equity", "Money received against share warrants"),
    "share_app": ("equity", "Share application money pending allotment"),
    # liabilities
    "lt_borrow": ("liability", "Long-term borrowings"),
    "dtl": ("liability", "Deferred tax liabilities (net)"),
    "other_ltl": ("liability", "Other long-term liabilities"),
    "lt_prov": ("liability", "Long-term provisions"),
    "st_borrow": ("liability", "Short-term borrowings"),
    "trade_pay": ("liability", "Trade payables"),
    "other_cl": ("liability", "Other current liabilities"),
    "st_prov": ("liability", "Short-term provisions"),
    # assets
    "ppe": ("asset", "Property, plant and equipment"),
    "intangible": ("asset", "Intangible assets"),
    "cwip": ("asset", "Capital work-in-progress"),
    "nc_inv": ("asset", "Non-current investments"),
    "dta": ("asset", "Deferred tax assets (net)"),
    "lt_loans": ("asset", "Long-term loans and advances"),
    "other_nca": ("asset", "Other non-current assets"),
    "c_inv": ("asset", "Current investments"),
    "inventories": ("asset", "Inventories"),
    "trade_rec": ("asset", "Trade receivables"),
    "cash": ("asset", "Cash and cash equivalents"),
    "st_loans": ("asset", "Short-term loans and advances"),
    "other_ca": ("asset", "Other current assets"),
    # income
    "revenue": ("income", "Revenue from operations"),
    "other_income": ("income", "Other income"),
    # expenses
    "materials": ("expense", "Cost of materials consumed"),
    "purchases": ("expense", "Purchases of stock-in-trade"),
    "cogs": ("expense", "Cost of goods sold (as booked in Zoho)"),
    "inv_change": ("expense", "Changes in inventories"),
    "direct_exp": ("expense", "Direct expenses"),
    "employee": ("expense", "Employee benefits expense"),
    "finance": ("expense", "Finance costs"),
    "depreciation": ("expense", "Depreciation and amortisation expense"),
    "partner_remu": ("expense", "Remuneration to partners"),
    "partner_interest": ("expense", "Interest on partners' capital"),
    "other_exp": ("expense", "Other expenses"),
    "exceptional": ("expense", "Exceptional items"),
    "extraordinary": ("expense", "Extraordinary items"),
    "tax": ("expense", "Tax expense"),
}
SIGN = {"asset": 1, "expense": 1, "liability": -1, "equity": -1, "income": -1}
BS_NATURES = ("asset", "liability", "equity")

# sub-schedule -> (head, label). The order here is the order shown inside a schedule.
SUBS: dict[str, tuple[str, str]] = {
    "cap_equity": ("capital", "Equity share capital"),
    "cap_pref": ("capital", "Preference share capital"),
    "cap_partner": ("capital", "Partners' contribution / capital"),
    "cap_proprietor": ("capital", "Proprietor's capital"),
    "cap_drawings": ("capital", "Less: Drawings"),
    "pc_current": ("partner_current", "Partners' current accounts"),
    "pc_drawings": ("partner_current", "Less: Drawings"),
    "res_premium": ("reserves", "Securities premium"),
    "res_general": ("reserves", "General reserve"),
    "res_surplus": ("reserves", "Surplus in the Statement of Profit and Loss (opening balance)"),
    "res_other": ("reserves", "Other reserves"),
    "warrants": ("warrants", "Money received against share warrants"),
    "share_app": ("share_app", "Share application money pending allotment"),
    "ltb_secured_bank": ("lt_borrow", "Secured: term loans from banks"),
    "ltb_secured_other": ("lt_borrow", "Secured: term loans from others (vehicle loans, NBFCs)"),
    "ltb_unsecured_related": ("lt_borrow", "Unsecured: loans from related parties (directors, partners, relatives)"),
    "ltb_unsecured_other": ("lt_borrow", "Unsecured: other loans"),
    "dtl": ("dtl", "Deferred tax liability (net)"),
    "oltl_deposits": ("other_ltl", "Security deposits received"),
    "oltl_other": ("other_ltl", "Other long-term liabilities"),
    "ltp_employee": ("lt_prov", "Provision for employee benefits (gratuity, leave)"),
    "ltp_other": ("lt_prov", "Other long-term provisions"),
    "stb_secured_bank": ("st_borrow", "Secured: cash credit / overdraft from banks"),
    "stb_cmltd": ("st_borrow", "Current maturities of long-term borrowings"),
    "stb_unsecured_related": ("st_borrow", "Unsecured: loans from related parties"),
    "stb_unsecured_other": ("st_borrow", "Unsecured: other short-term loans"),
    "tp_msme": ("trade_pay", "Total outstanding dues of micro and small enterprises"),
    "tp_others": ("trade_pay", "Total outstanding dues of creditors other than micro and small enterprises"),
    "ocl_statutory": ("other_cl", "Statutory dues payable (GST, TDS, PF, ESI, PT)"),
    "ocl_advances": ("other_cl", "Advances received from customers"),
    "ocl_capital_creditors": ("other_cl", "Creditors for capital goods"),
    "ocl_employee": ("other_cl", "Salaries and other employee dues payable"),
    "ocl_expenses": ("other_cl", "Expenses payable"),
    "ocl_other": ("other_cl", "Other payables"),
    "stp_tax": ("st_prov", "Provision for income tax (net of advance tax and TDS)"),
    "stp_employee": ("st_prov", "Provision for employee benefits"),
    "stp_other": ("st_prov", "Other provisions"),
    "ppe_land": ("ppe", "Gross block: Freehold land"),
    "ppe_building": ("ppe", "Gross block: Buildings"),
    "ppe_plant": ("ppe", "Gross block: Plant and equipment"),
    "ppe_office": ("ppe", "Gross block: Office equipment"),
    "ppe_computers": ("ppe", "Gross block: Computers"),
    "ppe_furniture": ("ppe", "Gross block: Furniture and fixtures"),
    "ppe_vehicles": ("ppe", "Gross block: Vehicles"),
    "ppe_gross": ("ppe", "Gross block: Others"),
    "ppe_acc_dep": ("ppe", "Less: Accumulated depreciation"),
    "int_software": ("intangible", "Gross block: Computer software"),
    "int_goodwill": ("intangible", "Gross block: Goodwill"),
    "int_brands": ("intangible", "Gross block: Brands / trademarks"),
    "int_gross": ("intangible", "Gross block: Other intangible assets"),
    "int_amort": ("intangible", "Less: Accumulated amortisation"),
    "cwip": ("cwip", "Capital work-in-progress"),
    "nci": ("nc_inv", "Non-current investments"),
    "dta": ("dta", "Deferred tax asset (net)"),
    "ltl_capital_adv": ("lt_loans", "Capital advances"),
    "ltl_deposits": ("lt_loans", "Security deposits"),
    "ltl_other": ("lt_loans", "Other long-term loans and advances"),
    "onca_bank_deposits": ("other_nca", "Bank deposits with more than 12 months' maturity"),
    "onca_other": ("other_nca", "Other non-current assets"),
    "ci": ("c_inv", "Current investments"),
    "inv_stock": ("inventories", "Stock-in-trade"),
    "inv_raw": ("inventories", "Raw materials"),
    "inv_wip": ("inventories", "Work-in-progress"),
    "inv_finished": ("inventories", "Finished goods"),
    "tr_unsecured": ("trade_rec", "Unsecured, considered good"),
    "tr_doubtful": ("trade_rec", "Doubtful"),
    "tr_provision": ("trade_rec", "Less: Allowance for doubtful debts"),
    "cash_on_hand": ("cash", "Cash on hand"),
    "cash_bank": ("cash", "Balances with banks in current accounts"),
    "cash_other_bank": ("cash", "Other bank balances (deposits up to 12 months)"),
    "stl_suppliers": ("st_loans", "Advances to suppliers"),
    "stl_employees": ("st_loans", "Loans and advances to employees"),
    "stl_related": ("st_loans", "Loans and advances to related parties"),
    "stl_other": ("st_loans", "Other loans and advances"),
    "oca_gst": ("other_ca", "Balances with government authorities (GST input credit)"),
    "oca_tds": ("other_ca", "Advance tax, TDS and TCS receivable"),
    "oca_gateway": ("other_ca", "Amounts receivable from payment gateways and card settlements"),
    "oca_prepaid": ("other_ca", "Prepaid expenses"),
    "oca_interest": ("other_ca", "Interest accrued"),
    "oca_other": ("other_ca", "Other current assets"),
    "rev_products": ("revenue", "Sale of products"),
    "rev_services": ("revenue", "Sale of services"),
    "rev_other_operating": ("revenue", "Other operating revenue"),
    "oi_interest": ("other_income", "Interest income"),
    "oi_dividend": ("other_income", "Dividend income"),
    "oi_other": ("other_income", "Other non-operating income"),
    "mat_consumed": ("materials", "Cost of materials consumed"),
    "pur_stock": ("purchases", "Purchases (as booked)"),
    "cogs": ("cogs", "Cost of goods sold (as booked in Zoho)"),
    "inv_change": ("inv_change", "Changes in inventories (as booked)"),
    "dx_freight": ("direct_exp", "Freight and carriage inward"),
    "dx_other": ("direct_exp", "Other direct expenses"),
    "emp_salaries": ("employee", "Salaries, wages and bonus"),
    "emp_contribution": ("employee", "Contribution to provident and other funds"),
    "emp_welfare": ("employee", "Staff welfare expenses"),
    "fin_interest": ("finance", "Interest expense"),
    "fin_other": ("finance", "Other borrowing costs"),
    "dep": ("depreciation", "Depreciation and amortisation"),
    "pr_remuneration": ("partner_remu", "Remuneration to partners"),
    "pr_interest": ("partner_interest", "Interest on partners' capital"),
    "oe_rent": ("other_exp", "Rent"),
    "oe_power": ("other_exp", "Power and fuel"),
    "oe_repairs": ("other_exp", "Repairs and maintenance"),
    "oe_insurance": ("other_exp", "Insurance"),
    "oe_rates": ("other_exp", "Rates and taxes"),
    "oe_travel": ("other_exp", "Travelling and conveyance"),
    "oe_communication": ("other_exp", "Communication expenses"),
    "oe_printing": ("other_exp", "Printing and stationery"),
    "oe_professional": ("other_exp", "Legal and professional fees"),
    "oe_audit": ("other_exp", "Payment to auditors"),
    "oe_advertisement": ("other_exp", "Advertisement and sales promotion"),
    "oe_freight_out": ("other_exp", "Freight and delivery outward"),
    "oe_bank": ("other_exp", "Bank and payment gateway charges"),
    "oe_csr": ("other_exp", "Corporate social responsibility expenditure"),
    "oe_bad_debts": ("other_exp", "Bad debts written off"),
    "oe_misc": ("other_exp", "Miscellaneous expenses"),
    "exceptional": ("exceptional", "Exceptional items"),
    "extraordinary": ("extraordinary", "Extraordinary items"),
    "tax_current": ("tax", "Current tax"),
    "tax_deferred": ("tax", "Deferred tax"),
    "tax_earlier": ("tax", "Tax relating to earlier years"),
}

# heads that make no sense for a kind of entity: the mapping screen hides their sub-schedules
NOT_FOR = {
    "schedule3": {"partner_current", "partner_remu", "partner_interest", "extraordinary"},
    "llp": {"warrants", "share_app"},
    "firm": {"warrants", "share_app", "extraordinary"},
}
SUBS_NOT_FOR = {
    "schedule3": {"cap_partner", "cap_proprietor", "cap_drawings"},
    "llp": {"cap_equity", "cap_pref", "cap_proprietor"},
    "firm": {"cap_equity", "cap_pref"},
}


# the asset classes of the PPE schedule: sub-schedule -> column heading, in the order the format prints them
PPE_CLASSES = {"ppe": [("ppe_land", "Freehold land"), ("ppe_building", "Buildings"), ("ppe_plant", "Plant and equipment"),
                       ("ppe_office", "Office equipment"), ("ppe_computers", "Computers"), ("ppe_furniture", "Furniture & fixtures"),
                       ("ppe_vehicles", "Vehicles"), ("ppe_gross", "Others")],
               "intangible": [("int_goodwill", "Goodwill"), ("int_brands", "Brands / trademarks"), ("int_software", "Computer software"),
                              ("int_gross", "Others")]}
ACC_DEP = {"ppe": "ppe_acc_dep", "intangible": "int_amort"}


def subs_for(fmt: str) -> list[str]:
    return [s for s, (h, _) in SUBS.items() if h not in NOT_FOR.get(fmt, set()) and s not in SUBS_NOT_FOR.get(fmt, set())]


def head_of(sub: str) -> str:
    return SUBS[sub][0]


def nature_of_sub(sub: str) -> str:
    return HEADS[SUBS[sub][0]][0]


# Titles that change with the entity
TITLES = {
    "schedule3": {"capital": "Share capital"},
    "llp": {"capital": "Partners' contribution", "reserves": "Reserves and surplus"},
    "firm": {"capital": "Capital accounts", "reserves": "Reserves"},
}


def head_title(fmt: str, head: str, entity_type: str | None = None) -> str:
    if fmt == "firm" and head == "capital" and entity_type == "proprietorship":
        return "Proprietor's capital account"
    return TITLES.get(fmt, {}).get(head, HEADS[head][1])


# ---- schedules (notes) and the face of each statement ------------------------------------------
# A schedule is one or more heads printed together. For Schedule III and LLPs each head is its own note
# (direct expenses sit inside Other expenses). For firms, related heads share one schedule.
_S3_BS = ["capital", "reserves", "warrants", "share_app", "lt_borrow", "dtl", "other_ltl", "lt_prov", "st_borrow", "trade_pay",
          "other_cl", "st_prov", "ppe", "intangible", "cwip", "nc_inv", "dta", "lt_loans", "other_nca", "c_inv", "inventories",
          "trade_rec", "cash", "st_loans", "other_ca"]
_S3_PL = ["revenue", "other_income", "materials", "purchases", "inv_change", "employee", "finance", "depreciation", "other_exp",
          "exceptional", "tax"]
_LLP_BS = ["capital", "partner_current", "reserves"] + _S3_BS[4:]
# LLPs, as their accounts are usually drawn up: direct expenses on their own, partners' remuneration below the profit line
_LLP_PL = ["revenue", "other_income", "materials", "purchases", "inv_change", "direct_exp", "employee", "finance", "depreciation",
           "other_exp", "exceptional", "extraordinary", "partners", "tax"]


def _one(heads: list[str]) -> list[tuple[str, list[str]]]:
    out = []
    llp = "partners" in heads
    for h in heads:
        if h == "partners":
            out.append(("partners", ["partner_remu", "partner_interest"]))
        elif h == "other_exp" and llp:
            out.append(("other_exp", ["other_exp"]))
        elif h == "other_exp":
            out.append(("other_exp", ["direct_exp", "other_exp"]))
        elif h == "purchases":
            out.append(("purchases", ["purchases", "cogs", "inv_change"]))  # stock booked in any form; see app.fs.build
        elif h == "inv_change":
            out.append(("inv_change", []))  # opening less closing stock, worked out
        else:
            out.append((h, [h]))
    return out


SCHEDULES: dict[str, list[tuple[str, list[str]]]] = {
    "schedule3": _one(_S3_BS + _S3_PL),
    "llp": _one(_LLP_BS + _LLP_PL),
    "firm": [
        ("capital", ["capital"]),
        ("partner_current", ["partner_current"]),
        ("reserves", ["reserves"]),
        ("loans", ["lt_borrow", "st_borrow"]),
        ("cl_prov", ["trade_pay", "other_cl", "st_prov", "other_ltl", "lt_prov", "dtl"]),
        ("fixed_assets", ["ppe", "intangible", "cwip"]),
        ("investments", ["nc_inv", "c_inv"]),
        ("current_assets", ["inventories", "trade_rec", "cash", "st_loans", "lt_loans", "other_ca", "other_nca", "dta"]),
        ("revenue", ["revenue"]),
        ("materials", ["materials"]),
        ("purchases", ["purchases", "cogs", "inv_change"]),
        ("direct_exp", ["direct_exp"]),
        ("other_income", ["other_income"]),
        ("employee", ["employee"]),
        ("finance", ["finance"]),
        ("depreciation", ["depreciation"]),
        ("other_exp", ["other_exp"]),
        ("partners", ["partner_interest", "partner_remu"]),
        ("exceptional", ["exceptional"]),
        ("tax", ["tax"]),
    ],
}
SCHEDULE_TITLES = {
    "llp": {"partners": "Partners' remuneration and interest", "direct_exp": "Direct expenses"},
    "firm": {"loans": "Loan funds", "cl_prov": "Current liabilities and provisions", "fixed_assets": "Fixed assets",
             "investments": "Investments", "current_assets": "Current assets, loans and advances", "revenue": "Sales and operating income",
             "purchases": "Purchases", "employee": "Salaries and staff expenses", "other_exp": "Administrative, selling and other expenses",
             "partners": "Interest and remuneration to partners", "materials": "Raw materials consumed"},
}


def schedule_title(fmt: str, code: str, entity_type: str | None = None) -> str:
    if code == "inv_change" and fmt != "firm":
        return "Changes in inventories of finished goods, work-in-progress and stock-in-trade"
    t = SCHEDULE_TITLES.get(fmt, {}).get(code)
    if t:
        return t
    return head_title(fmt, code, entity_type) if code in HEADS else code


def schedule_of_head(fmt: str) -> dict[str, str]:
    return {h: code for code, heads in SCHEDULES[fmt] for h in heads}
