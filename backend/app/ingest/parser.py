"""Turn an uploaded CSV/XLSX into rows of the common schema, driven by a source profile.

Common schema: date, amount, reference, description, counterparty, mode
(+ balance and status for Zoho invoice exports).

A profile config looks like:

    {
      "sheet": "Sheet1",                 # optional, name or 0-based index (xlsx)
      "columns": {                       # common field -> source column (or list of alternatives)
        "date": "Settlement Date",
        "amount": "Amount Received",
        "counterparty": ["Payer Name", "Customer Name"],
        "reference": "Transaction ID"
      },
      "amount_columns": {"UPI TBDS": "UPI", "Card": "Card"},   # wide layout: one record per non-empty column, mode = value
      "constant": {"mode": "UPI"},       # fixed values
      "dayfirst": true,
      "date_formats": ["%d-%b-%y"],
      "skip_zero": true,
      "include_if": [{"column": "Status", "regex": "SUCCESS"}],
      "exclude_if": [{"column": "Payer Name", "regex": "^EDI Rental"}]
    }
"""

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl

FIELDS = ("date", "amount", "reference", "description", "counterparty", "mode", "balance", "status", "invoice_total",
          "payment_ref", "debit", "credit")


@dataclass
class ParsedRow:
    row_no: int
    date: date | None
    amount: Decimal
    reference: str | None = None
    description: str | None = None
    counterparty: str | None = None
    mode: str | None = None
    balance: Decimal | None = None
    status: str | None = None
    invoice_total: Decimal | None = None
    payment_ref: str | None = None
    raw: dict = field(default_factory=dict)
    date_typed: bool = field(default=False, repr=False, compare=False)  # the date came from a date cell, not text


class ProfileError(ValueError):
    pass


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _hkey(s: Any) -> str:
    """Column names compared without spaces, underscores or punctuation: "SettlementDate" = "Settlement Date"."""
    return re.sub(r"[^a-z0-9]", "", _norm(s))


def _rows(ws) -> list[list[Any]]:
    """All rows of a read-only sheet. Some exporters (card terminal settlement reports) write a wrong size into the
    file (A1 only), and openpyxl then reads just the first row; the size is worked out from the cells instead."""
    if hasattr(ws, "reset_dimensions"):
        ws.reset_dimensions()
    return [list(r) for r in ws.iter_rows(values_only=True)]


def read_table(path: Path, sheet: str | int | None = None) -> list[list[Any]]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        if sheet is None:
            ws = wb.worksheets[0]
        elif isinstance(sheet, int):
            ws = wb.worksheets[sheet]
        else:
            ws = wb[sheet]
        rows = _rows(ws)
        wb.close()
        return rows
    if suffix in (".csv", ".txt"):
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
        # the sniffer only picks the delimiter: its guess at the quoting (e.g. doublequote off when the first 4 KB has no
        # doubled quote) would split a later field like "14"" Snare Wire, 30 Strands" and shift the rest of the row
        try:
            delim = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|").delimiter
        except csv.Error:
            delim = ","
        return [row for row in csv.reader(io.StringIO(text), delimiter=delim, quotechar='"', doublequote=True,
                                          skipinitialspace=False)]
    raise ProfileError(f"Unsupported file type {suffix}. Use .xlsx or .csv")


def list_columns(path: Path, sheet: str | int | None = None, scan_rows: int = 25) -> tuple[int, list[str], list[list[Any]]]:
    """Guess the header row (the first row with mostly text cells) and return it with a preview."""
    rows = read_table(path, sheet)
    best, best_score = 0, -1
    for i, r in enumerate(rows[:scan_rows]):
        cells = [c for c in r if c not in (None, "")]
        score = sum(1 for c in cells if isinstance(c, str) and not _looks_number(c))
        if score > best_score and len(cells) >= 2:
            best, best_score = i, score
    header = [str(c).strip() if c is not None else "" for c in (rows[best] if rows else [])]
    return best, header, rows[best + 1 : best + 11]


def _looks_number(s: str) -> bool:
    return parse_amount(s) is not None


