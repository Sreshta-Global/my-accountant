"""Payroll's Excel and text files: the two sheets staff fill in, the salary register, and the files for the bank, PF, ESI and the states."""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.payroll import engine as g
from app.payroll.rules import STATES
from app.payroll.service import GIVEN, SHAPES

HEAD = PatternFill("solid", fgColor="1F4E79")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

PEOPLE = [("code", "Employee number"), ("name", "Name"), ("designation", "Designation"), ("state", "State of work"), ("gender", "Gender (M/F)"), ("dob", "Date of birth"),
          ("joined", "Joined on"), ("left", "Left on"), ("father", "Father's or husband's name"), ("address", "Address"), ("email", "Email"), ("mobile", "Mobile"), ("pan", "PAN"), ("uan", "UAN"), ("esi_no", "ESI number"),
          ("account", "Bank account"), ("ifsc", "IFSC"), ("pf", "In PF (Yes/No)"), ("pension", "Pension member (Yes/No)"), ("starts", "Salary from"),
          *((k, v[0]) for k, v in g.PART_KINDS.items())]
MONTH = [("code", "Employee number"), ("name", "Name"), ("off", "Unpaid days"), ("overtime", "Overtime"), ("bonus", "Bonus or incentive"), ("arrears", "Arrears"),
         ("loan", "Loan recovery"), ("tds", "TDS")]
OTHER = "Other unpaid days, not in Leave"
DATES = {"dob", "joined", "left", "starts"}
TEXT = {"code", "pan", "uan", "esi_no", "account", "ifsc", "mobile"}


