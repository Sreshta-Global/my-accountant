"""MCA's own offline Excel for AOC-4, its two extracts and MGT-7A: read, filled and given back with nothing else in it changed.

MCA makes the file for one company and one year, with its own number in it, so it always comes from the portal. Hidden columns of the sheet
FORM name each box. A box is found by that name, never by its place, as the rows move with the answers given on the portal. Only open and
empty boxes are filled. What MCA or a person wrote stays, and is compared. What the app does not know is listed, never guessed."""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import Decimal as D
from decimal import InvalidOperation
from xml.sax.saxutils import escape

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from app.roc import yearly as yr
from app.roc.paper import blanks, p as para

MAX_FILE, MAX_OPEN, MAX_FILES = 8 * 2**20, 60 * 2**20, 8
PRE = "requestBody.formData."
FORMS = (("mgt7a", "MGT-7A", r"form no\.? ?mgt-7a\b"), ("aoc4", "AOC-4", r"form (no\.? ?)?aoc-4\b(?!.*(cfs|nbfc|xbrl))"), ("auditor", "Extract of Auditor's Report", r"extract of auditor.?s report \(standalone\)"), ("board", "Extract of Board's Report", r"extract of board.?s report"))
MAIN = {"A": (1, 3), "B": (5, 9), "C": (10, 33), "D": (35, 35), "E": (36, 39), "F": (41, 43), "G": (45, 47), "H": (49, 53), "I": (55, 56), "J": (58, 63), "K": (64, 66), "L": (68, 68), "M": (69, 75), "N": (77, 82), "O": (84, 84), "P": (85, 85), "Q": (86, 88), "R": (90, 93), "S": (94, 96)}


class Unreadable(ValueError):
    pass


# ---- the file ------------------------------------------------------------------------------------------------------------------
def unpack(name: str, data: bytes) -> Iterator[tuple[str, bytes]]:
    """The Excel files of an upload: the file itself, or those in MCA's zip."""
    if len(data) > MAX_FILE:
        raise Unreadable(f"{name} is too big for a file from MCA")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            rows = z.infolist()
            if sum(x.file_size for x in rows) > MAX_OPEN or len(rows) > 2000:
                raise Unreadable(f"{name} is too big for a file from MCA")
            if "[Content_Types].xml" in z.namelist():
                yield name, data
                return
            for x in rows:
                if x.filename.lower().endswith(".xlsx") and "__MACOSX" not in x.filename:
                    yield x.filename.rsplit("/", 1)[-1], z.read(x)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
        raise Unreadable(f"{name} can't be opened. Upload the zip as it came from MCA.") from e


@dataclass
class Box:
    cell: str
    open: bool
    value: str  # what stands there already
    limit: int | None = None


@dataclass
class Table:
    rows: list[int]
    cols: dict[str, tuple[int, str]]  # {field: (rows below the first, column)}


@dataclass
class Sheet:
    name: str  # of the file
    form: str
    title: str
    data: bytes
    boxes: dict[str, Box]
    tables: dict[str, Table]
    links: dict[str, str]  # {field: what is chosen in the dropdown}
    cell: dict  # {address: Box}
    path: str  # of the sheet inside the file
    put: dict[str, str] = field(default_factory=dict)
    left: list[dict] = field(default_factory=list)  # {cell, what, why}
    differs: list[dict] = field(default_factory=list)  # {cell, what, mca, app}
    look: list[str] = field(default_factory=list)

    def value(self, key: str) -> str:
        return self.boxes[key].value if key in self.boxes else ""

    def give(self, box: Box | None, what: str, v, why: str = "") -> None:
        """Writes one box. An empty value goes to the list when why tells where it has to come from."""
        if box is None:
            return
        text = v if isinstance(v, str) else money(v) if isinstance(v, D) else "" if v is None else str(v)
        if box.value:
            if text and not same(box.value, text):
                self.differs.append({"cell": box.cell, "what": what, "mca": box.value, "app": text})
        elif not box.open:
            return
        elif not text:
            if why:
                self.left.append({"cell": box.cell, "what": what, "why": why})
        elif box.limit and len(text) > box.limit:
            self.left.append({"cell": box.cell, "what": what, "why": f"The text has {len(text)} characters and MCA takes {box.limit}. Write it shorter"})
        elif "[" in text and blanks([para(text)]):
            self.left.append({"cell": box.cell, "what": what, "why": why or "Answer it in My Accountant, under Information"})
        else:
            self.put[box.cell] = text

    def set(self, key: str, what: str, v, why: str = "") -> None:
        self.give(self.boxes.get(key), what, v, why)

    def row(self, table: str, i: int, values: dict, what: str, why: str = "") -> None:
        t = self.tables.get(table)
        if t and i < len(t.rows):
            for k, v in values.items():
                if k in t.cols:
                    down, col = t.cols[k]
                    self.give(self.cell.get(f"{col}{t.rows[i] + down}"), what, v, why)


def money(v: D) -> str:
    return f"{v:.2f}"


