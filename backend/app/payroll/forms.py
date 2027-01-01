"""The statutory forms on paper, and Form T in Excel. What goes into them is worked out in app.payroll.registers."""

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from reportlab.lib.colors import HexColor, black
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.platypus import PageBreak, SimpleDocTemplate, Spacer, Table, TableStyle

from app.payroll import registers as rg
from app.payroll import sheets
from app.payroll.payslip import inr
from app.proposals.pdf import P, _fonts, st

LINE = HexColor("#555555")


def _s(size=12, font="Regular", align=0):
    return st(size, size * 1.35, font, black, align)


def day(v) -> str:
    v = date.fromisoformat(v) if isinstance(v, str) and v else v
    return f"{v:%d-%m-%Y}" if v else ""


def num(v) -> str:
    return f"{round(float(v), 2):g}"


def _doc(size, title: str, company: dict, margin=36):
    _fonts()
    b = io.BytesIO()
    return b, SimpleDocTemplate(b, pagesize=size, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=margin, title=title, author=company["name"])


def _top(form: str, rule: str, title: str) -> list:
    return [P(form, _s(20, "Bold", 1)), P(f"[See rule {rule} of the Karnataka Shops and Commercial Establishments Rules, 1963]", _s(11, align=1)), P(title, _s(14, "SemiBold", 1)), Spacer(1, 8)]


def _place(company: dict) -> str:
    return ", ".join(x for x in (company["name"], " ".join((company.get("address") or "").split())) if x)


def _table(body: list, widths: list, size=6.5, head=1, left=(), extra=()) -> Table:
    t = Table(body, widths, repeatRows=head)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, LINE), ("FONT", (0, 0), (-1, -1), "B-Regular", size), ("FONT", (0, 0), (-1, head - 1), "B-SemiBold", size), ("LEADING", (0, 0), (-1, -1), size * 1.25), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), *(("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)),
                           *(("ALIGN", (c, head), (c, -1), "LEFT") for c in left), *extra]))
    return t


def _sign(width: float, who="Signature of the employer") -> list:
    t = Table([[P("Date:", _s()), P(who, _s(align=2))]], [width / 2] * 2)
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    return [Spacer(1, 42), t]


def _facts(pairs: list[tuple[str, str]], width: float, cols=2) -> Table:
    cells = [P(f"{k}: {v or ''}", _s()) for k, v in pairs]
    cells += [""] * (-len(cells) % cols)
    t = Table([cells[i:i + cols] for i in range(0, len(cells), cols)], [width / cols] * cols)
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 2)]))
    return t


# ---- Form T --------------------------------------------------------------------------------------------------------------------
_SUMS = [k for k, _ in rg.EARNED + rg.CUTS] + ["net"]


def form_t(company: dict, reg: dict, month: date, rows: list[dict], legend: list[tuple[str, str]], who: str) -> bytes:
    b, doc = _doc(landscape(A3), f"Form T {month:%B %Y}", company, 28)
    W, n = doc.width, len(rows[0]["days"]) if rows else 31
    small = _s(9)
    heads = ["No.", "Name", "Father or husband", "M/F", "Designation", "Joined", "ESI No.", "PF No. (UAN)", "Wages fixed"]
    wide = [22, 104, 100, 22, 84, 48, 54, 62, 50]
    body = [[*heads, "Attendance", *[""] * (n - 1), "Days worked", "Hours"], [*[""] * 9, *(str(i) for i in range(1, n + 1)), "", ""]]
    for r in rows:
        body.append([r["n"], P(f"{r['name']} ({r['code']})", small), P(r["father"], small), r["sex"], P(r["designation"], small), day(r["joined"]), r["esi_no"], r["uan"], inr(r["fixed"]), *r["days"], num(r["worked"]), num(r["hours"])])
    spans = [("SPAN", (c, 0), (c, 1)) for c in (*range(9), 9 + n, 10 + n)] + [("SPAN", (9, 0), (8 + n, 0)), ("LEFTPADDING", (9, 1), (8 + n, -1), 0), ("RIGHTPADDING", (9, 1), (8 + n, -1), 0)]
    spans += [("FONTSIZE", (9 + i, k + 2), (9 + i, k + 2), 4.6) for k, r in enumerate(rows) for i, c in enumerate(r["days"]) if len(c) > 3]
    one = _table(body, [*wide, *[16.2] * n, 42, W - sum(wide) - 16.2 * n - 42], 6.5, 2, extra=spans)
    e, c = rg.EARNED, rg.CUTS
    body = [["No.", "Name", "Wages earned ₹", *[""] * (len(e) - 1), "Cut from wages ₹", *[""] * (len(c) - 1), "Net pay", "How paid", "Signature or thumb impression"], ["", "", *(P(h, _s(7, "SemiBold", 1)) for _, h in e + c), "", "", ""]]
    for r in rows:
        body.append([r["n"], P(r["name"], small), *(inr(r[k]) for k, _ in e + c), inr(r["net"]), P(r["mode"], small), ""])
    body.append(["", "Total", *(inr(sum(r[k] for r in rows)) for k in _SUMS), "", ""])
    k, m = 2 + len(e), 2 + len(e) + len(c)
    spans = [("SPAN", (x, 0), (x, 1)) for x in (0, 1, m, m + 1, m + 2)] + [("SPAN", (2, 0), (k - 1, 0)), ("SPAN", (k, 0), (m - 1, 0)), ("FONT", (0, -1), (-1, -1), "B-SemiBold", 6.5), ("TOPPADDING", (0, 2), (-1, -2), 6), ("BOTTOMPADDING", (0, 2), (-1, -2), 7),
                                                                        ("FONT", (2, 0), (m - 1, 0), "P-SemiBold", 6)]
    each = (W - 22 - 104 - 50 - 46 - 110) / (m - 2)
    two = _table(body, [22, 104, *[each] * (m - 2), 50, 46, 110], 6.5, 2, extra=spans)
    doc.build([*_top("FORM T", "24(9-B)", "Combined muster roll cum register of wages"),
               _facts([("Establishment", _place(company)), ("Employer", ", ".join(x for x in (reg["employer"], reg["employer_address"]) if x)), ("Month", f"{month:%B %Y}")], W, 3), Spacer(1, 6), one, Spacer(1, 6),
               P(". ".join(f"{a}: {t}" for a, t in legend) + ".", _s(10)), Spacer(1, 10), two, Spacer(1, 6), P(f"Attendance confirmed by {who}. The labour welfare fund is under Others. Date of suspension, if any:", _s(10)), *_sign(W)])
    return b.getvalue()


