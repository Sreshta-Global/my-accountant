"""Papers of a company (notices, minutes, extracts, reports) as a few kinds of pieces, and the same paper in Word and as a PDF. Text is justified.

In a text, **words** are bold and a new line starts a new line."""

from __future__ import annotations

import io
import re
from copy import deepcopy
from dataclasses import dataclass, field
from html import escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH as A
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from app.core import logo as logos
from app.drafting.doc import _font, _printable
from app.payroll import template as tp

BLANK = re.compile(r"\[[^\[\]]{3,120}\]")  # something the app does not know yet
MARK = re.compile(r"[{\[<«]{1,2}\s*text\s*[}\]>»]{1,2}", re.IGNORECASE)


@dataclass
class E:
    kind: str  # c: centred | p | h: small heading | H: heading of a report | t: table | sign | br | logo
    text: str = ""
    size: float = 11.5
    bold: bool = False
    after: float = 7
    indent: float = 0
    align: str = "J"  # J | L | R
    rows: list = field(default_factory=list)  # of t; of sign: a list of lines for each who signs
    widths: list = field(default_factory=list)  # in cm
    right: tuple = ()  # columns of numbers
    strong: tuple = ()  # rows in bold
    head: bool = True
    top: bool = False  # the name and address of the company, left out where the firm's format has them


def c(text, size=12, bold=True, after=7) -> E:
    return E("c", text, size, bold, after)


def p(text, indent=0, align="J", after=7, bold=False) -> E:
    return E("p", text, indent=indent, align="L" if align == "J" and "\n" in text else align, after=after, bold=bold)


def h(text) -> E:
    return E("h", text, bold=True, after=3, align="L")


def H(text) -> E:
    return E("H", text.upper(), bold=True, after=6, align="L")


def t(rows, widths, right=(), strong=(), head=True) -> E:
    return E("t", rows=[[str(x if x is not None else "") for x in r] for r in rows], widths=widths, right=tuple(right), strong=tuple(strong), head=head)


def sign(*who) -> E:
    return E("sign", rows=[list(x) for x in who])


BR = E("br")


def paras(text: str, indent=0) -> list[E]:
    """What staff typed: every line is a paragraph."""
    return [p(x.strip(), indent) for x in (text or "").split("\n") if x.strip()]


def blanks(es: list[E]) -> list[str]:
    """What is still to be filled in, as it is written in the paper."""
    out: dict[str, None] = {}
    for e in es:
        for x in [e.text, *(y for r in e.rows for y in r)]:
            for m in BLANK.findall(x):
                out[m[1:-1]] = None
    return list(out)


def _even(e: E, i: int, j: int, v: str) -> bool:
    """Only a wide cell is justified. In a narrow one the words would stand far apart."""
    return e.widths[j] >= 7 and "\n" not in v and not (e.head and i == 0)


def _bits(text: str):
    text = re.sub(r"₹\s*", "Rs. ", text)  # the font of the PDF has no rupee sign
    for i, x in enumerate(text.split("**")):
        if x:
            yield x, i % 2 == 1


# ---- Word -----------------------------------------------------------------------------------------------------------------
def _runs(par, e: E, text: str, bold: bool, size: float | None, mark=True) -> None:
    for x, strong in _bits(text):
        for part in re.split(rf"({BLANK.pattern})", x):
            if not part:
                continue
            r = par.add_run()
            for i, line in enumerate(_printable(part).split("\n")):
                if i:
                    r.add_break()
                r.add_text(line)
            r.bold = True if bold or strong else None
            r.underline = True if e.kind == "H" else None
            if size:
                r.font.size = Pt(size)
            if mark and BLANK.fullmatch(part):
                r.font.highlight_color = 7  # yellow


def _borders(tb) -> None:
    pr, box = tb._tbl.tblPr, OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        x = OxmlElement(f"w:{side}")
        for k, v in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", "444444")):
            x.set(qn(f"w:{k}"), v)
        box.append(x)
    pr.append(box)


def _grid(d, e: E):
    n = len(e.rows[0])
    tb = d.add_table(len(e.rows), n)
    tb.autofit = False
    for j, w in enumerate(e.widths):
        tb.columns[j].width = Cm(w)
    return tb


