"""The proposal as a PDF: the firm's design on A4. Drawn in the design's own units, 794 by 1123 to a page."""

import io
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import segno
from PIL import Image, ImageChops, ImageEnhance
from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, KeepTogether, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle

from app.proposals import content as ct

ASSETS = Path(__file__).parent / "assets"
U = 595.28 / 794
W, H = 794, 1123
BLUE, SLATE, PAPER, INK, MUTED, RULE, TINT = (HexColor(x) for x in ("#289DD2", "#365B6D", "#F2F1EB", "#1f2a30", "#5a6a72", "#9fb0b8", "#dcebf3"))
_ready = False


def _fonts() -> None:
    global _ready
    if not _ready:
        for n in ("Regular", "Medium", "SemiBold", "Bold", "ExtraBold"):
            pdfmetrics.registerFont(TTFont(f"B-{n}", ASSETS / f"Barlow-{n}.ttf"))
        for n in ("Regular", "SemiBold", "Bold"):
            pdfmetrics.registerFont(TTFont(f"P-{n}", ASSETS / f"Poppins-{n}.ttf"))
        _ready = True


def st(size=13.5, lead=20, font="Regular", color=INK, align=0, **kw) -> ParagraphStyle:
    return ParagraphStyle("x", fontName=f"B-{font}", fontSize=size * U, leading=lead * U, textColor=color, alignment=align, splitLongWords=1, **kw)


def P(text: str, s: ParagraphStyle | None = None, raw=False) -> Paragraph:
    """Barlow has no rupee sign, so that one letter comes from Poppins."""
    s = s or st()
    t = text if raw else escape(text).replace("\n", "<br/>")
    font = {"B-Bold": "P-Bold", "B-ExtraBold": "P-Bold", "B-SemiBold": "P-SemiBold"}.get(s.fontName, "P-Regular")
    return Paragraph(t.replace("₹", f'<font name="{font}" size="{s.fontSize * .9:.2f}">₹</font>'), s)


H1, H3 = st(44, 50, "Bold", SLATE), st(17, 24, "SemiBold", SLATE)
MUT, RIGHT, HEAD, HEADR, BOLD = st(color=MUTED), st(align=TA_RIGHT), st(font="SemiBold", color=white), st(font="SemiBold", color=white, align=TA_RIGHT), st(font="SemiBold")


def dmy(v) -> str:
    v = datetime.fromisoformat(v).date() if isinstance(v, str) else v
    return f"{v:%d-%b-%Y}"


# ---- the fixed drawings ------------------------------------------------------------------------------------------------
def poly(c, color, *pts) -> None:
    p = c.beginPath()
    p.moveTo(pts[0][0] * U, (H - pts[0][1]) * U)
    for x, y in pts[1:]:
        p.lineTo(x * U, (H - y) * U)
    p.close()
    c.setFillColor(color)
    c.drawPath(p, stroke=0, fill=1)