def plain(v):
    """Text that Excel would run as a formula is kept as text."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v


def sheet(ws, heads: list[str], rows: list[list], widths: list[int] | None = None, total: bool = False) -> None:
    ws.append(heads)
    for c in ws[1]:
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), HEAD, Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append([plain(x) for x in r])
    if total and rows:
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
    for i, h in enumerate(heads, 1):
        ws.column_dimensions[get_column_letter(i)].width = widths[i - 1] if widths else max(12, min(28, len(h) + 4))
    ws.freeze_panes = "A2"


def out(wb: Workbook) -> bytes:
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


# ---- the sheets staff fill in ---------------------------------------------------------------------------------------
def people_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Employees"
    sheet(ws, [h for _, h in PEOPLE], [])
    for i, (k, _) in enumerate(PEOPLE, 1):
        fmt = "@" if k in TEXT else "dd-mm-yyyy" if k in DATES else None
        if fmt:
            for r in range(2, 502):
                ws.cell(r, i).number_format = fmt
    st = wb.create_sheet("States")
    for s in STATES:
        st.append([s])
    dv = DataValidation(type="list", formula1=f"States!$A$1:$A${len(STATES)}", allow_blank=True)
    ws.add_data_validation(dv)
    col = get_column_letter([k for k, _ in PEOPLE].index("state") + 1)
    dv.add(f"{col}2:{col}501")
    return out(wb)


def plain_sheet(title: str, heads: list[str], rows: list[list]) -> bytes:
    wb = Workbook()
    wb.active.title = title
    sheet(wb.active, heads, rows)
    return out(wb)


def leave_template(heads: list[str], types: list[str]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Leave"
    sheet(ws, heads, [])
    for r in range(2, 502):
        ws.cell(r, 1).number_format = "@"
        ws.cell(r, 4).number_format = ws.cell(r, 5).number_format = "dd-mm-yyyy"
    st = wb.create_sheet("Types")
    for t in types:
        st.append([plain(t)])
    dv = DataValidation(type="list", formula1=f"Types!$A$1:$A${max(1, len(types))}", allow_blank=True)
    ws.add_data_validation(dv)
    dv.add("C2:C501")
    return out(wb)


def month_template(rows: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Attendance"
    other = any(r.get("leave") for r in rows)  # loss of pay from Leave is not typed again
    sheet(ws, [OTHER if k == "off" and other else h for k, h in MONTH], [[r["person"]["code"], r["person"]["name"], *(float(r["given"].get(k) or 0) for k in GIVEN)] for r in rows], [16, 28, 13, 13, 18, 13, 14, 13])
    return out(wb)


class Unreadable(Exception):
    pass


def _rows(data: bytes, cols: list[tuple[str, str]]) -> list[tuple[int, dict]]:
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True, max_row=5002, max_col=60)
        heads = [str(h or "").strip().lower() for h in next(it)]
    except Exception as exc:  # noqa: BLE001  (openpyxl raises many kinds for a file that is not a workbook)
        raise Unreadable("This file can't be read. Use the Excel template (.xlsx) from this page.") from exc
    heads = ["unpaid days" if h == OTHER.lower() else h for h in heads]
    where = {k: heads.index(h.lower()) for k, h in cols if h.lower() in heads}
    if "code" not in where:
        raise Unreadable("The column Employee number is missing. Use the Excel template from this page.")
    return [(n, {k: r[i] if i < len(r) else None for k, i in where.items()}) for n, r in enumerate(it, 2) if any(x not in (None, "") for x in r)]


def _text(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip().lstrip("'")


def _day(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for f in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(_text(v), f).date()
        except ValueError:
            pass
    raise ValueError(f"“{_text(v)}” is not a date. Type it as 31-12-2026")


def _money(v) -> Decimal:
    if v in (None, ""):
        return Decimal(0)
    try:
        d = Decimal(str(v).replace(",", "").replace("₹", "").strip())
    except InvalidOperation:
        raise ValueError(f"“{_text(v)}” is not a number") from None
    if not d.is_finite() or d < 0 or d > 100_000_000:
        raise ValueError(f"“{_text(v)}” is not an amount that can be used")
    return d


def read_people(data: bytes) -> tuple[list[dict], list[str]]:
    """(employees, what is wrong). Nothing should be saved while something is wrong."""
    good, bad, seen = [], [], set()
    for n, r in _rows(data, PEOPLE):
        say = lambda t: bad.append(f"Row {n}: {t}")  # noqa: B023, E731
        d: dict = {}
        for k, v in r.items():
            try:
                if k in DATES:
                    d[k] = _day(v)
                elif k in g.PART_KINDS:
                    d[k] = _money(v)
                elif k in ("uan", "esi_no", "account") and isinstance(v, (int, float)) and abs(v) >= 1e15:
                    say(f"{dict(PEOPLE)[k]} lost its last digits in Excel. Format the cell as Text and type it again")
                else:
                    d[k] = _text(v)
            except ValueError as e:
                say(f"{dict(PEOPLE)[k]}: {e}")
        for k in SHAPES:
            if d.get(k):
                d[k] = d[k].replace(" ", "").upper()
                if not re.fullmatch(SHAPES[k][0], d[k]):
                    say(SHAPES[k][1])
        if not d.get("code") or not d.get("name"):
            say("Employee number and Name are needed")
        elif d["code"].lower() in seen:
            say(f"Employee number {d['code']} is there twice")
        seen.add((d.get("code") or "").lower())
        if len(d.get("code") or "") > 30 or len(d.get("name") or "") > 120:
            say("Employee number or Name is too long")
        if d.get("state"):
            hit = next((s for s in STATES if s.lower() == d["state"].lower()), None)
            if not hit:
                say(f"“{d['state']}” is not a state in the list")
            d["state"] = hit
        if d.get("gender"):
            d["gender"] = d["gender"][:1].upper()
            if d["gender"] not in "MFO":
                say("Gender is M or F")
        for k in ("pf", "pension"):
            if k in d:
                v = d[k].lower()
                if v not in ("", "yes", "y", "no", "n"):
                    say(f"{dict(PEOPLE)[k]}: type Yes or No")
                d[k] = None if not v else v[0] == "y"
        parts = [{"kind": k, "name": g.PART_KINDS[k][0], "amount": float(d.pop(k))} for k in g.PART_KINDS if d.get(k)]
        for k in g.PART_KINDS:
            d.pop(k, None)
        if d.get("left") and d.get("joined") and d["left"] < d["joined"]:
            say("Left on is before Joined on")
        good.append({**d, "parts": parts})
    return good, bad


def read_month(data: bytes, codes: dict[str, int]) -> tuple[dict[int, dict], list[str]]:
    good, bad = {}, []
    for n, r in _rows(data, MONTH):
        code = _text(r.get("code"))
        eid = codes.get(code.lower())
        if eid is None:
            bad.append(f"Row {n}: employee number {code or '(empty)'} is not on the rolls this month")
            continue
        if eid in good:
            bad.append(f"Row {n}: employee number {code} is there twice")
        got = {}
        for k in GIVEN:
            if k in r:
                try:
                    got[k] = float(_money(r[k]))
                except ValueError as e:
                    bad.append(f"Row {n}: {dict(MONTH)[k]}: {e}")
        good[eid] = got
    return good, bad


# ---- what comes out -----------------------------------------------------------------------------------------------------
def register(company: str, month: date, rows: list[dict], t: dict, entry: list[tuple[str, int, int]] | None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = f"{month:%b %Y}"
    names = list(dict.fromkeys(x["name"] for r in rows for x in r["earnings"]))
    keys = [("gross", "Total pay"), ("wages", "Wages by law"), ("pf_wages", "PF wages"), ("pf", "PF"), ("esi", "ESI"), ("pt", "Professional tax"), ("lwf", "Labour welfare fund"),
            ("tds", "TDS"), ("loan", "Loan recovery"), ("deductions", "All deductions"), ("net", "Net pay"), ("pension", "Company: pension"), ("pf_co", "Company: PF"),
            ("esi_co", "Company: ESI"), ("lwf_co", "Company: welfare fund")]
    part = lambda r, n: sum(x["amount"] for x in r["earnings"] if x["name"] == n)  # noqa: E731
    body = [[r["person"]["code"], r["person"]["name"], r["state"], r["paid_days"], *(part(r, n) for n in names), *(r[k] for k, _ in keys)] for r in rows]
    body.append(["", "Total", "", "", *(sum(part(r, n) for r in rows) for n in names), *(t[k] for k, _ in keys)])
    sheet(ws, ["Employee number", "Name", "State", "Days paid", *names, *(h for _, h in keys)], body, total=True)
    if entry:
        sheet(wb.create_sheet("Salary entry"), ["Ledger", "Debit", "Credit"], [[a, d or None, c or None] for a, d, c in entry] + [["Total", sum(x[1] for x in entry), sum(x[2] for x in entry)]],
              [44, 16, 16], total=True)
    return out(wb)


def bank(rows: list[dict], month: date) -> bytes:
    wb = Workbook()
    by = lambda r: r["net"] > 0 and r["person"].get("pay_by", "bank") == "bank" and r["person"].get("account") and r["person"].get("ifsc")  # noqa: E731
    yes, no = [r for r in rows if by(r)], [r for r in rows if r["net"] > 0 and not by(r)]
    sheet(wb.active, ["Name", "Account number", "IFSC", "Amount", "Remark"], [[r["person"]["name"], r["person"]["account"], r["person"]["ifsc"], r["net"], f"Salary {month:%b %Y}"] for r in yes], [30, 24, 16, 14, 20])
    wb.active.title = "Bank"
    if no:
        sheet(wb.create_sheet("Pay another way"), ["Employee number", "Name", "Amount", "Why"],
              [[r["person"]["code"], r["person"]["name"], r["net"], "Paid in cash or by cheque" if r["person"].get("pay_by", "bank") != "bank" else "No bank account entered"] for r in no], [16, 30, 14, 30])
    return out(wb)


def lacking(rows: list[dict], kind: str) -> list[str]:
    key, on = {"pf": ("uan", "pf_wages"), "esi": ("esi_no", "esi_covered")}[kind]
    return [r["person"]["name"] for r in rows if r[on] and not r["person"].get(key)]


def ecr(rows: list[dict]) -> bytes:
    """EPFO's ECR: UAN, name, gross, EPF, EPS and EDLI wages, employee share, pension share, the difference, days without pay, refunds."""
    lines = []
    for r in rows:
        if r["pf_wages"]:
            name = re.sub(r"[^A-Z .]", " ", r["person"]["name"].upper()).strip()
            days = g.up(Decimal(str(r["off"])))
            lines.append("#~#".join(str(x) for x in (r["person"]["uan"], name, r["gross"], r["pf_wages"], r["pension_wages"], r["insurance_wages"], r["pf"], r["pension"], r["pf_co"], days, 0)))
    return ("\r\n".join(lines) + "\r\n").encode("ascii")


