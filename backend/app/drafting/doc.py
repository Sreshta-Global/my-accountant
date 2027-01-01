"""A reply as a few kinds of blocks: headings, paragraphs, lists and tables. Whatever is pasted is cut down to these,
so nothing else ever reaches the page, the Word file or the PDF."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path

from app.core import logo as logos

INLINE = {"b": "b", "strong": "b", "i": "i", "em": "i", "u": "u"}
HEADS = {f"h{i}" for i in range(1, 7)}
BREAKS = {"p", "div", "section", "article", "blockquote", "pre", "header", "footer", "main", "figure", "hr", "dl", "dt", "dd"}
SKIP = {"script", "style", "head", "title", "svg", "button", "textarea", "select", "iframe", "object", "math", "template", "noscript"}
MAX_HTML = 600_000


@dataclass
class Block:
    kind: str  # p | h | ul | ol | table
    html: str = ""  # of p and h: text with <b>, <i>, <u> and <br> only
    items: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    head: bool = False  # the first row of the table is its heading

    @property
    def text(self) -> str:
        return plain(self.html)


def plain(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br>", "\n", html)))


class _Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[Block] = []
        self.buf: list[str] = []
        self.on: list[tuple[str, str]] = []  # inline tags now open: (tag as written, our tag)
        self.kind = "p"
        self.lists: list[Block] = []
        self.in_item = False
        self.table: Block | None = None
        self.depth = 0  # of tables in tables, whose text is kept in the outer cell
        self.cell = False
        self.skip = 0

    # ---- inline
    def _take(self) -> str:
        s = "".join(self.buf) + "".join(f"</{o}>" for _, o in reversed(self.on))
        self.buf = [f"<{o}>" for _, o in self.on]
        s = re.sub(r"[ \t\r\n\f\xa0]+", " ", s)
        for _ in range(3):
            s = re.sub(r"<(b|i|u)>\s*</\1>", " ", s)
        s = re.sub(r"</(b|i|u)>(\s*)<\1>", r"\2", s)
        return re.sub(r"^(?:\s|<br>)+|(?:\s|<br>)+$", "", re.sub(r" *<br> *", "<br>", s))

    def _flush(self) -> None:
        s = self._take()
        if self.cell and self.table:
            if s:
                cell = self.table.rows[-1]
                cell[-1] = f"{cell[-1]}<br>{s}" if cell[-1] else s
        elif self.lists and self.in_item:
            if s:
                items = self.lists[-1].items
                items[-1] = f"{items[-1]}<br>{s}" if items[-1] else s
        elif s:
            self.out.append(Block(self.kind, s))

    # ---- tags
    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        if self.skip:
            return
        if tag == "br":
            self.buf.append("<br>")
        elif tag in INLINE:
            self.on.append((tag, INLINE[tag]))
            self.buf.append(f"<{INLINE[tag]}>")
        elif tag == "table":
            self._flush()
            self.depth += 1
            if self.depth == 1:
                self.table = Block("table")
                self.out.append(self.table)
        elif tag == "tr" and self.table and self.depth == 1:
            self._flush()
            self.cell = False
            self.table.rows.append([])
        elif tag in ("td", "th") and self.table and self.depth == 1:
            self._flush()
            if not self.table.rows:
                self.table.rows.append([])
            if tag == "th" and len(self.table.rows) == 1:
                self.table.head = True
            self.table.rows[-1].append("")
            self.cell = True
        elif self.cell:
            if tag in BREAKS or tag in HEADS or tag == "li":
                self._flush()
        elif tag in ("ul", "ol"):
            self._flush()
            b = Block(tag)
            if not self.lists:
                self.out.append(b)
            else:  # a list in a list goes on in the same one
                b = self.lists[-1]
            self.lists.append(b)
        elif tag == "li":
            self._flush()
            if not self.lists:
                self.lists.append(Block("ul"))
                self.out.append(self.lists[-1])
            self.lists[-1].items.append("")
            self.in_item = True
        elif tag in HEADS:
            self._flush()
            self.kind = "h"
        elif tag in BREAKS:
            self._flush()

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in INLINE:
            if any(t == tag for t, _ in self.on):
                i = max(j for j, (t, _) in enumerate(self.on) if t == tag)
                closing = self.on[i:]
                self.buf.append("".join(f"</{o}>" for _, o in reversed(closing)))
                self.on = self.on[:i] + closing[1:]
                self.buf.append("".join(f"<{o}>" for _, o in closing[1:]))
        elif tag == "table":
            if self.depth == 1:
                self._flush()
                self.table, self.cell = None, False
            self.depth = max(0, self.depth - 1)
        elif tag in ("td", "th") and self.depth == 1:
            self._flush()
            self.cell = False
        elif self.cell:
            if tag in BREAKS or tag in HEADS or tag == "li":
                self._flush()
        elif tag in ("ul", "ol") and self.lists:
            self._flush()
            self.lists.pop()
            self.in_item = bool(self.lists)
        elif tag == "li":
            self._flush()
            self.in_item = False
        elif tag in HEADS:
            self._flush()
            self.kind = "p"
        elif tag in BREAKS:
            self._flush()

    def handle_data(self, data):
        if self.skip:
            return
        if self.table and not self.cell:  # stray space between cells
            return
        if self.lists and not self.in_item and not data.strip():
            return
        self.buf.append(escape(data, quote=False))


def blocks(html: str) -> list[Block]:
    r = _Reader()
    r.feed(html[:MAX_HTML])
    r.close()
    r._flush()
    out = []
    for b in r.out:
        if b.kind in ("ul", "ol"):
            b.items = [i for i in b.items if plain(i).strip()]
            if b.items:
                out.append(b)
        elif b.kind == "table":
            b.rows = [x for x in b.rows if any(plain(c).strip() for c in x)]
            if b.rows:
                w = max(map(len, b.rows))
                b.rows = [x + [""] * (w - len(x)) for x in b.rows]
                out.append(b)
        elif b.text.strip():
            out.append(b)
    return out


def html_of(bs: list[Block]) -> str:
    out = []
    for b in bs:
        if b.kind == "h":
            out.append(f"<h3>{re.sub(r'</?b>', '', b.html)}</h3>")
        elif b.kind == "p":
            out.append(f"<p>{b.html}</p>")
        elif b.kind == "table":
            rows = []
            for i, r in enumerate(b.rows):
                t = "th" if b.head and i == 0 else "td"
                rows.append("<tr>" + "".join(f"<{t}>{c}</{t}>" for c in r) + "</tr>")
            out.append(f"<table><tbody>{''.join(rows)}</tbody></table>")
        else:
            out.append(f"<{b.kind}>" + "".join(f"<li>{i}</li>" for i in b.items) + f"</{b.kind}>")
    return "".join(out)


def clean(html: str) -> str:
    return html_of(blocks(html))


def text_of(bs: list[Block]) -> str:
    out = []
    for b in bs:
        if b.kind == "table":
            out.append("\n".join(" | ".join(plain(c) for c in r) for r in b.rows))
        elif b.items:
            out.append("\n".join(plain(i) for i in b.items))
        else:
            out.append(b.text)
    return "\n".join(out)


# ---- plain text and Markdown, as an AI's "copy" button gives it -----------------------------------------------------
def _inline(s: str) -> str:
    s = escape(s, quote=False)
    s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|__(?=\S)(.+?)(?<=\S)__", lambda m: f"<b>{m.group(1) or m.group(2)}</b>", s)
    s = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=\S)\*(?![\w*])", r"<i>\1</i>", s)
    s = re.sub(r"\[([^\]\n]+)\]\((?:https?|mailto)[^)\s]*\)", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return re.sub(r"\\([\\`*_{}\[\]()#+.!|-])", r"\1", s)


def from_text(t: str) -> str:
    """Markdown or plain text as HTML, still to be cleaned."""
    out: list[str] = []
    para: list[str] = []
    mode: str | None = None

    def end_para() -> None:
        if para:
            out.append("<p>" + "<br>".join(para) + "</p>")
            para.clear()

    def to(m: str | None) -> None:
        nonlocal mode
        end_para()
        if mode != m:
            if mode:
                out.append(f"</{mode}>")
            if m:
                out.append(f"<{m}>")
            mode = m

    lines = t.replace("\r\n", "\n").split("\n")
    for i, line in enumerate(lines):
        s = line.strip()
        after = next((x.strip() for x in lines[i + 1:] if x.strip()), "")
        if not s:
            if mode == "table" or (mode in ("ul", "ol") and not re.match(r"[-*•]\s|\d{1,2}[.)]\s", after)):
                to(None)
            end_para()
        elif re.fullmatch(r"[-*_]{3,}", s) or s.startswith("```"):
            to(None)
        elif m := re.match(r"#{1,6}\s+(.+?)\s*#*$", s):
            to(None)
            out.append(f"<h3>{_inline(m.group(1))}</h3>")
        elif s.startswith("|") and s.count("|") > 1:
            if re.fullmatch(r"[|\s:-]+", s):
                continue
            first = mode != "table"
            to("table")
            tag = "th" if first and re.fullmatch(r"[|\s:-]+", after) and "-" in after else "td"
            cells = re.split(r"(?<!\\)\|", s.strip("|"))
            out.append("<tr>" + "".join(f"<{tag}>{_inline(c.strip())}</{tag}>" for c in cells) + "</tr>")
        elif m := re.match(r"[-*•]\s+(.*)", s):
            to("ul")
            out.append(f"<li>{_inline(m.group(1))}</li>")
        elif (m := re.match(r"(\d{1,2})[.)]\s+(.*)", s)) and (mode == "ol" or m.group(1) == "1"):
            to("ol")
            out.append(f"<li>{_inline(m.group(2))}</li>")
        else:
            if mode:
                to(None)
            para.append(_inline(s))
    to(None)
    return "".join(out)


# ---- the AI's answer ------------------------------------------------------------------------------------------------
PARTS = {"points": r"points? raised", "needed": r"documents? (?:still )?needed", "reply": r"(?:draft )?(?:reply|document)", "cited": r"sections? and judge?ments?"}


def split(bs: list[Block]) -> dict[str, list[Block]]:
    """By the headings the instructions ask for. An answer without them is the reply as a whole."""
    out: dict[str, list[Block]] = {k: [] for k in PARTS}
    now, first = None, []
    for b in bs:
        name = None
        if b.kind in ("h", "p") and len(b.text) < 60:
            t = re.sub(r"^[\W\d]+|[\W]+$", "", b.text.strip())
            name = next((k for k, rx in PARTS.items() if re.fullmatch(rx + r"(?: from the client)?", t, re.I)), None)
            if name == "reply" and out["reply"]:
                name = None
        if name:
            now = name
        elif now:
            out[now].append(b)
        else:
            first.append(b)
    if not out["reply"]:
        return {**{k: [] for k in PARTS}, "reply": bs}
    return out


def lines(bs: list[Block]) -> list[str]:
    """The entries of a list the AI was asked for, however it wrote them."""
    out = []
    for b in bs:
        if b.kind == "table":
            out += [", ".join(plain(c).strip() for c in r if plain(c).strip()) for r in b.rows[1 if b.head else 0:]]
        else:
            out += b.items and [plain(i) for i in b.items] or b.text.split("\n")
    out = [re.sub(r"^[\W\d]{0,4}(?=[A-Za-z])", "", " ".join(x.split())) for x in out]
    return [x[:300] for x in out if x and not re.fullmatch(r"(?:none|nil|n/?a|not applicable|no .{0,40}needed)\W*", x, re.I)][:60]


# ---- Word and PDF ---------------------------------------------------------------------------------------------------
_RUN = re.compile(r"<(/?)(b|i|u)>|<br>")


def _runs(html: str):
    """(text, tags) pieces; a line break is ("\\n", ...)."""
    on: set[str] = set()
    at = 0
    for m in _RUN.finditer(html):
        if m.start() > at:
            yield unescape(html[at:m.start()]), frozenset(on)
        if m.group() == "<br>":
            yield "\n", frozenset(on)
        elif m.group(1):
            on.discard(m.group(2))
        else:
            on.add(m.group(2))
        at = m.end()
    if at < len(html):
        yield unescape(html[at:]), frozenset(on)


def is_amount(cell: str) -> bool:
    return bool(re.fullmatch(r"[₹(\-]?\s*(?:Rs\.?\s*)?[\d,]+(?:\.\d+)?\)?(?:/-)?|nil|-", plain(cell).strip(), re.I))


def _right(rows: list[list[str]], head: bool, col: int) -> bool:
    body = [r[col] for r in rows[1 if head else 0:] if plain(r[col]).strip()]
    return bool(body) and all(is_amount(c) for c in body)


def _printable(t: str) -> str:
    """Word can't hold control characters."""
    return "".join(ch for ch in t if ch in "\t\n" or ord(ch) >= 32)


