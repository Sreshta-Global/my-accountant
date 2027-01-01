"""A company's own Word file as its letter: finding the words to fill in, filling them in with the look kept, and reading it back for the screen.

A word to fill in stands in {brackets}, [brackets], <<arrows>> or <arrows>, or is a mail merge field. A person says what each one means (marks):
a key of options(), "ask" (typed in each letter) or "keep" (left as it is)."""

import io
import re
import zipfile
from copy import deepcopy
from html import escape
from types import SimpleNamespace

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph

from app.core import logo as logos
from app.drafting.doc import Block, _printable, word
from app.payroll import engine as g
from app.payroll import letters as L
from app.payroll import slip
from app.payroll.payslip import inr, words

MARK = re.compile(r"\{\{([^{}\n]{1,80})\}\}|\{([^{}\n]{1,80})\}|\[([^\[\]\n]{1,80})\]|<<([^<>\n]{1,80})>>|«([^«»\n]{1,80})»|<([^<>\n]{1,80})>")
MAX_FILE, MAX_OPEN = 5 * 1024 * 1024, 60 * 1024 * 1024
PAY = {"basic": "Basic pay a month", "da": "Dearness allowance a month", "allowances": "Other allowances a month", "pay_month": "Total pay a month", "pay_month_words": "Total pay a month, in words",
       "pay_year": "Total pay a year", "pay_year_words": "Total pay a year, in words", "pay_table": "Table of the break-up of pay"}
CORE = {"offer": ("name", "designation", "joined"), "appointment": (), "promotion": ("new_designation", "from")}  # Payroll itself needs these
LAW = ("parent", "dob", "lin", "uan", "esi_no", "designation", "skill", "joined", "basic", "duties")  # rule 6 of the Central OSH Rules, 2026; PF and ESI by their numbers
SAME = {  # other ways of writing them, letters and digits only
    "name": "employeename nameofemployee nameoftheemployee candidatename nameofcandidate nameofthecandidate fullname employee candidate",
    "designation": "position jobtitle role title nameofpost presentdesignation currentdesignation presentpost", "new_designation": "newpost newposition newrole newtitle promotedto promoteddesignation",
    "joined": "joiningdate dateofjoining doj startdate dateofappointment", "company": "companyname employer employername organisation organization organisationname organizationname firmname",
    "logo": "companylogo logohere", "company_address": "addressofcompany addressofthecompany officeaddress registeredoffice", "address": "employeeaddress candidateaddress residentialaddress addressofemployee addressofcandidate",
    "date": "letterdate dateofletter dateofissue issuedate", "ref": "refno reference referenceno referencenumber letterno letternumber refnumber", "code": "employeeid empid employeecode empcode employeeno empno",
    "parent": "fathername fathersname mothername mothersname parentname nameoffather", "dob": "birthdate", "uan": "uannumber uanno universalaccountnumber", "esi_no": "esino esicno esinumber esicnumber ipnumber",
    "place": "worklocation location joblocation placeofposting workplace", "reports_to": "reportingmanager manager reportingto reportingofficer supervisor", "department": "dept",
    "probation": "probationperiod probationmonths periodofprobation", "notice": "noticeperiod", "accept_by": "acceptancedate lastdate offervalidtill validtill acceptby", "hours": "workinghours officehours worktimings",
    "weekly_off": "weeklyoff", "signatory": "authorisedsignatory authorizedsignatory signatoryname nameofsignatory hrname", "signatory_post": "signatorydesignation designationofsignatory signatorytitle",
    "basic": "basicsalary basicpay", "da": "dearnessallowance", "pay_month": "monthlysalary grosssalary grosspay monthlygross salarypermonth monthlypay newsalary revisedsalary newmonthlysalary",
    "pay_year": "annualsalary salaryperannum yearlysalary annualgross", "pay_month_words": "salaryinwords amountinwords", "pay_table": "salarytable salarybreakup salarystructure breakupofpay annexure",
    "old_pay": "presentsalary currentsalary oldsalary", "from": "effectivedate effectivefrom witheffectfrom wef promotiondate", "duties": "responsibilities jobdescription rolesandresponsibilities natureofduties",
    "skill": "skillcategory categoryofskill", "job": "employmenttype typeofemployment", "until": "enddate contractenddate", "city": "jurisdiction", "lin": "labouridentificationnumber", "retire": "retirementage",
}


class Bad(ValueError):
    """Why the file can't be used, in words for the person."""


def norm(t: str) -> str:
    return re.sub(r"[\W_]+", "", t.casefold())


