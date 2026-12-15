"""Read marketplace (e-commerce operator) reports through a column mapping, never through column names in code.

A format is a list of parts. A part reads one table (a CSV, or one sheet of a workbook) and says, for each field
of the common schema, which column(s) hold it:

    {"sheet": "Sales Report",                       # optional; a CSV has one table
     "fields": {"doc_no": "Buyer Invoice ID",        # a text field: the first column that has a value
                "taxable": ["Taxable Value"],        # an amount field: the columns are added up
                ...},
     "doc_type": {"column": "Event Type", "map": {"sale": "invoice", "return": "credit_note"}, "default": "skip"},
     "sign": -1}                                     # amounts in this part are the other way round

Columns are matched by name, case and spacing ignored; a mapped name also matches a header that starts with it
(Flipkart's "Bank Settlement Value (Rs.) = SUM(J:R)"). When a marketplace renames a column the read stops and
names the column, and the mapping is changed once on screen.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl

from app.export.zoho_bills import STATES


class EcoError(Exception):
    """The file can't be read with this mapping. missing: the mapped columns not found, per part."""

    def __init__(self, msg: str, missing: dict | None = None):
        super().__init__(msg)
        self.missing = missing or {}


# ---- values ------------------------------------------------------------------------------------
NULLS = {"", "na", "n/a", "null", "none", "-", "nan", "not available", "\"\""}


def clean(v: Any) -> str | None:
    """Quotes, stray backslashes and 'NA' / 'null' placeholders removed (Flipkart and Myntra quote their text cells)."""
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    s = str(v).replace("\\", "").strip()
    while len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1].strip()
    s = s.lstrip("'").strip()
    s = re.sub(r"\s+", " ", s)
    return None if s.lower() in NULLS else s