def form_t_sheet(company: dict, month: date, rows: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = f"Form T {month:%b %Y}"
    n = len(rows[0]["days"]) if rows else 31
    first = [("n", "No."), ("code", "Employee number"), ("name", "Name"), ("father", "Father or husband"), ("sex", "M/F"), ("designation", "Designation"), ("joined", "Joined"), ("esi_no", "ESI No."), ("uan", "PF No. (UAN)"), ("fixed", "Wages fixed")]
    heads = [h for _, h in first] + [str(i) for i in range(1, n + 1)] + ["Days worked", "Hours"] + [h if k != "total" else "Total earned" for k, h in rg.EARNED] + [h if k != "cut" else "Total cut" for k, h in rg.CUTS] + ["Net pay", "How paid", "Signature"]
    body = [[*(day(r[k]) if k == "joined" else r[k] for k, _ in first), *r["days"], r["worked"], r["hours"], *(r[k] for k in _SUMS), r["mode"], None] for r in rows]
    blank = len(first) + n
    body.append([None, None, "Total", *[None] * (len(first) - 3 + n), sum(r["worked"] for r in rows), sum(r["hours"] for r in rows), *(sum(r[k] for r in rows) for k in _SUMS), None, None])
    sheets.sheet(ws, heads, body, [5, 12, 22, 22, 6, 18, 12, 13, 15, 11, *[5] * n, *[12] * (len(heads) - blank)], total=True)
    ws.insert_rows(1, 3)
    for i, t in enumerate(("FORM T. Combined muster roll cum register of wages. Rule 24(9-B), Karnataka Shops and Commercial Establishments Rules, 1963", _place(company), f"{month:%B %Y}"), 1):
        ws.cell(i, 1, sheets.plain(t)).font = Font(bold=True)
    for row in ws.iter_rows(min_row=5, min_col=len(first) + 1, max_col=blank):
        for c in row:
            c.alignment = Alignment(horizontal="center")
    ws.freeze_panes = f"{get_column_letter(4)}5"
    return sheets.out(wb)


# ---- Forms F and H ----------------------------------------------------------------------------------------------------------------
def leave_book(company: dict, form: str, pages: list[tuple[dict, dict]], month: date) -> bytes:
    """pages: (person, rg.leave_page). Form F is the employer's register, Form H the employee's own book."""
    b, doc = _doc(A4, f"Form {form} {month:%B %Y}", company)
    W, story = doc.width, []
    for i, (p, got) in enumerate(pages):
        if i:
            story.append(PageBreak())
        story += _top(f"FORM {form}", "8" if form == "F" else "9", "Register of leave with wages" if form == "F" else "Leave with wages book") + [P(_place(company), _s(align=1)), Spacer(1, 8)]
        story += [_facts([("Number in the register", p["code"]), ("Name", p["name"]), ("Date of entry into service", day(p["joined"])), ("Father's or husband's name", p.get("father")), *([("Address", p.get("address"))] if form == "H" else [])], W), Spacer(1, 8)]
        for part in got["earned"]:
            head = [["Days worked", "", "", "Leave earned", "Leave at credit", "Leave taken", "", "", "", "Wages paid on", "Amount ₹", "Remarks"], ["From", "To", "Total", "", "", "From", "To", "Days", "Balance on return", "", "", ""]]
            rows = []
            for r in part["rows"]:
                if "what" in r:
                    rows.append([r["what"], "", "", num(r["earned"]) if r.get("earned") else "", num(r["credit"]), *[""] * 7])
                elif "taken" in r:
                    rows.append([*[""] * 5, day(r["from"]), day(r["to"]), num(r["taken"]), num(r["back"]), day(r["paid_on"]), inr(r["amount"]), ""])
                else:
                    rows.append([day(r["start"]), day(r["end"]), num(r["worked"]), num(r["earned"]) if r["earned"] else "", num(r["credit"]), *[""] * 7])
            spans = [("SPAN", (0, 0), (2, 0)), ("SPAN", (5, 0), (8, 0)), *(("SPAN", (c, 0), (c, 1)) for c in (3, 4, 9, 10, 11)), *(("SPAN", (0, k + 2), (2, k + 2)) for k, r in enumerate(part["rows"]) if "what" in r), ("FONT", (10, 0), (10, 0), "P-SemiBold", 6)]
            w = [48, 48, 30, 38, 42, 48, 48, 28, 50, 48, 44]
            story += [P(f"Part I, {part['name']}", _s(12, "SemiBold")), Spacer(1, 3), _table([[P(x, _s(8.6, "SemiBold", 1)) if x and "₹" not in x else x for x in h] for h in head] + rows, [*w, W - sum(w)], 7, 2, extra=spans), Spacer(1, 12)]
        story += [P("Part II, Sick or accident leave with pay, and other leave", _s(12, "SemiBold")), Spacer(1, 3),
                  _table([["Year", "Leave", "Credit", "Taken", "Balance"], *([r["year"], P(r["name"], _s(9.4)), num(r["credit"]), num(r["taken"]), num(r["left"])] for r in got["other"])], [W * .16, W * .36, W * .16, W * .16, W * .16], 7), *_sign(W)]
        story += [Spacer(1, 8), P(f"Worked out up to {month:%B %Y}." + (" This book belongs to the employee." if form == "H" else ""), _s(10))]
    doc.build(story)
    return b.getvalue()


# ---- Form Q, Form P and the visit book -----------------------------------------------------------------------------------------------
def _weekly(off: list[int], sat24: bool) -> str:
    return ", ".join([rg.WEEK[d] for d in sorted(off)] + (["second and fourth Saturday"] if sat24 and 5 not in off else []))


def form_q(company: dict, reg: dict, people: list[dict], off: list[int], sat24: bool) -> bytes:
    b, doc = _doc(A4, "Form Q", company, 48)
    W, story = doc.width, []
    for i, p in enumerate(people):
        if i:
            story.append(PageBreak())
        lines = [("Name and address of the establishment", _place(company)), ("Name and address of the employer", ", ".join(x for x in (reg["employer"], reg["employer_address"]) if x)), ("Name of the employee", p["name"]), ("Postal address", p.get("address")),
                 ("Permanent address", p.get("home_address") or p.get("address")), ("Father's or husband's name", p.get("father")), ("Date of birth", day(p.get("dob"))), ("Date of entry into employment", day(p["joined"])), ("Designation", p.get("designation")),
                 ("Nature of work entrusted", p.get("work") or p.get("designation")), ("Weekly holiday", _weekly(off, sat24))]
        t = Table([[str(k), P(a, _s()), P(v or "", _s())] for k, (a, v) in enumerate(lines, 1)], [24, W * .4, W * .6 - 24])
        t.setStyle(TableStyle([("FONT", (0, 0), (0, -1), "B-Regular", 9), ("GRID", (0, 0), (-1, -1), .5, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        story += [*_top("FORM Q", "24(9-A)", "Appointment order"), t, *_sign(W)]
    doc.build(story)
    return b.getvalue()


def form_p(company: dict, off: list[int], sat24: bool) -> bytes:
    b, doc = _doc(A4, "Form P", company, 48)
    W = doc.width
    t = Table([[P("Name or class of persons employed", _s(17, "SemiBold")), P("Day on which the holiday is allowed", _s(17, "SemiBold"))], [P("All employees", _s(19)), P(_weekly(off, sat24), _s(19))]], [W / 2] * 2)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .8, LINE), ("TOPPADDING", (0, 0), (-1, -1), 12), ("BOTTOMPADDING", (0, 0), (-1, -1), 14), ("LEFTPADDING", (0, 0), (-1, -1), 12)]))
    doc.build([*_top("FORM P", "24(4)", "Notice of weekly holiday"), Spacer(1, 12), P(_place(company), _s(17, "SemiBold", 1)), Spacer(1, 24), t, *_sign(W)])
    return b.getvalue()


def visit_book(company: dict, pages=12) -> bytes:
    b, doc = _doc(A4, "Visit book", company)
    W, story = doc.width, []
    for i in range(pages):
        if i:
            story.append(PageBreak())
        t = Table([["Date", "Name and post of the Inspector", "Remarks", "Signature"], *[[""] * 4] * 7], [W * .13, W * .25, W * .44, W * .18], [22, *[86] * 7])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .6, LINE), ("FONT", (0, 0), (-1, 0), "B-SemiBold", 9), ("VALIGN", (0, 0), (-1, 0), "MIDDLE")]))
        story += [P("VISIT BOOK", _s(18, "Bold", 1)), P(f"{_place(company)}. Rule 24(11), Karnataka Shops and Commercial Establishments Rules, 1963", _s(11, align=1)), Spacer(1, 8), t, Spacer(1, 4), P(f"Page {i + 1}", _s(10, align=1))]
    doc.build(story)
    return b.getvalue()