def same(a: str, b: str) -> bool:
    try:
        return D(a.replace(",", "")) == D(b.replace(",", ""))
    except InvalidOperation:
        return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def read(name: str, data: bytes) -> Sheet:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(x.file_size for x in z.infolist()) > MAX_OPEN:
                raise ValueError("too big")
        wb = load_workbook(io.BytesIO(data))
        ws = wb["FORM"]
        path = ws_path(data, "FORM")
        if ws.max_row > 5000 or ws.max_column > 200:
            raise ValueError("too big")
    except Exception as e:
        raise Unreadable(f"{name} is not an offline Excel file from MCA") from e
    top = " ".join(str(ws.cell(r, c).value) for r in range(1, 8) for c in range(1, 8) if ws.cell(r, c).value)
    got = next(((k, t) for k, t, pat in FORMS if re.search(pat, top.replace("’", "'"), re.I)), None)
    if got is None:
        raise Unreadable(f"{name}: this form can't be filled here. The app fills AOC-4 with its extracts, and MGT-7A")
    heads: dict[str, list[int]] = {}
    for c in ws[1]:
        if c.value:
            heads.setdefault(str(c.value).strip(), []).append(c.column)
    try:
        target, ref, link = heads["target"][0], (heads.get("valueToRef") or heads["valueRef"])[0], heads["linkedRef"][0]
        part, rows = heads["sectionName"][0], heads["sectionName"][1]
    except (KeyError, IndexError) as e:
        raise Unreadable(f"{name}: MCA has changed this file, so the app can't find the boxes. Nothing was filled") from e
    limits: dict[str, int] = {}
    for dv in ws.data_validations.dataValidation:
        if dv.type == "textLength" and str(dv.formula1 or "").isdigit():
            for r in dv.sqref.ranges:
                for y in range(r.min_row, min(r.max_row, ws.max_row) + 1):
                    limits[f"{get_column_letter(r.min_col)}{y}"] = int(dv.formula1)
    cells = {}
    for r in ws.iter_rows(max_col=target - 1):
        shown = not ws.row_dimensions[r[0].row].hidden
        for c in r:
            if c.has_style or c.value is not None:
                cells[c.coordinate] = Box(c.coordinate, shown and not c.protection.locked, "" if c.value is None else str(c.value), limits.get(c.coordinate))
    boxes, links = {}, {}
    for r in range(2, ws.max_row + 1):
        key = ws.cell(r, target).value
        if not isinstance(key, str) or not key.startswith(PRE):
            continue
        key = key[len(PRE):]
        if m := re.fullmatch(r"=\$?([A-Z]{1,2})\$?(\d+)", str(ws.cell(r, ref).value)):
            if (at := m[1] + m[2]) in cells:
                boxes.setdefault(key, cells[at])
        elif m := re.fullmatch(r"=\$?(AA)\$?(\d+)", str(ws.cell(r, link).value)):
            links[key] = str(ws[m[1] + m[2]].value or "")
    last = {}
    for r in range(2, ws.max_row + 1):
        v = [ws.cell(r, part + i).value for i in range(6)]
        if v[0] and (a := row_of(ws, v[3])) and (b := row_of(ws, v[5])):
            last[v[0]] = (a, b, str(v[2]).lower() == "true")
    tables = {k: Table([a] if many else list(range(a, max(a + 1, b))), {}) for k, (a, b, many) in last.items()}
    for r in range(2, ws.max_row + 1):
        v = [ws.cell(r, rows + i).value for i in range(5)]
        if v[0] in tables and v[1] and v[4]:
            tables[v[0]].cols[str(v[1])] = (int(v[3] or 0), str(v[4]))
    return Sheet(name, *got, data, boxes, tables, links, cells, path)


def row_of(ws, v) -> int | None:
    """A row number, written as such or as a pointer to a cell that holds =ROW()."""
    if isinstance(v, (int, float)):
        return int(v)
    m = re.fullmatch(r"=\$?([A-Z]{1,2})\$?(\d+)", str(v))
    return int(m[2]) if m else None