def esi(rows: list[dict], month: date) -> bytes:
    """The columns of ESIC's monthly contribution sheet. Reason 1: on leave the whole month. 2: left service."""
    wb = Workbook()
    body = []
    for r in rows:
        if r["esi_covered"]:
            left = r["person"].get("left")
            gone = bool(left) and left <= g.ends(month)[1].isoformat()
            body.append([r["person"]["esi_no"], r["person"]["name"], g.up(Decimal(str(r["paid_days"]))), r["wages"], 2 if gone else 1 if not r["wages"] else 0,
                         date.fromisoformat(left).strftime("%d/%m/%Y") if gone else ""])
    sheet(wb.active, ["IP Number (10 Digits)", "IP Name (Only alphabets and space)", "No of Days for which wages paid/payable during the month", "Total Monthly Wages",
                      "Reason Code for Zero workings days", "Last Working Day"], body, [22, 34, 24, 18, 20, 18])
    return out(wb)


def state_list(rows: list[dict], state: str, kind: str) -> bytes:
    wb = Workbook()
    if kind == "pt":
        body = [[r["person"]["code"], r["person"]["name"], r["gross"], r["pt"]] for r in rows if r["state"] == state and r["pt"]]
        heads = ["Employee number", "Name", "Total pay", "Professional tax"]
        body.append(["", "Total", sum(b[2] for b in body), sum(b[3] for b in body)])
    else:
        body = [[r["person"]["code"], r["person"]["name"], r["lwf"], r["lwf_co"], r["lwf"] + r["lwf_co"]] for r in rows if r["state"] == state and r["lwf"] + r["lwf_co"]]
        heads = ["Employee number", "Name", "Employee's share", "Company's share", "Total"]
        body.append(["", "Total", *(sum(b[i] for b in body) for i in (2, 3, 4))])
    sheet(wb.active, heads, body, total=True)
    return out(wb)