def parse_amount(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    s = str(v).strip()
    neg = s.startswith("(") and s.endswith(")") or s.lower().endswith("dr")
    s = re.sub(r"(?i)(rs\.?|inr|₹|cr|dr|,|\s|\(|\))", "", s)
    if s in ("", "-"):
        return None
    try:
        d = Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return -d if neg else d


_DEFAULT_DATE_FORMATS = (
    "%d-%b-%y", "%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y",
    "%d %b %Y", "%d %B %Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M:%S",
    "%d/%m/%Y %H:%M", "%d-%b-%Y %H:%M:%S",
)


def parse_date(v: Any, formats: list[str] | None = None) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 20000 < v < 80000:  # Excel serial
        return date(1899, 12, 30) + timedelta(days=int(v))
    s = str(v).strip()
    # "01-Oct-26, 02-Oct-26" -> take the first
    s = re.split(r"[;,](?=\s*\d)", s)[0].strip()
    for fmt in list(formats or []) + list(_DEFAULT_DATE_FORMATS):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _clean_str(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s or None


def read_sheets(path: Path, sheet: str | int | None = None) -> list[tuple[str | None, list[list[Any]]]]:
    """(sheet name, rows) for every visible sheet of a workbook, or just the one asked for; a CSV is one unnamed table."""
    if sheet is not None or path.suffix.lower() not in (".xlsx", ".xlsm"):
        return [(sheet if isinstance(sheet, str) else None, read_table(path, sheet))]
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return [(ws.title, _rows(ws)) for ws in wb.worksheets if ws.sheet_state == "visible"]
    finally:
        wb.close()


def parse_file(path: Path, config: dict) -> list[ParsedRow]:
    """Every visible sheet that has the profile's header row is read (a workbook with one sheet per month), unless the
    profile names a sheet. Sheets without the header (notes, summaries, pivots) are skipped."""
    tables = read_sheets(path, config.get("sheet"))
    out: list[ParsedRow] = []
    first_error: ProfileError | None = None
    found = 0
    for name, rows in tables:
        try:
            got = _parse_rows(rows, config)
        except _NoHeader as e:
            first_error = first_error or e
            continue
        found += 1
        if len(tables) > 1:
            for r in got:
                r.raw = {"Sheet": name, **r.raw}
        out.extend(got)
    if not found:
        raise first_error or ProfileError("The file has no rows")
    return out


class _NoHeader(ProfileError):
    pass


def _parse_rows(rows: list[list[Any]], config: dict) -> list[ParsedRow]:
    colmap: dict = config.get("columns", {})
    amount_columns: dict = config.get("amount_columns") or {}

    def wanted(spec) -> list[str]:
        return [spec] if isinstance(spec, str) else list(spec or [])

    required = [c for c in (colmap.get("date"), colmap.get("amount")) if c]
    if amount_columns:  # wide layout: at least one of the mode columns must be there
        required.append(list(amount_columns))
    # Bank layout: separate debit and credit columns; amount = credit - debit.
    debit_credit = not colmap.get("amount") and (colmap.get("debit") or colmap.get("credit"))
    if debit_credit:
        required.append(wanted(colmap.get("debit")) + wanted(colmap.get("credit")))

    all_names = {_hkey(n) for spec in list(colmap.values()) + list(amount_columns) for n in wanted(spec)}
    for r in (config.get("include_if") or []) + (config.get("exclude_if") or []):
        all_names.add(_hkey(r["column"]))

    # Header row = first row (in the first 30) that contains every required column.
    header_idx = None
    req_norm = [[_hkey(n) for n in wanted(spec)] for spec in required]
    for i, r in enumerate(rows[:30]):
        cells = {_hkey(c) for c in r} - {""}
        if all(any(n in cells for n in alts) for alts in req_norm):
            header_idx = i
            break
    if header_idx is None:
        raise _NoHeader(
            "Could not find the header row. Expected columns: "
            + ", ".join(" / ".join(wanted(s)) for s in required)
        )
    if config.get("multiline"):
        rows, header_idx = _fold_multiline(rows, header_idx, config["multiline"], colmap.get("date"), wanted)
    header = [_hkey(c) for c in rows[header_idx]]

    def idx(spec) -> int | None:
        for n in wanted(spec):
            if _hkey(n) in header:
                return header.index(_hkey(n))
        return None

    pos = {f: idx(colmap.get(f)) for f in FIELDS if colmap.get(f)}
    amt_pos = {name: idx(name) for name in amount_columns if idx(name) is not None}
    inc = [(idx(r["column"]), re.compile(r["regex"], re.I)) for r in config.get("include_if") or []]
    exc = [(idx(r["column"]), re.compile(r["regex"], re.I)) for r in config.get("exclude_if") or []]
    const = config.get("constant") or {}
    formats = config.get("date_formats")
    skip_zero = config.get("skip_zero", True)
    sign = Decimal(-1) if config.get("negate") else Decimal(1)

    out: list[ParsedRow] = []
    for i, r in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        r = list(r) + [None] * (len(header) - len(r))
        if all(c in (None, "") for c in r):
            continue

        def cell(p):
            return r[p] if p is not None and p < len(r) else None

        if any(p is None or not rx.search(str(cell(p) or "")) for p, rx in inc):
            continue
        if any(p is not None and rx.search(str(cell(p) or "")) for p, rx in exc):
            continue
        raw = {rows[header_idx][j] if j < len(rows[header_idx]) else f"col{j}": _raw(v) for j, v in enumerate(r) if v not in (None, "")}
        base = dict(
            row_no=i,
            date=parse_date(cell(pos.get("date")), formats),
            reference=_clean_str(cell(pos.get("reference"))) or const.get("reference"),
            description=_clean_str(cell(pos.get("description"))) or const.get("description"),
            counterparty=_clean_str(cell(pos.get("counterparty"))) or const.get("counterparty"),
            mode=_clean_str(cell(pos.get("mode"))) or const.get("mode"),
            balance=parse_amount(cell(pos.get("balance"))),
            status=_clean_str(cell(pos.get("status"))),
            invoice_total=parse_amount(cell(pos.get("invoice_total"))),
            payment_ref=_clean_ref(cell(pos.get("payment_ref")), config.get("payment_ref_regex")),
            raw=raw,
        )
        if base["date"] is None and pos.get("date") is not None:
            continue  # totals / footer rows
        base["date_typed"] = isinstance(cell(pos.get("date")), (datetime, date))
        if base["mode"] is None and config.get("mode_from_ref") and base["payment_ref"]:
            base["mode"] = mode_from_ref(base["payment_ref"], config["mode_from_ref"])
        if amount_columns:
            for name, mode in amount_columns.items():
                if name not in amt_pos:
                    continue
                a = parse_amount(cell(amt_pos[name]))
                if a is None or (skip_zero and a == 0):
                    continue
                out.append(ParsedRow(amount=a * sign, **{**base, "mode": mode}))
        elif debit_credit:
            dr = parse_amount(cell(pos.get("debit"))) or Decimal(0)
            cr = parse_amount(cell(pos.get("credit"))) or Decimal(0)
            a = abs(cr) - abs(dr)
            if skip_zero and a == 0:
                continue
            out.append(ParsedRow(amount=a * sign, **base))
        else:
            a = parse_amount(cell(pos.get("amount")))
            if a is None or (skip_zero and a == 0):
                continue
            out.append(ParsedRow(amount=a * sign, **base))
    if config.get("dayfirst"):
        _unswap_dates(out)
    return out


def _unswap_dates(out: list[ParsedRow]) -> None:
    """A dd/mm date typed into Excel on an mm/dd computer: 13/04/2026 stays text, but 09/04/2026 becomes 4 Sep.

    When the text dates of a table (read day first) fall mostly in one month, a real date cell outside that month
    whose day is that month number is the swapped kind, and its day and month are swapped back.
    """
    text_months = Counter((r.date.year, r.date.month) for r in out if r.date and not r.date_typed)
    if not text_months:
        return
    (year, month), n = text_months.most_common(1)[0]
    if n < 5 or n < 0.6 * sum(text_months.values()):
        return  # not a one-month table
    for r in out:
        d = r.date
        if r.date_typed and d and (d.year, d.month) != (year, month) and d.day == month:
            r.date = date(d.year, month, d.month)


def _fold_multiline(rows, header_idx, cfg: dict, date_spec, wanted) -> tuple[list[list[Any]], int]:
    """Zoho Banking exports one transaction over several rows:

        Date | Statement Details                     | Deposits | Withdrawals
        3/9  | Reference#: xxxx3692                  | 11800    |
             | Description: UPI-ONE81 ...  Ref Num: ..|          |
             | Payee: Counter-                       |          |

    Rows without a date are joined to the dated row above. The details column is split on
    "Label: value" into extra columns named after the label (Reference#, Description, Payee...).
    """
    header = list(rows[header_idx])
    hnorm = [_hkey(c) for c in header]
    col = next((hnorm.index(_hkey(n)) for n in wanted(cfg.get("column")) if _hkey(n) in hnorm), None)
    dcol = next((hnorm.index(_hkey(n)) for n in wanted(date_spec) if _hkey(n) in hnorm), None)
    if col is None or dcol is None:
        return rows, header_idx
    strip = re.compile(cfg["strip_regex"], re.I) if cfg.get("strip_regex") else None
    labels: list[str] = []
    merged: list[tuple[list[Any], dict[str, str]]] = []
    for r in rows[header_idx + 1:]:
        r = list(r) + [None] * (len(header) - len(r))
        dated = r[dcol] not in (None, "")
        if dated:
            merged.append((r, {}))
        elif not merged:
            continue
        text = str(r[col] or "").replace("\xa0", " ").strip()
        m = re.match(r"^([^:]{1,40}):\s*(.*)$", text, re.S)
        if not m:
            continue
        label, value = m.group(1).strip(), m.group(2).strip()
        if strip:
            value = strip.sub("", value).strip()
        if label not in labels:
            labels.append(label)
        fields = merged[-1][1]
        fields[label] = f"{fields[label]} {value}".strip() if label in fields else value
    out_header = header + labels
    out = [out_header] + [r + [f.get(l) for l in labels] for r, f in merged]
    return out, 0


def _clean_ref(v: Any, regex: str | None = None) -> str | None:
    """A payment reference, optionally pulled out of free text (e.g. a Remarks column) by a regex."""
    s = _clean_str(v)
    if not s:
        return None
    if regex:
        m = re.search(regex, s)
        if not m:
            return None
        s = m.group(1) if m.groups() else m.group(0)
    return s


def mode_from_ref(ref: str, rule: dict) -> str | None:
    """{"card_max_digits": 6, "card": "Card", "other": "UPI"}: short all-digit refs are card digits."""
    digits = re.sub(r"\D", "", ref)
    if digits and digits == re.sub(r"\s", "", ref) and len(digits) <= int(rule.get("card_max_digits", 6)):
        return rule.get("card", "Card")
    return rule.get("other", "UPI")


def _raw(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v
