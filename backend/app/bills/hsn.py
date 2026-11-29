"""HSN / SAC codes on a bill, and the expense heads they usually mean.

Codes are read from the item table (the column under an "HSN" / "SAC" heading) or after an "HSN:" / "SAC:" label.
A 6-digit code starting 99 is a service (SAC). The map gives account names; only accounts that exist in the
org's Chart of Accounts are proposed (exact name first, then a name containing the stem).
"""

from __future__ import annotations

import re

LABEL = re.compile(r"\b(?:HSN|SAC)(?:\s*/\s*(?:HSN|SAC))?(?:\s*code)?\b", re.I)
CODE = re.compile(r"(?<![\d.,/-])(\d{4}|\d{6}|\d{8})(?![\d.,/-])")
STOP = re.compile(r"\b(?:total|amount\s+in\s+words|bank\s+details|declaration|terms)\b", re.I)

# (code prefix, account names, stems): longest prefix wins
MAP: list[tuple[str, list[str], list[str]]] = [
    # services (SAC)
    ("996311", ["Lodging", "Travel Expense", "Travel Expenses"], ["lodging", "travel"]),
    ("996312", ["Lodging", "Travel Expense", "Travel Expenses"], ["lodging", "travel"]),
    ("9963", ["Meals and Entertainment", "Staff Welfare"], ["meal", "staff welfare", "food"]),
    ("9964", ["Travel Expense", "Travel Expenses"], ["travel", "conveyance"]),
    ("9965", ["Freight and Forwarding", "Freight Charges", "Courier Charges"], ["freight", "transport", "carriage"]),
    ("9967", ["Freight and Forwarding", "Freight Charges"], ["freight", "transport"]),
    ("9968", ["Courier Charges", "Postage"], ["courier", "postage"]),
    ("9971", ["Bank Fees and Charges", "Bank Charges"], ["bank charge", "bank fee"]),
    ("9972", ["Rent Expense", "Rent"], ["rent"]),
    ("9973", ["Rent Expense", "Hire Charges", "Equipment Rental"], ["hire", "rental", "rent"]),
    ("9982", ["Legal and Professional Fees", "Professional Fees", "Audit Fees", "Consultant Expense"], ["professional", "legal", "audit fee", "consult"]),
    ("99831", ["IT and Internet Expenses", "Software Expenses", "Software Subscription"], ["software", "it and internet", "computer"]),
    ("99836", ["Advertising And Marketing", "Advertising and Marketing"], ["advertis", "marketing"]),
    ("9983", ["Consultant Expense", "Professional Fees", "Legal and Professional Fees"], ["consult", "professional"]),
    ("9984", ["Telephone Expense", "Telephone Expenses", "IT and Internet Expenses", "Internet Charges"], ["telephone", "internet", "mobile"]),
    ("99851", ["Manpower Charges", "Contract Labour"], ["manpower", "labour"]),
    ("99852", ["Security Charges"], ["security"]),
    ("99853", ["Housekeeping Charges", "Cleaning Charges"], ["housekeeping", "cleaning"]),
    ("9985", ["Office Expenses", "Office Supplies"], ["office exp"]),
    ("9987", ["Repairs and Maintenance"], ["repair", "maintenance"]),
    ("9988", ["Job Work Charges"], ["job work"]),
    ("9992", ["Training Expenses", "Staff Training"], ["training"]),
    ("9954", ["Repairs and Maintenance"], ["repair", "maintenance"]),
    # goods (HSN)
    ("2710", ["Fuel/Mileage Expenses", "Fuel Expense", "Automobile Expense"], ["fuel", "petrol", "automobile"]),
    ("2716", ["Electricity Expense", "Electricity Charges", "Light and Power"], ["electricity", "power"]),
    ("4802", ["Printing and Stationery", "Office Supplies"], ["stationery", "printing"]),
    ("4817", ["Printing and Stationery", "Office Supplies"], ["stationery", "printing"]),
    ("4820", ["Printing and Stationery", "Office Supplies"], ["stationery", "printing"]),
    ("4823", ["Printing and Stationery", "Office Supplies"], ["stationery", "printing"]),
    ("4911", ["Printing and Stationery", "Advertising And Marketing"], ["printing", "stationery"]),
    ("9608", ["Printing and Stationery", "Office Supplies"], ["stationery"]),
    ("3401", ["Housekeeping Charges", "Office Supplies"], ["housekeeping", "cleaning"]),
    ("3402", ["Housekeeping Charges", "Office Supplies"], ["housekeeping", "cleaning"]),
    ("0901", ["Staff Welfare"], ["staff welfare"]),
    ("0902", ["Staff Welfare"], ["staff welfare"]),
    ("1905", ["Staff Welfare"], ["staff welfare"]),
    ("2106", ["Staff Welfare"], ["staff welfare"]),
    ("2201", ["Staff Welfare"], ["staff welfare"]),
    ("8471", ["Computer Equipment", "Computers", "Office Equipment"], ["computer"]),
    ("8473", ["Computer Equipment", "Computers", "Repairs and Maintenance"], ["computer"]),
    ("8443", ["Computer Equipment", "Office Equipment"], ["computer", "office equipment"]),
    ("8517", ["Office Equipment", "Computer Equipment"], ["office equipment"]),
    ("8525", ["Office Equipment", "Computer Equipment"], ["office equipment", "cctv"]),
    ("8528", ["Office Equipment", "Computer Equipment"], ["office equipment"]),
    ("8415", ["Office Equipment", "Furniture and Equipment"], ["office equipment"]),
    ("8418", ["Office Equipment", "Kitchen Equipment", "Furniture and Equipment"], ["kitchen", "office equipment"]),
    ("8419", ["Office Equipment", "Kitchen Equipment", "Furniture and Equipment"], ["kitchen", "office equipment"]),
    ("8421", ["Office Equipment", "Kitchen Equipment", "Furniture and Equipment"], ["kitchen", "office equipment"]),
    ("8516", ["Office Equipment", "Kitchen Equipment", "Furniture and Equipment"], ["kitchen", "office equipment"]),
    ("8536", ["Repairs and Maintenance"], ["electrical", "repair"]),
    ("8544", ["Repairs and Maintenance"], ["electrical", "repair"]),
    ("9401", ["Furniture and Equipment", "Furniture and Fixtures"], ["furniture"]),
    ("9403", ["Furniture and Equipment", "Furniture and Fixtures"], ["furniture"]),
]
MAP.sort(key=lambda m: -len(m[0]))
DESCRIBE = {"9982": "legal and accounting services", "9983": "professional and technical services", "9984": "telecom services",
            "9972": "rent", "9987": "repair and maintenance", "9963": "food and accommodation", "9964": "passenger transport",
            "9965": "goods transport", "9968": "courier", "9971": "financial services", "9973": "rental of goods",
            "9985": "support services", "8471": "computers", "4820": "stationery", "2710": "fuel"}


