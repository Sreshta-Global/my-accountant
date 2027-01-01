"""Payslips on A4, one page for each employee."""

import io
from datetime import date

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Image, PageBreak, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core import logo as logos
from app.proposals.pdf import P, _fonts, dmy, st

BLUE, LINE, TINT = HexColor("#1F4E79"), HexColor("#d9dee3"), HexColor("#eef3f7")
_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "x x twenty thirty forty fifty sixty seventy eighty ninety".split()


def words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")
    for size, name in ((10_000_000, "crore"), (100_000, "lakh"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            return f"{words(n // size)} {name}" + (f" {words(n % size)}" if n % size else "")
    return ""


def inr(n: int) -> str:
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        head, tail = head[:-2], head[-2:] + "," + tail
    return ("-" if n < 0 else "") + (f"{head},{tail}" if head else tail)


def make(company: dict, month: date, rows: list[dict], logo: bytes | None = None) -> bytes:
    _fonts()
    b = io.BytesIO()
    doc = SimpleDocTemplate(b, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=48, bottomMargin=48, title=f"Payslip {month:%B %Y}", author=company["name"])
    small, right = st(11.5, 16, color=HexColor("#5a6a72")), st(align=2)
    bold, boldr = st(font="SemiBold"), st(font="SemiBold", align=2)
    W = doc.width
    story = []
    size = logos.fit(logo, 170, 48) if logo else None
    for i, r in enumerate(rows):
        p = r["person"]
        if i:
            story.append(PageBreak())
        top = Table([[[*([Image(io.BytesIO(logo), *size, hAlign="LEFT"), Spacer(1, 5)] if size else []), P(company["name"], st(22, 28, "Bold", BLUE)), P(company.get("address") or "", small)], [P("Payslip", st(17, 22, "SemiBold", align=2)), P(f"{month:%B %Y}", right)]]], [W * .68, W * .32])
        top.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 10), ("LINEBELOW", (0, 0), (-1, -1), 1.4, BLUE), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        acc = p.get("account") or ""
        facts = [("Employee", p["name"]), ("Work", p.get("designation")), ("Employee number", p["code"]), ("Joined on", dmy(p["joined"])), ("PAN", p.get("pan")), ("UAN", p.get("uan")),
                 ("ESI number", p.get("esi_no") if r["esi_covered"] else None), ("Bank account", f"ending {acc[-4:]}" if acc else None), ("Works in", r["state"]),
                 ("Days in month", r["days"]), ("Days paid", f"{r['paid_days']:g}")]
        cells = [[P(k, small), P(str(v))] for k, v in facts if v not in (None, "")]
        cells += [""] * (-len(cells) % 3)
        who = Table([cells[k:k + 3] for k in range(0, len(cells), 3)], [W / 3] * 3)
        who.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        cuts = [(n, r[k]) for k, n in (("pf", "PF"), ("esi", "ESI"), ("pt", "Professional tax"), ("lwf", "Labour welfare fund"), ("tds", "TDS"), ("loan", "Loan recovery")) if r[k]]
        earn = [(x["name"], x["amount"]) for x in r["earnings"] if x["amount"]]
        n = max(len(cuts), len(earn))
        cell = lambda a, k: [P(a[k][0]), P(inr(a[k][1]), right)] if k < len(a) else ["", ""]  # noqa: E731
        body = [[P("Earnings", bold), P("₹", boldr), "", P("Deductions", bold), P("₹", boldr)]] + [[*cell(earn, k), "", *cell(cuts, k)] for k in range(n)]
        body.append([P("Total", bold), P(inr(r["gross"]), boldr), "", P("Total", bold), P(inr(r["deductions"]), boldr)])
        tab = Table(body, [W * .33, W * .14, W * .06, W * .33, W * .14])
        tab.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), *(("LINEBELOW", c, d, .8, LINE) for c, d in (((0, 0), (1, 0)), ((3, 0), (4, 0)))),
                                 *(("LINEABOVE", c, d, .8, LINE) for c, d in (((0, -1), (1, -1)), ((3, -1), (4, -1)))), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        net = Table([[P("Net pay", st(15, 22, "SemiBold")), P(f"₹{inr(r['net'])}", st(20, 26, "Bold", align=2))], [P(f"Rupees {words(max(r['net'], 0))} only", small), ""]], [W * .6, W * .4])
        net.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), TINT), ("SPAN", (0, 1), (1, 1)), ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12), ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, 1), (-1, 1), 10)]))
        paid = [f"{n} ₹{inr(a)}" for n, a in (("PF", r["pf"]), ("ESI", r["esi_co"]), ("labour welfare fund", r["lwf_co"])) if a]
        story += [top, Spacer(1, 12), who, Spacer(1, 12), tab, Spacer(1, 16), net, Spacer(1, 12)]
        if (r.get("leave") or {}).get("left"):
            story.append(P("Leave left at the end of the month: " + ", ".join(f"{n} {d:g}" for n, d in r["leave"]["left"]) + ".", small))
        if paid:
            story.append(P("The company also paid for you: " + ", ".join(paid) + ".", small))
        story.append(P("Made by computer, so it needs no signature.", small))
    doc.build(story)
    return b.getvalue()
