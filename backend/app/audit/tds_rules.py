"""TDS sections, limits and rates by date, and which ledgers look like which section.

A sum is governed by the Act in force when it was credited or paid, whichever came first: the Income-tax Act, 1961 up to
31 March 2026 and the Income-tax Act, 2025 from 1 April 2026 (section 393 in place of 194A to 194T, 392 in place of 192).
The limits and rates below can be changed by a firm admin (firms.tds_rates), so a Budget change needs no new code.
"""

from __future__ import annotations

import re

NEW_ACT = "2026-04-01"
NO_PAN = 20.0  # 206AA / 397(2)
NO_PAN_GOODS = 5.0  # 194Q

# code -> (what it covers, 1961 section, 2025 section with its table entry, payment code from 1-Apr-2026)
SECTIONS: dict[str, tuple[str, str, str, str]] = {
    "194J-P": ("Professional or consultancy fees, royalty", "194J", "393(1) [6(iii)]", "1027"),
    "194J-T": ("Technical services, call centre", "194J", "393(1) [6(iii)]", "1026"),
    "194J-D": ("Director's fees or remuneration (not salary)", "194J", "393(1) [6(iii)]", "1028"),
    "194C": ("Contract, labour, transport, advertising, manpower", "194C", "393(1) [6(i)]", "1023 / 1024"),
    "194I-B": ("Rent: land, building, furniture", "194-I", "393(1) [2(ii)]", "1009"),
    "194I-P": ("Rent: plant, machinery, equipment", "194-I", "393(1) [2(ii)]", "1008"),
    "194H": ("Commission or brokerage", "194H", "393(1) [1(ii)]", "1006"),
    "194A": ("Interest (other than to a bank)", "194A", "393(1) [5(iii)]", "1022"),
    "194T": ("Partner's remuneration or interest", "194T", "393(3) [7]", "1067"),
    "194Q": ("Purchase of goods", "194Q", "393(1) [8(ii)]", "1031"),
    "192": ("Salary", "192", "392", "1002"),
}

# From `from` on: single = limit for one sum, limit = limit for the period, period = year | month, ind = rate for an
# individual or HUF, other = rate for anyone else, excess = only the part over the limit bears TDS.
def _r(section, frm, single, limit, ind, other, period="year", excess=False):
    return {"section": section, "from": frm, "single": single, "limit": limit, "period": period, "ind": ind, "other": other, "excess": excess}


BUILTIN: list[dict] = [
    _r("194J-P", "2021-04-01", None, 30000, 10, 10), _r("194J-P", "2025-04-01", None, 50000, 10, 10),
    _r("194J-T", "2021-04-01", None, 30000, 2, 2), _r("194J-T", "2025-04-01", None, 50000, 2, 2),
    _r("194J-D", "2021-04-01", None, 0, 10, 10),
    _r("194C", "2021-04-01", 30000, 100000, 1, 2),
    _r("194I-B", "2021-04-01", None, 240000, 10, 10), _r("194I-B", "2025-04-01", None, 50000, 10, 10, "month"),
    _r("194I-P", "2021-04-01", None, 240000, 2, 2), _r("194I-P", "2025-04-01", None, 50000, 2, 2, "month"),
    _r("194H", "2021-04-01", None, 15000, 5, 5), _r("194H", "2024-10-01", None, 15000, 2, 2), _r("194H", "2025-04-01", None, 20000, 2, 2),
    _r("194A", "2021-04-01", None, 5000, 10, 10), _r("194A", "2025-04-01", None, 10000, 10, 10),
    _r("194T", "2025-04-01", None, 20000, 10, 10),
    _r("194Q", "2021-07-01", None, 5000000, 0.1, 0.1, "year", True),
    # Salary has no flat rate. The limit is the pay above which a missing deduction is worth a warning: no tax is due up to
    # 7 lakh (12 lakh from 2025-26) in the new regime with the rebate, plus the standard deduction.
    _r("192", "2023-04-01", None, 750000, 0, 0), _r("192", "2024-04-01", None, 775000, 0, 0), _r("192", "2025-04-01", None, 1275000, 0, 0),
]
FIELDS = ("single", "limit", "period", "ind", "other", "excess")