def _write(d, es: list[E], logo: bytes | None, plain: bool) -> None:
    """plain: the paper is the app's own, so sizes are set here. In the firm's own format the sizes of its file stay."""
    size = lambda v: v if plain else None
    new_page = False
    for e in es:
        if e.kind == "br":
            new_page = True
            continue
        if e.kind in ("t", "sign") and new_page:
            d.add_paragraph().paragraph_format.page_break_before = True
            new_page = False
        if e.kind == "logo":
            if logo:
                x = d.add_paragraph()
                x.alignment, x.paragraph_format.space_after = A.CENTER, Pt(4)
                w, hh = logos.fit(logo, 6, 1.8)
                x.add_run().add_picture(io.BytesIO(logo), Cm(w), Cm(hh))
        elif e.kind == "t":
            tb = _grid(d, e)
            _borders(tb)
            for i, r in enumerate(e.rows):
                row = tb.rows[i]._tr.get_or_add_trPr()
                row.append(OxmlElement("w:cantSplit"))
                if e.head and i == 0:
                    row.append(OxmlElement("w:tblHeader"))
                for j, v in enumerate(r):
                    cell = tb.cell(i, j)
                    cell.width = Cm(e.widths[j])
                    x = cell.paragraphs[0]
                    f = x.paragraph_format
                    f.space_after = f.space_before = Pt(2)
                    f.keep_with_next = True if len(e.rows) <= 16 and i + 1 < len(e.rows) else None
                    x.alignment = A.RIGHT if j in e.right else A.JUSTIFY if _even(e, i, j, v) else A.LEFT
                    _runs(x, e, v, e.head and i == 0 or i in e.strong, size(10.5))
            d.add_paragraph().paragraph_format.space_after = Pt(2)
        elif e.kind == "sign":
            n = max(2, len(e.rows))
            tb = d.add_table(1, n)
            tb.autofit = False
            tb.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for j, lines in enumerate(e.rows):
                cell = tb.cell(0, j)
                cell.width = Cm(16 / n)
                cell.paragraphs[0].paragraph_format.space_after = Pt(26)
                for k, line in enumerate(lines):
                    x = cell.add_paragraph()
                    x.paragraph_format.space_after = Pt(0)
                    _runs(x, e, line, k == 0 and ":" not in line, size(11.5))
            d.add_paragraph().paragraph_format.space_after = Pt(4)
        else:
            x = d.add_paragraph()
            f = x.paragraph_format
            x.alignment = {"c": A.CENTER}.get(e.kind) or {"J": A.JUSTIFY, "L": A.LEFT, "R": A.RIGHT}[e.align]
            f.space_after = Pt(e.after)
            f.keep_with_next = True if e.kind in ("h", "H", "c") or e.text.endswith(":") else None
            if e.kind == "H":
                f.space_before = Pt(8)
            if e.indent:
                f.left_indent = Cm(e.indent)
            if new_page:
                f.page_break_before = True
            _runs(x, e, e.text, e.bold, size(e.size) if e.kind == "c" else None)
        new_page = False


def _page_number(par) -> None:
    par.alignment = A.CENTER
    r = par.add_run("Page ")
    r.font.size = Pt(9)
    for kind in ("begin", None, "end"):
        r = par.add_run()
        r.font.size = Pt(9)
        x = OxmlElement("w:fldChar" if kind else "w:instrText")
        if kind:
            x.set(qn("w:fldCharType"), kind)
        else:
            x.text = "PAGE"
        r._r.append(x)


