"""The statutory registers as pages of facts and tables, worked out from the record, and the same pages on paper and in Excel.

The columns follow copies of the forms on professional websites: MGT-1, CHG-7, MBP-2, MBP-4, BEN-3, SH-2, rule 17 (directors) and LLP Form 4A."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from reportlab.lib.colors import HexColor, black
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import KeepTogether, PageBreak, SimpleDocTemplate, Spacer, Table, TableStyle

from app.payroll.sheets import HEAD, out, plain
from app.proposals.pdf import P, _fonts, st
from app.roc.record import State, dmy, inr, join, line, said

LINE = HexColor("#555555")
#     key: (name, form, the section, for whom)
REGISTERS = {
    "members": ("Members", "Form MGT-1", "Section 88", "company"),
    "directors": ("Directors and key managers", "With their shareholding", "Section 170", "company"),
    "charges": ("Charges", "Form CHG-7", "Section 85", "company"),
    "loans": ("Loans, guarantees and investments", "Form MBP-2", "Section 186", "company"),
    "contracts": ("Contracts in which directors are interested", "Form MBP-4", "Section 189", "company"),
    "sbo": ("Significant beneficial owners", "Form BEN-3", "Section 90", "company"),
    "duplicates": ("Renewed and duplicate share certificates", "Form SH-2", "Section 46", "company"),
    "partners": ("Partners", "Form 4A", "LLP Rules, rule 22A", "llp"),
    "declared": ("Declarations of beneficial interest", "Forms 4B and 4C", "LLP Rules, rule 22B", "llp"),
    "llp_charges": ("Charges", "No form is prescribed", "For the LLP's own record", "llp"),
}
TITLE = {"members": "Register of Members", "directors": "Register of Directors and Key Managerial Personnel and their Shareholding", "charges": "Register of Charges", "loans": "Register of Loans, Guarantee, Security and Acquisition made by the Company",
         "contracts": "Register of Contracts with Related Party and Contracts and Bodies etc. in which Directors are Interested", "sbo": "Register of Beneficial Owners holding Significant Beneficial Interest", "duplicates": "Register of Renewed and Duplicate Share Certificates",
         "partners": "Register of Partners", "declared": "Declarations of Beneficial Interest in Contribution", "llp_charges": "Charges created by the LLP"}


@dataclass
class T:
    caption: str
    heads: list[str]
    rows: list[list[str]]


@dataclass
class Page:
    facts: list[tuple[str, str]] = field(default_factory=list)
    tables: list[T] = field(default_factory=list)


def money(v) -> str:
    return "" if v is None else inr(v)


def _yes(v: bool) -> str:
    return "Yes" if v else "No"


def _who(p: dict) -> list[tuple[str, str]]:
    body = p.get("kind") == "body"
    return [("Address", p["address"]), ("Email", p["email"]), ("PAN", p["pan"]), *([("CIN or registration number", p["cin"])] if body else [("Father's, mother's or spouse's name", p["father"]), ("Occupation", p["occupation"])]), ("Nationality", p["nationality"])]


def last(s: State, key: str) -> date | None:
    """The day of the last entry."""
    days = {"members": [r.on for r in s.rows], "directors": [d for x in s.directors for d in (x["from"], x["to"]) if d], "loans": [d for x in s.loans.values() for d in (x["on"], x["ended"]) if d],
            "contracts": [x["on"] for x in s.contracts + s.interests], "sbo": [d for x in s.sbos for d in (x["on"], x["to"]) if d], "duplicates": [x["on"] for x in s.swaps],
            "partners": [d for p in s.partners.values() for d in (p["rows"][-1]["on"], p["left"]) if d], "declared": [x["on"] for x in s.declared]}
    if key == "directors":
        days[key] += [r.on for r in s.rows if r.who in {x["who"] for x in s.directors}]
    if key in ("charges", "llp_charges"):
        days[key] = [d for c in s.charges.values() for d in (c["on"], c["ended"], *(x["on"] for x in c["changes"])) if d]
    return max(days[key], default=None)


def pages(s: State, key: str, people: dict[int, dict], srn: dict[str, str]) -> list[Page]:
    """people: {id: {name, folio, pan and what is in record.PERSON}}. srn: {what was due: how it was filed}"""
    name = lambda i: people[i]["name"] if i in people else ""  # noqa: E731
    fol = lambda i: (people[i]["folio"] or "") if i in people else ""  # noqa: E731
    if key == "members":
        res = []
        for cls, c in s.classes.items():
            for who in sorted({r.who for r in s.rows if r.cls == cls}, key=lambda i: (len(fol(i)), fol(i))):
                p, mine = people[who], [r for r in s.rows if r.who == who and r.cls == cls]
                have = s.held(who, cls)
                demat = any(x.who == who and x.cls == cls and x.cert is None for x in s.lots)
                facts = [("Class of shares", f"{cls}, ₹{inr(c['face'])} each"), ("Folio", p["folio"]), ("Member", p["name"]), ("Shares held", inr(have) + (", in demat" if demat else "")), ("Joint holders", p["joint"] or "None"), *_who(p),
                         ("Date of becoming a member", dmy(mine[0].on)), ("Date of ceasing", "" if have else dmy(mine[-1].on)), ("Nominee", " ".join(x for x in (p["nominee"], dmy_text(p["nominee_on"])) if x)), ("Guardian, if a minor", p["guardian"])]
                got = [[dmy(r.on), r.how, inr(r.shares) if r.shares else "", said(r.nos), fol(r.other), name(r.other), ", ".join(r.certs), r.lock_in, money(r.amount), money(r.paid), money(r.amount - r.paid) if r.amount is not None and r.paid is not None else "", r.noncash, inr(r.left), r.note, ""] for r in mine if r.got]
                gone = [[dmy(r.on), r.how, inr(r.shares), said(r.nos), fol(r.other), name(r.other), inr(r.left), r.note, ""] for r in mine if not r.got]
                res.append(Page(facts, [T("Shares received", ["Date", "Allotment or transfer", "Shares", "Share numbers", "Folio of transferor", "Name of transferor", "Certificate no.", "Lock-in", "Payable ₹", "Paid ₹", "Due ₹", "If not in cash", "Balance shares", "Remarks", "Signature"], got),
                                        T("Shares given", ["Date", "Transfer, buy-back or other", "Shares", "Share numbers", "Folio of transferee", "Name of transferee", "Balance shares", "Remarks", "Signature"], gone)]))
        return res
    if key == "directors":
        res = []
        for who in dict.fromkeys(d["who"] for d in s.directors):
            p = people[who]
            facts = [("Name", p["name"]), ("DIN", p["din"]), ("Former name", p["former"] or "None"), ("Father's, mother's or spouse's name", p["father"]), ("Date of birth", dmy_text(p["dob"])), ("Address", p["address"]), ("Nationality", p["nationality"]), ("Occupation", p["occupation"]), ("PAN", p["pan"]), ("Email", p["email"]),
                     ("Offices in other bodies corporate", p["others"] or "None")]
            posts = [[x["post"], dmy(x["approved_on"]), dmy(x["from"]), dmy(x["to"]), x["reason"], ""] for x in s.directors if x["who"] == who]
            held = [[r.cls, inr(s.classes[r.cls]["face"]) if r.cls in s.classes else "", inr(r.shares) if r.got else "", "" if r.got else inr(r.shares), dmy(r.on), r.how, money(r.amount), inr(r.left), "Demat" if "demat" in r.note else "Physical", ""] for r in s.rows if r.who == who and r.shares]
            res.append(Page(facts, [T("Office held", ["Post", "Board resolution", "From", "Until", "Reason", "Signature"], posts), T("Shares held in the company", ["Class", "Face value ₹", "Acquired", "Disposed", "Date", "How", "Price ₹", "Balance", "Form", "Pledged or encumbered"], held)]))
        return res
    if key in ("charges", "llp_charges"):
        rows = [[str(n), c["charge_id"], dmy(c["on"]), dmy(c["registered_on"]), c["property"], ", ".join(x for x in (c["period"], f"₹{inr(c['amount'])}") if x), ", ".join(x for x in (c["holder"], c["holder_address"]) if x), c["terms"], c["instrument"],
                 "; ".join(dmy(x["on"]) for x in c["changes"]), "; ".join(dmy(x["registered_on"]) for x in c["changes"]), "; ".join(x["instrument"] for x in c["changes"] if x["instrument"]), "; ".join(x["what"] + (f", ₹{inr(x['amount'])}" if x["amount"] is not None else "") for x in c["changes"]),
                 dmy(c["ended"]), dmy(c["ended_registered"]), "", ""] for n, c in enumerate(s.charges.values(), 1)]
        return [Page([], [T("", ["No.", "Charge ID", "Date of creation", "Registered on", "Property charged", "Period and amount", "Charge holder and address", "Terms and conditions", "Instrument creating it", "Date of modification", "Modification registered on", "Instrument modifying it", "Particulars of modification", "Date of satisfaction",
                                 "Satisfaction registered on", "Condonation of delay, if any", "Reasons for delay, if any"], rows)])] if rows else []
    if key == "loans":
        rows = [[str(n), x["nature"], dmy(x["on"]), ", ".join(v for v in (x["party"], x["address"]) if v), "Listed" if x["listed"] else "Unlisted", inr(x["amount"]), x["period"], x["purpose"], x["percent"], dmy(x["board_on"]), dmy(x["special_on"]), x["rate"], x["details"], ", ".join(v for v in (dmy(x["ended"]), x["end"]) if v), ""] for n, x in enumerate(s.loans.values(), 1)]
        return [Page([], [T("", ["No.", "Nature", "Date", "Name and address", "Listed or not", "Amount ₹", "Time period", "Purpose", "% of capital, reserves and premium", "Board resolution", "Special resolution", "Rate of interest", "Securities: number, kind and cost", "Repaid, ended or sold", "Signature"], rows)])] if rows else []
    if key == "contracts":
        a = [[dmy(x["on"]), x["party"], name(x["director"]), x["relation"], x["interest"], x["terms"], _yes(x["arms_length"]), dmy(x["board_on"]), *("" if x[k] is None else str(x[k]) for k in ("present", "for_", "against", "neutral")), dmy(x["signed_on"]), x["item"], money(x["amount"]), dmy(x["members_on"]), ""] for x in s.contracts]
        b = [[x["firm"], name(x["director"]), x["nature"], x["holding"], dmy(x["on"]), ""] for x in s.interests]
        return [Page([], [T("Part A. Contracts with related parties and contracts in which directors are interested", ["Date of contract", "Party", "Interested director", "Relation with director or company", "Nature of concern or interest", "Principal terms", "Arm's length", "Board approval", "Directors present", "In favour", "Against", "Neutral", "Register signed at the meeting of", "Item of section 188(1)", "Amount ₹", "Members' approval", "Signature"], a),
                          T("Part B. Bodies corporate, firms or associations in which a director is interested", ["Name", "Interested director", "Nature of interest, or change", "Shareholding", "Date it arose or changed", "Signature"], b)])] if a or b else []
    if key == "sbo":
        rows = []
        for n, x in enumerate(s.sbos, 1):
            p = people[x["who"]]
            rows.append([str(n), p["name"], ", ".join(v for v in (p["address"], p["email"]) if v), dmy_text(p["dob"]), p["father"], p["occupation"], p["nationality"], p["pan"], "", "Current" if x["to"] is None else "Ceased", dmy(x["on"]), dmy(x["to"]), dmy(x.get("entered")), srn.get(f"ben2:{x['event']}", ""), x["interest"], ""])
        return [Page([], [T("", ["No.", "Name", "Address and email", "Date of birth", "Father's, mother's or spouse's name", "Occupation", "Nationality", "PAN or UIN", "Passport no., if a foreign national", "Status", "Declaration under section 90", "Date of cessation", "Date of entry", "BEN-2 (SRN)", "Any other interest", "Instructions, if any"], rows)])] if rows else []
    if key == "duplicates":
        rows = [[str(n), fol(x["who"]), name(x["who"]), x["cls"], x["old"], dmy(x["old_on"]), x["new"], dmy(x["on"]), said(x["nos"]), inr(sum(b - a + 1 for a, b in x["nos"])), x["why"].capitalize(), dmy(x["approved_on"]), ""] for n, x in enumerate(s.swaps, 1)]
        return [Page([], [T("", ["No.", "Folio", "Name", "Class", "Old certificate", "Its date", "New certificate", "Its date", "Share numbers", "Shares", "Reason", "Board approval", "Signature"], rows)])] if rows else []
    if key == "partners":
        res = []
        for who in sorted(s.partners, key=lambda i: (len(fol(i)), fol(i))):
            p, all_ = people[who], []
            x = s.partners[who]
            while x:
                all_.insert(0, x)
                x = x["before"]
            now = all_[-1]
            own = [d for d in s.declared if d["who"] == who]
            facts = [("Folio", p["folio"]), ("Partner", p["name"]), ("DPIN", p["din"]), *_who(p), ("Date of becoming a partner", dmy(now["since"])), ("Date of cessation", dmy(now["left"])), ("Reason for cessation", now["reason"]), ("Nominee", " ".join(v for v in (p["nominee"], dmy_text(p["nominee_on"])) if v))]
            rows = [[dmy(r["on"]), r["form"], inr(r["contribution"]), f"{r['percent']:.2f}%", f"{inr(r['share'])}%", _yes(r["designated"]), srn.get(f"form3:{r['event']}", ""), ""] for y in all_ for r in y["rows"]]
            res.append(Page(facts, [T("Contribution", ["From", "Form of contribution", "Value ₹", "Share of total contribution", "Profit share", "Designated partner", "Form 3 (SRN and date)", "Signature"], rows),
                                    T("Beneficial interest declared under rule 22B", ["Received on", "Beneficial partner and address", "Contribution ₹", "Nature"], [[dmy(d["on"]), ", ".join(v for v in (name(d["owner"]), people[d["owner"]]["address"]) if v), inr(d["amount"]), d["nature"]] for d in own])]))
        return res
    if key == "declared":
        rows = [[str(n), dmy(x["on"]), name(x["who"]), name(x["owner"]), people[x["owner"]]["address"], inr(x["amount"]), x["nature"]] for n, x in enumerate(s.declared, 1)]
        return [Page([], [T("", ["No.", "Received on", "Registered partner (Form 4B)", "Beneficial partner (Form 4C)", "Address", "Contribution ₹", "Nature of interest"], rows)])] if rows else []
    raise KeyError(key)


def dmy_text(v: str | None) -> str:
    return dmy(date.fromisoformat(v)) if v else ""


KIND_OF = {"members": ("allot", "transfer", "reduce", "call_paid", "reissue", "restore", "demat"), "directors": ("director_in", "director_out", "allot", "transfer", "reduce", "reissue", "restore"), "charges": ("charge", "charge_change", "charge_paid"), "llp_charges": ("charge", "charge_change", "charge_paid"), "loans": ("loan", "loan_end"),
           "contracts": ("contract", "interest"), "sbo": ("sbo", "sbo_out"), "duplicates": ("certificate",), "partners": ("terms",), "declared": ("declared",)}


def struck(events: list, key: str, names: dict[int, str]) -> T | None:
    """Entries that were cancelled stay to be seen, with the reason."""
    rows = [[dmy(e.on), ". ".join(x for x in line(e, names) if x), f"{dmy(e.cancelled_at.date())}, {e.cancelled_by}", e.cancel_reason or ""] for e in events if e.cancelled_at is not None and e.confirmed_at is not None and e.kind in KIND_OF[key]]
    return T("Entries cancelled by correction", ["Date of the entry", "Entry", "Cancelled", "Reason"], rows) if rows else None


# ---- on paper --------------------------------------------------------------------------------------------------------------------
def _s(size=11.5, font="Regular", align=0):
    return st(size, size * 1.35, font, black, align)


def _widths(t: T, total: float) -> list[float]:
    """Wide enough for the longest word, then by how much text there is."""
    word = lambda x: max((len(w) for w in re.split(r"[\s]+", str(x))), default=0)  # noqa: E731
    need = [max(word(h), *(word(r[i]) for r in t.rows), 3) * 4.0 + 8 for i, h in enumerate(t.heads)]
    want = [max(n, min(150, max(len(h) * 1.6, *(len(r[i]) * 2.6 for r in t.rows), 20) + 8)) for i, (n, h) in enumerate(zip(need, t.heads))]
    if t.heads[-1] == "Signature":
        want[-1] = max(want[-1], 60)
    k = sum(need)
    if k >= total:
        return [n * total / k for n in need]
    spare, extra = total - k, sum(w - n for w, n in zip(want, need))
    return [n + (spare * (w - n) / extra if extra else spare / len(need)) for w, n in zip(want, need)]


def _grid(t: T, total: float) -> Table:
    size = 9 if len(t.heads) <= 12 else 7.8
    body = [[P(h, _s(size, "SemiBold")) for h in t.heads]] + [[P(str(c or ""), _s(size)) for c in r] for r in t.rows]
    g = Table(body, _widths(t, total), repeatRows=1)
    g.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, LINE), ("BACKGROUND", (0, 0), (-1, 0), HexColor("#f3f4f6")), ("VALIGN", (0, 0), (-1, -1), "TOP"), *((p, (0, 0), (-1, -1), 3) for p in ("LEFTPADDING", "RIGHTPADDING", "TOPPADDING", "BOTTOMPADDING"))]))
    return g


def _facts(pairs: list[tuple[str, str]], total: float, cols=3) -> Table:
    cells = [P(f"{k}: {v or ''}", _s()) for k, v in pairs]
    cells += [""] * (-len(cells) % cols)
    g = Table([cells[i:i + cols] for i in range(0, len(cells), cols)], [total / cols] * cols)
    g.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return g


def _foot(text: str):
    def draw(c, doc) -> None:
        c.saveState()
        c.setFont("B-Regular", 7)
        c.drawString(doc.leftMargin, 18, text)
        c.drawRightString(doc.pagesize[0] - doc.rightMargin, 18, f"Page {doc.page}")
        c.restoreState()
    return draw


def pdf(company: dict, key: str, made: list[Page], extra: T | None, until: date, signs: str) -> bytes:
    """company: {name, id_label, id_no, office}"""
    _fonts()
    b = io.BytesIO()
    doc = SimpleDocTemplate(b, pagesize=landscape(A4), leftMargin=28, rightMargin=28, topMargin=26, bottomMargin=32, title=f"{TITLE[key]}, {company['name']}", author=company["name"])
    W, story = doc.width, []
    form, law = REGISTERS[key][1:3]
    for i, p in enumerate(made or [Page()]):
        if i:
            story.append(PageBreak())
        story += [P(f"{form}. {law}", _s(11, align=1)), P(TITLE[key], _s(17, "Bold", 1)), Spacer(1, 4), _facts([("Company" if company["id_label"] == "CIN" else "LLP", company["name"]), (company["id_label"], company["id_no"]), ("Registered office", company["office"]), *p.facts], W), Spacer(1, 6)]
        for t in p.tables:
            if t.caption:
                story.append(P(t.caption, _s(12, "SemiBold")))
            story += [_grid(t, W) if t.rows else P("No entries", _s()), Spacer(1, 8)]
        if not p.tables:
            story.append(P("No entries", _s()))
    if extra:
        story += [P(extra.caption, _s(12, "SemiBold")), _grid(extra, W), Spacer(1, 8)]
    story.append(KeepTogether([Spacer(1, 26), P(f"Signature: {signs or '________________________'}", _s()), P("Place and date:", _s())]))
    foot = _foot(f"{company['name']}. As on {dmy(until)}.")
    doc.build(story, onFirstPage=foot, onLaterPages=foot)
    return b.getvalue()


def _table(ws, t: T) -> None:
    if t.caption:
        ws.append([t.caption])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.append(t.heads)
    for c in ws[ws.max_row]:
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), HEAD, Alignment(wrap_text=True, vertical="center")
    for r in t.rows:
        ws.append([plain(x) for x in r])
    ws.append([])


def xlsx(company: dict, key: str, made: list[Page], extra: T | None, until: date) -> bytes:
    """One sheet, a page under the other."""
    wb = Workbook()
    ws = wb.active
    ws.title = REGISTERS[key][0][:31]
    for row in ([f"{TITLE[key]}. {REGISTERS[key][1]}, {REGISTERS[key][2]}"], [company["name"], company["id_no"]], [company["office"]], [f"As on {dmy(until)}"], []):
        ws.append([plain(x or "") for x in row])
    ws["A1"].font = Font(bold=True, size=13)
    for p in made:
        for k, v in p.facts:
            ws.append([k, plain(v or "")])
            ws.cell(ws.max_row, 1).font = Font(bold=True)
        for t in p.tables:
            _table(ws, t)
        ws.append([])
    if not made:
        ws.append(["No entries"])
    if extra:
        _table(ws, extra)
    for i in range(1, 18):
        ws.column_dimensions[get_column_letter(i)].width = 20
    return out(wb)


def holders(s: State, people: dict[int, dict]) -> list[list]:
    """Folio, name, class, certificates, numbers, shares, and the part of the class in per cent."""
    res = []
    for (who, cls), n in s.holders().items():
        mine = [x for x in s.lots if x.who == who and x.cls == cls]
        res.append([people[who]["folio"] or "", people[who]["name"], cls, ", ".join(dict.fromkeys(x.cert or "Demat" for x in mine)), said([(x.a, x.b) for x in mine]), n, round(n * 100 / s.issued(cls), 2), who])
    return sorted(res, key=lambda r: (r[2], len(r[0]), r[0]))


def extract(company: dict, title: str, t: T, until: date, signs: str) -> bytes:
    """A list as on a day, to be certified: shareholders, or directors."""
    _fonts()
    b = io.BytesIO()
    doc = SimpleDocTemplate(b, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=36, title=f"{title}, {company['name']}", author=company["name"])
    foot = _foot(company["name"])
    doc.build([P(company["name"], _s(18, "Bold", 1)), P(", ".join(x for x in (f"{company['id_label']} {company['id_no']}", company["office"]) if x), _s(11, align=1)), Spacer(1, 12), P(f"{title} as on {dmy(until)}", _s(14, "SemiBold", 1)), Spacer(1, 8),
               _grid(t, doc.width) if t.rows else P("None", _s()), KeepTogether([Spacer(1, 50), P(f"For {company['name']}", _s()), Spacer(1, 40), P(signs or "Director", _s()), P("Place and date:", _s())])], onFirstPage=foot, onLaterPages=foot)
    return b.getvalue()


def certificate(company: dict, c: dict, holder: dict, face, paid, logo: bytes | None = None) -> bytes:
    """Form SH-1, one certificate on a sheet. The firm prints it, and the company signs it."""
    _fonts()
    b, nos = io.BytesIO(), join(c["nos"])
    doc = SimpleDocTemplate(b, pagesize=landscape(A4), leftMargin=60, rightMargin=60, topMargin=46, bottomMargin=36, title=f"Share certificate {c['no']}, {company['name']}", author=company["name"])
    W, n = doc.width, sum(y - x + 1 for x, y in nos)

    def frame(cv, d) -> None:
        cv.saveState()
        cv.setStrokeColor(HexColor("#1F4E79"))
        cv.setLineWidth(1.6)
        cv.rect(26, 26, d.pagesize[0] - 52, d.pagesize[1] - 52)
        cv.setLineWidth(.5)
        cv.rect(31, 31, d.pagesize[0] - 62, d.pagesize[1] - 62)
        cv.restoreState()

    who = ", ".join(x for x in (holder["name"], holder["joint"]) if x)
    sign = Table([[P(x, _s(11.5, align=1)) for x in ("Director", "Director", "Company Secretary or authorised person")]], [W / 3] * 3)
    full = paid == face
    doc.build([P("Form No. SH-1", _s(11, align=1)), P("Share Certificate", _s(22, "Bold", 1)), Spacer(1, 4), P(company["name"], _s(20, "SemiBold", 1)), P("(Incorporated under the Companies Act, 2013)" if (company.get("incorporated") or "") >= "2014-04-01" else "", _s(10.5, align=1)),
               P(f"CIN {company['id_no']}. Registered office: {company['office']}", _s(11.5, align=1)), Spacer(1, 10),
               P(f"This is to certify that the person named in this certificate is the registered holder of the shares named here in the above company, subject to its Memorandum and Articles of Association, and that the amount shown here has been paid up on each share.", _s(13, align=1)), Spacer(1, 10),
               P(f"{c['cls']} shares of ₹{inr(face)} each" + (", fully paid up" if full else ""), _s(14, "SemiBold", 1)), P(f"Amount paid up on each share: ₹{inr(paid)}", _s(12, align=1)), Spacer(1, 10),
               _facts([("Register folio no.", holder["folio"]), ("Certificate no.", c["no"]), ("Name of the holder", who), ("Number of shares", inr(n)), ("Distinctive numbers", said(nos)), ("Date", dmy(c["on"]))], W, 2), Spacer(1, 18),
               P(f"Given under the hand of the company on {dmy(c['on'])}.", _s(12, align=1)), Spacer(1, 46), sign, Spacer(1, 8),
               P("No transfer of the shares in this certificate can be registered unless the certificate is given to the company.", _s(10.5, align=1))], onFirstPage=frame, onLaterPages=frame)
    return b.getvalue()
