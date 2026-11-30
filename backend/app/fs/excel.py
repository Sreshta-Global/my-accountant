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
    ws.page_setup.fitToHeight = 0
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


def _note_rows(sh: dict) -> int:
    """About how many rows a note takes, to keep it on one page."""
    n = 4
    for hd in sh["heads"]:
        n += 3 + len(hd["extras"])
        for sb in hd["subs"]:
            n += len(sb["ledgers"]) + (0 if len(sb["ledgers"]) == 1 else 2)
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


def workbook(s, client_name: str, org_name: str, entity_type: str | None, result: dict, ledgers: list[dict], adjustments) -> bytes:
    fmt = format_of(entity_type) or result.get("format")
    unit = int(result.get("unit") or (s.settings or {}).get("unit") or 1)
    cur_label = f"{s.period_to:%d-%b-%Y}"
    pri_label = f"{s.prior_to:%d-%b-%Y}" if s.prior_to else "Previous year"
    pl_cur = f"Year ended {cur_label}"
    pl_pri = f"Year ended {pri_label}"
    B = Book()
    note_word = "Schedule" if fmt == "firm" else "Note"
    sheet_of = {sh["code"]: f"{'Sch' if fmt == 'firm' else 'Note'} {sh['no']}" for sh in result["schedules"]}
    notes_name = "Schedules" if fmt == "firm" else "Notes"
    link_of: dict[str, str] = {}  # schedule code -> "#'Notes'!A12", filled as the notes are laid out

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

    # sheet order: statements first, then notes, then the TB
    bs_ws = B.sheet("Balance Sheet")
    pl_ws = B.sheet("Profit and Loss")
    nws = B.sheet(notes_name)  # every note on one sheet, stacked, so several share an A4 page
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

    # ---- notes / schedules ----
    ws = nws
    ws["A1"] = client_name
    ws["A1"].font = TITLE
    ws["A2"] = f"{'Schedules' if fmt == 'firm' else 'Notes to the financial statements'} for the year ended {cur_label}"
    ws["A2"].font = BOLD
    ws["A3"] = f"(Amounts in {UNITS.get(unit, '₹')})"
    r = 5
    page_top = 1
    for sh in result["schedules"]:
        size = _note_rows(sh)
        if r > page_top and r - page_top + size > PAGE_ROWS and size <= PAGE_ROWS:
            ws.row_breaks.append(Break(id=r - 1))  # start this note on a fresh page rather than split it
            page_top = r
        while r - page_top >= PAGE_ROWS:
            page_top += PAGE_ROWS
        top = r
        link_of[sh["code"]] = f"#{_q(ws.title)}!A{top}"
        ws.cell(row=r, column=1, value=f"{note_word} {sh['no']}: {sh['title']}").font = BOLD
        back = ws.cell(row=r, column=3, value="Back to statement")
        back.hyperlink, back.font = f"#{_q('Balance Sheet' if sh.get('nature') == 'bs' else 'Profit and Loss')}!A1", LINK
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
        back.alignment = Alignment(horizontal="right")
        _hdr(ws, r + 1, ["Particulars", "", f"As at {cur_label}" if sh.get("nature") == "bs" else pl_cur,
                         f"As at {pri_label}" if sh.get("nature") == "bs" else pl_pri], first_col=1)
        r += 2
        head_cells = []
        multi = len([h for h in sh["heads"] if h["subs"] or h["extras"] or Decimal(h["cur"]) or Decimal(h["pri"])]) > 1 or sh["extras"]
        for hd in sh["heads"]:
            if not (hd["subs"] or hd["extras"] or Decimal(hd["cur"]) or Decimal(hd["pri"])):
                continue
            if multi:
                ws.cell(row=r, column=1, value=hd["title"]).font = BOLD
                r += 1
            sub_cells = []
            for sb in hd["subs"]:
                ws.cell(row=r, column=1, value=sb["label"]).font = Font(italic=True)
                single = len(sb["ledgers"]) == 1
                if not single:
                    r += 1
                start = r
                for lg in sb["ledgers"]:
                    ws.cell(row=r, column=1, value=f"   {lg['name']}")
                    tr = tb_row.get(lg["key"])
                    if tr:
                        ws.cell(row=r, column=2, value="TB").hyperlink = f"#{_q(tb_ws.title)}!A{tr}"
                        ws.cell(row=r, column=2).font = LINK
                    for col, ci in (("cur", 3), ("pri", 4)):
                        B.formula(ws, r, ci, "=" + ledger_formula(lg["key"], int(lg["sign"]), col))
                    if single:  # one ledger: its line is the sub-schedule, named after both
                        ws.cell(row=r, column=1, value=f"{sb['label']}: {lg['name']}" if lg["name"].lower() != sb["label"].lower()
                                else sb["label"])
                    r += 1
                if single:
                    sub_cells.append(r - 1)
                    continue
                ws.cell(row=r, column=1, value=f"Total: {sb['label']}" if len(sb["ledgers"]) > 1 else "").font = BOLD
                for ci in (3, 4):
                    L = get_column_letter(ci)
                    B.formula(ws, r, ci, f"=SUM({L}{start}:{L}{r - 1})", font=BOLD, border=TOP)
                sub_cells.append(r)
                r += 1
            extra_cells = []
            for e in hd["extras"]:
                ws.cell(row=r, column=1, value=e["label"])
                for col, ci in (("cur", 3), ("pri", 4)):
                    B.formula(ws, r, ci, "={{calc:" + e["calc"] + ":" + col + "}}")
                extra_cells.append((r, e.get("coef", 1)))
                r += 1
            ws.cell(row=r, column=1, value=f"Total: {hd['title']}" if multi else "Total").font = BOLD
            for col, ci in (("cur", 3), ("pri", 4)):
                L = get_column_letter(ci)
                parts = [f"{L}{x}" for x in sub_cells] + [f"{'+' if k > 0 else '-'}{L}{x}" for x, k in extra_cells]
                expr = "+".join(parts[: len(sub_cells)]) + "".join(parts[len(sub_cells):]) if parts else "0"
                B.formula(ws, r, ci, "=" + expr, font=BOLD, border=TOTAL if not multi else TOP)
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
            ws.cell(row=r, column=1, value=f"Total: {sh['title']}").font = BOLD
            for col, ci in (("cur", 3), ("pri", 4)):
                L = get_column_letter(ci)
                expr = "+".join(f"{L}{x}" for x in head_cells) or "0"
                expr += "".join(f"{'+' if k > 0 else '-'}{L}{x}" for x, k in sched_extra)
                B.formula(ws, r, ci, "=" + expr, font=BOLD, border=TOTAL)
                B.define(f"sched:{sh['code']}:{col}", ws, r, ci)
        else:
            for col, ci in (("cur", 3), ("pri", 4)):
                B.define(f"sched:{sh['code']}:{col}", ws, head_cells[-1], ci)
        r += 2  # a gap before the next note
    _widths(ws, [54, 4, 16, 16])
    _wrap(ws, 1)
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
    _statement(B, bs_ws, st["bs"], client_name, "Balance Sheet", f"As at {cur_label}", f"As at {pri_label}", link_of, note_word, unit,
               f"as at {cur_label}")
    _statement(B, pl_ws, st["pl"], client_name, st["pl"]["title"], pl_cur, pl_pri, link_of, note_word, unit,
               f"for the year ended {cur_label}")
    return B.save()