def valid(code: str) -> bool:
    if code.startswith("99"):
        return len(code) in (4, 6)
    ch = int(code[:2])
    return 1 <= ch <= 97 and ch != 77


def find_codes(lines: list[str]) -> list[str]:
    """HSN/SAC codes in reading order, without repeats."""
    out: list[str] = []

    def add(c: str) -> None:
        if valid(c) and c not in out:
            out.append(c)

    col = None  # character position of the HSN column, from the heading
    in_table = False
    for line in lines:
        m = LABEL.search(line)
        if m:
            rest = line[m.end():]
            lab = re.match(r"\s*[:#.-]?\s*(\d{4,8})\b", rest)
            if lab:  # "HSN: 998313"
                add(lab.group(1))
                continue
            col, in_table = m.start(), True
            continue
        if not in_table:
            continue
        if STOP.search(line):
            in_table = False
            continue
        cands = [(mm.start(), mm.group(1)) for mm in CODE.finditer(line)]
        if not cands:
            continue
        # the token nearest the heading's column; a lone SAC-looking code anywhere on the row also counts
        pos, code = min(cands, key=lambda c: abs(c[0] - (col or 0)))
        if code.startswith("99") or col is None or abs(pos - col) <= 25:
            add(code)
    return out[:20]


def suggest(codes: list[str], accounts) -> tuple[object, str] | None:
    """(account, code) for the first code the map knows and the Chart of Accounts has."""
    live = [a for a in accounts if a.is_active]
    by_name = {a.name.lower(): a for a in live}
    for code in codes:
        for prefix, names, stems in MAP:
            if not code.startswith(prefix):
                continue
            acc = next((by_name[n.lower()] for n in names if n.lower() in by_name), None)
            if acc is None:
                acc = next((a for s in stems for a in live
                            if s in a.name.lower() and not re.search(r"payable|receivable|deposit|advance|tds|gst|tax", a.name, re.I)), None)
            if acc:
                return acc, code
            break  # the longest matching prefix decides; no account for it means no guess
    return None


def describe(code: str) -> str:
    return next((DESCRIBE[p] for p in (code[:4],) if p in DESCRIBE), "")
