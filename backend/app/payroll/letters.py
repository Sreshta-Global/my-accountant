"""Offer, appointment and promotion letters: the standard wording, one company's changes to it, and the letter of one person.

What an appointment letter must say is in rule 6 of the Occupational Safety, Health and Working Conditions (Central) Rules, 2026."""

from __future__ import annotations

import re
from datetime import date
from html import escape

from app.drafting.doc import Block
from app.payroll import engine as g
from app.payroll.payslip import inr
from app.proposals.pdf import dmy

KINDS = {"offer": "Offer letter", "appointment": "Letter of appointment", "promotion": "Letter of promotion"}
JOBS = ["Regular", "Fixed term", "Part time", "Contractual"]
SKILLS = ["Unskilled", "Semi-skilled", "Skilled", "Highly skilled"]


def _f(key, label, kind="text", need=True, hint="", options=None, start="") -> dict:
    return {"key": key, "label": label, "kind": kind, "need": need, "hint": hint, "options": options, "start": start}


_DATE, _ADDRESS = _f("date", "Date of the letter", "date"), _f("address", "Address of the person", "long", need=False)
_JOB = [_f("job", "Type of employment", "select", options=JOBS, start="Regular"), _f("until", "Last day of the fixed term", "date")]
_BOSS = _f("reports_to", "Reports to", hint="name and post")
_PROBATION = _f("probation", "Probation, months", "number", start="6")
_PLACE = _f("place", "Place of work", hint="office or branch, and city")
FIELDS = {
    "offer": [_f("name", "Name of the person"), _ADDRESS, _DATE, _f("designation", "Post"), _f("department", "Department", need=False), *_JOB, _PLACE, _BOSS, _f("joined", "Joining date", "date"),
              _PROBATION, _f("parts", "Salary each month", "parts"), _f("accept_by", "Last day to accept", "date")],
    "appointment": [_DATE, _ADDRESS, _f("parent", "Father's or mother's name", hint="asked for by law"), *_JOB, _f("skill", "Category of skill", "select", options=SKILLS), _PLACE, _BOSS,
                    _f("duties", "Main duties", "long"), _PROBATION, _f("notice_probation", "Notice in probation, days", "number", start="15"), _f("notice", "Notice after that", start="one month"),
                    _f("offer_date", "Date of the offer letter", "date", need=False)],
    "promotion": [_DATE, _f("new_designation", "New post"), _f("from", "From", "date"), _f("parts", "New salary each month", "parts"), _f("reason", "Why", need=False, hint="a full sentence for the letter"),
                  _f("reports_to", "Reports to", need=False, hint="if it changes"), _f("duties", "New duties", "long", need=False), _f("appointed_on", "Date of the appointment letter", "date", need=False)],
}
# of the company, used in the letters of everyone
HEAD = [_f("contact", "Line below the address", need=False, hint="CIN or LLPIN, email, phone"), _f("prefix", "Letter number starts with", start="HR"), _f("lin", "Labour Identification Number (LIN)", need=False),
        _f("signatory", "Who signs"), _f("signatory_post", "Post of who signs"), _f("hours", "Working hours and days", hint="for example 9:30 am to 6:00 pm, Monday to Saturday"),
        _f("weekly_off", "Weekly holiday", start="Sunday"), _f("pay_day", "Salary is paid by", start="7th"), _f("retire", "Age of retirement", "number", start="58"), _f("city", "Courts at", hint="city")]
HEAD_NEED = {"offer": ("signatory", "signatory_post", "hours"), "appointment": ("signatory", "signatory_post", "hours", "weekly_off", "pay_day", "retire", "city"), "promotion": ("signatory", "signatory_post")}


def _t(key, title, text, law=False) -> dict:
    return {"key": key, "title": title, "text": text, "law": law}