def table(overrides: list[dict] | None) -> list[dict]:
    """The rates in use: the built-in rows, with the firm's own row in place of the one of the same section and date."""
    rows = {(r["section"], r["from"]): {**r, "own": False} for r in BUILTIN}
    for r in overrides or []:
        if r.get("section") in SECTIONS and r.get("from"):
            rows[(r["section"], r["from"])] = {**r, "own": True}
    return sorted(rows.values(), key=lambda r: (list(SECTIONS).index(r["section"]), r["from"]))


def rate_on(rows: list[dict], section: str, day: str) -> dict | None:
    """The row in force on a day; None before the section applied."""
    got = [r for r in rows if r["section"] == section and r["from"] <= day]
    return max(got, key=lambda r: r["from"]) if got else None


def label(section: str, day: str) -> str:
    """The section as cited for a sum of that date: "194J", or "393(1) [6(iii)] (old 194J)" under the 2025 Act."""
    _, old, new, _ = SECTIONS[section]
    return f"{new} (old {old})" if day >= NEW_ACT else old


def family(section: str) -> str:
    return section.split("-")[0]


# ---- which section a ledger looks like -------------------------------------------------------
# First match wins. A suggestion only: the mapping is confirmed per company.
GUESS: list[tuple[str, str]] = [
    (r"\b(gst|cgst|sgst|igst|tds|tcs|cess)\b|income\s*tax|deprecia|amorti|provision for tax|bad debt|round|exchange|forex|donation|"
     r"\bbank (fees?|charges?)|penalt|late fees?|insurance|\bpf\b|provident|\besic?\b|gratuity|bonus payable|electricity|power and fuel|"
     r"telephone|internet|postage|stationery|staff welfare|conveyance|travel|membership|subscription|contract (asset|liabilit)", ""),
    (r"director'?s?\b.*(fee|sitting|remuneration|commission)|sitting fee", "194J-D"),
    (r"partner'?s?\b.*(remuneration|salary|interest|commission|bonus)|(remuneration|salary|interest)\b.*\bpartner", "194T"),
    (r"\b(salar(y|ies)|wages|payroll|stipend|bonus|staff cost)\b", "192"),
    (r"technical (service|fee|support)|call cent(re|er)", "194J-T"),
    (r"professional|consult|legal|audit fee|auditor|advis(o|e)ry|retainer|architect|royalt|recruit|hiring (cost|charge|fee|expense)|accounting (fee|charge|service)", "194J-P"),
    (r"(hire|rent|lease)\b.*(machin|equipment|vehicle|plant|computer|laptop|generator)|(machin|equipment|vehicle|plant|computer|laptop|generator)"
     r"\w*\b.*\b(hire|rent|rental|lease)", "194I-P"),
    (r"\b(rent|rental|rentals|lease|godown|warehouse charges|co-?working)\b", "194I-B"),
    (r"commission|brokerage", "194H"),
    (r"interest", "194A"),
    (r"contract|labou?r|job ?work|freight|transport|cartage|carriage|courier|advertis|marketing|printing|repair|maintenance|"
     r"\bamc\b|security (service|charge|guard)|housekeeping|catering|manpower|installation|loading|event", "194C"),
]


def guess(name: str) -> str:
    """The section a ledger's name suggests, or "" for none."""
    low = name.lower().replace("_", " ")
    for rx, sec in GUESS:
        if re.search(rx, low):
            return sec
    return ""


# Wording in the name of a TDS ledger, or in Zoho's own name for a TDS rate's section
TDS_WORDS: list[tuple[str, str]] = [
    (r"194\W?j|professional|technical|consult|director|\b102[678]\b", "194J"), (r"194\W?c\b|contract|\b102[34]\b", "194C"),
    (r"194\W?i\b|rent\b|\b100[89]\b", "194I"), (r"194\W?h|commission|brokerage|\b1006\b", "194H"),
    (r"194\W?t\b|partner|\b1067\b", "194T"), (r"194\W?q|purchase|goods|\b1031\b", "194Q"),
    (r"194\W?a\b|interest|\b1022\b", "194A"), (r"\b192|salar|\b1002\b", "192"),
]


def tds_family(text: str) -> str | None:
    """The section family a TDS ledger or TDS rate is for, from its name; None when it doesn't say."""
    low = (text or "").lower().replace("_", " ")
    got = {fam for rx, fam in TDS_WORDS if re.search(rx, low)}
    return got.pop() if len(got) == 1 else None


PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")


def pan_ok(pan: str | None) -> bool:
    return bool(pan and PAN_RE.match(pan))
