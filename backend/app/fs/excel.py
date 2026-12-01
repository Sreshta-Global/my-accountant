"""The financial statements as one Excel workbook in which every figure is a live formula.

  Cover               the company, the period, the format and a linked list of contents
  Trial Balance       each ledger: Zoho's balance, adjustments, final balance, last year; and what it is mapped to
  Adjustments         the year-end entries
  Balance Sheet, Profit and Loss   each figure = the total of its note / schedule (the note number links to it)
  Note n / Sch n      sub-schedules: each ledger line = its Trial Balance row; sub-totals and totals are SUMs

So a number on the face of the Balance Sheet leads, by formulas, to its note, to the sub-schedule, to the ledger and
to Zoho's trial balance figure. Formulas are written with a placeholder for cells on other sheets and resolved once
every sheet is laid out.
"""

from __future__ import annotations

import io
import re
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

from app.fs.build import UNITS
from app.fs.catalog import ENTITY_TYPES, SUBS, format_of

HEAD = PatternFill("solid", fgColor="1F3A5F")
SOFT = PatternFill("solid", fgColor="EEF2F7")
WHITE = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)
TITLE = Font(bold=True, size=14)
LINK = Font(color="1F5FBF", underline="single")
NUM = '#,##0.00;(#,##0.00);"-"'
TOP = Border(top=Side(style="thin"))
TOTAL = Border(top=Side(style="thin"), bottom=Side(style="double"))
REF = re.compile(r"\{\{([^}]+)\}\}")
ADDR = re.compile(r"'(?:[^']|'')+'![A-Z]{1,3}\d+")
NUMBER = re.compile(r"-?\d+(\.\d+)?")