def word(bs: list[Block], lead: list[str] | None = None, room: float = 0, logo: bytes | None = None) -> bytes:
    """lead: the letterhead, name first. logo: a picture above it. room: cm left free at the top of the first page for printed letter paper."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Cm(2.54)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    st.paragraph_format.space_after = Pt(8)
    st.paragraph_format.line_spacing = 1.15

    def fill(p, html, bold=False):
        for t, on in _runs(html):
            if t == "\n":
                p.add_run().add_break()
                continue
            r = p.add_run(_printable(t))
            r.bold = True if bold or "b" in on else None
            r.italic = True if "i" in on else None
            r.underline = True if "u" in on else None

    if room:
        d.add_paragraph().paragraph_format.space_after = Pt(room * 28.35)
    if logo:
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(4 if lead else 14)
        w, h = logos.fit(logo, *LOGO_CM)
        p.add_run().add_picture(io.BytesIO(logo), Cm(w), Cm(h))
    for i, x in enumerate(lead or []):
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(0 if i + 1 < len(lead) else 12)
        r = p.add_run(_printable(x))
        r.bold, r.font.size = i == 0, Pt(16 if i == 0 else 10)
        if i + 1 == len(lead):
            pr = p._p.get_or_add_pPr()
            line, edge = OxmlElement("w:pBdr"), OxmlElement("w:bottom")
            for k, v in (("val", "single"), ("sz", "8"), ("space", "6"), ("color", "444444")):
                edge.set(qn(f"w:{k}"), v)
            line.append(edge)
            pr.insert_element_before(line, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:spacing", "w:ind", "w:jc", "w:rPr")
    for b in bs:
        if b.kind == "table":
            t = d.add_table(rows=len(b.rows), cols=len(b.rows[0]))
            t.style = "Table Grid"
            right = [_right(b.rows, b.head, c) for c in range(len(b.rows[0]))]
            for i, r in enumerate(b.rows):
                for c, x in enumerate(r):
                    p = t.cell(i, c).paragraphs[0]
                    p.paragraph_format.space_after = Pt(2)
                    fill(p, x, bold=b.head and i == 0)
                    if right[c]:
                        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            d.add_paragraph().paragraph_format.space_after = Pt(2)
        elif b.kind == "h":
            p = d.add_paragraph()
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.space_before = Pt(6)
            fill(p, b.html, bold=True)
        elif b.kind == "p":
            p = d.add_paragraph()
            p.paragraph_format.keep_together = "____" in b.html  # a signature never breaks over two pages
            fill(p, b.html)
        else:  # numbers are written out, so that every list starts at 1
            for n, i in enumerate(b.items, 1):
                p = d.add_paragraph()
                p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Cm(1), Cm(-0.7)
                p.paragraph_format.tab_stops.add_tab_stop(Cm(1))
                p.paragraph_format.space_after = Pt(4)
                p.add_run(f"{n}.\t" if b.kind == "ol" else "•\t")
                fill(p, i)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


LOGO_CM = (6.5, 2)  # the largest it is printed
_FONT = "/usr/share/fonts/truetype/liberation/LiberationSerif-{}.ttf"


def _font() -> str:
    """Liberation Serif, which looks like Times; Times where it isn't installed. Neither has the rupee sign."""
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if "Reply" in pdfmetrics.getRegisteredFontNames():
        return "Reply"
    faces = {"": "Regular", "-B": "Bold", "-I": "Italic", "-BI": "BoldItalic"}
    if not all(Path(_FONT.format(f)).exists() for f in faces.values()):
        return "Times-Roman"
    for k, f in faces.items():
        pdfmetrics.registerFont(TTFont("Reply" + k, _FONT.format(f)))
        addMapping("Reply", int("B" in k), int("I" in k), "Reply" + k)
    return "Reply"