def photo(c, data: bytes | None, pts, dark=0.0) -> None:
    """The picture filling the shape. A plain band where the firm has given none."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x, y, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    if not data:
        poly(c, SLATE, *pts)
        return
    im = Image.open(io.BytesIO(data)).convert("RGB")
    k = max(w / im.width, h / im.height)
    cw, ch = w / k, h / k
    im = im.crop((int((im.width - cw) / 2), int((im.height - ch) / 2), int((im.width + cw) / 2), int((im.height + ch) / 2)))
    im.thumbnail((int(w * 1.7), int(h * 1.7)))
    if dark:
        im = ImageEnhance.Brightness(im).enhance(1 - dark)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=80)
    c.saveState()
    p = c.beginPath()
    p.moveTo(pts[0][0] * U, (H - pts[0][1]) * U)
    for a, z in pts[1:]:
        p.lineTo(a * U, (H - z) * U)
    p.close()
    c.clipPath(p, stroke=0, fill=0)
    c.drawImage(ImageReader(io.BytesIO(b.getvalue())), x * U, (H - y - h) * U, w * U, h * U)
    c.restoreState()


def box(c, items: list, x, y, w, h=2000) -> None:
    """Flowables from a point downwards."""
    top = (H - y) * U
    for f in items:
        _, fh = f.wrap(w * U, h * U)
        f.drawOn(c, x * U, top - fh)
        top -= fh


def logo(c, data: bytes | None, name: str, x, y, w, h) -> None:
    if not data:
        box(c, [P(name, st(24, 28, "Bold", SLATE))], x, y, 420)
        return
    pic = Image.open(io.BytesIO(data)).convert("RGBA")
    pic.thumbnail((1400, 1400))
    if pic.getextrema()[3][0] == 255:  # a logo on white takes the colour of the paper
        pic = ImageChops.multiply(pic.convert("RGB"), Image.new("RGB", pic.size, "#F2F1EB"))
    im = ImageReader(pic)
    iw, ih = pic.size
    k = min(w / iw, h / ih)
    c.drawImage(im, x * U, (H - y - ih * k) * U, iw * k * U, ih * k * U, mask="auto")


BODY_TOP = ((0, 0), (W, 0), (0, 88))
BODY_BOTTOM = ((0, H), (0, 1112), (W, 1040), (W, H))


class Tick(Flowable):
    """A tick, or a dash for what isn't included."""

    def __init__(self, on: bool):
        super().__init__()
        self.on, self.width, self.height = on, 14 * U, 14 * U
        self.hAlign = "CENTER"

    def draw(self):
        c = self.canv
        c.setLineCap(1)
        c.setLineJoin(1)
        c.setStrokeColor(BLUE if self.on else RULE)
        c.setLineWidth((2.2 if self.on else 1.3) * U)
        p = c.beginPath()
        if self.on:
            p.moveTo(1 * U, 7 * U)
            p.lineTo(5 * U, 3 * U)
            p.lineTo(13 * U, 12 * U)
        else:
            p.moveTo(3 * U, 7 * U)
            p.lineTo(11 * U, 7 * U)
        c.drawPath(p, stroke=1, fill=0)


class Square(Flowable):
    def __init__(self):
        super().__init__()
        self.width = self.height = 15 * U

    def draw(self):
        self.canv.setStrokeColor(SLATE)
        self.canv.setLineWidth(1.2 * U)
        self.canv.roundRect(0, 0, 14 * U, 14 * U, 3 * U, stroke=1, fill=0)


def grid(rows: list, widths: list[int], *extra, repeat=1, header=True) -> Table:
    style = [("GRID", (0, 0), (-1, -1), .7 * U, RULE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 11 * U), ("RIGHTPADDING", (0, 0), (-1, -1), 11 * U),
             ("TOPPADDING", (0, 0), (-1, -1), 6 * U), ("BOTTOMPADDING", (0, 0), (-1, -1), 8 * U)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), SLATE), ("LINEBELOW", (0, 0), (-1, 0), .7 * U, SLATE)]
    return Table(rows, colWidths=[w * U for w in widths], repeatRows=repeat if header else 0, style=TableStyle([*style, *extra]), hAlign="LEFT")


# ---- the pages ---------------------------------------------------------------------------------------------------------
def upi_link(bank: dict, number: str, amount) -> str:
    from urllib.parse import quote

    pay = f"upi://pay?pa={quote(bank['upi'], safe='@.-_')}&pn={quote(bank.get('upi_name') or bank.get('account_name') or '')}&cu=INR&tn={quote(number)}"
    return pay + (f"&am={amount:.2f}" if amount else "")


def qr_png(text: str) -> bytes:
    b = io.BytesIO()
    segno.make(text, error="m").save(b, kind="png", scale=8, border=2)
    return b.getvalue()