def _q(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


class Book:
    def __init__(self):
        self.wb = Workbook()
        self.syms: dict[str, str] = {}  # symbol -> "'Sheet'!C12" or an expression
        self.pending: list[tuple] = []  # (cell, template)

    def sheet(self, name: str, first=False):
        if first:
            ws = self.wb.active
            ws.title = name
        else:
            ws = self.wb.create_sheet(name)
        return ws

    def define(self, sym: str, ws, row: int, col: int) -> None:
        self.syms[sym] = f"{_q(ws.title)}!{get_column_letter(col)}{row}"

    def formula(self, ws, row: int, col: int, template: str, fmt=NUM, font=None, border=None) -> None:
        c = ws.cell(row=row, column=col)
        self.pending.append((c, template))
        c.number_format = fmt
        if font:
            c.font = font
        if border:
            c.border = border

    def value(self, sym: str, depth: int = 0) -> str:
        v = self.syms.get(sym, "0")
        if depth > 8:
            return "0"
        v = REF.sub(lambda m: self.value(m.group(1), depth + 1), v)
        return v if ADDR.fullmatch(v) or NUMBER.fullmatch(v) else f"({v})"

    def resolve(self) -> None:
        for c, t in self.pending:
            f = REF.sub(lambda m: self.value(m.group(1)), t)
            c.value = f if f.startswith("=") else "=" + f

    def save(self) -> bytes:
        self.resolve()
        for ws in self.wb.worksheets:
            _a4(ws)
        self.wb.calculation.fullCalcOnLoad = True
        buf = io.BytesIO()
        self.wb.save(buf)
        return buf.getvalue()


def _a4(ws) -> None:
    """Every sheet prints on A4: one page wide (as many pages tall as needed), heading rows repeated on each page,
    landscape only when the sheet is too wide to read in portrait, page numbers in the footer."""
    width = sum((ws.column_dimensions[get_column_letter(i)].width or 9) for i in range(1, ws.max_column + 1))
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "landscape" if width > 100 else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1 if ws.title in ("Balance Sheet", "Profit and Loss") else 0  # each statement on one page
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.5
    ws.page_margins.top = ws.page_margins.bottom = 0.6
    ws.page_margins.header = ws.page_margins.footer = 0.3
    if ws.freeze_panes:
        top = int("".join(ch for ch in ws.freeze_panes if ch.isdigit()) or 1) - 1
        if top >= 1:
            ws.print_title_rows = f"1:{top}"
    ws.print_area = f"A1:{get_column_letter(max(ws.max_column, 1))}{max(ws.max_row, 1)}"
    ws.oddFooter.left.text = "&A"
    ws.oddFooter.right.text = "Page &P of &N"


PAGE_ROWS = 46  # rows of normal height on a portrait A4 page with these margins


def _note_rows(sh: dict, inline: int = 12) -> int:
    """About how many rows a schedule takes on its sheet, to keep it on one page."""
    if sh.get("partners"):
        return 3 + sum(len(p["lines"]) + 3 for p in sh["partners"])
    n = 3
    for hd in sh["heads"]:
        n += 2 + len(hd["extras"])
        only = len(hd["subs"]) == 1 and len(hd["subs"][0]["ledgers"]) <= inline
        n += len(hd["subs"][0]["ledgers"]) if only else len(hd["subs"])
    return n + len(sh["extras"])


def _wrap(ws, *cols: int) -> None:
    for col in cols:
        for row in ws.iter_rows(min_col=col, max_col=col, min_row=4):
            for c in row:
                if isinstance(c.value, str):
                    c.alignment = Alignment(wrap_text=True, vertical="bottom", horizontal=c.alignment.horizontal)


def _hdr(ws, row: int, values: list[str], first_col: int = 1) -> None:
    for i, v in enumerate(values, start=first_col):
        c = ws.cell(row=row, column=i, value=v)
        c.fill, c.font = HEAD, WHITE
        c.alignment = Alignment(wrap_text=True, vertical="center")


def _widths(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def workbook(s, client_name: str, org_name: str, entity_type: str | None, result: dict, ledgers: list[dict], adjustments,
             profile: dict | None = None) -> bytes:
    """profile: what the client's statements print (id number, address, auditor, signatories); the set's settings hold the
    year's UDIN, place and date of signing under "sign"."""
    fmt = format_of(entity_type) or result.get("format")
    unit = int(result.get("unit") or (s.settings or {}).get("unit") or 1)
    cur_label = f"{s.period_to:%d-%b-%Y}"
    pri_label = f"{s.prior_to:%d-%b-%Y}" if s.prior_to else "Previous year"
    pl_cur = f"Year ended {cur_label}"
    pl_pri = f"Year ended {pri_label}"
    B = Book()
    note_word = "Schedule" if fmt == "firm" else "Note"
    if fmt == "llp":
        note_word = "Schedule"
    sheet_of = {sh["code"]: f"{note_word} {sh['no']}" for sh in result["schedules"]}
    plural = "Schedules" if note_word == "Schedule" else "Notes"
    link_of: dict[str, str] = {}  # schedule code -> "#'BS Schedules'!A12", filled as the schedules are laid out
    prof = profile or {}
    head = _Head(client_name, prof, fmt)

    # ---- cover ----
    cv = B.sheet("Cover", first=True)
    cv["A1"] = client_name
    cv["A1"].font = TITLE
    rows = [("Nature of entity", ENTITY_TYPES.get(entity_type, ("",))[0]), ("Books", org_name),
            ("Period", f"{s.period_from:%d-%b-%Y} to {s.period_to:%d-%b-%Y}"),
            ("Comparative", f"{s.prior_from:%d-%b-%Y} to {s.prior_to:%d-%b-%Y}" if s.prior_from else "None"),
            ("Format", {"schedule3": "Schedule III, Division I (Companies Act, 2013)", "llp": "LLP (Form 8 / ICAI technical guide)",
                        "firm": "Partnership / proprietorship (usual Indian format)"}.get(fmt, fmt)),
            ("Amounts", UNITS.get(unit, "₹")), ("Status", "Final" if s.status == "final" else "Draft"),
            ("Source", "Zoho Books trial balance, mapped and adjusted in My Accountant")]
    for i, (k, v) in enumerate(rows, start=3):
        cv.cell(row=i, column=1, value=k).font = BOLD
        cv.cell(row=i, column=2, value=v)
    r0 = len(rows) + 4
    cv.cell(row=r0, column=1, value="Contents").font = BOLD
    contents = ["Balance Sheet", "Profit and Loss"] + [sh["code"] for sh in result["schedules"]] + ["Trial Balance", "Adjustments"]
    titles = {sh["code"]: sh["title"] for sh in result["schedules"]}
    cover_links = []
    for i, name in enumerate(contents, start=r0 + 1):
        c = cv.cell(row=i, column=1, value=sheet_of.get(name, name))
        c.font = LINK
        cover_links.append((c, name))
        cv.cell(row=i, column=2, value=titles.get(name, ""))
    w = result.get("warnings") or []
    if w:
        r = r0 + len(contents) + 2
        cv.cell(row=r, column=1, value="Points to check").font = BOLD
        for j, t in enumerate(w, start=r + 1):
            cv.cell(row=j, column=1, value="•")
            cv.cell(row=j, column=2, value=t).alignment = Alignment(wrap_text=True)
    _widths(cv, [22, 66])
    for row in cv.iter_rows(min_col=2, max_col=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    # sheet order: statements, schedules, sub-schedules, then the TB
    bs_ws = B.sheet("Balance Sheet")
    pl_ws = B.sheet("Profit and Loss")
    sch_ws = {"bs": B.sheet(f"BS {plural}"), "pl": B.sheet(f"PL {plural}")}
    sub_ws = {"bs": B.sheet(f"BS Sub {plural}"), "pl": B.sheet(f"PL Sub {plural}")}
    ppe_res = result.get("ppe") or {}
    ppe_ws = B.sheet("PPE Schedule") if ppe_res else None
    tb_ws = B.sheet("Trial Balance")
    adj_ws = B.sheet("Adjustments")

    # ---- trial balance ----
    tb_ws["A1"] = f"{client_name}: trial balance as on {cur_label}"
    tb_ws["A1"].font = TITLE
    _hdr(tb_ws, 3, ["Ledger", "Code", "Zoho type", "Mapped to", "Schedule", "Debit", "Credit", "Adjustment Dr", "Adjustment Cr",
                    "Final (Dr + / Cr -)", f"{pri_label} Debit", f"{pri_label} Credit", f"{pri_label} (Dr + / Cr -)"])
    tb_row: dict[str, int] = {}
    r = 4
    head_title = {}
    for sh in result["schedules"]:
        for hd in sh["heads"]:
            head_title[hd["head"]] = f"{sheet_of[sh['code']]}: {hd['title']}"
    for lg in ledgers:
        adj_dr = adj_cr = Decimal(0)
        a = Decimal(lg.get("adj") or 0)
        adj_dr, adj_cr = (a, Decimal(0)) if a > 0 else (Decimal(0), -a)
        sub = lg.get("sub")
        vals = [lg["name"], lg.get("code"), lg.get("type"), SUBS[sub][1] if sub in SUBS else "NOT MAPPED",
                head_title.get(SUBS[sub][0], "") if sub in SUBS else "", float(lg.get("tb_debit") or 0), float(lg.get("tb_credit") or 0),
                float(adj_dr), float(adj_cr)]
        for i, v in enumerate(vals, start=1):
            c = tb_ws.cell(row=r, column=i, value=v)
            if i >= 6:
                c.number_format = NUM
        if sub not in SUBS:
            tb_ws.cell(row=r, column=4).font = Font(bold=True, color="C00000")
        tb_ws.cell(row=r, column=10, value=f"=F{r}-G{r}+H{r}-I{r}").number_format = NUM
        tb_ws.cell(row=r, column=11, value=float(lg.get("pri_debit") or 0)).number_format = NUM
        tb_ws.cell(row=r, column=12, value=float(lg.get("pri_credit") or 0)).number_format = NUM
        tb_ws.cell(row=r, column=13, value=f"=K{r}-L{r}").number_format = NUM
        tb_row[lg["key"]] = r
        r += 1
    last = r - 1
    tb_ws.cell(row=r, column=1, value="Total").font = BOLD
    for col in range(6, 14):
        L = get_column_letter(col)
        c = tb_ws.cell(row=r, column=col, value=f"=SUM({L}4:{L}{last})" if last >= 4 else 0)
        c.number_format, c.font, c.border = NUM, BOLD, TOTAL
    tb_ws.freeze_panes = "B4"
    tb_ws.auto_filter.ref = f"A3:M{max(last, 4)}"
    _widths(tb_ws, [36, 8, 14, 30, 24, 14, 14, 13, 13, 15, 14, 14, 15])
    _wrap(tb_ws, 1, 4, 5)

    def ledger_formula(key: str, sign: int, col: str) -> str:
        rr = tb_row.get(key)
        if not rr:
            return "0"
        c = "J" if col == "cur" else "M"
        s_ = "" if sign == 1 else "-"
        return f"{s_}{_q(tb_ws.title)}!{c}{rr}" + (f"/{unit}" if unit != 1 else "")

    # ---- adjustments ----
    adj_ws["A1"] = "Year-end adjustments"
    adj_ws["A1"].font = TITLE
    _hdr(adj_ws, 3, ["Entry", "Date", "Narration", "Ledger", "Debit", "Credit"])
    r = 4
    for a in adjustments:
        for ln in a.lines:
            for i, v in enumerate([a.entry_no, a.date, a.narration, ln["name"], float(ln["debit"]) if ln.get("debit") else None,
                                   float(ln["credit"]) if ln.get("credit") else None], start=1):
                c = adj_ws.cell(row=r, column=i, value=v)
                if i == 2:
                    c.number_format = "DD-MMM-YYYY"
                if i >= 5:
                    c.number_format = NUM
            r += 1
    if r == 4:
        adj_ws.cell(row=4, column=1, value="No adjustments")
    _widths(adj_ws, [8, 13, 60, 44, 15, 15])

    # ---- schedules and sub-schedules: stacked, several to an A4 page ----
    tb_link = lambda key: f"#{_q(tb_ws.title)}!A{tb_row[key]}" if key in tb_row else None  # noqa: E731
    period = {"bs": (f"As at {cur_label}", f"As at {pri_label}"), "pl": (pl_cur, pl_pri)}
    stack = {}
    for k in ("bs", "pl"):
        for ws, what in ((sch_ws[k], plural), (sub_ws[k], f"Sub-{plural.lower()}")):
            top = head.put(ws, f"{what.upper()} FORMING PART OF THE {'BALANCE SHEET' if k == 'bs' else 'PROFIT AND LOSS ACCOUNT'}",
                           cols=4)
            _hdr(ws, top, ["Particulars", "", *period[k]])
            ws.cell(row=top + 1, column=3, value=f"Amount in {UNITS.get(unit, '₹')}").alignment = Alignment(horizontal="right")
            ws.cell(row=top + 1, column=4, value=f"Amount in {UNITS.get(unit, '₹')}").alignment = Alignment(horizontal="right")
            ws.freeze_panes = f"A{top + 2}"
            stack[ws.title] = _Stack(ws, top + 3, PAGE_ROWS - (top + 1))

    def ledger_line(ws, r, label, lg, coef=1, indent="   "):
        c = ws.cell(row=r, column=1, value=f"{indent}{label}")
        link = tb_link(lg["key"])
        if link:  # clicking the name opens its Trial Balance row; nothing extra is printed
            c.hyperlink = link
        for col, ci in (("cur", 3), ("pri", 4)):
            f = ledger_formula(lg["key"], int(lg["sign"]), col)
            B.formula(ws, r, ci, "=" + (f if coef == 1 else f"({f})*{coef}"))

    def total_line(ws, r, label, cells, border=TOTAL, extra=()):
        ws.cell(row=r, column=1, value=label).font = BOLD
        for ci in (3, 4):
            L = get_column_letter(ci)
            expr = "+".join(f"{L}{x}" for x in cells) or "0"
            expr += "".join(f"{'+' if k > 0 else '-'}{L}{x}" for x, k in extra)
            B.formula(ws, r, ci, "=" + expr, font=BOLD, border=border)

    def sub_schedule(k, sh, sb):
        """The ledgers behind one line of a schedule, on the sub-schedule sheet; returns the link to them."""
        ws = sub_ws[k]
        r = stack[ws.title].place(len(sb["ledgers"]) + 3)
        t = ws.cell(row=r, column=1, value=f"{sb['label']} ({note_word} {sh['no']})")
        t.font, t.hyperlink = BOLD, link_of[sh["code"]]
        start = r + 1
        for i, lg in enumerate(sb["ledgers"]):
            ledger_line(ws, start + i, lg["name"], lg, indent="")
        end = start + len(sb["ledgers"]) - 1
        ws.cell(row=end + 1, column=1, value="Total").font = BOLD
        for ci in (3, 4):
            L = get_column_letter(ci)
            B.formula(ws, end + 1, ci, f"=SUM({L}{start}:{L}{end})", font=BOLD, border=TOTAL)
            B.define(f"subsch:{sb['sub']}:{'cur' if ci == 3 else 'pri'}", ws, end + 1, ci)
        stack[ws.title].done(end + 3)
        return f"#{_q(ws.title)}!A{r}"

    INLINE = 12  # a schedule of one kind of ledger lists up to this many ledgers itself; more go to a sub-schedule
    ppe_row = 1
    for sh in result["schedules"]:
        if sh["code"] in ppe_res:  # fixed assets: the columnar schedule on its own (landscape) sheet
            link_of[sh["code"]] = f"#{_q(ppe_ws.title)}!A{ppe_row}"
            ppe_row = _ppe_table(B, ppe_ws, ppe_row, ppe_res[sh["code"]], sh, head, note_word, s, ledger_formula, unit)
            continue
        k = sh.get("nature", "bs")
        ws = sch_ws[k]
        r = stack[ws.title].place(_note_rows(sh, INLINE))
        link_of[sh["code"]] = f"#{_q(ws.title)}!A{r}"
        t = ws.cell(row=r, column=1, value=f"{note_word.upper()} {sh['no']}: {sh['title']}")
        t.font, t.hyperlink = BOLD, f"#{_q('Balance Sheet' if k == 'bs' else 'Profit and Loss')}!A1"
        r += 1
        if sh.get("partners"):  # partners' current accounts, partner by partner
            block_cells = []
            for i, pb in enumerate(sh["partners"]):
                ws.cell(row=r, column=1, value=f"{pb['name']} ({D_(pb['share'])}%)").font = BOLD
                r += 1
                start = r
                for ln in pb["lines"]:
                    if ln.get("ledger"):
                        ledger_line(ws, r, ln["label"], ln["ledger"], coef=_coef(ln["coef"]))
                    else:
                        ws.cell(row=r, column=1, value=f"   {ln['label']}")
                        for col, ci in (("cur", 3), ("pri", 4)):
                            B.formula(ws, r, ci, "=({{calc:" + ln["calc"] + ":" + col + "}})*" + _coef(ln["coef"]))
                    r += 1
                letter = chr(65 + i)
                for ci in (3, 4):
                    L = get_column_letter(ci)
                    B.formula(ws, r, ci, f"=SUM({L}{start}:{L}{r - 1})" if r > start else "=0", font=BOLD, border=TOP)
                ws.cell(row=r, column=1, value=f"Total ({letter})").font = BOLD
                block_cells.append(r)
                r += 2
            total_line(ws, r, f"Total ({' + '.join(chr(65 + i) for i in range(len(block_cells)))})", block_cells)
            for col, ci in (("cur", 3), ("pri", 4)):
                B.define(f"head:partner_current:{col}", ws, r, ci)
                B.define(f"sched:{sh['code']}:{col}", ws, r, ci)
            stack[ws.title].done(r + 2)
            continue
        live = [h for h in sh["heads"] if h["subs"] or h["extras"] or Decimal(h["cur"]) or Decimal(h["pri"])]
        multi = len(live) > 1 or bool(sh["extras"])
        head_cells = []
        for hd in live:
            if multi:
                ws.cell(row=r, column=1, value=hd["title"]).font = BOLD
                r += 1
            line_cells = []
            only = len(hd["subs"]) == 1 and len(hd["subs"][0]["ledgers"]) <= INLINE
            for j, sb in enumerate(hd["subs"]):
                n = len(sb["ledgers"])
                if only:  # one kind of ledger: list them in the schedule itself
                    for lg in sb["ledgers"]:
                        ledger_line(ws, r, lg["name"], lg, indent="")
                        line_cells.append(r)
                        r += 1
                    continue
                label = f"({chr(97 + j)}) {sb['label']}"
                if n == 1:
                    lg = sb["ledgers"][0]
                    ledger_line(ws, r, f"{label}" + (f": {lg['name']}" if lg["name"].lower() != sb["label"].lower() else ""), lg, indent="")
                else:
                    ws.cell(row=r, column=1, value=label).hyperlink = sub_schedule(k, sh, sb)
                    for col, ci in (("cur", 3), ("pri", 4)):
                        B.formula(ws, r, ci, "={{subsch:" + sb["sub"] + ":" + col + "}}")
                for col, ci in (("cur", 3), ("pri", 4)):
                    B.define(f"sub:{sb['sub']}:{col}", ws, r, ci)
                line_cells.append(r)
                r += 1
            extra_cells = []
            for e in hd["extras"]:
                ws.cell(row=r, column=1, value=e["label"])
                for col, ci in (("cur", 3), ("pri", 4)):
                    B.formula(ws, r, ci, "={{calc:" + e["calc"] + ":" + col + "}}")
                extra_cells.append((r, e.get("coef", 1)))
                r += 1
            total_line(ws, r, f"Total: {hd['title']}" if multi else "Total", line_cells, border=TOP if multi else TOTAL,
                       extra=extra_cells)
            if only and hd["subs"]:
                for col, ci in (("cur", 3), ("pri", 4)):
                    B.define(f"sub:{hd['subs'][0]['sub']}:{col}", ws, r, ci)
            for col, ci in (("cur", 3), ("pri", 4)):
                B.define(f"head:{hd['head']}:{col}", ws, r, ci)
            head_cells.append(r)
            r += 2 if multi else 1
        sched_extra = []
        for e in sh["extras"]:
            ws.cell(row=r, column=1, value=e["label"])
            for col, ci in (("cur", 3), ("pri", 4)):
                B.formula(ws, r, ci, "={{calc:" + e["calc"] + ":" + col + "}}")
            sched_extra.append((r, e.get("coef", 1)))
            r += 1
        if multi or not head_cells:
            total_line(ws, r, f"Total: {sh['title']}", head_cells, extra=sched_extra)
            for col, ci in (("cur", 3), ("pri", 4)):
                B.define(f"sched:{sh['code']}:{col}", ws, r, ci)
        else:
            r = head_cells[-1]
            for col, ci in (("cur", 3), ("pri", 4)):
                B.define(f"sched:{sh['code']}:{col}", ws, r, ci)
        stack[ws.title].done(r + 2)
    for ws in (*sch_ws.values(), *sub_ws.values()):
        _widths(ws, [58, 1, 16, 16])
        _wrap(ws, 1)
        ws.sheet_view.showGridLines = False
        if ws.max_row <= stack[ws.title].first:
            ws.cell(row=stack[ws.title].first, column=1, value="Nothing to show")
    if ppe_ws is not None:
        ppe_ws.sheet_view.showGridLines = False
    for c, name in cover_links:
        c.hyperlink = link_of.get(name) or f"#{_q(name)}!A1"

    # stock and profit symbols used by the notes and statements
    calc = result["calc"]
    for col in ("cur", "pri"):
        known = bool((calc.get("opening_known") or {}).get(col))
        B.syms[f"calc:closing_stock:{col}"] = "{{head:inventories:" + col + "}}"
        B.syms[f"calc:closing_face:{col}"] = "{{head:inventories:" + col + "}}" if known else "0"
        src = (calc.get("opening_source") or {}).get(col)
        if src == "prior" and col == "cur":
            B.syms["calc:opening_stock:cur"] = "{{head:inventories:pri}}"
        elif src == "typed":
            B.syms[f"calc:opening_stock:{col}"] = f"{(Decimal(calc['opening_stock'][col]) / unit).normalize():f}"
        else:
            B.syms[f"calc:opening_stock:{col}"] = "0"

    # ---- statements ----
    st = result["statements"]
    sign = (s.settings or {}).get("sign") or {}
    for ws, stmt, title, ch, ph in ((bs_ws, st["bs"], f"BALANCE SHEET AS AT {s.period_to:%d %B %Y}".upper(), f"As at {cur_label}",
                                     f"As at {pri_label}"),
                                    (pl_ws, st["pl"], f"{st['pl']['title']} for the year ended {s.period_to:%d %B %Y}".upper(), pl_cur,
                                     pl_pri)):
        end = _statement(B, ws, stmt, head, title, ch, ph, link_of, note_word, unit)
        _signatures(ws, end + 1, fmt, client_name, prof, sign, note_word, wide=stmt["layout"] != "vertical")
    return B.save()


def _ppe_table(B: Book, ws, r: int, p: dict, sh: dict, head, note_word: str, s, ledger_formula, unit: int) -> int:
    """Property, plant and equipment (or intangible assets) in the columnar form: asset classes across, gross block,
    depreciation and net block down, over both years. Returns the next free row."""
    classes = p["classes"]
    n = len(classes)
    tcol = 2 + n  # the Total column
    last = get_column_letter(tcol)
    if r == 1:
        r = head.put(ws, f"{note_word.upper()} {sh['no']}: {sh['title']}".upper(), cols=tcol) - 1
    else:
        r += 1
        ws.cell(row=r, column=1, value=f"{note_word.upper()} {sh['no']}: {sh['title']}".upper()).font = BOLD
        r += 1
    ws.cell(row=r, column=tcol, value=f"(Amount in {UNITS.get(unit, '₹')})").alignment = Alignment(horizontal="right")
    r += 1
    _hdr(ws, r, ["Particulars", *[c["label"] for c in classes], "Total"])
    r += 1
    pf = f"{s.prior_from:%-d %B %Y}" if s.prior_from else "the start of last year"
    pt = f"{s.prior_to:%-d %B %Y}" if s.prior_to else "the end of last year"
    ct = f"{s.period_to:%-d %B %Y}"
    known = p["prior_known"]

    def tb_sum(ledgers, col, neg=False):
        parts = [ledger_formula(lg["key"], int(lg["sign"]), col) for lg in ledgers]
        f = "+".join(parts) or "0"
        return f"=-({f})" if neg else f"={f}"

    def num(v):
        return float(Decimal(str(v)) / unit)

    def put(row, ci, value=None, formula=None, bold=False, border=None):
        c = ws.cell(row=row, column=ci)
        if formula is not None:
            B.formula(ws, row, ci, formula, font=BOLD if bold else None, border=border)
        elif value is not None:
            c.value = value
            c.number_format = NUM
            if bold:
                c.font = BOLD
            if border:
                c.border = border
        return c

    def block(title, items, ledgers_of, neg, per_class=True):
        """items: [(col_index, data with cur/pri movements, ledgers)]; writes the seven movement rows; returns {date: row}."""
        nonlocal r
        ws.cell(row=r, column=1, value=title).font = BOLD
        r += 1
        rows = {}
        for key, label in (("p_open", f"At {pf}"), ("p_add", "Additions"), ("p_ded", "Deductions / adjustments"), ("p_close", f"At {pt}"),
                           ("c_add", "Additions" if not neg else "Charge for the year"), ("c_ded", "Deductions / adjustments"),
                           ("c_close", f"At {ct}")):
            if neg and key == "p_add":
                label = "Charge for the year"
            ws.cell(row=r, column=1, value=label).font = BOLD if key.endswith("close") else Font()
            rows[key] = r
            r += 1
        for ci, d, lgs in items:
            L = get_column_letter(ci)
            R = rows
            if known:
                put(R["p_open"], ci, num(d["pri"]["open"]))
                put(R["p_ded"], ci, num(d["pri"]["ded"]))
                put(R["p_add"], ci, formula=f"={L}{R['p_close']}-{L}{R['p_open']}+{L}{R['p_ded']}")
            if lgs is not None:
                put(R["p_close"], ci, formula=tb_sum(lgs, "pri", neg), bold=True, border=TOP)
                put(R["c_close"], ci, formula=tb_sum(lgs, "cur", neg), bold=True, border=TOP)
            else:
                put(R["p_close"], ci, num(d["pri"]["close"]), bold=True, border=TOP)
                put(R["c_close"], ci, num(d["cur"]["close"]), bold=True, border=TOP)
            put(R["c_ded"], ci, num(d["cur"]["ded"]))
            put(R["c_add"], ci, formula=f"={L}{R['c_close']}-{L}{R['p_close']}+{L}{R['c_ded']}")
        return rows

    items = [(2 + i, c, c["ledgers"]) for i, c in enumerate(classes)]
    g = block("Gross block", items, None, neg=False)
    for key, row in g.items():  # Total column: the sum across
        if not known and key in ("p_open", "p_add", "p_ded"):
            continue
        put(row, tcol, formula=f"=SUM(B{row}:{get_column_letter(tcol - 1)}{row})" if n else "=0", bold=key.endswith("close"),
            border=TOP if key.endswith("close") else None)
    r += 1
    dep_title = "Accumulated depreciation" if p["head"] == "ppe" else "Accumulated amortisation"
    split = p.get("dep_classes")
    if split:  # from the fixed asset register, which agrees with the books: class by class, the Total adds across
        zero = {"open": 0, "add": 0, "ded": 0, "close": 0}
        items = []
        for i, c in enumerate(classes):
            v = split.get(c["sub"]) or {}
            cur = v.get("cur") or zero
            items.append((2 + i, {"cur": cur, "pri": v.get("pri") or {**zero, "close": cur["open"]}}, None))
        d = block(dep_title, items, None, neg=True)
        for key, row in d.items():
            if not known and key in ("p_open", "p_add", "p_ded"):
                continue
            put(row, tcol, formula=f"=SUM(B{row}:{get_column_letter(tcol - 1)}{row})" if n else "=0", bold=key.endswith("close"),
                border=TOP if key.endswith("close") else None)
    else:
        d = block(dep_title, [(tcol, p["dep"], p["dep"]["ledgers"])], None, neg=True)
    r += 1
    ws.cell(row=r, column=1, value="Net block").font = BOLD
    r += 1
    net = {}
    for key, label in (("p_close", f"At {pt}"), ("c_close", f"At {ct}")):
        ws.cell(row=r, column=1, value=label).font = BOLD
        for i in range(n):
            L = get_column_letter(2 + i)
            if split:
                put(r, 2 + i, formula=f"={L}{g[key]}-{L}{d[key]}", bold=True)
            elif len(classes) == 1:
                put(r, 2 + i, formula=f"={L}{g[key]}-{last}{d[key]}", bold=True)
        put(r, tcol, formula=f"={last}{g[key]}-{last}{d[key]}", bold=True, border=TOTAL)
        net[key] = r
        r += 1
    if split:
        ws.cell(row=r, column=1, value=f"{dep_title.split()[1].capitalize()} by class is taken from the fixed asset "
                "register.").font = Font(italic=True, size=9)
        r += 1
    elif len(classes) > 1:
        ws.cell(row=r, column=1, value=f"{dep_title.split()[1].capitalize()} is kept in the books as one figure, so it is shown "
                "in the Total column only.").font = Font(italic=True, size=9)
        r += 1
    B.define(f"sched:{sh['code']}:cur", ws, net["c_close"], tcol)
    B.define(f"sched:{sh['code']}:pri", ws, net["p_close"], tcol)
    B.define(f"head:{p['head']}:cur", ws, net["c_close"], tcol)
    B.define(f"head:{p['head']}:pri", ws, net["p_close"], tcol)
    _widths(ws, [34, *[13] * n, 15])
    _wrap(ws, 1)
    for ci in range(2, tcol + 1):
        ws.cell(row=g["p_open"] - 2, column=ci).alignment = Alignment(wrap_text=True, horizontal="center", vertical="center")
    return r + 1


def D_(v) -> str:
    return f"{Decimal(str(v)).normalize():f}"


def _coef(v) -> str:
    return f"{Decimal(str(v)).normalize():f}"


class _Head:
    """The heading every printed page carries: name, identification number, address, then the title."""

    def __init__(self, client: str, prof: dict, fmt: str | None):
        self.lines = [client.upper()]
        if prof.get("id_no"):
            what = {"llp": "A Limited Liability Partnership with LLP Identification No.", "schedule3": "CIN:"}.get(fmt or "", "Registration No.")
            self.lines.append(f"({what} {prof['id_no']})")
        if prof.get("address"):
            self.lines.append(" ".join(str(prof["address"]).split()))

    def put(self, ws, title: str, cols: int) -> int:
        """Writes the heading; returns the row for the column headings."""
        for i, t in enumerate([*self.lines, title], start=1):
            c = ws.cell(row=i, column=1, value=t)
            c.font = TITLE if i == 1 else BOLD if t == title else Font(italic=True)
            c.alignment = Alignment(horizontal="center")
            ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=cols)
        return len(self.lines) + 3


class _Stack:
    """Lays blocks one after another on a sheet, starting a block on a fresh page when it would not fit on this one."""

    def __init__(self, ws, first: int, page_rows: int):
        self.ws, self.first, self.r, self.page_rows, self.page_top = ws, first, first, page_rows, first

    def place(self, size: int) -> int:
        while self.r - self.page_top >= self.page_rows:
            self.page_top += self.page_rows
        if self.r > self.page_top and self.r - self.page_top + size > self.page_rows and size <= self.page_rows:
            self.ws.row_breaks.append(Break(id=self.r - 1))
            self.page_top = self.r
        return self.r

    def done(self, next_row: int) -> None:
        self.r = next_row


def _signatures(ws, r: int, fmt: str | None, client: str, prof: dict, sign: dict, note_word: str, wide: bool) -> None:
    """Accounting policies reference, "As per our report of even date", the auditor and the partners / directors."""
    aud = prof.get("auditor") or {}
    people = prof.get("signatories") or []
    r += 1
    if fmt in ("llp", "schedule3"):
        ws.cell(row=r, column=2, value="Background and significant accounting policies" if fmt == "llp" else
                "Corporate information and significant accounting policies")
        ws.cell(row=r, column=3, value="1 & 2").alignment = Alignment(horizontal="center")
        r += 2
    if not (aud.get("firm") or people):
        return
    a_col, p_cols = (2, [7, 9]) if wide else (2, [4, 5])
    if aud.get("firm"):
        ws.cell(row=r, column=a_col, value="As per our report of even date")
    ws.cell(row=r + 1, column=p_cols[0], value=f"For {client}").font = BOLD
    r += 1
    if aud.get("firm"):
        for i, t in enumerate([f"For {aud['firm']}", "Chartered Accountants", f"FRN: {aud.get('frn') or ''}"]):
            ws.cell(row=r + i, column=a_col, value=t).font = BOLD if i == 0 else Font()
    r += 5  # room to sign
    did = {"llp": "DPIN", "schedule3": "DIN"}.get(fmt or "")
    a_lines = [aud.get("name") or "", aud.get("designation") or "", f"Membership No: {aud.get('membership_no') or ''}",
               f"UDIN: {sign.get('udin') or ''}"] if aud.get("firm") else []
    rows_used = len(a_lines)
    for i, p in enumerate(people):
        col = p_cols[i % 2]
        base = r + (i // 2) * 7
        lines = [p.get("name") or "", p.get("designation") or ("Designated Partner" if fmt == "llp" else "Director" if fmt == "schedule3" else "Partner")]
        if did and p.get("din"):
            lines.append(f"{did}: {p['din']}")
        for j, t in enumerate(lines):
            ws.cell(row=base + j, column=col, value=t).font = BOLD if j == 0 else Font()
            ws.cell(row=base + j, column=col).alignment = Alignment(wrap_text=True, vertical="top")
        rows_used = max(rows_used, (i // 2) * 7 + len(lines))
    for j, t in enumerate(a_lines):
        ws.cell(row=r + j, column=a_col, value=t).font = BOLD if j == 0 else Font()
    r += rows_used + 1
    for t in (f"Place: {sign.get('place') or ''}", f"Date: {sign.get('date') or ''}"):
        ws.cell(row=r, column=a_col, value=t)
        r += 1


def _statement(B: Book, ws, stmt: dict, head: _Head, title: str, cur_h: str, pri_h: str, sheet_of: dict, note_word: str,
               unit: int) -> int:
    """Lays a statement out under the heading; returns its last row."""
    amt = f"Amount in {UNITS.get(unit, '₹')}"
    if stmt["layout"] == "vertical":
        h = head.put(ws, title, cols=5)
        _hdr(ws, h, ["", "Particulars", note_word, cur_h, pri_h])
        for ci in (4, 5):
            ws.cell(row=h + 1, column=ci, value=amt).alignment = Alignment(horizontal="right")
        rows = _shown_rows(stmt["rows"])
        _rows(B, ws, rows, start=h + 2, cols=(1, 2, 3, 4, 5), sheet_of=sheet_of, name=stmt.get("title", title))
        _widths(ws, [5, 50, 9, 16, 16])
        _wrap(ws, 2)
        end = h + 1 + len(rows)
    else:
        h = head.put(ws, title, cols=9)
        _hdr(ws, h, [pri_h, stmt["left_title"], note_word[:3] + ".", cur_h, "", pri_h, stmt["right_title"], note_word[:3] + ".", cur_h])
        ws.cell(row=h, column=5).fill = PatternFill(fill_type=None)
        left, right = _align(stmt["left"], stmt["right"])
        _rows(B, ws, left, start=h + 1, cols=(None, 2, 3, 4, 1), sheet_of=sheet_of, name="L", tform=True)
        _rows(B, ws, right, start=h + 1, cols=(None, 7, 8, 9, 6), sheet_of=sheet_of, name="R", tform=True)
        _widths(ws, [13, 32, 5, 14, 1, 13, 32, 5, 14])
        _wrap(ws, 2)
        _wrap(ws, 7)
        end = h + max(len(left), len(right))
        h -= 1
    ws.freeze_panes = f"A{h + 2}"
    ws.sheet_view.showGridLines = False
    return end


def _shown_rows(rows):
    return rows


def _align(left: list[dict], right: list[dict]) -> tuple[list, list]:
    """Pad the shorter side of each block so that the totals of a T-form account sit on the same row."""
    def blocks(rows):
        out, cur = [], []
        for r in rows:
            cur.append(r)
            if r["kind"] in ("total", "blank"):
                out.append(cur)
                cur = []
        if cur:
            out.append(cur)
        return out
    lb, rb = blocks(left), blocks(right)
    L, R = [], []
    for i in range(max(len(lb), len(rb))):
        a = lb[i] if i < len(lb) else []
        b = rb[i] if i < len(rb) else []
        n = max(len(a), len(b))
        pad = lambda x: x[:-1] + [None] * (n - len(x)) + x[-1:] if x and x[-1]["kind"] in ("total", "blank") else x + [None] * (n - len(x))  # noqa: E731
        L += pad(a)
        R += pad(b)
    return L, R


def _rows(B: Book, ws, rows: list, start: int, cols: tuple, sheet_of: dict, name: str, tform=False) -> None:
    c_no, c_lab, c_note, c_cur, c_pri = cols
    at: dict[str, int] = {}
    order: list[str] = []
    for i, r in enumerate(rows):
        if r is None:
            continue
        at[r["id"]] = start + i
    for i, r in enumerate(rows):
        if r is None:
            continue
        rr = start + i
        order.append(r["id"])
        if c_no and r.get("no"):
            ws.cell(row=rr, column=c_no, value=r["no"])
        lab = ws.cell(row=rr, column=c_lab, value=("   " * int(r.get("level") or 0)) + (r.get("label") or ""))
        if r["kind"] in ("section", "group", "total", "subtotal"):
            lab.font = BOLD
        if r["kind"] in ("section", "group", "blank"):
            continue
        target = r.get("sched") or r.get("note_sched")
        if r.get("note") and target in sheet_of:
            n = ws.cell(row=rr, column=c_note, value=r["note"])
            n.hyperlink = sheet_of[target]  # clickable, printed as a plain number
            n.alignment = Alignment(horizontal="center")
        for col, ci in (("cur", c_cur), ("pri", c_pri)):
            L = get_column_letter(ci)
            if r.get("sched"):
                t = "={{sched:" + r["sched"] + ":" + col + "}}"
            elif r.get("subref"):
                t = "={{sub:" + r["subref"] + ":" + col + "}}"
            elif r.get("calc"):
                k = r.get("coef", 1)
                t = ("=" if k > 0 else "=-") + "{{calc:" + r["calc"] + ":" + col + "}}"
            elif r.get("gp"):
                t = "=MAX(0," + _lin(r.get("expr_gp") or [], at, L, B, col) + ")"
            elif r.get("ref"):
                t = "={{row:" + r["ref"] + ":" + col + "}}"
            elif r.get("sumall") or r.get("sumfrom"):
                ids = order[:-1]
                if r.get("sumfrom"):
                    ids = ids[ids.index(r["sumfrom"]):] if r["sumfrom"] in ids else ids
                else:
                    # from the start of this block (after the last blank or total)
                    blk = []
                    for x in ids:
                        rx = next(y for y in rows if y and y["id"] == x)
                        if rx["kind"] in ("total", "blank"):
                            blk = []
                        else:
                            blk.append(x)
                    ids = blk
                t = "=" + ("+".join(f"{L}{at[x]}" for x in ids) or "0")
            elif r.get("expr") is not None:
                t = "=" + _lin(r["expr"], at, L, B, col)
            else:
                t = "=0"
            B.formula(ws, rr, ci, t, font=BOLD if r["kind"] in ("total", "subtotal") else None,
                      border=TOTAL if r["kind"] == "total" else TOP if r["kind"] == "subtotal" else None)
            B.define(f"row:{r['id']}:{col}", ws, rr, ci)
            if r.get("defines"):
                B.define(f"calc:{r['defines']}:{col}", ws, rr, ci)
    # the firm's T-form P&L: profit = net profit less net loss
    if tform and "np" in at and "calc:profit_pos:cur" in B.syms:
        for col in ("cur", "pri"):
            B.syms[f"calc:profit:{col}"] = "{{calc:profit_pos:" + col + "}}-{{calc:profit_neg:" + col + "}}"


def _lin(parts, at, L, B, col) -> str:
    out = ""
    for rid, k in parts:
        if rid in at:
            ref = f"{L}{at[rid]}"
        else:
            ref = "{{row:" + rid + ":" + col + "}}"
        out += ("+" if k > 0 else "-") + ref
    return (out[1:] if out.startswith("+") else out) or "0"