def options(kind: str) -> dict[str, str]:
    """What the app can fill in on its own, and what it is called."""
    if kind == "payslip":
        return slip.OPTIONS
    of = {f["key"]: f["label"] for f in L.FIELDS[kind] if f["kind"] != "parts"}
    head = {f["key"]: f["label"] for f in L.HEAD if f["key"] != "prefix"}
    who = {"name": "Name of the person", "designation": "Present post" if kind == "promotion" else "Post", "joined": "Joining date"}
    if kind != "offer":
        who |= {"code": "Employee number", "dob": "Date of birth", "uan": "Universal Account Number (UAN)", "esi_no": "ESI number"}
    pay = ({"old_pay": "Present pay a month"} if kind == "promotion" else {}) | {k: ("New pay: " + v[0].lower() + v[1:] if kind == "promotion" else v) for k, v in PAY.items()}
    return {"ref": "Letter number", "date": "Date of the letter", **who, **{k: v for k, v in of.items() if k not in who}, **pay, "company": "Name of the company", "logo": "Logo of the company", "company_address": "Address of the company", **head}


def guess(kind: str, text: str) -> str:
    t, known, same = norm(text), options(kind), slip.SAME if kind == "payslip" else SAME
    for k, label in known.items():
        if t in (norm(k), norm(label)) or t in same.get(k, "").split():
            return k
    return "ask"