def _scope(d: ct.Data, c: ct.Choice | None) -> list:
    out: list = []
    for n, s in enumerate(ct.taken(d, c) if c else d.services, 1):
        # a service without scope lines is still listed: the client must see everything that is offered
        rows = [x for x in s.scope if x.lines or x.name] or [ct.Scope(name=s.name)]
        label = ct.names(d).get(s.waits)
        when = ", ".join(x for x in (f"starts after {escape(label)}" if label else "", f"from {dmy(s.start)}" if s.start else "") if x)
        tail = f'  <font name="B-Medium" size="{12 * U:.1f}" color="#17587a">{when}</font>' if when else ""
        if s.optional and not c:
            tail += f'  <font name="B-Medium" size="{12 * U:.1f}" color="#17587a">optional</font>'
        head = P(f"{n}. {escape(s.name)}{tail}", H3, raw=True)
        lines = [[P("Process", HEAD), P("What we do", HEAD), P("How often", HEAD)]]
        for r in rows:
            what = [P(f"{i}.  {x}" if len(r.lines) > 1 else x, st(leftIndent=17 * U if len(r.lines) > 1 else 0, firstLineIndent=-17 * U if len(r.lines) > 1 else 0)) for i, x in enumerate(r.lines, 1)]
            lines.append([P(r.name or s.name, BOLD), what or P(s.name), P(r.often)])
        t = grid(lines, [150, 411, 105]) if len(lines) > 1 else Spacer(1, 1)
        block = [head, Spacer(1, 8 * U), t, Spacer(1, 22 * U)]
        out += [KeepTogether(block)] if sum(len(r.lines) for r in rows) < 24 else block
    return out


def _packages(d: ct.Data, c: ct.Choice | None) -> list:
    """Side by side; or, once chosen, what the chosen one has."""
    k = d.pack
    if k is None:
        return []
    opts = ct.offered(d)
    if c and c.option:
        opts = [o for o in opts if o.key == c.option]
        head = [P(k.name, HEAD), P(opts[0].name, st(font="SemiBold", color=white, align=TA_CENTER))]
        widths = [526, 140]
    else:
        head = [P(k.name, HEAD), *[P(o.name, st(font="SemiBold", color=white, align=TA_CENTER)) for o in opts]]
        w = min(118, 400 // len(opts))
        widths = [666 - w * len(opts), *[w] * len(opts)]
    keys = {o.key for o in opts}
    rows, style = [head], []
    # a long list still goes on one page
    tight = sum(bool(keys & set(x.on)) for g in k.groups for x in g.lines) > 24
    small = st(13, 15 if tight else 16)
    mid = st(align=TA_CENTER, font="SemiBold")
    rows.append([P("Fee, GST extra", BOLD), *[P(ct.inr(o.fee), mid) for o in opts]])
    style.append(("BACKGROUND", (0, 1), (-1, 1), TINT))
    for g in k.groups:
        lines = [x for x in g.lines if keys & set(x.on)]
        if not lines:
            continue
        style += [("SPAN", (0, len(rows)), (-1, len(rows))), ("BACKGROUND", (0, len(rows)), (-1, len(rows)), HexColor("#e6e9e6"))]
        rows.append([P(g.name, st(13, 17, "SemiBold")), *[""] * len(opts)])
        rows += [[P(x.name, small), *[Tick(o.key in x.on) for o in opts]] for x in lines]
    extras = [x for x in k.extras if not c or c.extras.get(x.key)]
    if extras:
        style += [("SPAN", (0, len(rows)), (-1, len(rows))), ("BACKGROUND", (0, len(rows)), (-1, len(rows)), HexColor("#e6e9e6"))]
        rows.append([P("Added to the package" if c else "You can add", st(13, 17, "SemiBold")), *[""] * len(opts)])
        for x in extras:
            n = c.extras[x.key] if c else 1
            style.append(("SPAN", (1, len(rows)), (-1, len(rows))))
            rows.append([P(f"{x.name}{f', {x.help}' if x.help else ''}", small), P(ct.inr(x.fee * n) + (f" for {n}" if c and x.many else " each" if x.many else ""), st(13, 16, "SemiBold", align=TA_CENTER)), *[""] * (len(opts) - 1)])
    style += [("ALIGN", (1, 0), (-1, -1), "CENTER"), ("VALIGN", (1, 1), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 1), (-1, -1), (0 if tight else .5) * U), ("BOTTOMPADDING", (0, 1), (-1, -1), (1.8 if tight else 3) * U)]
    out: list = [grid(rows, widths, *style)]
    if k.note and not c:
        out += [Spacer(1, 10 * U), P(k.note, st(13, 18))]
    if k.excludes:
        out += [Spacer(1, 6 * U), P(f"Not included: {k.excludes[0].lower() + k.excludes[1:]}", st(13, 18, color=MUTED))]
    return out