STANDARD = {
    "offer": {
        "opening": "We are pleased to offer you the position of {designation} at {company}. The main terms are below.",
        "terms": [
            _t("true", "Your details", "The information and documents you give us must be true and complete."),
            _t("checks", "Checks", "We must receive satisfactory references and checks of your education and past employment. We will do these checks only with your consent."),
            _t("free", "Free to join", "You must be free to join us, and must give us the relieving letter from your present employer where one applies."),
            _t("full", "Full terms", "We will give you a letter of appointment with the full terms on or before the day you join. If this offer and that letter differ, the letter of appointment will apply."),
            _t("papers", "Papers to bring", "On joining, please bring proof of identity, address and date of birth, your PAN card, education and experience certificates, relieving letter and last three payslips if you have worked "
               "before, UAN and ESI number if you have them, a cancelled cheque, and two photographs."),
        ],
        "closing": "Please sign the copy of this letter and return it by {accept_by}. The offer lapses if we do not hear from you by then.\n\nWe look forward to working with you.",
    },
    "appointment": {
        "opening": "We are pleased to appoint you as {designation} at {company} from {joined}, on the terms below.",
        "terms": [
            _t("probation", "Probation", "You will be on probation for {probation} months. We may extend it once by up to 3 months, in writing and with reasons. We will confirm you in writing when you complete it satisfactorily."),
            _t("duties", "Duties", "You will do the work described above and other reasonable work suited to your position. You will report to {reports_to}."),
            _t("hours", "Hours and weekly rest", "Your normal hours are {hours}. Your weekly holiday is {weekly_off}. Working hours will stay within the limits set by law."),
            _t("overtime", "Overtime", "If the law entitles you to overtime, extra hours will be paid at twice the normal rate of wages."),
            _t("pay", "Pay", "Your pay will be credited to your bank account by the {pay_day} of the next month, with a payslip. We will deduct only what the law allows or requires."),
            _t("leave", "Leave and holidays", "You will get 12 days of paid sick leave a year and one day of earned leave for every 20 days worked. You will also get the national and festival holidays declared each year. "
               "Where the law gives more, you will get what the law gives."),
            _t("social", "Social security", "Provident fund, ESI, gratuity, bonus and compensation for work injury will be given as the law provides.", True),
            _t("maternity", "Maternity benefit", "Women employees are entitled to maternity benefit under the Code on Social Security, 2020.", True),
            _t("transfer", "Transfer", "We may transfer you to another office or branch of the company, with 15 days' notice in writing. Your total pay will not be reduced because of a transfer."),
            _t("other", "Other work", "While you are employed here, you will not take up other paid work without our written consent."),
            _t("secret", "Confidentiality", "You will keep our business, client and employee information confidential, during your employment and after it ends. This does not stop you from reporting a wrong to an authority."),
            _t("work", "Work you create", "Work you create in the course of your employment belongs to the company."),
            _t("conduct", "Conduct", "You will follow the company's lawful policies, including the policy against sexual harassment at the workplace. No one will be punished for misconduct without a chance to be heard."),
            _t("privacy", "Your personal information", "We will use your personal information only for employment, payroll and legal requirements, and will keep it secure."),
            _t("notice", "Notice", "During probation, either side may end this employment with {notice_probation} days' written notice. After confirmation, the notice is {notice}, or pay in place of notice. "
               "The company will end your employment only for a reasonable cause and as the law allows."),
            _t("leaving", "Leaving", "On your last day you will return all company property and records. Your final wages will be paid within two working days of your leaving, and other dues within the time set by law."),
            _t("retire", "Retirement", "The age of retirement is {retire} years."),
            _t("courts", "Law and courts", "Indian law applies to this letter, and the courts at {city} will have jurisdiction. If a term here gives you less than the law, the law will apply."),
        ],
        "closing": "Any change to these terms will be made in writing.\n\nPlease sign the copy of this letter and return it to us. We wish you success with us.",
    },
    "promotion": {
        "opening": "Congratulations. In recognition of your work, we are pleased to promote you to {new_designation} from {from}.",
        "terms": [
            _t("service", "Service", "Your service continues without a break from your original date of joining, {joined}."),
            _t("same", "Other terms", "All other terms in your letter of appointment stay the same."),
            _t("law", "Deductions", "PF, ESI and professional tax will follow your new pay, as the law provides."),
        ],
        "closing": "Please sign the copy of this letter and return it to us. We thank you for your work and wish you success in your new role.",
    },
}
_OF_HEAD = ["company", "hours", "weekly_off", "pay_day", "retire", "city"]
WORDS = {  # the words in {brackets} each letter can use, and what they are
    "offer": ["name", "designation", "department", "joined", "place", "reports_to", "probation", "accept_by", *_OF_HEAD],
    "appointment": ["name", "designation", "joined", "place", "reports_to", "probation", "notice_probation", "notice", *_OF_HEAD],
    "promotion": ["name", "designation", "new_designation", "from", "joined", "reports_to", *_OF_HEAD],
}
NAMES = {"company": "Name of the company", "name": "Name", "designation": "Post", "joined": "Joining date", **{f["key"]: f["label"] for fs in FIELDS.values() for f in fs if f["key"] != "from"},
         "from": "From", **{f["key"]: f["label"] for f in HEAD}}
