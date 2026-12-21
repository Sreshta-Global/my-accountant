"""Pick the accounting details out of a bill's text.

Indian GST bills vary a lot, so every field is a proposal the reviewer can correct.
What is looked for:
  GSTINs        every valid-looking GSTIN; the seller's is chosen later (known vendor first,
                then the first one that is not the buyer's)
  bill number   after "Invoice No", "Bill No", "Inv #", "Document No" ...
  bill date     after "Invoice Date", "Dated", "Date" ..., else the first date on the bill
  amounts       taxable value, CGST, SGST, IGST, cess, round off and grand total from labelled
                lines (the last amount on the line, the largest across lines)
Then the figures are checked against each other: taxable + tax + cess + round off = total.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

GSTIN_RE = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z])\b")
# 1,00,000.00 | 100000.00 | 1,000 | 250 ; never a percentage
AMOUNT_RE = re.compile(r"(?<![\d.,/])-?(?:\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+\.\d{1,2}|\d{1,9})(?![\d/]|\s*%|\.\d{3})")
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
DATE_RES = [
    (re.compile(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b"), "dmy"),
    (re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-/.,]*([A-Za-z]{3,9})[\s\-/.,']*(\d{2,4})\b"), "dMy"),
    (re.compile(r"\b([A-Za-z]{3,9})[\s\-/.]+(\d{1,2})(?:st|nd|rd|th)?,?[\s\-/.]+(\d{4})\b"), "Mdy"),
]
GSTIN_LABEL = re.compile(r"GST\s*[I1l]?\s*N?\s*(?:/\s*U\s*[I1l]\s*N)?\s*(?:N[O0]\.?|NUMBER)?\s*[:\-.]?", re.I)
_B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6", "T": "7"}
_TO_ALPHA = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B", "6": "G", "7": "T", "4": "A"}
GST_RATES = (Decimal("0"), Decimal("0.1"), Decimal("0.25"), Decimal("1"), Decimal("1.5"), Decimal("3"), Decimal("5"),
             Decimal("6"), Decimal("7.5"), Decimal("12"), Decimal("18"), Decimal("28"), Decimal("40"))

BILL_NO_LABEL = re.compile(
    r"(?<!way\s)(?<!way-)(?<!way)(?:tax\s+)?(?:invoice|in[vw]\w{0,2}ice|inv|bill|document|doc|voucher)\s*(?:no|n[ao]|number|num|#)(?![a-z])\.?\s*[:\-#.]*\s*", re.I)
BILL_NO_TOKEN = re.compile(r"([A-Z0-9][A-Z0-9/\-_.]{0,39})", re.I)
INVOICE_LIKE = re.compile(r"\b(?!(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\-/]\d{2,4}\b)([A-Z]{1,8}[/\-][A-Z0-9/\-]*\d[A-Z0-9/\-]*)\b", re.I)
DATE_LABEL = re.compile(r"(?:invoice|inv|bill|document|doc)\.?\s*date|\bdated\b|date\s+of\s+(?:invoice|issue|supply)|\bdate\b", re.I)
DUE_LABEL = re.compile(r"due\s*date|payment\s+due|due\s+on", re.I)
TOTAL_LABEL = re.compile(
    r"grand\s*total|total\s+invoice\s+(?:value|amount)|invoice\s+(?:total|value|amount)|total\s+amount\s+(?:after\s+tax|payable|due)|"
    r"amount\s+payable|net\s+(?:payable|amount)|total\s+payable|balance\s+due|total\s+amount|total\s*(?:rs|inr|₹)?\.?\s*[:\-]?\s*$|^\s*total\b|\btotal\b",
    re.I)
NOT_TOTAL = re.compile(r"sub\s*-?\s*total|total\s+tax|tax\s+total|total\s+(?:cgst|sgst|igst|gst|cess)|taxable|total\s+qty|quantity|"
                       r"in\s+words|total\s+discount|items?\b", re.I)
TAXABLE_LABEL = re.compile(r"taxable\s*(?:value|amount|amt)?|sub\s*-?\s*total|assessable\s+value|total\s+before\s+tax|amount\s+before\s+tax", re.I)
ROUND_LABEL = re.compile(r"round(?:ed|ing)?\s*-?\s*off|rounding", re.I)
DISCOUNT_LABEL = re.compile(r"(?:less\s*:?\s*)?(?:trade\s+|cash\s+|special\s+)?(?:discount|disc\.?)(?!\w)", re.I)
NOT_DISCOUNT = re.compile(r"total\s+discount\s*%|discount\s+(?:allowed\s+)?on\s+payment|after\s+discount", re.I)
TDS_LABEL = re.compile(r"\bT\.?D\.?S\.?\b", re.I)
TCS_LABEL = re.compile(r"\bT\.?C\.?S\.?\b", re.I)
RCM_LABEL = re.compile(r"(?:reverse\s+charge|\bRCM\b)[^\n]{0,40}?[:\-]?\s*\(?\s*(yes|no|y|n)\b", re.I)
TAX_LABELS = {"cgst": re.compile(r"\bC\.?\s?GST\b", re.I), "sgst": re.compile(r"\b(?:S|U)\.?\s?T?GST\b", re.I),
              "igst": re.compile(r"\bI\.?\s?GST\b", re.I), "cess": re.compile(r"\bcess\b", re.I)}
HEADER_WORDS = re.compile(
    r"continued|jurisdiction|computer\s+generated|signatory|tax\s+invoice|^invoice$|original|duplicate|triplicate|for\s+recipient|bill\s+of\s+supply|cash\s+memo|retail\s+invoice|"
    r"gstin|page\s+\d|^bill$|e-?invoice|irn|ack|receipt|quotation|estimate|purchase\s+order|^\W*$", re.I)


@dataclass
class Extracted:
    gstins: list[str] = field(default_factory=list)
    bill_no: str | None = None
    bill_date: str | None = None
    due_date: str | None = None
    supplier_name: str | None = None
    taxable: str | None = None
    cgst: str | None = None
    sgst: str | None = None
    igst: str | None = None
    cess: str | None = None
    round_off: str | None = None
    total: str | None = None
    rate: str | None = None
    inter_state: bool | None = None
    hsn: list[str] = field(default_factory=list)  # HSN / SAC codes on the bill
    checks: list[str] = field(default_factory=list)  # problems found while reading
    found: list[str] = field(default_factory=list)  # fields that were read, not derived
    discount: str | None = None  # a discount on the whole bill, as printed (before tax unless printed after the taxes)
    discount_percent: str | None = None
    discount_after_tax: bool = False
    tds: str | None = None  # TDS printed on the bill (some suppliers show what you should deduct)
    tds_rate: str | None = None
    tcs: str | None = None  # TCS the supplier collected (206C), part of the total
    reverse_charge: bool | None = None  # "Reverse charge: Yes / No" on the bill
    items: list[dict] | None = None  # the item table, one dict per row (see app.bills.items), when it adds up
    items_note: str | None = None  # why the item table wasn't used

    def as_dict(self) -> dict:
        return asdict(self)


def to_dec(s: str | None) -> Decimal | None:
    if s is None:
        return None
    try:
        return Decimal(str(s).replace(",", "").replace("₹", "").strip())
    except (InvalidOperation, ValueError):
        return None


def money(d: Decimal | int) -> str:
    return str(Decimal(d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def amounts_in(line: str) -> list[Decimal]:
    out = []
    for m in AMOUNT_RE.finditer(line):
        v = to_dec(m.group(0))
        if v is not None:
            out.append(v)
    return out


def _mk_date(y: int, m: int, d: int) -> date | None:
    if y < 100:
        y += 2000
    try:
        dd = date(y, m, d)
    except ValueError:
        return None
    return dd if 2000 <= dd.year <= 2100 else None


def find_dates(text: str) -> list[date]:
    found: list[tuple[int, date]] = []
    for rx, kind in DATE_RES:
        for m in rx.finditer(text):
            a, b, c = m.groups()
            d = None
            if kind == "ymd":
                d = _mk_date(int(a), int(b), int(c))
            elif kind == "dmy":
                d = _mk_date(int(c), int(b), int(a))  # Indian bills: day first
            elif kind == "dMy" and b[:3].lower() in MONTHS:
                d = _mk_date(int(c), MONTHS[b[:3].lower()], int(a))
            elif kind == "Mdy" and a[:3].lower() in MONTHS:
                d = _mk_date(int(c), MONTHS[a[:3].lower()], int(b))
            if d:
                found.append((m.start(), d))
    return [d for _, d in sorted(found, key=lambda x: x[0])]


def gstin_ok(g: str) -> bool:
    """Format and check digit (GSTN's mod-36 algorithm)."""
    if not GSTIN_RE.fullmatch(g or ""):
        return False
    total = 0
    for i, ch in enumerate(g[:14]):
        p = _B36.index(ch) * (2 if i % 2 else 1)
        total += p // 36 + p % 36
    return _B36[(36 - total % 36) % 36] == g[14]


def _coerce_gstin(s: str) -> str | None:
    """Repair common OCR slips position by position (digits where digits belong, letters where letters belong),
    accepting the result only when its check digit is right. Q for 9 is tried as well."""
    if len(s) != 15:
        return None
    kinds = "DDAAAAADDDDAXZX"  # D digit, A letter, X either, Z the letter Z
    out = []
    for ch, k in zip(s, kinds):
        if k == "D" and not ch.isdigit():
            ch = _TO_DIGIT.get(ch, ch)
        elif k == "A" and not ch.isalpha():
            ch = _TO_ALPHA.get(ch, ch)
        elif k == "Z" and ch in "2S7":
            ch = "Z"
        out.append(ch)
    g = "".join(out)
    if gstin_ok(g):
        return g
    for i, ch in enumerate(g):  # one more slip: try each look-alike once
        for alt in {"Q": "9", "0": "D", "1": "I", "I": "1", "O": "0", "8": "B", "B": "8", "5": "S", "S": "5", "2": "Z", "Z": "2"}.get(ch, ""):
            h = g[:i] + alt + g[i + 1:]
            if gstin_ok(h):
                return h
    return None


def find_gstins(text: str) -> list[str]:
    """Valid GSTINs in reading order. OCR'd ones are repaired when the check digit confirms the repair."""
    up = (text or "").upper()
    found: list[tuple[int, str]] = []
    for m in re.finditer(r"[0-9A-Z]{2}[0-9A-Z ]{11,16}[0-9A-Z]", up):
        chunk = m.group(0)
        for cand in {chunk.replace(" ", ""), chunk.split(" ")[0]}:
            for k in range(0, max(1, len(cand) - 14)):
                w = cand[k:k + 15]
                g = w if gstin_ok(w) else None
                if g:
                    found.append((m.start() + k, g))
    for m in GSTIN_LABEL.finditer(up):
        tail = re.sub(r"[^0-9A-Z]", "", up[m.end():m.end() + 30])
        for cand in (tail[:15], tail[:16]):
            g = _coerce_gstin(cand[:15]) if len(cand) >= 15 else None
            if not g and len(cand) == 16:  # one extra character crept in
                g = next((h for j in range(16) if (h := _coerce_gstin(cand[:j] + cand[j + 1:]))), None)
            if g:
                found.append((m.end(), g))
                break
    out: list[str] = []
    for _, g in sorted(found):
        if g not in out:
            out.append(g)
    return out


def fix_ocr_digits(text: str) -> str:
    """'5,5OO.OO' -> '5,500.00', '39.000.00' -> '39,000.00', '44,500-60' -> '44,500.60' inside number-like tokens."""
    def fix(m):
        t = m.group(0)
        t = t.translate(str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1"}))
        t = re.sub(r"(\d)\.(\d{3})(?=[.,]\d{2}\b)", r"\1,\2", t)
        t = re.sub(r"(\d{1,3}(?:,\d{2,3})+)-(\d{2})\b", r"\1.\2", t)
        return t
    return re.sub(r"(?<![A-Za-z])\d[\dOolI,.\-]*[\dOo](?![A-Za-z])", fix, text)


_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                     "sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_SCALE = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000, "lac": 100000, "lacs": 100000,
          "crore": 10000000, "crores": 10000000, "million": 1000000}


def words_to_amount(phrase: str) -> Decimal | None:
    """'Fifty Two Thousand Five Hundred Ten Only' -> 52510; 'One Lakh ... and Fifty Paise' -> x.50."""
    words = re.findall(r"[a-z]+", phrase.lower().replace("forty", "forty").replace("fourty", "forty"))
    rupees, paise, cur, total, seen, in_paise = 0, 0, 0, 0, False, False
    for w in words:
        if w in ("paise", "paisa"):
            paise, in_paise = total + cur, False
            total = cur = 0
            continue
        if w in ("and", "rupees", "rupee", "indian", "inr", "rs", "only"):
            if w == "and" and seen and rupees == 0:
                pass
            continue
        if w in _UNITS:
            cur += _UNITS[w]
        elif w in _TENS:
            cur += _TENS[w]
        elif w == "hundred":
            cur = (cur or 1) * 100
        elif w in _SCALE:
            total += (cur or 1) * _SCALE[w]
            cur = 0
        else:
            if seen:
                break
            continue
        seen = True
    if not seen:
        return None
    rupees = total + cur if not paise else rupees
    if paise:  # "X rupees and Y paise": the part before was rupees
        return None
    return Decimal(rupees)


def amount_in_words(lines: list[str]) -> Decimal | None:
    for i, line in enumerate(lines):
        if re.search(r"in\s+words|rupees\s+[a-z]", line, re.I) and not re.search(r"tax\s+amount|tax\s*\(in", line, re.I):
            seg = line + " " + (lines[i + 1] if i + 1 < len(lines) and not re.search(r"\d", lines[i + 1]) else "")
            seg = re.split(r"(?i)in\s+words\s*\)?\s*:?", seg)[-1]
            paise = re.search(r"(?i)\band\s+([a-z ]+?)\s+paise", seg)
            rup = words_to_amount(re.split(r"(?i)\band\s+[a-z ]+?\s+paise", seg)[0])
            if rup:
                p = words_to_amount(paise.group(1)) if paise else None
                return rup + (p or Decimal(0)) / 100
    return None


def hsn_summary(lines: list[str]) -> tuple[Decimal, Decimal, Decimal] | None:
    """Tally-style tax summary rows: 'taxable  9%  cgst  9%  sgst  [total tax]' or 'taxable 18% igst'.
    Returns (taxable, cgst+sgst, igst) summed over the rows."""
    taxable = intra = inter = Decimal(0)
    rows = 0
    for line in lines:
        if re.search(r"\btotal\b", line, re.I):
            continue
        parts = re.split(r"(\d{1,2}(?:\.\d+)?)\s*%", line)
        if len(parts) < 3:
            continue
        before = amounts_in(parts[0])
        rates = [Decimal(parts[k]) for k in range(1, len(parts), 2)]
        after = [amounts_in(parts[k + 1]) for k in range(1, len(parts), 2)]
        if not before or not all(after) or any(nearest_rate(r) is None for r in rates):
            continue
        t = before[-1]
        taxes = [a[0] for a in after]
        if len(rates) >= 2 and rates[0] == rates[1] and abs(taxes[0] - t * rates[0] / 100) <= 1 and abs(taxes[1] - taxes[0]) <= Decimal("0.01"):
            taxable += t
            intra += taxes[0] + taxes[1]
            rows += 1
        elif len(rates) == 1 and abs(taxes[0] - t * rates[0] / 100) <= 1:
            taxable += t
            inter += taxes[0]
            rows += 1
    return (taxable, intra, inter) if rows else None


def nearest_rate(r: Decimal) -> Decimal | None:
    best = min(GST_RATES, key=lambda g: abs(g - r))
    return best if abs(best - r) <= Decimal("0.3") else None


def _after_label(lines: list[str], i: int, m: re.Match) -> list[str]:
    """Text after a label on its line; then the next line under the label's column (Tally-style header boxes);
    then the whole next line."""
    rest = re.split(r"\s{3,}", lines[i][m.end():].strip(" :.-#|"), maxsplit=1)[0]
    nxt = lines[i + 1] if i + 1 < len(lines) else ""
    below = nxt[max(0, m.start() - 2):m.start() + 45].strip()
    return [rest, below, nxt]


def _labelled_amount(lines: list[str], label: re.Pattern, exclude: re.Pattern | None = None) -> Decimal | None:
    best = None
    for i, line in enumerate(lines):
        m = label.search(line)
        if not m or (exclude and exclude.search(line)):
            continue
        vals = amounts_in(line[m.end():])
        if not vals and i + 1 < len(lines):
            nxt = lines[i + 1]
            vals = amounts_in(nxt) if len(nxt.split()) <= 3 else []
        if vals:
            v = abs(vals[-1])
            best = v if best is None or v > best else best
    return best


def _tax_amount(lines: list[str], key: str) -> Decimal | None:
    rx = TAX_LABELS[key]
    others = [r for k, r in TAX_LABELS.items() if k != key and k != "cess"]
    best = None
    for line in lines:
        m = rx.search(line)
        if not m or any(o.search(line) for o in others) or TAXABLE_LABEL.search(line) and key != "cess":
            continue
        vals = [v for v in amounts_in(line[m.end():]) if v > 0]
        if vals:
            v = vals[-1]
            best = v if best is None or v > best else best
    return best


def _bill_no(lines: list[str]) -> str | None:
    for i, line in enumerate(lines):
        for m in BILL_NO_LABEL.finditer(line):
            chunks = _after_label(lines, i, m)
            for j, chunk in enumerate(chunks):
                chunk = chunk.strip(" :|")
                if j == 2:  # whole next line: only an invoice-looking token counts
                    t = INVOICE_LIKE.search(chunk)
                    if t and not find_dates(t.group(1)):
                        return t.group(1).strip(".-/")
                    continue
                if j == 1:  # under the label: an invoice-looking token, or the cell holds a single token
                    t = INVOICE_LIKE.search(chunk)
                    if t and not find_dates(t.group(1)):
                        return t.group(1).strip(".-/")
                    if " " in chunk.split("   ")[0].strip():
                        continue
                t = BILL_NO_TOKEN.match(chunk)
                if not t:
                    continue
                tok = t.group(1).strip(".-/")
                if not tok or tok.lower() in ("date", "dated", "no", "number", "dt") or not re.search(r"\d", tok):
                    continue
                if find_dates(tok) and len(tok) <= 10:
                    continue
                return tok
    return None


def _labelled_date(lines: list[str], label: re.Pattern, skip: re.Pattern | None = None) -> date | None:
    for i, line in enumerate(lines):
        for m in label.finditer(line):
            if skip and skip.search(line[max(0, m.start() - 12):m.end()]):
                continue
            for chunk in _after_label(lines, i, m):
                ds = find_dates(chunk)
                if ds:
                    return ds[0]
    return None


COMPANY = re.compile(r"\b(?:PVT|PRIVATE|LTD|LIMITED|LLP|SOLUTIONS?|SERVICES|SYSTEMS|TRADERS|TRADING|ENTERPRISES?|INDUSTRIES|"
                     r"ELECTRICALS?|AGENCIES|ASSOCIATES|STORES?|MART|TECHNOLOGIES|& CO|AND CO|CORPORATION|HOTEL|RESTAURANT)\b", re.I)
ADDRESS = re.compile(r"\b(?:road|rd|cross|floor|street|nagar|block|layout|main|tower|building|near|opp|plot|sector|phase|stage|"
                     r"email|e-mail|web|www|ph|phone|mobile|tel|pin|state|code|bangalore|bengaluru|mumbai|delhi|chennai)\b|@|\d{6}", re.I)


def _clean_name(t: str) -> str:
    t = re.sub(r"\s{2,}.*$", "", t.strip(" |:/\\"))  # first column only
    t = re.sub(r"\(\s*F\.?Y\.?.*$", "", t, flags=re.I)  # "(FY 2026-27)" after Tally company names
    t = re.split(r"\s(?:in[vw]\w{0,2}ice|dated|e-?way|gstin|ack|irn)\b", t, maxsplit=1, flags=re.I)[0]  # OCR runs columns together
    return t.strip(" ,.-|")[:120]


LABEL_ONLY = re.compile(r"^\W*(?:(?:billing|shipping|delivery|registered|office)\s+address|address|bill(?:ed)?\s+to|ship(?:ped)?\s+to|"
                        r"sold\s+to|buyer|customer|details?)\b", re.I)


def _cut_names(t: str, names: list[str]) -> str:
    """Two-column invoices print the seller and the buyer side by side: cut a known company's name off the seller's."""
    for n in names:
        if n and len(n) >= 6:
            i = t.lower().find(n.lower())
            if i > 0:
                t = t[:i]
    return t.strip(" ,.-|")


def _supplier_name(lines: list[str], buyer_words: set[str] = frozenset(), names: list[str] | None = None) -> str | None:
    names = names or []

    def is_buyer(t):
        w = set(re.findall(r"[a-z]{4,}", t.lower()))
        return bool(buyer_words) and len(w & buyer_words) >= 2

    for i, line in enumerate(lines[:40]):  # "Sold By:" / "Supplier:" / "From:" then the name
        m = re.search(r"(?:sold\s+by|supplier|seller|from)\s*:\s*(.*)$", line, re.I)
        if m:
            first = _clean_name(m.group(1))
            if re.search(r"sold\s+to|bill(?:ed)?\s+to|buyer|ship(?:ped)?\s+to|customer", first, re.I) or LABEL_ONLY.match(first):
                first = ""  # "Sold By : Billing Address :" - the labels of two columns, the names are on the next line
            cand = first or (_cut_names(_clean_name(lines[i + 1]), names) if i + 1 < len(lines) else "")
            if len(re.sub(r"[^A-Za-z]", "", cand)) >= 3 and not is_buyer(cand):
                return cand
    for line in lines:  # "For ACME TRADERS" above the signature
        m = re.search(r"(?:^|\s{2,})for,?\s+(?:m/s\.?\s*)?([A-Za-z0-9&.,'()\- ]{3,80}?)\s*:?\s*$", line, re.I)
        if m and not re.search(r"recipient|supply|transporter|office use|customer|buyer|warranty|any queries|damage", m.group(1), re.I) \
                and not is_buyer(m.group(1)) and (COMPANY.search(m.group(1)) or re.match(r"^\s*for\b", line, re.I)):
            return m.group(1).strip(" .,")
    tops = [_clean_name(l) for l in lines[:25]]
    ok = [t for t in tops if len(re.sub(r"[^A-Za-z]", "", t)) >= 4 and not HEADER_WORDS.search(t) and not GSTIN_RE.search(t)
          and not re.match(r"^\W*\d", t) and not ADDRESS.search(t) and not is_buyer(t) and not re.search(r"[a-f0-9]{12}", t)]
    return next((t for t in ok if COMPANY.search(t)), ok[0] if ok else None)


def extract(text: str, buyer_names: list[str] | None = None, company_names: list[str] | None = None,
            purchase: bool = False) -> Extracted:
    """buyer_names: this company's names. company_names: every company of the firm, cut off a seller's name printed beside them.
    purchase: a bill from a supplier: also read the discount, TDS, TCS and reverse charge (sales invoices read as before)."""
    ex = Extracted()
    ex.gstins = find_gstins(text)
    text = fix_ocr_digits(text or "")
    lines = [l.rstrip() for l in text.splitlines() if l.strip()]
    from app.bills.hsn import find_codes

    ex.hsn = find_codes(lines)

    ex.bill_no = _bill_no(lines)
    d = _labelled_date(lines, DATE_LABEL, skip=DUE_LABEL)
    if d is None:
        ds = find_dates(text or "")
        d = ds[0] if ds else None
    else:
        ex.found.append("bill_date")
    ex.bill_date = d.isoformat() if d else None
    due = _labelled_date(lines, DUE_LABEL)
    ex.due_date = due.isoformat() if due else None
    if ex.bill_no:
        ex.found.append("bill_no")
    stop = {"private", "limited", "india", "business", "services", "solutions", "trading", "company"}
    buyer_words = {w for n in buyer_names or [] for w in re.findall(r"[a-z]{4,}", n.lower())} - stop
    ex.supplier_name = _supplier_name(lines, buyer_words, [*(buyer_names or []), *(company_names or [])])

    total = _labelled_amount(lines, TOTAL_LABEL, NOT_TOTAL)
    taxable = _labelled_amount(lines, TAXABLE_LABEL, re.compile(r"\b(?:c|s|i|u)\.?\s?gst\b", re.I))
    taxes = {k: _tax_amount(lines, k) for k in TAX_LABELS}
    round_off = None
    for line in lines:
        m = ROUND_LABEL.search(line)
        if m:
            vals = amounts_in(line[m.end():])
            if vals:
                v = vals[-1]
                neg = re.search(r"\(-\)|-\s*\d|less", line[m.end():], re.I)
                round_off = -abs(v) if neg else v
    disc, disc_pct, disc_after = _discount(lines) if purchase else (None, None, False)
    tds_amt, tds_rate = _rate_and_amount(lines, TDS_LABEL) if purchase else (None, None)
    tcs_amt, _ = _rate_and_amount(lines, TCS_LABEL) if purchase else (None, None)
    rcm = RCM_LABEL.search(text) if purchase else None
    ex.reverse_charge = rcm.group(1).lower().startswith("y") if rcm else None
    if total is None:  # no label: the largest amount on the bill
        every = [v for l in lines for v in amounts_in(l) if v < Decimal("100000000")]
        total = max(every) if every else None
        if total is not None:
            ex.checks.append("Total not labelled on the bill; the largest amount was taken")
    else:
        ex.found.append("total")
    if taxable is not None and total is not None and taxable > total:
        taxable = None
    if taxable is None and not any(taxes.values()):
        for line in lines:
            if re.match(r"^\W*(?:grand\s+)?total\b", line.strip(), re.I) or re.search(r"\btotal\s*[:\-]?\s*\d", line, re.I):
                vals = [v for v in amounts_in(line) if v > 0]
                if len(vals) >= 3 and total is not None and vals[-1] == total and abs(sum(vals[:-1]) - total) <= Decimal("1"):
                    taxable = vals[0]
                    rest = sum(vals[1:-1])
                    key = "igst" if re.search(r"\bIGST\b", text, re.I) and not re.search(r"\bCGST\b", text, re.I) else None
                    if key:
                        taxes["igst"] = rest
                    else:
                        taxes["cgst"] = taxes["sgst"] = rest / 2
                    ex.found.append("taxable")
                    break
    for k in ("cgst", "sgst", "igst", "cess"):
        if taxes[k] is not None and total is not None and taxes[k] >= total:
            taxes[k] = None
    words = amount_in_words(lines)
    cg, sg, ig, ce = (taxes[k] or Decimal(0) for k in ("cgst", "sgst", "igst", "cess"))
    hs = hsn_summary(lines)
    if hs:
        h_taxable, h_intra, h_inter = hs
        if taxable is None or (total is not None and abs(total - (taxable + cg + sg + ig + ce)) > 1) or \
                (words is not None and abs(words - (h_taxable + h_intra + h_inter + ce)) <= 1):
            taxable, cg, sg, ig = h_taxable, h_intra / 2, h_intra / 2, h_inter
            if "taxable" not in ex.found:
                ex.found.append("taxable")
    if words is not None and (total is None or "total" not in ex.found or
                              (taxable is not None and abs(words - (taxable + cg + sg + ig + ce)) <= 1 and words != total)):
        total = words
        ex.checks = [c for c in ex.checks if "largest amount" not in c]
        if "total" not in ex.found:
            ex.found.append("total")
    if cg and sg and cg != sg:  # one of them was misread; trust the pair only when equal
        ex.checks.append("CGST and SGST differ on the bill; check them")
    tax = cg + sg + ig
    ro = round_off or Decimal(0)
    extra = (tcs_amt or Decimal(0)) - (disc if disc and disc_after else Decimal(0))  # TCS is added after tax, as is a discount after tax
    pre = disc if disc and not disc_after else Decimal(0)  # a discount before tax: the lines are kept at their amount before it
    if pre and taxable is not None and total is not None:
        rest = tax + ce + ro + extra
        if abs(total - (taxable - pre + rest)) <= 1:
            pass  # the taxable read is the sub total before the discount
        elif abs(total - (taxable + rest)) <= 1:
            taxable += pre  # the taxable read is already after the discount
        else:
            pre = Decimal(0)  # can't tell how the discount fits: leave it to the reviewer
            ex.checks.append(f"A discount of {money(disc)} is printed, but it doesn't fit the totals; check it")
    extra -= pre
    if ex.reverse_charge and tax and total is not None and taxable is not None and abs(total - (taxable + ce + ro + extra)) <= 1:
        tax_payable = Decimal(0)  # reverse charge: the GST is printed but not charged to you
    else:
        tax_payable = tax
    if taxable is None and total is not None:
        taxable = total - tax_payable - ce - ro - extra
    elif taxable is not None:
        ex.found.append("taxable")
    if total is not None and taxable is not None:
        diff = total - (taxable + tax_payable + ce + ro + extra)
        if abs(diff) > Decimal("1.00"):
            if not tax:  # tax not read: derive it from the difference
                tax = total - taxable - ce - ro - extra
                ex.checks.append("Tax amount not found on the bill; worked out as total minus taxable value")
            else:
                ex.checks.append(f"Amounts don't add up: taxable + tax + cess is {money(taxable + tax_payable + ce + ro + extra)} but total is {money(total)}")
        elif round_off is None and diff:
            ro = diff
    ex.inter_state = True if ig else False if (cg or sg) else None
    no_tax_on_bill = not tax and not re.search(r"bill\s+of\s+supply|exempt|nil\s*rated|composition|not\s+registered|unregistered", text, re.I)
    if no_tax_on_bill and "taxable" not in ex.found:
        ex.checks.append("No GST amounts found on the bill; enter the rate (0 if no GST was charged)")
    elif taxable and taxable > 0 and tax >= 0:
        r = nearest_rate(tax / (taxable - pre) * 100) if taxable - pre > 0 else None
        if r is None:
            ex.checks.append("Tax is not one GST rate on the taxable value; the bill may have several rates")
        ex.rate = str(r.normalize()) if r is not None else None
        if r is not None and r == 0 and tax == 0:
            ex.rate = "0"
    from app.bills.items import find_items

    items, note = find_items(lines, taxable, total, ex.rate, ex.hsn)
    if items:
        line_tax = sum((Decimal(x["taxable"]) * Decimal(x["rate"] or 0) / 100 for x in items), Decimal(0))
        if pre and taxable:
            line_tax = line_tax * (taxable - pre) / taxable  # the bill's discount before tax lowers each line's GST
        if tax and abs(line_tax - tax) > Decimal("1") + Decimal("0.5") * len(items):
            items, note = None, (f"The item lines' GST comes to {money(line_tax)}, the bill shows {money(tax)}; "
                                 "one line per GST rate is used instead")
        elif tax or line_tax == 0:
            ex.checks = [c for c in ex.checks if "several rates" not in c]
    ex.items, ex.items_note = items, note
    ex.taxable = money(taxable) if taxable is not None else None
    ex.total = money(total) if total is not None else None
    ex.cgst, ex.sgst, ex.igst = (money(v) if v else None for v in (cg, sg, ig))
    ex.cess = money(ce) if ce else None
    ex.round_off = money(ro) if ro else None
    ex.discount = money(disc) if disc else None
    ex.discount_percent = str(disc_pct.normalize()) if disc and disc_pct else None
    ex.discount_after_tax = bool(disc and disc_after)
    ex.tds = money(tds_amt) if tds_amt else None
    ex.tds_rate = str(tds_rate.normalize()) if tds_amt and tds_rate else None
    ex.tcs = money(tcs_amt) if tcs_amt else None
    return ex


def _rate_and_amount(lines: list[str], label: re.Pattern) -> tuple[Decimal | None, Decimal | None]:
    """'TDS @ 2% : 1,000.00' or 'Less: TDS u/s 194C (2%) 1000' -> (1000, 2). The last labelled line wins."""
    amt = rate = None
    for line in lines:
        m = label.search(line)
        if not m or re.search(r"tds\s+(?:not|nil)|tan\b|no\s+tds", line, re.I):
            continue
        rest = line[m.end():]
        rest = re.sub(r"(?:u/?s|section|sec\.?)\s*\d{3}[A-Z]{0,3}(?:\(\d\))?", " ", rest, flags=re.I)  # 194C, 206C(1H)
        pm = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", rest)
        vals = [v for v in amounts_in(re.sub(r"\d{1,2}(?:\.\d+)?\s*%", " ", rest)) if v > 0]
        if vals:
            amt, rate = vals[-1], Decimal(pm.group(1)) if pm else None
    return amt, rate


def _discount(lines: list[str]) -> tuple[Decimal | None, Decimal | None, bool]:
    """(amount, % if printed, after tax?) of a discount on the whole bill. A discount column in the item table is not this:
    only a line that is mostly the label and one amount counts. After tax = it comes below the CGST/SGST/IGST lines."""
    found, pct, at = None, None, -1
    for i, line in enumerate(lines):
        m = DISCOUNT_LABEL.search(line)
        if not m or NOT_DISCOUNT.search(line):
            continue
        rest = line[m.end():]
        pm = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", rest)
        vals = [abs(v) for v in amounts_in(re.sub(r"\d{1,2}(?:\.\d+)?\s*%", " ", rest))]
        words = re.sub(r"[\d.,%₹()\-:@/]+", " ", line).split()
        if len(vals) == 1 and vals[0] > 0 and len(words) <= 6:
            found, pct, at = vals[0], Decimal(pm.group(1)) if pm else None, i
    if found is None:
        return None, None, False
    tax_rows = [i for i, l in enumerate(lines) if any(rx.search(l) for k, rx in TAX_LABELS.items() if k != "cess") and amounts_in(l)]
    after = bool(tax_rows) and at > max(tax_rows)
    return found, pct, after


def quality(ex: Extracted, method: str) -> str:
    if method == "none" or not ex.total:
        return "unread"
    need = {"bill_no", "bill_date", "total"}
    if need <= set(ex.found) and ex.gstins and ex.rate is not None and not any("add up" in c for c in ex.checks):
        return "good"
    return "partial"