def ws_path(data: bytes, title: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        book, rels = z.read("xl/workbook.xml").decode(), z.read("xl/_rels/workbook.xml.rels").decode()
    tag = next(x for x in re.findall(r"<sheet [^>]*>", book) if f'name="{title}"' in x)
    rid = re.search(r'r:id="([^"]+)"', tag)[1]
    rel = next(x for x in re.findall(r"<Relationship [^>]*>", rels) if f'Id="{rid}"' in x)
    return "xl/" + re.search(r'Target="([^"]+)"', rel)[1].removeprefix("/xl/")


def write(s: Sheet) -> bytes:
    """The same file with the boxes filled. Only the cells and the list of texts are touched, so dropdowns, locks and hidden parts stay."""
    if not s.put:
        return s.data
    out, done = io.BytesIO(), set()
    with zipfile.ZipFile(io.BytesIO(s.data)) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        shared = "xl/sharedStrings.xml" in z.namelist()
        texts = z.read("xl/sharedStrings.xml").decode() if shared else ""
        have = len(re.findall(r"<si[ >/]", texts))
        add: list[str] = []

        def one(m: re.Match) -> str:
            v = s.put.get(m[1])
            if v is None or "<f" in m[0]:
                return m[0]
            done.add(m[1])
            say = f'<t xml:space="preserve">{escape(clean(v))}</t>'
            attrs = re.sub(r'\s(t|cm|vm)="[^"]*"', "", m[2])
            if not shared:
                return f'<c r="{m[1]}"{attrs.rstrip()} t="inlineStr"><is>{say}</is></c>'
            add.append(f"<si>{say}</si>")
            return f'<c r="{m[1]}"{attrs.rstrip()} t="s"><v>{have + len(add) - 1}</v></c>'

        sheet = re.sub(r'<c r="([A-Z]+\d+)"([^>]*?)(?:/>|>.*?</c>)', one, z.read(s.path).decode(), flags=re.S)
        texts = re.sub(r'\s(count|uniqueCount)="\d+"', "", texts, count=2).replace("</sst>", "".join(add) + "</sst>")
        for x in z.infolist():
            new.writestr(x, sheet if x.filename == s.path else texts if x.filename == "xl/sharedStrings.xml" else z.read(x), zipfile.ZIP_DEFLATED)
    if lost := set(s.put) - done:
        raise Unreadable(f"{s.name}: the box {min(lost)} could not be written. Nothing was filled")
    return out.getvalue()


def clean(v: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)


# ---- what goes in ------------------------------------------------------------------------------------------------------------------
INFO = "Answer it in My Accountant, under Information"
BOOKS = "Bring in the accounts under Information, from Financial statements"
REC = "Add it to the company record"
day = lambda d: f"{d:%d/%m/%Y}" if d else ""  # noqa: E731
pref = lambda cls: "pref" in cls.lower()  # noqa: E731
# balance sheet: our line, and the name of MCA's box without InCurrentDate
SHEET = {"s_capital": "equityAndLiabilities.shareHoldersFund.shareCapital", "s_reserves": "equityAndLiabilities.shareHoldersFund.reservsAndSurplus", "s_warrants": "equityAndLiabilities.shareHoldersFund.moneyRecievedAgainestShareWarrants", "s_share_app": "equityAndLiabilities.shareApplicationMoney",
         "s_lt_borrow": "equityAndLiabilities.nonCurrentLiabilities.longTermBorrowings", "s_dtl": "equityAndLiabilities.nonCurrentLiabilities.deferredTaxLiabilities", "s_other_ltl": "equityAndLiabilities.nonCurrentLiabilities.otherLongTermLiabilities", "s_lt_prov": "equityAndLiabilities.nonCurrentLiabilities.longTermProvisions",
         "s_st_borrow": "equityAndLiabilities.currentLiabilities.shortTermBorrowings", "s_other_cl": "equityAndLiabilities.currentLiabilities.otherCurrentLiabilities", "s_st_prov": "equityAndLiabilities.currentLiabilities.shortTermProvisions",
         "s_ppe": "assets.nonCurrentAssets.propertyAndEquipments", "s_intangible": "assets.nonCurrentAssets.intangibleAssets", "s_cwip": "assets.nonCurrentAssets.capitalWorkInProgress", "s_nc_inv": "assets.nonCurrentAssets.nonCurrentInvestments", "s_dta": "assets.nonCurrentAssets.deferredTaxAssets", "s_lt_loans": "assets.nonCurrentAssets.longTermLoans", "s_other_nca": "assets.nonCurrentAssets.otherNonCurrentAssets",
         "s_c_inv": "assets.currentAssets.currentInvestment", "s_inventories": "assets.currentAssets.inventories", "s_trade_rec": "assets.currentAssets.tradeReceivables", "s_cash": "assets.currentAssets.cashAndCashEquivalents", "s_st_loans": "assets.currentAssets.shortTermLoansAndAdvances", "s_other_ca": "assets.currentAssets.otherCurrentAssets"}
LABEL = {"s_capital": "Share capital", "s_reserves": "Reserves and surplus", "s_warrants": "Money received against share warrants", "s_share_app": "Share application money", "s_lt_borrow": "Long term borrowings", "s_dtl": "Deferred tax liabilities", "s_other_ltl": "Other long term liabilities", "s_lt_prov": "Long term provisions", "s_st_borrow": "Short term borrowings", "s_other_cl": "Other current liabilities", "s_st_prov": "Short term provisions",
         "s_ppe": "Property, plant and equipment", "s_intangible": "Intangible assets", "s_cwip": "Capital work in progress", "s_nc_inv": "Non-current investments", "s_dta": "Deferred tax assets", "s_lt_loans": "Long term loans and advances", "s_other_nca": "Other non-current assets", "s_c_inv": "Current investments", "s_inventories": "Inventories", "s_trade_rec": "Trade receivables", "s_cash": "Cash and cash equivalents", "s_st_loans": "Short term loans and advances", "s_other_ca": "Other current assets"}
OWED = {"tp_msme": ("totaloutstandingduesMicroSmallEntCurrentYear", "totaloutstandingduesMicroSmallEntPreviousYear", "Dues of micro and small enterprises"), "tp_others": ("totaloutduesOtherthanMicroSmallEntCurrentYear", "totaloutduesOtherThanMicroSmallEntPreviousYear", "Dues of other creditors")}
# breakup of the balance sheet: our sub-heads, the box
BREAK = [(("ltb_unsecured_related",), "detailOfLongTermBorrowings.loansFromRelatedParties", "Unsecured long term loans from related parties"), (("ltb_unsecured_other",), "detailOfLongTermBorrowings.otherLoans", "Other unsecured long term loans"), (("stb_unsecured_related",), "detailOfShortTermBorrowings.loansFromRelatedParties", "Unsecured short term loans from related parties"), (("stb_unsecured_other",), "detailOfShortTermBorrowings.otherLoans", "Other unsecured short term loans"),
         (("ltl_capital_adv",), "detailsOfLongTermLoansGood.capitalAdvances", "Capital advances"), (("ltl_deposits", "ltl_other"), "detailsOfLongTermLoansGood.otherLoans", "Other long term loans and advances")]
EVENTS = {"Rights issue": ("rightsIssue", "rightIssue"), "Bonus shares": ("bonusIssue", "bonusIssue"), "Private placement": ("privatePlacement", "privatePlacement"), "Bought back": ("buyBackOfShares", "buyBackShares"), "Forfeited": ("sharesForfeited", "sharedForfeited")}
GROUPS = ("indian", "nonresidentIndian", "foreignNational", "centralGovernment", "government", "governmentCompanies", "insuranceCompanies", "banks", "financialInstitutions", "foreignInstitutionalInvestors", "mutualFunds", "ventureCapital", "bodycorporate", "others")
DUTY = ("The Directors confirm that: (a) the annual accounts follow the applicable accounting standards, with proper explanation of material departures; (b) the accounting policies were applied consistently, and the judgments and estimates are reasonable and prudent, so as to give a true and fair view of the state of affairs at the end of the year and of the profit or loss for the year; "
        "(c) proper and sufficient care was taken to maintain adequate accounting records as the Act requires, to safeguard the assets and to prevent and detect fraud and other irregularities; (d) the annual accounts are on a going concern basis; (e) clause (e) of section 134(5) applies to listed companies only; (f) proper systems ensure compliance with all applicable laws, and they were adequate and operating effectively.")


class Facts:
    """What the boxes are filled from, worked out once."""

    def __init__(self, f: yr.File):
        self.f, self.a = f, f.answers
        self.full = replace(f, answers={**f.answers, "format": "full"})
        self.sec = {x["key"]: x for x in yr.sections(self.full)}
        self.s, self.b = (yr.sums(f.fig["cur"]), yr.sums(f.fig["pri"])) if f.fig else (None, None)
        self.parts = (f.fig or {}).get("parts") or {}
        self.end = f.at(min(f.end, f.today))
        self.first = f.begin == f.inc  # the first year: nothing came before it
        self.start = None if self.first else f.at(f.begin - timedelta(days=1))

    def line(self, key: str, w: str = "cur", of: str = "rows") -> D:
        return D(str(((self.parts.get(of) or {}).get(key) or {}).get(w) or 0))

    def text(self, key: str) -> str:
        return " ".join(self.sec[key]["text"].replace("**", "").split()) if key in self.sec else ""

    def cell(self, key: str, row: int) -> str:
        t = self.sec[key]["table"]
        return t.rows[row][1] if t else ""

    def moves(self, prefs: bool) -> tuple[dict[str, tuple[int, D]], list[str]]:
        """Shares issued and taken back in the year by kind: {kind: (shares, nominal)}, and what can't be placed."""
        out, odd = {}, []
        for x in self.end.rows:
            if not (self.f.begin <= x.on <= self.f.end and x.shares and pref(x.cls) == prefs) or x.how in ("Transfer", "Gift", "Transmission"):
                continue
            kind = x.how if x.how in EVENTS else "brought" if x.how == "Holding brought in" else "others" if x.got else "gone"
            n, v = out.get(kind, (0, D(0)))
            out[kind] = (n + x.shares, v + x.shares * self.end.classes[x.cls]["face"])
            if kind in ("others", "gone") and x.how not in odd:
                odd.append(x.how)
        return out, odd


def fill(f: yr.File, sheets: list[Sheet]) -> list[Sheet]:
    k = Facts(f)
    for s in sheets:
        {"mgt7a": _mgt7a, "aoc4": _aoc4, "auditor": _auditor, "board": _board}[s.form](s, k)
    return sheets


def check(f: yr.File, s: Sheet) -> None:
    """Refuses a file of another company or another year. The extracts carry only the name, so they are matched by it."""
    cin, name = s.value("cin"), s.value("companyName") or s.value("nameOfCompany") or s.value("companyNameAsOnFilingDate")
    cin = cin or next((m[0] for m in [re.search(r"[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}", s.name)] if m), "")
    if cin and f.cin and cin.upper() != f.cin.upper():
        raise Unreadable(f"{s.name} is the file of {name or cin}, not of {f.name}")
    if not cin and not (name and same(name, f.name)):
        raise Unreadable(f"{s.name}: the app can't see whose file this is. Keep the name the file had when it came from MCA")
    to = s.value("financialYearToDate") or s.value("financialYearTo") or s.value("toDate")
    if to and to != day(f.end):
        raise Unreadable(f"{s.name} is for the year ended {to}, not {day(f.end)}")
    if m := re.search(r"_(20\d\d)-(20\d\d)_", s.name):
        if int(m[1]) != f.year:
            raise Unreadable(f"{s.name} is for the year {m[1]}-{m[2]}, not {f.fy}")


def _sign(s: Sheet, k: Facts, key: str) -> None:
    i = k.a.get("sign1")
    s.set(key, "DIN of the Director who signs", k.f.people[i]["din"] if i in k.f.people else "", "Choose the first Director who signs, under Information, and add the DIN to the company record")


def _authority(s: Sheet, k: Facts, no: str, on: str) -> None:
    """The Board meeting that authorised the filing. The number of a resolution is not kept in the app."""
    m = k.f.accounts
    good = m and m["held"] and any(x["key"] == "filing" and x["result"] != "lost" for x in m["items"])
    s.set(no, "Number of the Board resolution that authorised the filing", "", "From the minutes of the Board meeting")
    s.set(on, "Date of that Board resolution", day(m["on"]) if good else "", "The Board meeting on the accounts has no item that authorises a Director to file")


def _boards(s: Sheet, k: Facts, table: str, counted: str, names: tuple[str, str, str]) -> list[dict]:
    bs, rows = k.f.boards(), len(s.tables[table].rows) if table in s.tables else 0
    told = s.value(counted)
    if told and told.isdigit() and int(told) != len(bs):
        s.look.append(f"Board meetings: the MCA file has {told}, and the company record has {len(bs)} held in the year. Put the missing ones right in My Accountant, or change the number on the MCA page and download the file again. The rows were left empty.")
        return bs
    for i, m in enumerate(bs[:rows]):
        came = sum(x["how"] != "absent" for x in m["present"])
        s.row(table, i, {names[0]: day(m["on"]), names[1]: len(m["present"]) or len(k.f.board(m["on"]))}, f"Board meeting of {day(m['on'])}")
        s.row(table, i, {names[2]: came or None}, f"Directors present on {day(m['on'])}", "Mark who was present in that meeting")
    return bs


def _capital_moves(s: Sheet, k: Facts, prefs: bool, put) -> None:
    """put(kind, which, value): which is start, shares, face, paid or premium."""
    got, odd = k.moves(prefs)
    if was := got.pop("brought", None):
        s.left.append({"cell": "", "what": f"{'Preference' if prefs else 'Equity'} shares issued in the year", "why": f"{was[0]} shares stand in the record as “Holding brought in”. Type how they were issued"})
    lots = [x for x in k.end.lots if pref(x.cls) == prefs]
    partly = any(x.paid != k.end.classes[x.cls]["face"] for x in lots) or any(x.paid != k.start.classes[x.cls]["face"] for x in (k.start.lots if k.start else []) if pref(x.cls) == prefs)
    word = "preference" if prefs else "equity"
    if not lots and not got:
        return
    before = [x for x in (k.start.lots if k.start else []) if pref(x.cls) == prefs]
    n = sum(x.b - x.a + 1 for x in before)
    face = sum(((x.b - x.a + 1) * k.start.classes[x.cls]["face"] for x in before), D(0))
    put("start", n, face, sum(((x.b - x.a + 1) * x.paid for x in before), D(0)), None, f"{word.capitalize()} shares at the beginning of the year")
    for kind, (n, face) in got.items():
        put(kind, n, face, None if partly else face, None, f"{word.capitalize()} shares: {kind if kind in EVENTS else ', '.join(odd)}")
        if kind in ("others", "gone"):
            put(kind + " name", None, None, None, None, ", ".join("Subscription to the memorandum" if x == "Subscribers to the memorandum" else x for x in odd))
    if partly:
        s.look.append(f"Some {word} shares are partly paid. Type the paid-up amounts of the changes in the year yourself.")
    if sum((x.amount or 0) > x.shares * k.end.classes[x.cls]["face"] for x in k.end.rows if x.got and x.shares and k.f.begin <= x.on <= k.f.end and pref(x.cls) == prefs and x.how not in ("Transfer", "Gift", "Transmission", "Bonus shares")):
        s.look.append(f"{word.capitalize()} shares were issued above face value in the year. Type the premium beside that issue.")


# ---- MGT-7A --------------------------------------------------------------------------------------------------------------------------------
def _mgt7a(s: Sheet, k: Facts) -> None:
    f, a, now = k.f, k.a, k.end
    agm = f.agm if f.agm and f.agm["held"] else None
    _compare_agm(s, k, "ifYesDateOfAGM")
    nic = a.get("nic") or ""
    ask = f"Type the first two digits of the NIC code, under Information{f'. The CIN has {f.cin[1:3]}, which may be from an older list' if re.match(r'[LU][0-9]{5}', f.cin or '') else ''}"
    main = next((m for m, (x, y) in MAIN.items() if nic.isdigit() and x <= int(nic) <= y), None)
    one = len(s.tables["BusinessActivites"].rows) == 1 if "BusinessActivites" in s.tables else False
    if one:
        s.row("BusinessActivites", 0, {"mainActivityGroupCode": main}, "Main activity group", ask)
        s.row("BusinessActivites", 0, {"businessActivityCode": nic if main else ""}, "Business activity", ask)
        s.row("BusinessActivites", 0, {"companyTurnover": "100" if k.s and k.s["revenue"] else ""}, "Share of the turnover", "From the accounts")
    else:
        s.left.append({"cell": "", "what": "Business activities", "why": "The MCA file has more than one. Type each code and its share of the turnover"})
    # share capital
    for prefs, table in ((False, "ClassOfShares"), (True, "PreferenceClassOfShare")):
        cls = [(c, v) for c, v in now.classes.items() if pref(c) == prefs]
        if len(cls) == 1 and table in s.tables:
            c, v = cls[0]
            n = now.issued(c)
            for col, x in (("Authorised", v["shares"]), ("Issued", n), ("Subscribed", n), ("PaidUp", n)):
                s.row(table, 0, {f"numEquityOrPreferenceShareIn{col}Capital": x or None, f"nominalValuePerShareIn{col}Capital": format(v["face"].normalize(), "f")}, f"{c} shares, {col.replace('PaidUp', 'paid up').lower()}", REC)
        elif len(cls) > 1:
            s.left.append({"cell": "", "what": f"{'Preference' if prefs else 'Equity'} shares by class", "why": "There is more than one class. Type each from the Share capital tab"})
        a_, b_ = ("preference", "preferenceShares") if prefs else ("equity", "equityShares")

        def put(kind, n, face, paid, premium, what, a_=a_, b_=b_, prefs=prefs):
            if kind.endswith(" name"):
                s.set(f"{a_}NumberOfShares.othersSpecify{'Increase' if kind.startswith('others') else 'Decrease'}DuringYear", "Name of the other change", what)
                return
            key = {"start": "beginningOfYear", "others": "othersSpecify1", "gone": "othersSpecify2"}.get(kind) or (EVENTS[kind][0] if not prefs or kind == "Forfeited" else "issueOfShares")
            for col, v in (("NumberOfShares", n), ("SharesTotalNominalAmount", face), ("SharesTotalPaidUpAmount", paid)):
                s.set(f"{a_}{col}.{key}", what, v)
        _capital_moves(s, k, prefs, put)
    if not now.lots:
        s.left.append({"cell": "", "what": "Shareholders and share capital", "why": "The company record has no shareholders yet"})
    s.set("turnover", "Turnover", k.s["revenue"] if k.s else "", BOOKS)
    s.set("netWorthOfCompany", "Net worth", k.s["reserves"] + now.paid_up() if k.s and now.lots else "", "Add the shareholders to the company record" if k.s else BOOKS)
    # who holds the shares
    hold = {x.who for x in now.lots}
    bodies = {i for i in hold if f.people[i]["kind"] == "body"}
    people = hold - bodies
    prom, here = a.get("prom"), a.get("resident")
    why = "Answer under Information whether all shareholders are promoters and live in India, or split them yourself"
    if hold and prom == "yes" and (here == "yes" or not people):
        s.look.append("All shareholders were put as promoters, as you answered under Information.")
        for side, mark in (("promoters", True), ("public", False)):
            for kind in ("Equity", "Preference"):
                held = lambda ids, kind=kind: sum(x.b - x.a + 1 for x in now.lots if x.who in ids and pref(x.cls) == (kind == "Preference"))
                for g in GROUPS:
                    s.set(f"{side}{kind}NumShares.{g}", f"Shares of {side}", (held(people) if g == "indian" else held(bodies) if g == "bodycorporate" else 0) if mark else 0)
        if bodies:
            s.look.append("Shares of companies and other bodies were put under Body corporate. Move them if the holder is a bank, an insurer, a fund or the Government.")
        s.set("totalNumOfShareHoldersPromoters", "Number of promoters", len(hold))
        s.set("totalNumOfShareHoldersOtherThanPromotoers", "Number of other shareholders", 0)
        was = len({x.who for x in k.start.lots}) if k.start else 0
        s.row("PromoterDetails", 0, {"beginningYear": was, "endYear": len(hold)}, "Number of promoters")
        s.row("PromoterDetails", 1, {"beginningYear": 0, "endYear": 0}, "Number of other members")
    elif hold:
        s.set("promotersEquityNumShares.indian", "Shareholding of promoters and others", "", why)
        s.set("totalNumOfShareHoldersPromoters", "Number of promoters and other members", "", why)
    s.row("PromoterDetails", 2, {"beginningYear": "", "endYear": ""}, "Number of debenture holders", "0 if the company has no debentures")
    women, trans = f.num("sh_f"), f.num("sh_t")
    if people and women is not None and trans is not None and women + trans <= len(people):
        for key, v in (("indvFemaleSH", int(women)), ("indvTransgenderSH", int(trans)), ("indvMaleSH", len(people) - int(women + trans)), ("othrThanIndvSH", len(bodies))):
            s.set(key, "Shareholders: women, men and others", v)
    elif hold:
        s.set("indvFemaleSH", "Shareholders: women, men and others", "", "Type the number of women and transgender persons among the shareholders, under Information")
    s.set("numOfShareHolderOrDebetureHolder", "Number of shareholders", len(hold) or "", REC)
    # meetings
    gm = [m for m in f.meetings if m["type"] != "Board" and m["held"] and f.begin <= m["on"] <= f.end]
    told = s.value("convenedMeetingCount")
    if told.isdigit() and int(told) != len(gm):
        s.look.append(f"Meetings of members: the MCA file has {told}, and the company record has {len(gm)} held from {day(f.begin)} to {day(f.end)}. An AGM held after 31 March is usually shown in the return of the next year. Check the number on the MCA page and download the file again, or type the row yourself.")
    else:
        for i, m in enumerate(gm):
            own = yr.members(f, m["on"])
            came = [x for x in m["present"] if x["how"] != "absent" and x["who"] in own]
            what = f"{m['type']} of {day(m['on'])}"
            s.row("ConvenedMeetings", i, {"typeOfMeeting": "Annual General Meeting" if m["type"] == "AGM" else "Extraordinary General Meeting", "date": day(m["on"]), "totalNumMembersEntitledToAttendMeeting": len(own)}, what)
            s.row("ConvenedMeetings", i, {"numOfMembersAttended": len(came) or None, "percentageOfTotalShareholding": money(D(sum(own[x["who"]] for x in came)) * 100 / sum(own.values())) if came else None}, what, "Mark who was present in that meeting")
    bs = _boards(s, k, "BoardMeetings", "boradMettingCount", ("date", "totalNumMembersEntitledToAttendMeeting", "numOfMembersAttended"))
    if bs and not any(m["present"] for m in bs):
        s.left.append({"cell": "", "what": "Attendance of each Director", "why": "Mark who was present in the Board meetings"})
    there = {x["who"]: x["how"] != "absent" for x in agm["present"]} if agm else {}
    for i, (who, had, came) in enumerate(yr.attendance(f)):
        s.row("DirectorAttendance", i, {"din": f.people[who]["din"], "directorName": f.who(who), "boardMeetingnumMeetingsDirectorWasEntitledToAttend": had, "boardMeetingattended": came}, f"Attendance of {f.who(who)}", REC)
        s.row("DirectorAttendance", i, {"whetherAttendedAGMHeldOn": ("Yes" if there[who] else "No") if who in there else ""}, f"Was {f.who(who)} at the AGM", "Choose Yes or No")
    s.look.append("Penalties and compounding of offences: choose Yes or No in the file yourself.")
    _sign(s, k, "dINPANMemNo")
    _sign(s, k, "dinpan")
    _authority(s, k, "declarantResolutionNo", "declarantResolutiondate")


def _compare_agm(s: Sheet, k: Facts, key: str) -> None:
    agm = k.f.agm if k.f.agm and k.f.agm["held"] else None
    if key and s.value(key):
        if agm is None:
            s.look.append(f"The MCA file says the AGM was held on {s.value(key)}. The company record has no AGM held for this year, so record it there.")
        elif not same(s.value(key), day(agm["on"])):
            s.differs.append({"cell": s.boxes[key].cell, "what": "Date of the AGM", "mca": s.value(key), "app": day(agm["on"])})


# ---- AOC-4 --------------------------------------------------------------------------------------------------------------------------------------
def _aoc4(s: Sheet, k: Facts) -> None:
    f, a = k.f, k.a
    _compare_agm(s, k, "dateOfAGM")
    acc = f.accounts
    key = "dateOfBordOfDirMeeting"
    if acc and acc["held"] and s.value(key) and s.value(key) != day(acc["on"]):
        s.differs.append({"cell": s.boxes[key].cell, "what": "Board meeting that approved the Board's Report", "mca": s.value(key), "app": day(acc["on"])})
    if s.links.get("compIsMaintainingBooks") == "2":
        s.look.append("The MCA file says that the books are not kept in electronic form. If they are, as in Zoho or Tally, change it on the MCA page and download the file again.")
    _balance(s, k)
    _profit(s, k)
    for prefs, base in ((False, "raisedShareCapital.equityShare."), (True, "raisedShareCapital.preferenceShare.")):
        def put(kind, n, face, paid, premium, what, base=base, prefs=prefs):
            if kind.endswith(" name"):
                s.set(f"{base}{'increase' if kind.startswith('others') else 'decrease'}Amount.otherValue", "Name of the other change", what)
                return
            if kind == "start":
                stem = base + "atTheBeginningOfTheYear"
            elif kind in ("others", "gone"):
                stem = f"{base}{'increase' if kind == 'others' else 'decrease'}Amount.others"
            else:
                stem = f"{base}{'decrease' if kind in ('Bought back', 'Forfeited') else 'increase'}Amount.{EVENTS[kind][1] if not prefs or kind == 'Forfeited' else 'issueOfShare'}"
            for col, v in (("NumberOfShares", n), ("TotalNominalAmount", face), ("TotalPaidupAmount", paid)):
                s.set(stem + col, what, v)
        _capital_moves(s, k, prefs, put)
    # product
    what = "Main product or service"
    s.set("principalProducts.totalNumberOfProduct", "Number of product or service categories", 1 if a.get("prod4") else "", "Type the product or service codes under Information")
    if a.get("prod4"):
        rev = k.s["revenue"] if k.s else ""
        s.row("DetailsRelatedToPrincipalProducts", 0, {"productCode": a["prod4"], "turnoverOfService": rev, "highestTurnoverContributingProductCode": a.get("prod8"), "highestTurnoverContributingProductDescription": a.get("prod_name"), "turnoverOfHighestContributingProduct": rev}, what, INFO)
        s.look.append("The whole turnover was put under one product or service. Split it if there are more.")
    _sign(s, k, "identificationNumber")
    _authority(s, k, "resolutionNumber", "resolutionNumberDate")
    s.left.append({"cell": "", "what": "Certificate of the professional", "why": "Membership number and certificate of practice, if a professional certifies the form"})


def _balance(s: Sheet, k: Facts) -> None:
    f = k.f
    if not k.parts:
        s.left.append({"cell": "", "what": "Balance sheet and details", "why": "Take the figures again from Financial statements, under Information" if f.fig and f.fig.get("source") in ("statements", "draft") else BOOKS})
        return
    bare = not k.first and not k.line("total_assets", "pri")
    if bare:
        s.left.append({"cell": "", "what": "Previous year", "why": "Financial statements have no figures of the previous year. Bring them in there and take the figures again"})
    sides, B = ("cur",) if k.first or bare else ("cur", "pri"), "balanceSheet."
    end = {"cur": "InCurrentDate", "pri": "InPreviousDate"}
    if not k.first:
        s.set(B + "previousReportingPeriodDate", "End of the previous year", day(f.end.replace(year=f.year)))
    for w in sides:
        sums = {"equityAndLiabilities": D(0), "assets": D(0)}
        for key, box in SHEET.items():
            v = k.line(key, w)
            s.set(B + box + end[w], LABEL[key], v)
            sums[box.split(".")[0]] += v if B + box + end[w] in s.boxes else 0
        for sub, (c, p_, what) in OWED.items():
            v = k.line(sub, w, "subs")
            s.set(B + "equityAndLiabilities.currentLiabilities." + (c if w == "cur" else p_), what, v)
            sums["equityAndLiabilities"] += v
        for side, total in (("equityAndLiabilities", "total_liabilities"), ("assets", "total_assets")):
            if sums[side] != k.line(total, w):
                s.look.append(f"The {'assets' if side == 'assets' else 'liabilities'} of the {'year' if w == 'cur' else 'previous year'} come to {yr.paise(sums[side])} in the form and {yr.paise(k.line(total, w))} in Financial statements. Check them.")
        for subs, box, what in BREAK:
            s.set("detailedBS." + box + end[w], what, sum((k.line(x, w, "subs") for x in subs), D(0)))
    total = lambda *xs: sum((k.line(x, "cur", "subs") for x in xs), D(0))  # noqa: E731
    P = "financialParameters."
    s.set(P + "netWorthOfCompany", "Net worth", k.line("s_capital") + k.line("s_reserves"))
    s.set(P + "securedLoan", "Secured loans", total("ltb_secured_bank", "ltb_secured_other", "stb_secured_bank"))
    s.set(P + "depreciationAndAmortization", "Depreciation", k.line("s_depreciation"))
    s.set(P + "grossPropertyPlantsAssets", "Gross fixed assets", total(*(x for x in (k.parts.get("subs") or {}) if x.startswith(("ppe_", "int_")) and x not in ("ppe_acc_dep", "int_amort"))))
    if total("stb_cmltd"):
        s.look.append("Current maturities of long term loans are in the short term borrowings. Put them in the details of borrowings as secured or unsecured.")
    for w in sides:
        if k.line("s_trade_rec", w):
            s.left.append({"cell": "", "what": f"Trade receivables by age{'' if w == 'cur' else ', previous year'}", "why": f"Split {yr.paise(k.line('s_trade_rec', w))} into over six months and the rest"})


def _profit(s: Sheet, k: Facts) -> None:
    f, a, P = k.f, k.a, "statementOfProfitAndLoss."
    if not k.parts:
        s.left.append({"cell": "", "what": "Profit and loss", "why": "Take the figures again from Financial statements, under Information" if f.fig and f.fig.get("source") in ("statements", "draft") else BOOKS})
        return
    made, out = a.get("goods"), f.num("fx_in")
    if not k.first:
        s.set(P + "previousPeriodFromDate", "Beginning of the previous year", day(max(f.begin.replace(year=f.year - 1), f.inc)))
    for w in ("cur",) if k.first or not k.line("total_assets", "pri") else ("cur", "pri"):
        c, sub = w == "cur", lambda *xs, w=w: sum((k.line(x, w, "subs") for x in xs), D(0))
        word, tail = ("current" if c else "previous"), "" if c else ", previous year"
        goods, service, other = sub("rev_products"), sub("rev_services"), sub("rev_other_operating")
        box = {"made": "currentDomesticsaleOfGoodsManufactured" if c else "previouDomesticssaleOfGoodsManufactured", "bought": f"{word}DomesticsaleOfGoodsTraded"}
        if out == 0 and (c or not goods + service or f.num("fx_pri") == 0):
            if goods and made not in box:
                s.left.append({"cell": "", "what": f"Sale of goods{tail}", "why": f"Put {yr.paise(goods)} as goods made or goods traded. Answer it under Information to have it filled"})
            else:
                for m, b in box.items():
                    s.set(P + b, f"Sale of goods {m}{tail}", goods if m == made else D(0))
            s.set(P + f"{word}DomesticsaleOrSupplyOfServices", f"Sale of services{tail}", service)
        elif goods or service:
            s.left.append({"cell": "", "what": f"Turnover{tail}", "why": f"Split goods {yr.paise(goods)} and services {yr.paise(service)} into sales in India and exports"})
        if other:
            s.left.append({"cell": "", "what": f"Other operating revenue{tail}", "why": f"The form has no line for it. Add {yr.paise(other)} to goods or services"})
        s.set(P + f"{word}OtherDividendIncome", f"Dividend income{tail}", sub("oi_dividend"))
        s.set(P + f"{word}otherIncome", f"Interest income{tail}", sub("oi_interest"))
        s.set(P + ("coNonOperatingIncome" if c else "poNonOperatingIncome"), f"Other income{tail}", k.line("s_other_income", w) - sub("oi_dividend", "oi_interest"))
        s.set(P + f"{word}costOfMaterialConsumed", f"Cost of materials{tail}", k.line("s_materials", w))
        s.set(P + f"{word}purchaseOfStockInTrade", f"Purchases{tail}", k.line("s_purchases", w))
        moved = k.line("s_inv_change", w)
        by = {n: k.line(x, "pri", "subs") - k.line(x, "cur", "subs") for n, x in (("finishedGoods", "inv_finished"), ("workInProgress", "inv_wip"), ("stockInTrade", "inv_stock"))} if c else {}
        if not moved or by and sum(by.values()) == moved:
            for n in ("finishedGoods", "workInProgress", "stockInTrade"):
                s.set(P + word + n, f"Change in stock{tail}", by.get(n, D(0)) if moved else D(0))
        else:
            s.left.append({"cell": "", "what": f"Change in stock{tail}", "why": f"Split {yr.paise(moved)} into finished goods, work in progress and stock in trade"})
        audit, cover, power = sub("oe_audit"), sub("oe_insurance"), sub("oe_power")
        for n, what, v in (("employeeBenefitExpenses", "Employee benefit expenses", k.line("s_employee", w)), ("paymentOfAuditors", "Payment to auditors", audit), ("InsuranceExpenses", "Insurance", cover), ("powerAndFuel", "Power and fuel", power), ("financeCost", "Finance cost", k.line("s_finance", w)), ("deprecationExpenses", "Depreciation", k.line("s_depreciation", w)), ("otherExpenses", "Other expenses", k.line("s_other_exp", w) - audit - cover - power),
                           ("exceptionalItems", "Exceptional items", k.line("s_exceptional", w)), ("extraordinaryItems", "Extraordinary items", k.line("s_extraordinary", w)), ("deferredTax", "Deferred tax", sub("tax_deferred"))):
            s.set(P + word + n, what + tail, v)
        s.set(P + ("currentPeroidcurrentTax" if c else "previousPeriodcurrentTax"), f"Current tax{tail}", k.line("s_tax", w) - sub("tax_deferred"))
        profit = k.line("s_revenue", w) + k.line("s_other_income", w) - sum((k.line(f"s_{x}", w) for x in ("materials", "purchases", "inv_change", "employee", "finance", "depreciation", "other_exp", "exceptional", "extraordinary", "tax")), D(0))
        if profit != (k.s if c else k.b)["pat"]:
            s.look.append(f"The profit{tail} comes to {yr.paise(profit)} in the form and {yr.paise((k.s if c else k.b)['pat'])} in Financial statements. Check the lines.")
        if k.line("s_employee", w):
            s.look.append(f"Employee benefit expenses{tail} are in one figure. If the pay of the directors is in it, move that part to Managerial remuneration.")
    Q_ = "financialPM."
    s.set(Q_ + "proposedDividend", "Proposed dividend", f.dividend_total())
    s.set(Q_ + "rentPaid", "Rent paid", k.line("oe_rent", "cur", "subs"))
    s.set(Q_ + "incomeInForeignCurrency", "Income in foreign currency", f.num("fx_in"), INFO)
    s.set(Q_ + "expenditureInForeignCurrency", "Expenditure in foreign currency", f.num("fx_out"), INFO)
    for part in ("Before", "After"):
        for n in ("basic", "diluted"):
            for w in ("current",) if k.first else ("current", "previous"):
                s.set(f"{P}{w}{n}EarningsPerEquityShare{part}ExtraordinaryItems", f"Earnings per share, {n}{'' if w == 'current' else ', previous year'}", "", "Type it from the signed accounts")
    for n, what in (("basicEarningPerShare", "basic"), ("diluted", "diluted")):
        s.set(Q_ + n, f"Earnings per share, {what}", "", "Type it from the signed accounts")


# ---- the two extracts ------------------------------------------------------------------------------------------------------------------------------------
def _auditor(s: Sheet, k: Facts) -> None:
    for key, what in (("opinionOfTheAuditor1", "Opinion of the auditor"), ("basisOfOpinion1", "Basis of opinion"), ("emphasisOfMatter1", "Emphasis of matter"), ("keyAuditMatter1", "Key audit matters"), ("otherInformation1", "Other information"), ("mamagementResponsibility1", "Responsibilities of the management"), ("auditorResponsibility1", "Responsibilities of the auditor"), ("otherMattersAsPerRule11I", "Other matters under rule 11"),
                      ("reportOnLegalAndRegulatory1", "Report on other legal and regulatory requirements"), ("reportingOnInternetFinancialControls1", "Report on internal financial controls")):
        s.set(key, what, "", "Copy it from the signed Auditors' Report")
    told, remark = s.value("noOfQualification"), k.a.get("remark")
    if remark and told.isdigit() and (remark == "no") != (int(told) == 0):
        s.look.append(f"The MCA file has {told} remarks of the auditor, which does not go with your answer on the Auditors' report under Information.")
    _sign(s, k, "declaration.decalartionId")


def _board(s: Sheet, k: Facts) -> None:
    f, a = k.f, k.a
    site = a.get("site")
    s.set("webAddress", "Web address of the annual return", "" if site == "no" else site, "" if site == "no" else INFO)
    _boards(s, k, "BoardMeetingDetails", "noOfBoardMeetingHeld", ("dateOfMeeting", "totalNoOfDirectors", "noOfDirectorAttended"))
    duty = k.text("responsibility")
    s.set("directorResponsibilityStatement", "Directors' responsibility statement", duty if k.sec["responsibility"]["changed"] else DUTY)
    s.set("fraudReportedByAuditors", "Frauds reported by the auditors", k.text("fraud"), INFO)
    none = k.text("committees")
    s.set("disclosureOfStatementOnDecalaration", "Declaration by Independent Directors", none)
    s.set("disclosureForCompaniesOnDirectorAppointmentAndReumeration", "Policy on appointment and pay of directors", none)
    s.set("briefDetails", "Why section 186 transactions are not reportable", k.text("loans") if a.get("s186") == "no" else "", INFO)
    s.set("descriptionOfStateOfCompanyAffairs", "State of the company's affairs", k.text("affairs"), INFO)
    s.set("reserveDetails.briefDescription", "Amount carried to reserves", k.text("reserves"), INFO)
    s.set("reserveDetails.amount", "Amount carried to reserves", f.num("reserve"), INFO)
    s.set("dividendDetails.briefDescription", "Dividend", k.text("dividend"), INFO)
    s.set("dividendDetails.amount", "Dividend", f.dividend_total(), INFO)
    for key, sec, what in (("detailsOfMaterialChangesAndCommitment", "material", "Material changes after the year"), ("disclosureOfStementOnDevelopmentAndImplemetationOfRiskMgmt", "risk", "Risk management"), ("stmtRegBoardOpinion", "committees", "Opinion of the Board on Independent Directors"), ("detInResOfAdequacy", "controls", "Internal financial controls"), ("disWhetherMaintananceCRReq", "cost", "Cost records"), ("detProceedingPending", "ibc", "Insolvency proceedings"), ("detDiffBetweenValuationAmt", "ots", "One time settlement"),
                           ("rule8Disclosure.disclosureOfChangeInNatureOfBusiness", "nature", "Change in the nature of business"), ("rule8Disclosure.detailsOfSinificantAndMaterialOrderPassedByRegulator", "orders", "Orders of regulators and courts"), ("stmtIndicatingAnnualEval", "evaluation", "Annual evaluation of the Board"), ("stmtCompiledMaternityBenefit", "maternity", "Maternity Benefit Act")):
        s.set(key, what, k.text(sec), INFO)
    for key, row, what in (("detRegardEngyConserRule83A", 2, "Conservation of energy"), ("detRegardTechAbsorptionAsperRule83B", 4, "Technology absorption")):
        s.set(key, what, k.cell("energy", row), INFO)
    got, paid = k.cell("energy", 6), k.cell("energy", 7)
    s.set("detForeignExngeEarnOutgoAsPerRul83C", "Foreign exchange earned and spent", f"Foreign exchange earned: {got if got == 'Nil' or '[' in got else 'Rs. ' + got}. Foreign exchange outgo: {paid if paid == 'Nil' or '[' in paid else 'Rs. ' + paid}.", INFO)
    said = ""
    if k.s:
        was = "" if k.first else " (previous year {})"
        x = lambda n: yr.rs(k.s[n]) + was.format(yr.rs(k.b[n]))  # noqa: E731
        said = f"Revenue from operations {x('revenue')}; total income {x('income')}; profit or loss before tax {x('pbt')}; profit or loss after tax {x('pat')}."
    s.set("rule8Disclosure.disclsoreOfFinancialSummaryOrHighlight", "Financial summary", said, BOOKS)
    ch = yr.moved(f)
    s.set("rule8Disclosure.detailsOfDirectorsOrKeyManagerialAppointedOrresignedDuringYear", "Directors appointed or resigned", yr.joined(ch) + "." if ch else "No Director or Key Managerial Personnel was appointed or resigned during the year.")
    if a.get("deposits") == "no":
        for key in ("depositsAcceptedDuringYear", "depositsRemainedUnpaidOrUnclaimedAtEndOfYear", "amountOfDefaultInRepaymentOfDepositBeginingOfYear", "maximumAmountOfDefaultInRepaymentOfDepositDuringYear", "amountOfDefaultInRepaymentOfDepositEndOfYear", "noOfCasesOfDefaultInRepaymentOfDepositBeginingOfYear", "maximumNoOfCasesOfDefaultInRepaymentOfDepositDuringYear", "noOfCasesOfDefaultInRepaymentOfDepositEndOfYear"):
            s.set("rule8Disclosure." + key, "Deposits", 0)
    else:
        s.set("rule8Disclosure.depositsAcceptedDuringYear", "Deposits", "", "Answer on deposits under Information, or type the amounts" if not a.get("deposits") else "Type the amounts of the deposits")
    posh = k.text("posh").split(" The details of complaints")[0]
    s.set("stmtUnderSexualHarassAct", "Committee for complaints of sexual harassment", posh, INFO)
    for key, q, what in (("numOfSHComplaintsRcvd", "posh_in", "Complaints received"), ("numOfSHComplaintsDispOff", "posh_out", "Complaints disposed of"), ("numOfSHComplaintsBeyond90Days", "posh_left", "Complaints beyond 90 days"), ("numOfFemaleEmployee", "emp_f", "Women employed"), ("numOfMaleEmployee", "emp_m", "Men employed"), ("numOfTransEmployee", "emp_t", "Transgender persons employed")):
        v = f.num(q)
        s.set(key, what, None if v is None else int(v), INFO)
    _sign(s, k, "declaration.pan")
    _authority(s, k, "declaration.resolutionNo", "declaration.decalartionDate")