def _fees(d: ct.Data, c: ct.Choice | None) -> list:
    out: list = []
    services = ct.taken(d, c) if c else d.services
    rows = [[P("Service", HEAD), P("How it is charged", HEAD), P("Fee", HEADR)]]
    if d.pack and c and c.option:
        o = next(x for x in d.pack.options if x.key == c.option)
        rows.append([P(f"{d.pack.name}, {o.name}", BOLD), P("One time"), P(ct.inr(o.fee), RIGHT)])
        rows += [[P(x.name + (f" x {n}" if n > 1 else ""), BOLD), P("One time"), P(ct.inr(x.fee * n), RIGHT)] for x in d.pack.extras if (n := c.extras.get(x.key, 0))]
    elif d.pack:
        rows.append([P(d.pack.name, BOLD), P("One time, by the package you choose"), [P(f"{o.name} {ct.inr(o.fee)}", RIGHT) for o in ct.offered(d)]])
    for s in services:
        r = ct.fee_rows(s.fee)
        extra = [P(s.fee.note, MUT)] if s.fee.note else []
        name = [P(s.name, BOLD), *([P("Optional", MUT)] if s.optional and not c else [])]
        if len(r) == 1:
            rows.append([name, [P(r[0][0]), *extra], P(r[0][1], RIGHT)])
        else:
            rows.append([name, [Table([[P(a), P(b, RIGHT)] for a, b in r], colWidths=[325 * U, 134 * U], style=TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1 * U), ("VALIGN", (0, 0), (-1, -1), "TOP")])), *extra], ""])
    spans = [("SPAN", (1, i), (2, i)) for i, r in enumerate(rows) if r[2] == ""]
    out.append(grid(rows, [185, 331, 150], *spans))
    if c or not d.pack or len(ct.offered(d)) == 1:
        t = ct.totals(d, c or ct.tidy(d, ct.Choice(services=[s.ref for s in d.services])))
        cells = [[P(label, st(color=white)), P(("from " if key == "month" and t["grows"] else "") + ct.inr(t[key]), st(25, 32, "Bold", white))]
                 for key, label in ct.EVERY.items() if t[key]]
        if cells:
            n = max(3, len(cells))
            w = (666 - 12 * (n - 1)) / n
            row, widths, style = [], [], [("LEFTPADDING", (0, 0), (-1, -1), 16 * U), ("TOPPADDING", (0, 0), (-1, -1), 10 * U), ("BOTTOMPADDING", (0, 0), (-1, -1), 14 * U), ("VALIGN", (0, 0), (-1, -1), "TOP")]
            for i, x in enumerate(cells):
                if i:
                    row.append("")
                    widths.append(12 * U)
                style.append(("BACKGROUND", (len(row), 0), (len(row), 0), BLUE))
                row.append(x)
                widths.append(w * U)
            out += [Spacer(1, 18 * U), Table([row], colWidths=widths, style=TableStyle(style), hAlign="LEFT")]
    if d.remarks:
        out += [Spacer(1, 22 * U), P("Remarks", H3), Spacer(1, 6 * U), P(d.remarks, st(14, 22))]
    terms = [*d.terms, *([f"This proposal is valid until {dmy(d.valid_until)}."] if d.valid_until and not c else [])]
    if terms:
        rows = [P(f"{i}.  {x}", st(14, 23, leftIndent=20 * U, firstLineIndent=-20 * U)) for i, x in enumerate(terms, 1)]
        out += [Spacer(1, 24 * U), KeepTogether([P("Terms and conditions", H3), Spacer(1, 6 * U), rows[0]]), *rows[1:]]
    return out