GAP = "____________"


def wording(own: dict | None) -> dict:
    """The company's letters: its own words where it has them, and the standard ones otherwise."""
    own = own or {}
    head = {f["key"]: f["start"] for f in HEAD} | {"printed": False} | {k: v for k, v in (own.get("head") or {}).items()}
    out = {"head": head}
    for k, std in STANDARD.items():
        base = {t["key"]: t for t in std["terms"]}
        mine = own.get(k) or std
        out[k] = {"opening": mine["opening"], "closing": mine["closing"], "own": k in own,
                  "terms": [{"key": t["key"], "title": t["title"], "text": t["text"], "law": t["key"] in base and base[t["key"]]["law"],
                             "how": "added" if t["key"] not in base else "standard" if (t["title"], t["text"]) == (base[t["key"]]["title"], base[t["key"]]["text"]) else "changed"} for t in mine["terms"]]}
    return out


def wording_problems(kind: str, w: dict) -> list[str]:
    out = []
    for at, text in [("Opening", w["opening"]), ("Closing", w["closing"]), *((t["title"], t["text"]) for t in w["terms"])]:
        if not text.strip():
            out.append(f"{at or 'A term'} has no words")
        bad = [x for x in re.findall(r"\{([^{}]*)\}", text) if x not in WORDS[kind]]
        if bad:
            out.append(f"{at}: this letter can't fill in {', '.join('{' + x + '}' for x in bad)}")
    keys = {t["key"] for t in w["terms"]}
    out += [f"{t['title']} is needed by law and must stay" for t in STANDARD[kind]["terms"] if t["law"] and t["key"] not in keys]
    return out


def money(parts: list[dict] | None) -> int:
    return sum(g.rupee(p["amount"]) for p in parts or [])


def _day(v) -> str:
    return dmy(v) if v else ""