def pdf(bs: list[Block], title: str, lead: list[str] | None = None, room: float = 0, logo: bytes | None = None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import HRFlowable, Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.proposals.pdf import _fonts

    font = _font()
    base = ParagraphStyle("b", fontName=font, fontSize=11.5, leading=16.5, spaceAfter=8)
    head = ParagraphStyle("h", parent=base, spaceBefore=6, keepWithNext=1)
    item = ParagraphStyle("i", parent=base, leftIndent=0.9 * cm, bulletIndent=0.25 * cm, spaceAfter=4)
    cell = ParagraphStyle("c", parent=base, fontSize=10.5, leading=14, spaceAfter=0)
    num = ParagraphStyle("n", parent=cell, alignment=TA_RIGHT)

    _fonts()

    def fit(html: str) -> str:
        """The text font has no rupee sign and would leave a gap, so that one letter comes from Poppins."""
        return html.replace("<br>", "<br/>").replace("₹", '<font name="P-Regular">₹</font>')

    width = A4[0] - 5 * cm
    flow = [Spacer(1, room * cm)] if room else []
    if logo:
        w, h = logos.fit(logo, *LOGO_CM)
        flow += [Image(io.BytesIO(logo), w * cm, h * cm, hAlign="LEFT"), Spacer(1, 6 if lead else 14)]
    for i, x in enumerate(lead or []):
        flow.append(Paragraph(f"<b>{fit(escape(x))}</b>" if i == 0 else fit(escape(x)), ParagraphStyle(f"l{i > 0}", parent=base, fontSize=16 if i == 0 else 10, leading=21 if i == 0 else 13.5, spaceAfter=0)))
    if lead:
        flow.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#444444"), spaceBefore=6, spaceAfter=12))
    for b in bs:
        if b.kind == "table":
            right = [_right(b.rows, b.head, c) for c in range(len(b.rows[0]))]
            rows = [[Paragraph(f"<b>{fit(x)}</b>" if b.head and i == 0 else fit(x), num if right[c] else cell) for c, x in enumerate(r)] for i, r in enumerate(b.rows)]
            size = [min(max(max(len(plain(r[c])) for r in b.rows), 6), 45) for c in range(len(b.rows[0]))]
            t = Table(rows, colWidths=[width * x / sum(size) for x in size], repeatRows=1 if b.head else 0)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#555555")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
            flow += [t, Spacer(1, 10)]
        elif b.kind == "h":
            flow.append(Paragraph(f"<b>{fit(b.html)}</b>", head))
        elif b.kind == "p":
            p = Paragraph(fit(b.html), base)
            flow.append(KeepTogether(p) if "____" in b.html else p)  # a signature never breaks over two pages
        else:
            flow += [Paragraph(fit(i), item, bulletText=f"{n}." if b.kind == "ol" else "•") for n, i in enumerate(b.items, 1)]
    out = io.BytesIO()

    def foot(c, d):
        c.setFont(font, 9)
        c.drawCentredString(A4[0] / 2, 1.3 * cm, str(d.page))

    SimpleDocTemplate(out, pagesize=A4, leftMargin=2.5 * cm, rightMargin=2.5 * cm, topMargin=2.3 * cm, bottomMargin=2.3 * cm, title=title, author="").build(
        flow or [Paragraph(" ", base)], onFirstPage=foot, onLaterPages=foot)
    return out.getvalue()