def _docs(d: ct.Data, c: ct.Choice | None) -> list:
    out: list = []
    for g in ct.stages(d, c):
        rows = []
        for x in g["docs"]:
            rows.append([Square(), P(escape(x["name"]) + (f'<font color="#5a6a72">. {escape(x["help"])}</font>' if x["help"] else ""), raw=True), P(", ".join(x["need"]), st(12, 18, "Medium", HexColor("#17587a"), TA_RIGHT))])
        t = Table(rows, colWidths=[26 * U, 410 * U, 230 * U], hAlign="LEFT", style=TableStyle([
            ("LINEABOVE", (0, 0), (-1, -1), .7 * U, HexColor("#cfd6d9")), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 5 * U),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8 * U), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (0, -1), 8 * U)]))
        say = "Please send these to start. Each one is asked only once." if g["stage"] == "now" else "Nothing to send now. We will ask you when it is time."
        block = [P(g["title"], H3), P(say, MUT), Spacer(1, 8 * U), t, Spacer(1, 22 * U)]
        out += [KeepTogether(block)] if len(rows) < 18 else block
    return out


def _payment(d: ct.Data, c: ct.Choice | None, number: str, bank: dict, qr: bytes | None) -> list:
    out: list = []
    fixed = c or (ct.tidy(d, ct.Choice(services=[s.ref for s in d.services])) if not d.pack or len(ct.offered(d)) == 1 else None)
    t = ct.totals(d, fixed) if fixed else None
    if d.advance != "none":
        how = t["advance_for"] if t else {"half": "Half of the fees", "full": "The fees", "amount": "Advance"}[d.advance]
        said = f"{how}, {ct.inr(t['advance'])}" + (f", and GST at {d.gst_rate.normalize():f}%, {ct.inr(t['advance_gst'])}" if t["advance_gst"] else "") if t else f"{how} of what you choose. The amount shows when you accept."
        if not t or t["advance"]:
            out += [Table([[[P("Advance on acceptance", st(17, 24, "SemiBold", white)), P(said, st(color=white))], P(ct.inr(t["advance_total"]) if t else "", st(32, 38, "Bold", white, TA_RIGHT))]],
                          colWidths=[(446 if t else 640) * U, (220 if t else 26) * U], style=TableStyle([("BACKGROUND", (0, 0), (-1, -1), SLATE), ("LEFTPADDING", (0, 0), (-1, -1), 22 * U), ("RIGHTPADDING", (0, 0), (-1, -1), 22 * U if t else 0),
                                                                                                         ("TOPPADDING", (0, 0), (-1, -1), 14 * U), ("BOTTOMPADDING", (0, 0), (-1, -1), 18 * U), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))]
            if t and len(t["advance_parts"]) > 1:
                rows = [[P("Counted on", HEAD), P("Fee", HEADR)], *[[P(x, BOLD), P(ct.inr(v), RIGHT)] for x, v in t["advance_parts"]]]
                out += [Spacer(1, 14 * U), grid(rows, [516, 150])]
            out.append(Spacer(1, 28 * U))
    left, right = [], []
    if bank.get("account_no"):
        rows = [[P(a, MUT), P(bank[k], BOLD)] for a, k in (("Account name", "account_name"), ("Account number", "account_no"), ("Bank and branch", "bank"), ("IFSC", "ifsc")) if bank.get(k)]
        left = [P("By bank transfer", H3), Spacer(1, 10 * U), grid(rows, [130, 282], header=False), Spacer(1, 14 * U), P(f"Please write {number} in the payment remarks.")]
    if bank.get("upi") or qr:
        amount = t["advance_total"] if t else None
        im = qr or qr_png(upi_link(bank, number, amount))
        from reportlab.platypus import Image as Pic

        w, h = ImageReader(io.BytesIO(im)).getSize()
        k = min(200 * U / w, 270 * U / h)
        right = [P("By UPI", H3), Spacer(1, 10 * U), Table([[Pic(io.BytesIO(im), w * k, h * k)]], colWidths=[220 * U], style=TableStyle([("BACKGROUND", (0, 0), (-1, -1), white), ("BOX", (0, 0), (-1, -1), .7 * U, HexColor("#cfd6d9")), ("ALIGN", (0, 0), (-1, -1), "CENTER")])),
                 Spacer(1, 8 * U), P(bank.get("upi") or "", st(font="SemiBold", align=TA_CENTER)), P("Scan with any UPI app", st(color=MUTED, align=TA_CENTER))]
    if left or right:
        out.append(Table([[left or "", right or ""]], colWidths=[446 * U, 220 * U], style=TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (0, 0), 34 * U), ("RIGHTPADDING", (1, 0), (1, 0), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")])))
    return out


def _answer(answer: dict, entity: dict) -> list:
    at = datetime.fromisoformat(answer["at"]).astimezone(ZoneInfo("Asia/Kolkata"))
    rows = [("Accepted by", answer["name"]), ("Designation", answer.get("designation") or ""), ("On", f"{at:%d-%b-%Y, %H:%M} IST"),
            ("How", "By the client, on the link sent with the proposal" if answer["how"] == "link" else f"Recorded by {answer.get('staff') or entity['name']}: {answer['how']}")]
    return [P("Acceptance", H3), Spacer(1, 10 * U), grid([[P(a, MUT), P(b, BOLD)] for a, b in rows if b], [150, 516], header=False)]


def make(d: ct.Data, *, number: str, version: int, on, entity: dict, bank: dict, pictures: dict[str, bytes], choice: ct.Choice | None = None, answer: dict | None = None) -> bytes:
    """pictures: logo, cover, intro, about, qr, all optional. With a choice it is the accepted copy: only what was chosen."""
    _fonts()
    det = entity.get("details", {})
    name = entity["name"]
    show = d.pages

    def cover(c, _):
        c.setFillColor(PAPER)
        c.rect(0, 0, W * U, H * U, stroke=0, fill=1)
        photo(c, pictures.get("cover"), ((0, 230), (W, 308), (W, 828), (0, 754)), dark=.6)
        poly(c, BLUE, (0, 240), (W, 180), (W, 318))
        poly(c, BLUE, (0, 748), (W, 822), (0, 890))
        poly(c, SLATE, (0, 890), (W, 822), (W, H), (0, H))
        logo(c, pictures.get("logo"), name, 44, 40, 300, 100)
        box(c, [P("BUSINESS", st(78, 76, "ExtraBold", white)), P("PROPOSAL", st(78, 76, "ExtraBold", white))], 78, 392, 640)
        soft = HexColor("#d3dde1")
        box(c, [P("Accepted by" if answer else "Prepared for", st(16, 24, color=soft)), P(d.client.name, st(20, 26, "SemiBold", white)), P(f"{number}{f', version {version}' if version > 1 else ''} · {dmy(on)}", st(16, 24, color=soft))], 78, 958, 400)
        box(c, [P(name, st(15, 22, "SemiBold", white, TA_RIGHT)), P("\n".join(x for x in (det.get("address"), det.get("website") or det.get("email")) if x), st(15, 22, color=white, align=TA_RIGHT))], 478, 958, 260)

    def foot(c, doc):
        poly(c, SLATE, *BODY_BOTTOM)
        box(c, [P(f"{doc.page:02d}", st(38, 40, "ExtraBold", SLATE, TA_RIGHT))], 638, 992, 100)

    def intro(c, doc):
        c.setFillColor(PAPER)
        c.rect(0, 0, W * U, H * U, stroke=0, fill=1)
        photo(c, pictures.get("intro"), ((0, 0), (W, 0), (W, 330), (0, 330)))
        poly(c, BLUE, (W, 215), (W, 360), (225, 300))
        poly(c, PAPER, (0, 345), (225, 300), (W, 360), (W, 420), (0, 420))
        box(c, [P("Introduction", H1), Spacer(1, 24 * U), P(det.get("intro", ""), st(17, 30))], 78, 430, 638)
        foot(c, doc)

    def about(c, doc):
        c.setFillColor(PAPER)
        c.rect(0, 0, W * U, H * U, stroke=0, fill=1)
        poly(c, BLUE, (0, 60), (480, 60), (480, 426), (0, 426))
        photo(c, pictures.get("about"), ((495, 0), (W, 0), (W, 494), (384, 494)))
        box(c, [P("What", st(64, 72, "Bold", white)), P("We Do", st(64, 72, "Bold", white))], 78, 120, 300)
        box(c, [P(det.get("about", ""), st(15, 27))], 78, 560, 290)
        for i, x in enumerate(det.get("offers", [])[:6]):
            y = 560 + i * 74
            c.setFillColor(BLUE)
            c.roundRect(420 * U, (H - y - 40) * U, 46 * U, 40 * U, 6 * U, stroke=0, fill=1)
            box(c, [P(f"{i + 1:02d}", st(18, 26, "Medium", white, TA_CENTER))], 420, y + 5, 46)
            box(c, [P(x, st(18, 24, "SemiBold"))], 484, y + 7, 250)
        foot(c, doc)

    def body(c, doc):
        c.setFillColor(PAPER)
        c.rect(0, 0, W * U, H * U, stroke=0, fill=1)
        poly(c, BLUE, *BODY_TOP)
        foot(c, doc)

    def thanks(c, _):
        c.setFillColor(BLUE)
        c.rect(0, 0, W * U, H * U, stroke=0, fill=1)
        poly(c, PAPER, (0, 0), (W, 0), (W, 208), (0, 250))
        poly(c, SLATE, (0, 142), (W, 208), (0, 250))
        poly(c, PAPER, (0, 860), (W, 918), (W, H), (0, H))
        poly(c, SLATE, (0, 862), (W, 815), (W, 920))
        box(c, [P("Thank You", st(64, 80, "Bold", white, TA_CENTER))], 0, 470, W)
        box(c, [P(det.get("website") or name, st(18, 24, align=TA_CENTER))], 0, 985, W)

    pad = {"leftPadding": 0, "rightPadding": 0, "topPadding": 0, "bottomPadding": 0}
    full = lambda i: [Frame(64 * U, 140 * U, 666 * U, 870 * U, id=i, **pad)]  # noqa: E731
    out = io.BytesIO()
    doc = BaseDocTemplate(out, pagesize=(W * U, H * U), title=f"Proposal {number}", author=name, subject=f"For {d.client.name}")
    doc.addPageTemplates([PageTemplate(id=i, frames=full(i), onPage=f) for i, f in (("cover", cover), ("intro", intro), ("about", about), ("body", body), ("thanks", thanks))])
    story: list = [Spacer(1, 1)]

    def page(template: str, title: str = "", rows: list | None = None) -> None:
        story.extend([NextPageTemplate(template), PageBreak()])
        story.extend([P(title, H1), Spacer(1, 20 * U), *rows] if rows else [Spacer(1, 1)])

    if show.intro and det.get("intro") and not answer:
        page("intro")
    if show.intro and (det.get("about") or det.get("offers")) and not answer:
        page("about")
    if d.pack:
        page("body", "Your Package" if choice else "Choose Your Package" if len(ct.offered(d)) > 1 else "What Is Included", _packages(d, choice))
    if show.scope and (rows := _scope(d, choice)):
        page("body", "Scope of Work", rows)
    page("body", "Commercials", _fees(d, choice))
    if show.docs and (rows := _docs(d, choice)):
        page("body", "Documents We Need", rows)
    rows = _payment(d, choice, number, bank, pictures.get("qr")) if show.payment else []
    if answer:
        rows += [Spacer(1, 40 * U), *_answer(answer, entity)]
    else:
        rows += [Spacer(1, 40 * U), KeepTogether([P("To accept", H3), Spacer(1, 6 * U), P("Open the link sent with this proposal, " + ("choose your package " if d.pack and len(ct.offered(d)) > 1 else "") + "and press Accept. Work starts when we have your acceptance and the documents marked “Now”.", st(15, 23)),
                                                  *([Spacer(1, 50 * U), P(f"For {name}", BOLD), P(", ".join(x for x in (det.get("signatory"), det.get("designation")) if x), MUT)] if det.get("signatory") else [])])]
    page("body", "Payment" if show.payment else "Acceptance", rows)
    page("thanks")
    doc.build(story)
    return out.getvalue()