def _statement(B: Book, ws, stmt: dict, client: str, title: str, cur_h: str, pri_h: str, sheet_of: dict, note_word: str, unit: int,
               when: str) -> None:
    ws["A1"] = client
    ws["A1"].font = TITLE
    ws["A2"] = f"{title} {when}"
    ws["A2"].font = BOLD
    ws["A3"] = f"(Amounts in {UNITS.get(unit, '₹')})"
    if stmt["layout"] == "vertical":
        _hdr(ws, 5, ["", "Particulars", note_word, cur_h, pri_h])
        _rows(B, ws, stmt["rows"], start=6, cols=(1, 2, 3, 4, 5), sheet_of=sheet_of, name=stmt.get("title", title))
        _widths(ws, [5, 50, 7, 16, 16])
        _wrap(ws, 2)
    else:
        _hdr(ws, 5, [pri_h, stmt["left_title"], note_word[:3] + ".", cur_h, "", pri_h, stmt["right_title"], note_word[:3] + ".", cur_h])
        ws.cell(row=5, column=5).fill = PatternFill(fill_type=None)
        left, right = _align(stmt["left"], stmt["right"])
        _rows(B, ws, left, start=6, cols=(None, 2, 3, 4, 1), sheet_of=sheet_of, name="L", tform=True)
        _rows(B, ws, right, start=6, cols=(None, 7, 8, 9, 6), sheet_of=sheet_of, name="R", tform=True)
        _widths(ws, [13, 32, 5, 14, 1, 13, 32, 5, 14])
        _wrap(ws, 2)
        _wrap(ws, 7)
    ws.freeze_panes = "A6"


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
        if r["kind"] in ("section", "group", "total"):
            lab.font = BOLD
        if r["kind"] in ("section", "group", "blank"):
            continue
        if r.get("note") and r.get("sched") in sheet_of:
            n = ws.cell(row=rr, column=c_note, value=r["note"])
            n.hyperlink, n.font = sheet_of[r["sched"]], LINK
            n.alignment = Alignment(horizontal="center")
        for col, ci in (("cur", c_cur), ("pri", c_pri)):
            L = get_column_letter(ci)
            if r.get("sched"):
                t = "={{sched:" + r["sched"] + ":" + col + "}}"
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
            B.formula(ws, rr, ci, t, font=BOLD if r["kind"] == "total" else None, border=TOTAL if r["kind"] == "total" else None)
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