# ---- the Word file ----------------------------------------------------------------------------------------------------------
def _open(data: bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_OPEN:
                raise Bad("This Word file is too big. Make its pictures smaller and try again.")
            if any("vbaproject" in n.lower() for n in z.namelist()):
                raise Bad("This Word file has macros in it. Save it as a plain Word document (.docx) and try again.")
        return Document(io.BytesIO(data))
    except Bad:
        raise
    except Exception as e:  # a broken file fails in many ways inside the reader
        raise Bad("This file could not be read as Word. Open it in Word, save it again as .docx and try again.") from e


def _roots(d) -> list[tuple]:
    """The page itself, and every heading and footer that has words of its own, each with the part of the file it is in."""
    out = [(d.element.body, d.part)]
    for rel in d.part.rels.values():
        if not rel.is_external and rel.reltype.rsplit("/", 1)[-1] in ("header", "footer"):
            out.append((rel.target_part.element, rel.target_part))
    return out


def _spots(p) -> tuple[str, list]:
    """The words of one paragraph, and for each letter the piece of the file it stands in. A paragraph inside a text box is its own."""
    text, at = "", []
    for x in p.iter(qn("w:t"), qn("w:br"), qn("w:tab"), qn("w:cr")):
        if next(x.iterancestors(qn("w:p")), None) is not p or x.getparent().tag != qn("w:r"):
            continue
        if x.tag == qn("w:t"):
            s = x.text or ""
            text += s
            at += [(x, i) for i in range(len(s))]
        else:
            text += "\n"
            at.append((None, 0))
    return text, at


def _found(text: str) -> list:
    return [(m, next(x for x in m.groups() if x is not None).strip()) for m in MARK.finditer(text) if re.search(r"[^\W\d_]", m[0])]


def marks(data: bytes) -> list[dict]:
    """The words to fill in, in the order they come, each once: its id, the word as written, and how often."""
    d, out = _open(data), {}
    for root, _ in _roots(d):
        for p in root.iter(qn("w:p")):
            if any(True for _ in p.iterancestors("{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback")):
                continue  # Word keeps a second copy of each text box for old versions
            for _, word_ in _found(_spots(p)[0]):
                x = out.setdefault(norm(word_), {"id": norm(word_), "text": word_, "times": 0})
                x["times"] += 1
    return list(out.values())


def _put(p, start: int, end: int, at: list, value: str) -> None:
    """Puts the value where the mark was, in the letters (font, bold) the mark began with."""
    first, by = at[start][0], {}
    for el, i in at[start:end]:
        by.setdefault(el, []).append(i)
    for el, idx in by.items():
        s = el.text
        el.text = s[: idx[0]] + (value if el is first else "") + s[idx[-1] + 1:]
        el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    if "\n" in value:  # an address on several lines
        lines = first.text.split("\n")
        first.text = lines[0]
        last = first
        for s in lines[1:]:
            br, t = OxmlElement("w:br"), OxmlElement("w:t")
            t.text = s
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            last.addnext(br)
            br.addnext(t)
            last = t


def _table(d, rows: list[list[str]]):
    """A plain ruled table in the file's own letters. The last row is the total."""
    t = d.add_table(len(rows), len(rows[0]))
    b = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        x = OxmlElement(f"w:{side}")
        for k, v in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", "555555")):
            x.set(qn(f"w:{k}"), v)
        b.append(x)
    pr = t._tbl.tblPr
    layout = pr.find(qn("w:tblLayout"))
    pr.insert(list(pr).index(layout), b) if layout is not None else pr.append(b)
    for i, r in enumerate(rows):
        for c, x in enumerate(r):
            p = t.cell(i, c).paragraphs[0]
            p.add_run(x).bold = i in (0, len(rows) - 1) or None
            p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(3)
            if c % 2 if len(r) == 4 else c:  # earnings and deductions stand side by side, each with its amount
                p.alignment = 2
    t._tbl.getparent().remove(t._tbl)
    return t._tbl


def _picture(p, part, logo: bytes) -> None:
    """The logo at the start of the paragraph its word stood in."""
    w, h = logos.fit(logo, 6.5, 2)
    run = Paragraph(p, SimpleNamespace(part=part)).add_run()
    run.add_picture(io.BytesIO(logo), Cm(w), Cm(h))
    first = p.find(qn("w:r"))
    if first is not run._r:
        first.addprevious(run._r)


def _fill(d, root, part, meaning: dict[str, str], values: dict[str, str], pay: list[list[str]], logo: bytes | None) -> None:
    for p in list(root.iter(qn("w:p"))):
        text, at = _spots(p)
        table = picture = False
        for m, word_ in reversed(_found(text)):
            is_ = meaning.get(norm(word_), "keep")
            if is_ == "keep":
                continue
            table |= is_ == "pay_table"
            picture |= is_ == "logo"
            value = "" if is_ in ("pay_table", "logo") else values.get(f"ask:{norm(word_)}" if is_ == "ask" else is_) or ""
            _put(p, m.start(), m.end(), at, _printable(value).replace("\r", ""))
        if picture and logo:
            _picture(p, part, logo)
        if table and pay:
            t = _table(d, deepcopy(pay))
            if _spots(p)[0].strip():
                p.addnext(t)
                t.addnext(OxmlElement("w:p"))
            else:  # a table is always followed by a paragraph, so this one stays below it
                p.addprevious(t)


def _done(d) -> bytes:
    for x in list(d.settings.element.iter(qn("w:mailMerge"))):  # or Word asks for the old list of names each time it is opened
        x.getparent().remove(x)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def fill(data: bytes, meaning: dict[str, str], values: dict[str, str], pay: list[list[str]], logo: bytes | None = None) -> bytes:
    """meaning: what each mark is, by its id. values: by key, and by "ask:id" for those typed in each letter."""
    d = _open(data)
    for root, part in _roots(d):
        _fill(d, root, part, meaning, values, pay, logo)
    return _done(d)


def fill_all(data: bytes, meaning: dict[str, str], people: list[tuple[dict[str, str], list[list[str]]]], logo: bytes | None = None) -> bytes | None:
    """One file with a page for each person, to print in one go. None when the heading or footer has words of one person, as it is the same on every page."""
    d = _open(data)
    (body, part), *rest = _roots(d)
    for root, other in rest:
        if any(meaning.get(norm(w), "keep") not in slip.COMMON for p in root.iter(qn("w:p")) for _, w in _found(_spots(p)[0])):
            return None
        _fill(d, root, other, meaning, people[0][0], [], logo)
    last = body.find(qn("w:sectPr"))
    page = [x for x in body if x is not last]
    for x in page:
        body.remove(x)
    for i, (values, pay) in enumerate(people):
        one = OxmlElement("w:body")
        for x in page:
            one.append(deepcopy(x))
        for x in [*one.iter(qn("w:bookmarkStart")), *one.iter(qn("w:bookmarkEnd"))] if i else []:
            x.getparent().remove(x)
        if i:
            if one[0].tag != qn("w:p"):
                thin = Paragraph(OxmlElement("w:p"), SimpleNamespace(part=part))
                thin.paragraph_format.line_spacing, thin.paragraph_format.space_before, thin.paragraph_format.space_after = Pt(1), Pt(0), Pt(0)
                one.insert(0, thin._p)
            Paragraph(one[0], SimpleNamespace(part=part)).paragraph_format.page_break_before = True
        _fill(d, one, part, meaning, values, pay, logo)
        for x in list(one):
            last.addprevious(x) if last is not None else body.append(x)
    return _done(d)


def _html(p) -> str:
    out = ""
    for r in p.iter(qn("w:r")):
        if next(r.iterancestors(qn("w:p")), None) is not p:
            continue
        s = "".join(escape(x.text or "", quote=False) if x.tag == qn("w:t") else "<br>" if x.tag in (qn("w:br"), qn("w:cr")) else " " if x.tag == qn("w:tab") else "" for x in r)
        b = r.find(f"{qn('w:rPr')}/{qn('w:b')}")
        out += f"<b>{s}</b>" if s.strip() and b is not None and b.get(qn("w:val")) not in ("0", "false") else s
    return out.replace("</b><b>", "")


def read(data: bytes) -> list[Block]:
    """The words of a filled letter, for the screen only. Its pictures, fonts and spacing are in the Word file."""
    d, out = _open(data), []
    for x in d.element.body:
        if x.tag == qn("w:tbl"):
            rows = [["<br>".join(filter(None, (_html(p) for p in c.iter(qn("w:p"))))) for c in r.iter(qn("w:tc"))] for r in x.iter(qn("w:tr"))]
            wide = max((len(r) for r in rows), default=0)
            if wide:
                out.append(Block("table", rows=[r + [""] * (wide - len(r)) for r in rows]))
            continue
        for p in x.iter(qn("w:p")):
            s = _html(p)
            if not s.replace("<br>", "").strip():
                continue
            if p.find(f"{qn('w:pPr')}/{qn('w:numPr')}") is not None:
                if out and out[-1].kind == "ul":
                    out[-1].items.append(s)
                else:
                    out.append(Block("ul", items=[s]))
            else:
                out.append(Block("p", s))
    return out


# ---- what goes in -----------------------------------------------------------------------------------------------------------
def values(kind: str, d: dict, who: dict, company: dict, w: dict, ref: str) -> tuple[dict[str, str], list[list[str]]]:
    h = w["head"]
    dates = {f["key"] for f in L.FIELDS[kind] if f["kind"] == "date"}
    v = {k: L._day(x) if k in dates else x.strip() for k, x in d.items() if isinstance(x, str)}
    if v.get("job") == "Fixed term" and v.get("until"):
        v["job"] = f"Fixed term, till {v['until']}"
    parts = (who.get("parts") if kind == "appointment" else d.get("parts")) or []
    by = lambda k: sum(g.rupee(p["amount"]) for p in parts if p["kind"] == k)  # noqa: E731
    total = L.money(parts)
    v |= {k: str(h.get(k) or "") for k in (f["key"] for f in L.HEAD)} | {"ref": ref, "company": company["name"], "company_address": company.get("address") or ""}
    v["lin"] = v["lin"] or "Not yet allotted"
    if who:
        v |= {k: who.get(k) or "" for k in ("name", "code", "designation")} | {"dob": L._day(who.get("dob")), "joined": L._day(who.get("joined"))}
        v["uan"] = who.get("uan") or ("To be allotted" if who.get("pf") else "Not applicable")
        v["esi_no"] = (who.get("esi_no") or "To be allotted") if who.get("esi") else "Not applicable"
        v["old_pay"] = inr(L.money(who.get("parts"))) if who.get("parts") else ""
    if total:
        v |= {"basic": inr(by("basic")), "da": inr(by("da")) if by("da") else "Nil", "allowances": inr(total - by("basic") - by("da")), "pay_month": inr(total), "pay_year": inr(total * 12),
              "pay_month_words": f"Rupees {words(total)} only", "pay_year_words": f"Rupees {words(total * 12)} only"}
    table = [["Part of pay", "Monthly Rs.", "Yearly Rs."], *([p["name"], inr(g.rupee(p["amount"])), inr(g.rupee(p["amount"]) * 12)] for p in parts), ["Total before deductions", inr(total), inr(total * 12)]] if total else []
    return v, table


def fields(kind: str, t: dict) -> list[dict]:
    """What is typed for one letter: what Payroll needs, what this file uses, and the words no one else knows."""
    used = set(t["meaning"].values())
    out = []
    for f in L.FIELDS[kind]:
        k = f["key"]
        if f["kind"] == "parts" or k in CORE[kind] or k in used or k == "date" or (k in ("job", "until") and used & {"job", "until"}):
            out.append({**f, "need": f["need"] or k in CORE[kind]})
    return out + [L._f(f"ask:{m['id']}", m["text"]) for m in t["marks"] if t["meaning"].get(m["id"]) == "ask"]


def missing(kind: str, t: dict, d: dict, who: dict, v: dict, table: list) -> list[str]:
    out, used = [], set(t["meaning"].values())
    for f in fields(kind, t):
        if f["kind"] != "parts" and f["need"] and not v.get(f["key"]) and (f["key"] != "until" or d.get("job") == "Fixed term"):
            out.append(f["label"])
    if who:
        out += [f"{n} (under Employees)" for k, n in (("designation", "Post"), ("dob", "Date of birth")) if k in used and not v.get(k)]
    if not table and (kind != "appointment" or used & set(PAY)):
        out.append({"offer": "Salary each month", "appointment": "Salary (under Employees)", "promotion": "New salary each month"}[kind])
    out += [f"{f['label']} (under Wording of the letters)" for f in L.HEAD if f["key"] in used and f["key"] not in ("lin", "contact", "prefix") and not v.get(f["key"])]
    if "company_address" in used and not v.get("company_address"):
        out.append("Address of the company (under Company settings)")
    return out


def not_found(kind: str, t: dict) -> list[str]:
    """What the law asks an appointment letter to say, and this file has no place for."""
    used, names = set(t["meaning"].values()), options(kind)
    if kind == "payslip":
        return slip.not_found(used)
    if used & {"pay_table"}:
        used |= {"basic"}
    return [names[k] for k in LAW if k not in used] if kind == "appointment" else []


def starter(kind: str, w: dict) -> bytes:
    """The app's own letter as a Word file with its marks in, to change in Word and send back."""
    names = options(kind)
    if kind == "payslip":
        return _slip_starter()
    rows = {"offer": ("designation", "department", "job", "place", "reports_to", "joined", "hours", "probation", "pay_month", "pay_year"),
            "appointment": ("name", "dob", "parent", "lin", "uan", "esi_no", "designation", "job", "skill", "joined", "place", "basic", "da", "allowances", "duties"),
            "promotion": ("designation", "new_designation", "from", "reports_to", "old_pay", "pay_month", "duties")}[kind]
    e = lambda s: escape(s, quote=False)  # noqa: E731
    P = lambda s: Block("p", s)  # noqa: E731
    paras = lambda s: [P(e(x.strip())) for x in re.split(r"\n\s*\n", s) if x.strip()]  # noqa: E731
    title = {"offer": "Offer of employment as {designation}", "appointment": "Appointment as {designation}", "promotion": "Promotion to {new_designation}"}[kind]
    return word([P("Ref: {ref}<br>Date: {date}"), P("To<br><b>{name}</b><br>" + ("Employee number: {code}" if kind == "promotion" else "{address}")), P(f"<b>Subject: {title}</b>"), P("Dear {name},"),
                 *paras(w[kind]["opening"]), Block("table", rows=[[e(names[k]), f"{{{k}}}"] for k in rows]),
                 Block("ol", items=[f"<b>{e(t['title'])}.</b> {e(t['text'])}" if t["title"] else e(t["text"]) for t in w[kind]["terms"]]), *paras(w[kind]["closing"]),
                 P("Yours sincerely,<br>For <b>{company}</b><br><br><br>Signature and seal: ______________________________<br>{signatory}<br>{signatory_post}"),
                 P("I accept the terms of this letter.<br><br>Signature: ______________________________<br>Name: {name}<br>Date: ______________________________"),
                 Block("h", "Annexure: break-up of pay"), P("{pay_table}")], ["{company}", "{company_address}", "{contact}"])


def _slip_starter() -> bytes:
    P = lambda s: Block("p", s)  # noqa: E731
    facts = [("Employee", "name"), ("Employee number", "code"), ("Post", "designation"), ("Joined on", "joined"), ("UAN", "uan"), ("ESI number", "esi_no"), ("PAN", "pan"), ("Bank account ending", "account_end"),
             ("Days in the month", "month_days"), ("Days paid", "paid_days"), ("Salary of a full month", "full"), ("State", "state")]
    cells = [x for n, k in facts for x in (n, f"{{{k}}}")]
    return word([P("{logo}"), P("<b>{company}</b><br>{company_address}"), P("<b>Payslip for {month}</b>"), Block("table", rows=[cells[i:i + 4] for i in range(0, len(cells), 4)]), P("{pay_table}"),
                 P("<b>Net pay: Rs. {net}</b><br>{net_words}"), P("The company also paid: PF Rs. {co_pf}, ESI Rs. {co_esi}."), P("For {company}<br><br><br>Signature: ______________________________")])