# ---- Form U -----------------------------------------------------------------------------------------------------------------------------
def form_u(company: dict, reg: dict, year: int, got: dict, typed: dict) -> bytes:
    b, doc = _doc(A4, f"Form U {year}", company)
    W, v = doc.width, got["values"]
    fields = {title: fs for title, fs in rg.RETURN}

    def show(k: str, kind: str) -> str:
        x = typed.get(k)
        return "" if x in (None, "") else ("Yes" if x == "yes" else "No") if kind == "yesno" else inr(round(x)) if kind == "number" and float(x).is_integer() else str(x)

    def part(title: str) -> list:
        return [P(title, _s(13, "SemiBold")), Spacer(1, 3), two([(label, show(k, kind)) for k, label, kind in fields[title]]), Spacer(1, 10)]

    def two(rows: list[tuple[str, str]]) -> Table:
        t = Table([[P(a, _s(11.5)), P(x, _s(11.5))] for a, x in rows], [W * .5, W * .5])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        return t

    some = ("men", "women", "unknown") if v["unknown"] else ("men", "women")
    name = {"men": "Men", "women": "Women", "unknown": "Not entered"}
    by = lambda rows: _table([["", *(name[s] for s in some), "Total"], *([label, *(num(v[k.format(s)]) for s in some), num(sum(v[k.format(s)] for s in some))] for label, k in rows)], [W * .46, *[W * .54 / (len(some) + 1)] * (len(some) + 1)], 8.5, left=(0,))  # noqa: E731
    doc.build([*_top("FORM U", "24(9-C)", "Combined annual return"), _facts([("Year", str(year))], W, 1),
               two([("Name of the establishment", company["name"]), ("Full postal address", " ".join((company.get("address") or "").split())), ("Name and address of the employer", ", ".join(x for x in (reg["employer"], reg["employer_address"]) if x)),
                    *((label, show(k, kind)) for k, label, kind in fields["The establishment"])]), Spacer(1, 10),
               *part("Manager or person in charge"),
               P("Employment", _s(13, "SemiBold")), Spacer(1, 3), two([("Employees at the start of the year", str(v["start"])), ("Employees at the end of the year", str(v["end"])), ("Total wages paid, with overtime and allowances", "Rs. " + inr(round(v["wages"])))]), Spacer(1, 4),
               by([("Persons who worked", "{}"), ("Days worked", "{}_days"), ("Hours worked, with overtime", "{}_hours")]), Spacer(1, 10),
               P(f"Employees who left in the year: {v['left']}", _s()), *part("Employment that ended"), *part("Welfare"),
               P("Leave", _s(13, "SemiBold")), Spacer(1, 3), by([("Employees who could take earned leave", "el_{}_eligible"), ("Employees who took earned leave", "el_{}_took"), ("Days of earned leave taken", "el_{}_days"), ("Employees who took sick or other leave", "sl_{}_took"),
                                                            ("Days of sick or other leave taken", "sl_{}_days")]), Spacer(1, 10),
               *part("Leave paid in money"), *part("Maternity"), *part("Cut from wages in the year"), *part("Contract workers"), *_sign(W, "Signature of the employer or authorised signatory")])
    return b.getvalue()
