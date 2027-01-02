"""The Excel sheet that brings a company's old registers in: people, share capital, every share movement, and directors."""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.payroll.sheets import out, sheet

PEOPLE = [("name", "Name"), ("kind", "Person or Company"), ("folio", "Folio"), ("din", "DIN"), ("pan", "PAN"), ("cin", "CIN, for a company"), ("father", "Father's, mother's or spouse's name"), ("dob", "Date of birth"), ("occupation", "Occupation"), ("nationality", "Nationality"),
          ("address", "Address"), ("email", "Email"), ("mobile", "Mobile"), ("joint", "Joint holders"), ("nominee", "Nominee"), ("nominee_on", "Date of nomination")]
CAPITAL = [("on", "Date"), ("cls", "Class"), ("face", "Face value"), ("shares", "Number of shares")]
SHARES = [("on", "Date"), ("what", "What happened"), ("giver", "From"), ("to", "To"), ("cls", "Class"), ("shares", "Shares"), ("nos", "Share numbers"), ("cert", "Certificate given"), ("balance", "Certificate for the balance"), ("price", "Price, in all"), ("paid", "Paid up on each share")]
DIRECTORS = [("who", "Name"), ("post", "Post"), ("on", "From"), ("until", "Until"), ("reason", "Reason for leaving")]
SHEETS = {"People": PEOPLE, "Share capital": CAPITAL, "Shares": SHARES, "Directors": DIRECTORS}
WHAT = {"Subscribed": "subscribed", "Private placement": "private", "Rights issue": "rights", "Bonus": "bonus", "Other allotment": "other", "Holding brought in": "opening", "Transfer": "transfer", "Gift": "gift", "Transmission": "transmission", "Bought back": "bought back", "Forfeited": "forfeited", "Redeemed": "redeemed"}
DATES = {"dob", "nominee_on", "on", "until"}
TEXT = {"folio", "din", "pan", "cin", "mobile", "nos", "cert", "balance"}
GUIDE = ["Fill in the four sheets and upload this file. Nothing is saved unless every row can be used.", "People: one row for each shareholder and director, past and present. Use the same spelling of the name in the other sheets.", "Share capital: the authorised capital on the day the company was formed, and again on each day it changed.",
         "Shares: every movement from the first day, in the order of the dates. When the old movements are not known, enter today's holdings as “Holding brought in” on the day from which the record starts.", "Share numbers: for example 1 to 5000. Left empty, the app gives the next numbers.", "Directors: one row for each post. Leave “Until” empty for those who are still there."]


def template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Read me"
    for t in GUIDE:
        ws.append([t])
    ws.column_dimensions["A"].width = 140
    for name, cols in SHEETS.items():
        ws = wb.create_sheet(name)
        sheet(ws, [h for _, h in cols], [])
        for i, (k, _) in enumerate(cols, 1):
            fmt = "@" if k in TEXT else "dd-mm-yyyy" if k in DATES else None
            for r in range(2, 302) if fmt else ():
                ws.cell(r, i).number_format = fmt
        pick = {"kind": ["Person", "Company"], "what": list(WHAT)}
        for i, (k, _) in enumerate(cols, 1):
            if k in pick:
                dv = DataValidation(type="list", formula1='"' + ",".join(pick[k]) + '"', allow_blank=True)
                ws.add_data_validation(dv)
                dv.add(f"{get_column_letter(i)}2:{get_column_letter(i)}301")
    return out(wb)


class Unreadable(ValueError):
    pass


def text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def day(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for f in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%b-%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text(v), f).date()
        except ValueError:
            continue
    raise ValueError(f"the date “{text(v)[:20]}” can't be read. Write it as 31-03-2026")


def number(v) -> Decimal | None:
    t = text(v).replace(",", "").replace("₹", "").strip()
    if not t:
        return None
    try:
        n = Decimal(t)
    except InvalidOperation as x:
        raise ValueError(f"“{t[:20]}” is not a number") from x
    if not n.is_finite() or n < 0:
        raise ValueError(f"“{t[:20]}” is not a number")
    return n


def key(name: str) -> str:
    return re.sub(r"[^\w]", "", name.lower())


def read(data: bytes) -> dict[str, list[tuple[int, dict]]]:
    """{sheet: [(row number, {column: cell})]}, the empty rows left out."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as x:
        raise Unreadable("This is not an Excel file (.xlsx). Download the sheet, fill it in and upload it again.") from x
    got = {}
    for name, cols in SHEETS.items():
        if name not in wb.sheetnames:
            raise Unreadable(f"The sheet “{name}” is missing. Use the sheet downloaded from here.")
        ws = wb[name]
        rows = ws.iter_rows(values_only=True, max_row=5001)
        heads = [key(text(h)) for h in next(rows, ())]
        at = {k: heads.index(key(h)) for k, h in cols if key(h) in heads}
        lost = [h for k, h in cols if k not in at]
        if lost:
            raise Unreadable(f"{name}: the column “{lost[0]}” is missing")
        got[name] = [(n, {k: r[i] if i < len(r) else None for k, i in at.items()}) for n, r in enumerate(rows, 2) if any(text(x) for x in r)]
    return got