def num(v: Any) -> Decimal:
    if v is None:
        return Decimal(0)
    if isinstance(v, bool):
        return Decimal(0)
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    s = clean(v)
    if not s:
        return Decimal(0)
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"(?i)(rs\.?|inr|₹|,|\s|\(|\))", "", s)
    try:
        d = Decimal(s)
    except InvalidOperation:
        return Decimal(0)
    return -d if neg else d


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def day(v: Any) -> date | None:
    """2026-04-16T10:54:27+05:30, 2026-04-22 00:00:00.0, 16-04-2026 12:46, 02/04/2026, 31 Mar 2026 9:05 pm UTC, 1 Sept 2026."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 20000 < v < 80000:
        return date(1899, 12, 30) + timedelta(days=int(v))
    s = clean(v)
    if not s:
        return None
    try:
        if m := re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})\b", s):
            y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
            return date(y, int(m[2]), int(m[1]))
        if m := re.match(r"^(\d{1,2})[\s-]+([A-Za-z]{3,9})[\s,-]+(\d{4}|\d{2})\b", s):
            mon = MONTHS.get(m[2][:3].lower())
            if mon:
                y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
                return date(y, mon, int(m[1]))
        if m := re.match(r"^([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})", s):
            mon = MONTHS.get(m[1][:3].lower())
            if mon:
                return date(int(m[3]), mon, int(m[2]))
    except ValueError:
        return None
    return None


_ABBR = {"TG": "36", "TS": "36", "AP": "37", "AD": "37", "CT": "22", "CG": "22", "OD": "21", "OR": "21", "UT": "05", "UK": "05", "UA": "05", "JK": "01",
         "LA": "38", "LD": "31", "DD": "26", "DN": "26", "PY": "34", "PO": "34", "AN": "35", "CH": "04", "GJ": "24"}
_NAMES = {
    "jammu and kashmir": "01", "jammu & kashmir": "01", "himachal pradesh": "02", "punjab": "03", "chandigarh": "04",
    "uttarakhand": "05", "uttaranchal": "05", "haryana": "06", "delhi": "07", "new delhi": "07", "nct of delhi": "07", "rajasthan": "08",
    "uttar pradesh": "09", "bihar": "10", "sikkim": "11", "arunachal pradesh": "12", "nagaland": "13", "manipur": "14", "mizoram": "15",
    "tripura": "16", "meghalaya": "17", "assam": "18", "west bengal": "19", "jharkhand": "20", "odisha": "21", "orissa": "21",
    "chhattisgarh": "22", "chattisgarh": "22", "madhya pradesh": "23", "gujarat": "24", "daman and diu": "26", "daman & diu": "26",
    "dadra and nagar haveli": "26", "dadra and nagar haveli and daman and diu": "26", "dadra & nagar haveli": "26",
    "maharashtra": "27", "karnataka": "29", "goa": "30", "lakshadweep": "31", "kerala": "32", "tamil nadu": "33",
    "puducherry": "34", "pondicherry": "34", "andaman and nicobar islands": "35", "andaman & nicobar islands": "35",
    "andaman and nicobar": "35", "telangana": "36", "andhra pradesh": "37", "ladakh": "38", "other territory": "97",
}


def state_code(v: Any) -> str | None:
    """'KARNATAKA', 'West Bengal', 'KA', 'IN-KA', '29', '29-Karnataka' -> '29'."""
    s = clean(v)
    if not s:
        return None
    if m := re.match(r"^(\d{1,2})\b", s):
        c = m[1].zfill(2)
        return c if c in STATES else None
    t = s.upper()
    if t.startswith("IN-"):
        t = t[3:]
    if len(t) == 2:
        if t in _ABBR:
            return _ABBR[t]
        hit = [k for k, v in STATES.items() if v == t]
        return hit[0] if hit else None
    return _NAMES.get(re.sub(r"\s+", " ", s.lower().replace(".", "")).strip())


def gstin_of(v: Any) -> str | None:
    s = (clean(v) or "").upper().replace(" ", "")
    return s if re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]", s) else None


# ---- tables -----------------------------------------------------------------------------------
def hkey(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "").replace("\n", " ")).strip().lower()


def read_tables(path: Path) -> list[tuple[str | None, list[list[Any]]]]:
    """(sheet title, rows); a CSV is one table with no title. Every cell as read; blank rows dropped."""
    suf = path.suffix.lower()
    if suf in (".xlsx", ".xlsm"):
        # not read-only: some marketplace workbooks declare a wrong sheet size and read-only mode sees one row
        wb = openpyxl.load_workbook(path, data_only=True)
        try:
            out = []
            for ws in wb.worksheets:
                if ws.sheet_state != "visible":
                    continue
                rows = [list(r) for r in ws.iter_rows(values_only=True) if any(c not in (None, "") for c in r)]
                out.append((ws.title, rows))
            return out
        finally:
            wb.close()
    if suf in (".csv", ".txt", ".tsv"):
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        sample = text[:4096]
        delim = "\t" if suf == ".tsv" or sample.count("\t") > sample.count(",") else ","
        rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
        return [(None, rows)]
    raise EcoError(f"{path.name}: upload the report as Excel (.xlsx) or CSV")


@dataclass
class Table:
    title: str | None
    header: list[str]
    rows: list[list[Any]]
    header_row: int  # 1-based row number of the header in the sheet (blank rows dropped)

    def col(self, name: str) -> int | None:
        k = hkey(name)
        keys = [hkey(h) for h in self.header]
        if k in keys:
            return keys.index(k)
        starts = [i for i, h in enumerate(keys) if h.startswith(k)]
        return starts[0] if len(starts) == 1 else None


def _names(spec) -> list[str]:
    if spec is None:
        return []
    return [spec] if isinstance(spec, str) else [s for s in spec if s]


def part_columns(part: dict) -> list[str]:
    names = []
    for spec in (part.get("fields") or {}).values():
        names += _names(spec)
    for spec in (part.get("cn_fields") or {}).values():
        names += _names(spec)
    dt = part.get("doc_type") or {}
    if dt.get("column"):
        names.append(dt["column"])
    return names


def required_columns(part: dict) -> list[str]:
    req = [f for f in part.get("required") or []]
    out = []
    for f in req:
        out += _names((part.get("fields") or {}).get(f))
    dt = part.get("doc_type") or {}
    if dt.get("column"):
        out.append(dt["column"])
    return out


def sheet_matches(title: str | None, want: str | None) -> bool:
    if not want:
        return True
    if title is None:
        return False
    a, b = re.sub(r"[^a-z0-9]", "", title.lower()), re.sub(r"[^a-z0-9]", "", want.lower())
    return a == b or a.startswith(b)


def find_table(tables: list[tuple[str | None, list[list[Any]]]], part: dict) -> tuple[Table | None, list[str]]:
    """The table for this part and the mapped columns it lacks. The header is the row (in the first 30) with the
    most mapped columns; it must hold every required one."""
    names = part_columns(part)
    req = required_columns(part)
    best: tuple[int, Table, list[str]] | None = None
    for title, rows in tables:
        if not sheet_matches(title, part.get("sheet")):
            continue
        for i, r in enumerate(rows[:30]):
            t = Table(title, [clean(c) or "" for c in r], [], i + 1)
            have = sum(1 for n in names if t.col(n) is not None)
            if not have:
                continue
            missing_req = [n for n in req if t.col(n) is None]
            score = have - 100 * len(missing_req)
            if best is None or score > best[0]:
                t.rows = rows[i + 1:]
                best = (score, t, missing_req)
    if best is None:
        return None, req or names
    _, t, missing_req = best
    if missing_req:
        return None, missing_req
    return t, []


# ---- a row through a part ----------------------------------------------------------------------
TEXT_FIELDS = {"warehouse", "doc_no", "doc_date", "original_no", "order_id", "item_id", "customer_name", "buyer_gstin", "state", "hsn",
               "eco_gstin", "seller_gstin", "sku", "item_name", "payout_ref", "payout_date", "line_type", "group", "note"}


@dataclass
class Row:
    part: int
    sheet: str | None
    row_no: int
    values: dict = field(default_factory=dict)
    doc_type: str = "invoice"
    file: str | None = None  # the uploaded file the row came from


def _shape(cells: list, width: int) -> tuple:
    out = []
    for i in range(width):
        c = clean(cells[i]) if i < len(cells) else None
        if not c:
            out.append("")
        else:
            try:
                Decimal(str(c).replace(",", ""))
                out.append("n")
            except (ArithmeticError, ValueError):
                out.append("t")
    return tuple(out)


def realign(table: Table) -> list[list[Any]]:
    """Rows with a value past the last named column have a cell too many (Myntra's sheets sometimes carry an unheaded
    Seller ID in some rows): the extra cell is dropped where the row then looks like the other rows. One that fits
    no way is left out rather than read into the wrong columns."""
    width = max((i + 1 for i, h in enumerate(table.header) if h and hkey(h) not in ("", "none")), default=0)
    def long(r):
        return any(clean(c) for c in r[width:])
    normal = [r for r in table.rows if not long(r)]
    if len(normal) == len(table.rows) or not width:
        return table.rows
    common = Counter(_shape(r, width) for r in normal if any(clean(c) for c in r)).most_common(1)
    if not common:
        return table.rows
    want = common[0][0]
    out = []
    for r in table.rows:
        if not long(r):
            out.append(r)
            continue
        for k in range(1, len(r)):
            cand = list(r[:k]) + list(r[k + 1:])
            if not long(cand) and _shape(cand, width) == want:
                key = [clean(c) for c in cand[:width]]
                if not any([clean(c) for c in x[:width]] == key for x in normal):  # the same line shown twice
                    out.append(cand)
                break
    return out


def rows_of(table: Table, part: dict, index: int) -> list[Row]:
    fields = part.get("fields") or {}
    cn_fields = part.get("cn_fields") or {}
    sign = Decimal(str(part.get("sign", 1)))
    signs = {f: Decimal(str(s)) for f, s in (part.get("signs") or {}).items()}
    cols = {f: [c for c in (table.col(n) for n in _names(spec)) if c is not None] for f, spec in fields.items()}
    cn_cols = {f: [c for c in (table.col(n) for n in _names(spec)) if c is not None] for f, spec in cn_fields.items()}
    dt = part.get("doc_type") or {}
    dt_col = table.col(dt["column"]) if dt.get("column") else None
    dt_map = {hkey(k): v for k, v in (dt.get("map") or {}).items()}
    out = []
    for k, r in enumerate(realign(table)):
        def get(c):
            return r[c] if c < len(r) else None

        kind = dt.get("fixed") or "invoice"
        raw_type = None
        if dt_col is not None:
            raw_type = clean(get(dt_col)) or ""
            # a type nobody has named yet is never guessed: it is left out and reported (see build_docs)
            kind = dt_map.get(hkey(raw_type), dt.get("default", "unknown"))
        if kind == "skip":  # not invoiced (cancelled, never shipped, returned to origin before delivery): counted only
            oc = next((c for c in cols.get("order_id") or [] if clean(get(c))), None)
            out.append(Row(index, table.title, table.header_row + 1 + k,
                           {"_type": str(raw_type or "(blank)"), "order_id": clean(get(oc)) if oc is not None else None}, "skip"))
            continue
        use = {**cols, **{f: c for f, c in cn_cols.items() if c}} if kind == "credit_note" and cn_cols else cols
        vals: dict[str, Any] = {}
        for f, cs in use.items():
            if f in TEXT_FIELDS:
                vals[f] = next((clean(get(c)) for c in cs if clean(get(c))), None)
            else:
                vals[f] = sum((num(get(c)) for c in cs), Decimal(0)) * sign * signs.get(f, Decimal(1))
        if all(v in (None, Decimal(0)) for v in vals.values()):
            continue  # a totals or spacer row
        if any(not vals.get(f) for f in part.get("need") or []):
            continue  # e.g. a settlement row with no payout in this part (Myntra's prepaid half of a COD order)
        if clean(get(0)) and str(clean(get(0))).lower().startswith(("total", "grand total")) and not vals.get("doc_no"):
            continue
        if kind == "unknown":
            vals["_type"] = str(raw_type or "(blank)")
        out.append(Row(index, table.title, table.header_row + 1 + k, vals, kind))
    return out


def prepared(files: list, part: dict) -> list:
    """The files as the part reads them: a part with "prepare" first turns the report into a plain table (Shopify)."""
    if part.get("prepare") == "web_payments":
        from app.sales.web_payments import looks_like, transactions_table as orders_table
    elif part.get("prepare") == "shopify_orders":
        from app.sales.eco_shopify import looks_like, orders_table
    else:
        return files

    out = []
    for f in files:
        tabs = []
        for title, rows in f:
            hi = next((i for i, r in enumerate(rows[:30]) if looks_like(r)), None)
            tabs.append((title, orders_table(rows[hi:])) if hi is not None else (title, rows))
        out.append(tabs)
    return out


def read_format(paths: list[Path], fmt: dict) -> tuple[list[Row], dict]:
    """Every part of the format over every file. A part marked optional may be absent (Flipkart's Cash Back sheet).
    Raises EcoError naming the columns a required part lacks."""
    # each file is read on its own: two months' reports (or a settlement's electronic and COD files) are two tables
    # of the same part, and all of them count
    files = [read_tables(p) for p in paths]
    tables = [t for f in files for t in f]
    rows: list[Row] = []
    missing: dict[str, list[str]] = {}
    used = 0
    for i, part in enumerate(fmt.get("parts") or []):
        found, miss = [], []
        for f, path in zip(prepared(files, part), paths):
            t, m = find_table(f, part)
            if t is None:
                miss = miss or m
            else:
                found.append((t, Path(path).name))
        if not found:
            if not part.get("optional"):
                missing[part.get("label") or part.get("sheet") or f"part {i + 1}"] = miss
            continue
        used += 1
        for t, name in found:
            for r in rows_of(t, part, i):
                r.file = name
                rows.append(r)
    if missing:
        what = "; ".join(f"{k}: {', '.join(v) or 'the header row'}" for k, v in missing.items())
        raise EcoError(f"These columns weren't found in the file ({what}). The report's format may have changed: "
                       "map the columns again.", missing)
    if not used:
        raise EcoError("Nothing in the file matches this format")
    return rows, {"tables": [t for t, _ in tables]}


def columns_of(paths: list[Path]) -> list[dict]:
    """Each table's likely header (the row in the first 30 with the most text cells), for the mapping screen."""
    out = []
    for p in paths:
        for title, rows in read_tables(p):
            best, idx = [], 0
            for i, r in enumerate(rows[:30]):
                cells = [clean(c) for c in r]
                texts = [c for c in cells if c and not re.fullmatch(r"[-\d.,]+", c)]
                if len(texts) > len([c for c in best if c]):
                    best, idx = cells, i
            out.append({"file": p.name, "sheet": title, "header_row": idx + 1, "columns": [c for c in best if c]})
    return out