def word(es: list[E], logo: bytes | None = None) -> bytes:
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height, s.left_margin, s.right_margin, s.top_margin, s.bottom_margin = Cm(21), Cm(29.7), Cm(2.5), Cm(2.5), Cm(2), Cm(2)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(11.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    st.paragraph_format.line_spacing = 1.12
    _page_number(s.footer.paragraphs[0])
    _write(d, es, logo, True)
    return _out(d)


def _out(d) -> bytes:
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def _place(d):
    """The paragraph of the firm's format where the paper goes."""
    for x in d.element.body.iterchildren(qn("w:p")):
        if MARK.search(tp._spots(x)[0]):
            return x
    return None


def check_format(data: bytes) -> list[str]:
    """What the firm's format has that the app fills in. Raises template.Bad when it can't be used."""
    d = tp._open(data)
    if _place(d) is None:
        raise tp.Bad("Write {Text} on a line of its own in the Word file, where the notice, minutes or extract should come. Then upload it again.")
    return [k for k in ("Company", "CIN", "Address") if any(tp.norm(w) == tp.norm(k) for root, _ in tp._roots(d) for x in root.iter(qn("w:p")) for _, w in tp._found(tp._spots(x)[0]))]


def in_format(data: bytes, es: list[E], values: dict[str, str], logo: bytes | None = None) -> bytes:
    """The paper inside the firm's own Word file: its heading, footer, font and margins stay."""
    d = tp._open(data)
    at, body = _place(d), d.element.body
    if "Company" in check_format(data):
        es = [e for e in es if not e.top]
    before = list(body)
    _write(d, es, logo, False)
    for x in [x for x in list(body) if x not in before]:
        at.addprevious(x)
    body.remove(at)
    for root, _ in tp._roots(d):
        for x in list(root.iter(qn("w:p"))):
            text, spots = tp._spots(x)
            for m, w in reversed(tp._found(text)):
                if tp.norm(w) in values:
                    tp._put(x, m.start(), m.end(), spots, values[tp.norm(w)])
    return _out(d)


# ---- PDF -------------------------------------------------------------------------------------------------------------------
def pdf(es: list[E], title: str, author: str, logo: bytes | None = None) -> bytes:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (
        CondPageBreak,
        Image,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    font = _font()

    def html(text: str, bold=False, line=False) -> str:
        s = "".join(f"<b>{escape(x)}</b>" if strong and not bold else escape(x) for x, strong in _bits(_printable(text))).replace("\n", "<br/>")
        s = BLANK.sub(lambda m: f'<font backColor="#fff2a8">{m[0]}</font>', s)
        s = f"<u>{s}</u>" if line else s
        return f"<b>{s}</b>" if bold else s

    def par(text, size=11.5, align=TA_JUSTIFY, bold=False, line=False, **kw):
        return Paragraph(html(text, bold, line), ParagraphStyle("x", fontName=font, fontSize=size, leading=size * 1.28, alignment=align, **kw))

    story: list = []
    for e in es:
        if e.kind == "br":
            story.append(PageBreak())
        elif e.kind == "logo":
            if logo:
                w, hh = logos.fit(logo, 6 * cm, 1.8 * cm)
                story += [Image(io.BytesIO(logo), w, hh), Spacer(1, 4)]
        elif e.kind == "t":
            rows = [[par(v if v.strip() else v.replace("\n", "\xa0\n\xa0"), 10.3, TA_RIGHT if j in e.right else TA_JUSTIFY if _even(e, i, j, v) else TA_LEFT, e.head and i == 0 or i in e.strong) for j, v in enumerate(r)] for i, r in enumerate(e.rows)]
            g = Table(rows, [w * cm for w in e.widths], repeatRows=1 if e.head else 0, hAlign="LEFT")
            g.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, HexColor("#444444")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), *([("NOSPLIT", (0, 0), (-1, -1))] if len(rows) <= 16 else [])]))
            story += [g, Spacer(1, 9)]
        elif e.kind == "sign":
            n = max(2, len(e.rows))
            cells = [[Spacer(1, 30), *(par(x, align=TA_LEFT, bold=k == 0 and ":" not in x) for k, x in enumerate(lines))] for lines in e.rows] + [""] * (n - len(e.rows))
            g = Table([cells], [16 * cm / n] * n, hAlign="LEFT")
            g.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("NOSPLIT", (0, 0), (-1, -1))]))
            story += [g, Spacer(1, 8)]
        elif e.kind == "c":
            story.append(par(e.text, e.size, TA_CENTER, e.bold, spaceAfter=e.after, keepWithNext=1 if e.bold else 0))
        else:
            if e.kind in ("h", "H"):
                story.append(CondPageBreak(70))
            lead = e.kind in ("h", "H") or e.text.endswith(":")
            story.append(par(e.text, e.size, {"J": TA_JUSTIFY, "L": TA_LEFT, "R": TA_RIGHT}[e.align], e.bold, e.kind == "H", spaceAfter=e.after, spaceBefore=6 if e.kind == "H" else 0, leftIndent=e.indent * cm, keepWithNext=1 if lead else 0))

    def foot(cv, doc) -> None:
        cv.saveState()
        cv.setFont(font, 9)
        cv.drawCentredString(A4[0] / 2, 24, f"Page {doc.page}")
        cv.restoreState()

    b = io.BytesIO()
    SimpleDocTemplate(b, pagesize=A4, leftMargin=2.5 * cm - 6, rightMargin=2.5 * cm - 6, topMargin=1.8 * cm, bottomMargin=1.9 * cm, title=title, author=author).build(deepcopy(story), onFirstPage=foot, onLaterPages=foot)
    return b.getvalue()