def build(kind: str, d: dict, who: dict, company: dict, w: dict, ref: str) -> dict:
    """d: what is typed for this letter. who: the person from Payroll, or {} on an offer. company: the payroll settings. w: wording().
    Returns the blocks, the letterhead, and what is still missing."""
    h, e = w["head"], lambda v: escape(str(v), quote=False)
    d = {k: v.strip() if isinstance(v, str) else v for k, v in d.items()}
    missing: list[str] = []
    labels = NAMES | {f["key"]: f["label"] for f in FIELDS[kind]}

    def got(key: str, label: str | None = None, value=None, need=True) -> str:
        v = value if value not in (None, "") else d.get(key)
        if v in (None, "", []):
            say = label or labels.get(key, key)
            if need and say not in missing:
                missing.append(say)
            return GAP
        return e(v)

    fixed = d.get("job") == "Fixed term"
    for f in FIELDS[kind]:
        if f["need"] and f["kind"] != "parts" and (f["key"] != "until" or fixed):
            got(f["key"])
    name = got("name", value=who.get("name"))
    post = got("designation", "Post (under Employees)" if who else None, who.get("designation"))
    joined = got("joined", value=_day(who.get("joined") or d.get("joined")))
    old = who.get("parts") or []
    parts = (d.get("parts") if kind != "appointment" else old) or []
    if not money(parts):
        missing.append({"offer": "Salary each month", "appointment": "Salary (under Employees)", "promotion": "New salary each month"}[kind])
    for k in HEAD_NEED[kind]:
        got(k, f"{NAMES[k]} (under Wording of the letters)", h.get(k))
    values = {"company": e(company["name"]), "name": name, "designation": post, "joined": joined, **{k: e(h.get(k) or "") or GAP for k in _OF_HEAD[1:]}}
    for k in WORDS[kind]:
        if k not in values:
            values[k] = got(k, value=_day(d.get(k)) if k in ("from", "accept_by") else None, need=False)
    bold = {"designation", "new_designation", "joined", "from", "accept_by"}

    def say(text: str, strong=False) -> str:
        t = re.sub(r"\{(\w+)\}", lambda m: f"<b>{values[m[1]]}</b>" if strong and m[1] in bold else values.get(m[1], m[0]), e(text))
        return " ".join(t.split())

    paras = lambda text, strong=False: [Block("p", say(x, strong)) for x in re.split(r"\n\s*\n", text) if x.strip()]  # noqa: E731
    B, P = [], lambda html: B.append(Block("p", html))  # noqa: E731
    H, T = lambda text: B.append(Block("h", text)), lambda rows, head=False: B.append(Block("table", rows=rows, head=head))  # noqa: E731
    P(f"Ref: {e(ref)}<br>Date: {got('date', value=_day(d.get('date')))}")
    where = "<br>" + e(d["address"]).replace("\n", "<br>") if d.get("address") else ""
    if kind == "promotion":
        where = f"<br>Employee number: {e(who.get('code') or '')}<br>{post}"
    P(f"To<br><b>{name}</b>{where}")
    subject = {"offer": f"Offer of employment as {post}", "appointment": f"Appointment as {post}", "promotion": f"Promotion to {values.get('new_designation', '')}"}[kind]
    P(f"<b>Subject: {subject}</b>")
    P(f"Dear {name},")
    B += paras(w[kind]["opening"], True)
    if d.get("reason"):
        P(e(d["reason"]))
    until = f"Fixed term, till {got('until', value=_day(d.get('until')))}" if fixed else got("job", need=False)
    rs = lambda n: f"₹{inr(n)} a month"  # noqa: E731
    if kind == "offer":
        T([["Post", post], *([["Department", e(d["department"])]] if d.get("department") else []), ["Type of employment", until], ["Place of work", got("place")], ["Reports to", got("reports_to")], ["Joining date", joined],
           ["Working hours and days", values["hours"]], ["Probation", f"{got('probation')} months"], ["Total pay before deductions", f"{rs(money(parts))}, ₹{inr(money(parts) * 12)} a year"]])
        H("Conditions of this offer")
    elif kind == "appointment":
        by = lambda k: sum(g.rupee(p["amount"]) for p in parts if p["kind"] == k)  # noqa: E731
        rest = money(parts) - by("basic") - by("da")
        T([["Name of employee", name], ["Date of birth", got("dob", "Date of birth (under Employees)", _day(who.get("dob")))], ["Father's or mother's name", got("parent")],
           ["Aadhaar number (only with the employee's consent, by hand)", GAP], ["Labour Identification Number of the establishment", e(h.get("lin") or "") or "Not yet allotted"],
           ["Universal Account Number (UAN) for PF", e(who.get("uan") or "") or ("To be allotted" if who.get("pf") else "Not applicable")],
           ["ESI insurance number", (e(who.get("esi_no") or "") or "To be allotted") if who.get("esi") else "Not applicable"],
           ["Designation", post], ["Type of employment", until], ["Category of skill", got("skill")], ["Date of joining", joined], ["Place of work", got("place")],
           ["Basic pay", rs(by("basic"))], ["Dearness allowance", rs(by("da")) if by("da") else "Nil"], ["Other allowances", f"{rs(rest)}, as in the Annexure" if rest else "Nil"],
           ["Provident fund", "Applies" if who.get("pf") else "Does not apply"], ["ESI", "Applies" if who.get("esi") else "Does not apply"], ["Broad nature of duties", got("duties").replace("\n", "<br>")]])
        H("Terms of employment")
    else:
        H("What changes")
        rows = [["", "Present", f"From {values['from']}"], ["Post", post, values["new_designation"]]]
        if d.get("reports_to"):
            rows.append(["Reports to", "As now", e(d["reports_to"])])
        T([*rows, ["Total pay before deductions", rs(money(old)), rs(money(parts))]], True)
        if d.get("duties"):
            H("Your new duties")
            P(e(d["duties"]).replace("\n", "<br>"))
        H("Other terms")
    terms = [f"<b>{e(t['title'])}.</b> {say(t['text'])}" if t["title"] else say(t["text"]) for t in w[kind]["terms"]]
    if kind == "promotion" and d.get("appointed_on"):
        terms.append(f"Your letter of appointment is dated {_day(d['appointed_on'])}.")
    if terms:
        B.append(Block("ol", items=terms))
    if kind == "appointment" and d.get("offer_date"):
        P(f"This letter replaces the offer letter dated {_day(d['offer_date'])}.")
    B += paras(w[kind]["closing"])
    P(f"Yours sincerely,<br>For <b>{e(company['name'])}</b><br><br><br>Signature and seal: ______________________________<br>{e(h.get('signatory') or '') or GAP}<br>{e(h.get('signatory_post') or '') or GAP}")
    H("Acceptance by the candidate" if kind == "offer" else "Acceptance by the employee")
    P({"offer": f"I accept this offer and will join on {joined}.", "promotion": "I accept the promotion and the terms in this letter.",
       "appointment": "I have read and understood this letter, and I accept the appointment on these terms. I have received a signed copy."}[kind])
    if kind == "appointment":
        P("Aadhaar (strike out one): I agree / I do not agree to give my Aadhaar number for PF, ESI and other legal requirements.")
    P(f"Signature: ______________________________<br>Name: {name}<br>Date: ______________________________")
    H("Annexure: break-up of pay")
    if kind == "promotion":
        keys = list(dict.fromkeys((p["kind"], p["name"]) for p in [*old, *parts]))
        of = lambda ps, k: sum(g.rupee(p["amount"]) for p in ps if (p["kind"], p["name"]) == k)  # noqa: E731
        T([["Part of pay", "Present, monthly ₹", "New, monthly ₹", "New, yearly ₹"], *([e(k[1]), inr(of(old, k)), inr(of(parts, k)), inr(of(parts, k) * 12)] for k in keys),
           ["<b>Total before deductions</b>", *(f"<b>{inr(x)}</b>" for x in (money(old), money(parts), money(parts) * 12))]], True)
    else:
        T([["Part of pay", "Monthly ₹", "Yearly ₹"], *([e(p["name"]), inr(g.rupee(p["amount"])), inr(g.rupee(p["amount"]) * 12)] for p in parts),
           ["<b>Total before deductions</b>", f"<b>{inr(money(parts))}</b>", f"<b>{inr(money(parts) * 12)}</b>"]], True)
    P("Your share of provident fund and ESI, professional tax, income tax and any other lawful deduction will be taken from this total.")
    lead = [] if h.get("printed") else [x for x in (company["name"], " ".join((company.get("address") or "").split()), h.get("contact")) if x]
    return {"blocks": B, "lead": lead, "room": 3.5 if h.get("printed") else 0, "missing": missing}


def fresh(kind: str, today: date, before: dict) -> dict:
    """What a new letter starts with. before: what was typed in the person's last letters."""
    d = {f["key"]: f["start"] for f in FIELDS[kind] if f["kind"] != "parts"}
    carry = {k: v for k, v in before.items() if k in d and k not in ("date", "from", "reason", "duties" if kind == "promotion" else "", "reports_to" if kind == "promotion" else "") and v}
    return {**d, **carry, "date": today.isoformat()}
