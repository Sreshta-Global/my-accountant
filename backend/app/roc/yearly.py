"""The yearly work of a private limited company: its Board meetings, the AGM, the Board's Report and what AOC-4 and MGT-7 ask for.

Nothing is assumed: a question that isn't answered leaves a [mark] in the paper, which the page counts. The rules were read in the Secretarial Standards
and on professional websites on 1 January 2027, not on the MCA site. The Board's Report follows the office format the firm sent, corrected for the rules now in force."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal as D
from itertools import pairwise
from typing import Annotated, Any, Literal

from pydantic import Field

from app.roc.due import first_fy, fy
from app.roc.paper import BR, E, H, c, h, p, paras, sign, t
from app.roc.record import Pid, State, Text, Typed, dmy, inr

Long = Annotated[str, Field(max_length=6000)]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
NTH = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth", "Eleventh", "Twelfth", "Thirteenth", "Fourteenth", "Fifteenth", "Sixteenth", "Seventeenth", "Eighteenth", "Nineteenth", "Twentieth"]


# ---- words ------------------------------------------------------------------------------------------------------------------
def day(d: date | str | None, week=False) -> str:
    d = date.fromisoformat(d) if isinstance(d, str) and d else d
    return f"{d:%A}, {d.day} {d:%B %Y}" if d and week else f"{d.day} {d:%B %Y}" if d else "[date]"


def clock(v: str | None, what="time") -> str:
    if not v:
        return f"[{what}]"
    hh, mm = int(v[:2]), v[3:]
    return f"{(hh - 1) % 12 + 1}.{mm} {'a.m.' if hh < 12 else 'p.m.'}"


def nth(n: int) -> str:
    return NTH[n - 1] if 1 <= n <= len(NTH) else f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def rs(v) -> str:
    return f"Rs. {inr(v)}"


def paise(v) -> str:
    v = D(v or 0)
    s = inr(abs(v))
    s = s if "." in s else s + ".00"
    return f"({s})" if v < 0 else s


def joined(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def change(cur: D, pri: D) -> str:
    """, an increase of 21.14%"""
    if pri <= 0 or cur < 0 or cur == pri:
        return ""
    return f", {'an increase' if cur > pri else 'a decrease'} of {abs(cur - pri) * 100 / pri:.2f}%"


# ---- the figures ---------------------------------------------------------------------------------------------------------------
class Side(Typed):
    revenue: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)
    other_income: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)
    expenses: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)  # all but depreciation, finance costs, exceptional items and tax
    depreciation: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)
    finance: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)
    exceptional: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)  # an expense is positive
    current_tax: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)
    deferred_tax: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)  # a charge is positive
    reserves: Annotated[D, Field(max_digits=17, decimal_places=2)] = D(0)


class Figures(Typed):
    cur: Side
    pri: Side


def sums(x: dict) -> dict[str, D]:
    """Every total is worked out, never typed, so the table of the report always adds up."""
    s = {k: D(str(x.get(k) or 0)) for k in Side.model_fields}
    s["income"] = s["revenue"] + s["other_income"]
    s["before_dep"] = s["income"] - s["expenses"]
    s["before_exc"] = s["before_dep"] - s["depreciation"] - s["finance"]
    s["pbt"] = s["before_exc"] - s["exceptional"]
    s["pat"] = s["pbt"] - s["current_tax"] - s["deferred_tax"]
    return s


def from_statements(r: dict) -> dict:
    """The figures out of Financial statements, as shown there."""
    num = lambda v: D(str(v or 0))
    rows = {x["id"]: x for k in ("bs", "pl") for x in flat(r["statements"][k])}
    out = {}
    for w in ("cur", "pri"):
        at = lambda i: num((rows.get(i) or {}).get(w))  # noqa: B023
        head = lambda k: num(((r.get("heads") or {}).get(k) or {}).get(w))  # noqa: B023
        sub = lambda k: num(((r.get("subs") or {}).get(k) or {}).get(w))  # noqa: B023
        tax, deferred = head("tax"), sub("tax_deferred")
        exc = head("exceptional") + head("extraordinary")
        pat = num(((r.get("calc") or {}).get("profit") or {}).get(w))
        s = {"revenue": head("revenue"), "other_income": head("other_income"), "depreciation": head("depreciation"), "finance": head("finance"), "exceptional": exc, "current_tax": tax - deferred, "deferred_tax": deferred, "reserves": at("s_reserves")}
        s["expenses"] = s["revenue"] + s["other_income"] - s["depreciation"] - s["finance"] - exc - tax - pat
        out[w] = {k: str(round(v, 2)) for k, v in s.items()}
    return out


def parts_of(r: dict) -> dict:
    """The lines and their sub-heads by name, for MCA's own Excel."""
    two = lambda x: {w: str(x.get(w) or 0) for w in ("cur", "pri")}  # noqa: E731
    return {"rows": {x["id"]: two(x) for k in ("bs", "pl") for x in flat(r["statements"][k]) if x.get("id") and x.get("kind") in ("line", "total")}, "subs": {k: two(x) for k, x in (r.get("subs") or {}).items()}}


def flat(stmt: dict) -> list[dict]:
    """The rows of a statement, also when it is shown with two sides."""
    return [x for k in ("rows", "left", "right") for x in (stmt.get(k) or []) if isinstance(x, dict)]


def lines_of(r: dict) -> list[dict]:
    """Every line of the balance sheet and the profit and loss, for AOC-4."""
    return [{"of": of, "label": x["label"], "cur": str(x.get("cur") or 0), "pri": str(x.get("pri") or 0), "total": x["kind"] == "total"} for k, of in (("bs", "Balance sheet"), ("pl", "Profit and loss")) for x in flat(r["statements"][k]) if x.get("kind") in ("line", "total")]


# ---- the questions ----------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Q:
    key: str
    ask: str
    kind: str  # yn: yes or no | why: no, or the details | num | text | person | pick: one of options
    group: str
    short: bool = True  # also asked when the report is in the shorter form
    hint: str = ""
    need: bool = True
    when: tuple = ()  # only when this other answer is yes
    options: tuple = ()  # for pick: (what is stored, what is shown)


QS = [
    Q("business", "What does the company do?", "text", "The year", hint="Goes after “The Company is engaged in”, for example: making and selling packed foods"),
    Q("words", "Anything more on the business of the year", "text", "The year", need=False, hint="In full sentences"),
    Q("dividend", "Final dividend recommended, for each share", "num", "The year", hint="0 if there is none"),
    Q("reserve", "Amount to be moved to the General Reserve", "num", "The year", hint="0 if there is none"),
    Q("new_business", "Did the nature of the business change?", "why", "The year"),
    Q("material", "Did anything important for the finances happen after 31 March?", "why", "The year"),
    Q("revised", "Were the accounts or the report of an earlier year revised?", "why", "The year", False),
    Q("remark", "Does the Auditors' report have a qualification, reservation, adverse remark or disclaimer?", "why", "Auditors", hint="Write the remark and the explanation of the Board"),
    Q("fraud", "Did the Auditors report a fraud?", "why", "Auditors"),
    Q("aud_ends", "Does the term of the Auditors end at this AGM?", "yn", "Auditors"),
    Q("aud_name", "Auditors to be appointed", "text", "Auditors", when=("aud_ends",), hint="Name of the firm, also when it is the same one again"),
    Q("aud_frn", "Their firm registration number", "text", "Auditors", when=("aud_ends",)),
    Q("aud_until", "They hold office until", "text", "Auditors", when=("aud_ends",), hint="For example: the Annual General Meeting to be held in the year 2031"),
    Q("orders", "Any important order of a regulator, court or tribunal?", "why", "Law"),
    Q("rpt", "Were there contracts with related parties?", "yn", "Law", hint="Their details come from the company record"),
    Q("rpt_adv", "Advances paid for those contracts", "text", "Law", when=("rpt",), hint="Nil, or the amount with the name of the party. It goes into AOC-2"),
    Q("s186", "Were loans or guarantees given, or investments made?", "yn", "Law", False, "Their details come from the company record"),
    Q("deposits", "Were deposits accepted, or any left unpaid?", "why", "Law", False),
    Q("dir_loan", "Did the company take loans from directors or their relatives?", "why", "Law", False, "Give the amounts"),
    Q("csr", "Does the CSR rule (section 135) apply?", "why", "Law", False, "Net worth of Rs. 500 crore, turnover of Rs. 1,000 crore or net profit of Rs. 5 crore in the year before"),
    Q("subs", "Is there a subsidiary, associate or joint venture?", "why", "Law", False, "Names, and any that began or ended in the year"),
    Q("cost", "Must the company keep cost records (section 148)?", "yn", "Law", False),
    Q("iepf", "Was any amount due to the Investor Education and Protection Fund?", "why", "Law", False),
    Q("rating", "Does the company have a credit rating?", "why", "Law", False, "Agency, date, rating and any change"),
    Q("ibc", "Any application or case under the Insolvency and Bankruptcy Code?", "why", "Law", False),
    Q("ots", "Any one time settlement with a bank?", "why", "Law", False, "Give the difference in valuation and the reason"),
    Q("failed", "Was any corporate action not completed in time?", "why", "Law", False),
    Q("emp_f", "Women employed on 31 March", "num", "People"),
    Q("emp_m", "Men employed on 31 March", "num", "People"),
    Q("emp_t", "Transgender persons employed on 31 March", "num", "People"),
    Q("icc", "Is there an Internal Committee for complaints of sexual harassment?", "yn", "People", hint="Needed with ten or more workers"),
    Q("posh_in", "Complaints of sexual harassment received", "num", "People"),
    Q("posh_out", "Complaints disposed of", "num", "People"),
    Q("posh_left", "Complaints pending for more than 90 days", "num", "People"),
    Q("maternity", "Did the company follow the Maternity Benefit Act?", "yn", "People", hint="Yes also when no one was on such leave"),
    Q("fx_in", "Foreign exchange earned, received in the year", "num", "Energy and foreign exchange", False, "0 if there is none"),
    Q("fx_out", "Foreign exchange spent, paid in the year", "num", "Energy and foreign exchange", False, "0 if there is none. See imports and foreign software too"),
    Q("energy", "Were steps taken to save energy, or money spent on it?", "why", "Energy and foreign exchange", False),
    Q("tech", "Was technology brought in, or money spent on research?", "why", "Energy and foreign exchange", False),
    Q("controls", "Are the internal financial controls adequate, with no material weakness seen?", "yn", "Controls", False),
    Q("risk", "Main risks of the business", "text", "Controls", False, "Goes after “The Directors review the main risks of the business, such as”"),
    Q("site", "Is the annual return put on a website?", "why", "Annual return", hint="Give the web address"),
    Q("turnover", "Main activities with their share of turnover", "text", "Annual return", hint="For example: Packed foods, NIC 10799, 100%"),
    Q("pay", "Pay of the directors and key managers in the year", "text", "Annual return", hint="Name and amount of each, or None"),
    Q("nic", "Main activity: first two digits of the NIC code", "text", "For MCA's Excel files", hint="For example 62 for software", need=False),
    Q("goods", "Are the goods sold made by the company, or bought and sold?", "pick", "For MCA's Excel files", need=False, options=(("none", "It sells no goods"), ("made", "Made by the company"), ("bought", "Bought and sold"))),
    Q("fx_pri", "Foreign exchange earned in the year before", "num", "For MCA's Excel files", hint="0 if there was none. Leave it empty in the first year", need=False),
    Q("prod4", "Code of the main product or service, 4 digits", "text", "For MCA's Excel files", hint="ITC or NPCS code, as AOC-4 asks", need=False),
    Q("prod8", "Code of the one with the highest turnover, 8 digits", "text", "For MCA's Excel files", need=False),
    Q("prod_name", "Description of that product or service", "text", "For MCA's Excel files", need=False),
    Q("prom", "Are all shareholders promoters?", "yn", "For MCA's Excel files", need=False),
    Q("resident", "Are all shareholders who are persons Indians living in India?", "yn", "For MCA's Excel files", need=False),
    Q("sh_f", "Women among the shareholders on 31 March", "num", "For MCA's Excel files", need=False),
    Q("sh_t", "Transgender persons among the shareholders on 31 March", "num", "For MCA's Excel files", need=False),
    Q("sign1", "First Director who signs the report", "person", "Signing"),
    Q("sign2", "Second Director who signs the report", "person", "Signing"),
]
BY = {q.key: q for q in QS}
CARRY = ("business", "cost", "site", "turnover", "icc", "risk", "sign1", "sign2", "nic", "goods", "prod4", "prod8", "prod_name", "prom", "resident")  # taken over from last year, to be looked at


def asked(a: dict, full: bool) -> list[Q]:
    return [q for q in QS if (q.short or full) and all(a.get(k) == "yes" for k in q.when)]


def left(a: dict, full: bool) -> list[Q]:
    return [q for q in asked(a, full) if q.need and a.get(q.key) in (None, "")]


def check_answer(key: str, v: Any, people: set[int]) -> Any:
    """What is stored for an answer, or ValueError."""
    q = BY[key]
    if v is None or v == "":
        return None
    if q.kind == "num":
        try:
            n = D(str(v).replace(",", "").strip())
        except Exception as x:
            raise ValueError(f"{q.ask}: type a number") from x
        if not n.is_finite() or n < 0 or n > D("1e13") or (key.startswith(("emp", "posh", "sh_")) and n != n.to_integral_value()):
            raise ValueError(f"{q.ask}: the number is not right")
        return format(n.normalize(), "f")
    if q.kind == "person":
        if not isinstance(v, int) or v not in people:
            raise ValueError(f"{q.ask}: choose a person from the list")
        return v
    if not isinstance(v, str) or len(v) > 4000:
        raise ValueError(f"{q.ask}: the text is too long")
    if q.kind == "yn" and v not in ("yes", "no"):
        raise ValueError(f"{q.ask}: choose yes or no")
    if q.kind == "pick" and v not in [x for x, _ in q.options]:
        raise ValueError(f"{q.ask}: choose from the list")
    if (n := {"nic": 2, "prod4": 4, "prod8": 8}.get(key)) and v.strip() and not (v.strip().isascii() and v.strip().isdigit() and len(v.strip()) == n):
        raise ValueError(f"{q.ask}: type {n} digits")
    return v.strip() or None


# ---- a meeting ---------------------------------------------------------------------------------------------------------------------
class There(Typed):
    who: Pid
    how: Literal["person", "video", "proxy", "representative", "absent"] = "person"
    by: Annotated[Text, Field(max_length=200)] = ""  # name of the proxy or representative


class Item(Typed):
    key: Annotated[str, Field(max_length=20)] = "own"
    title: Annotated[Text, Field(max_length=300)] | None = None  # None: the words of the app
    note: Long | None = None  # for the agenda; for an AGM the explanatory statement
    minutes: Long | None = None
    resolution: Long | None = None
    kind: Literal["ordinary", "special"] = "ordinary"
    by: Pid | None = None
    second: Pid | None = None
    result: Literal["unanimous", "majority", "lost"] = "unanimous"
    dissent: Annotated[Text, Field(max_length=500)] = ""
    interested: list[Pid] = Field(default=[], max_length=50)
    work: Pid | None = None  # the share transfer or appointment it is for


class Meet(Typed):
    """What is kept of a meeting beside its type and date."""
    no: Annotated[Text, Field(max_length=30)] = ""
    start: Clock | None = None
    end: Clock | None = None
    place: Text = ""
    notice_on: date | None = None
    notice_by: Pid | None = None
    shorter: bool = False
    chair: Pid | None = None
    present: list[There] = Field(default=[], max_length=500)
    others: Annotated[str, Field(max_length=2000)] = ""  # in attendance, one on a line
    items: list[Item] = Field(default=[], max_length=40)


@dataclass
class File:
    """All that the papers of one year are made from."""
    name: str
    cin: str
    email: str
    phone: str
    small: bool
    inc: date
    year: int  # the year it begins in
    answers: dict
    fig: dict | None  # {cur, pri, lines, source}
    people: dict[int, dict]
    at: Callable[[date], State]
    office: Callable[[date], str]
    meetings: list[dict] = field(default_factory=list)  # {id, type, on, fy, held, **Meet}
    words: dict = field(default_factory=dict)  # sections of the report changed by hand
    today: date = field(default_factory=date.today)
    loose: bool = False  # words as they would be made now, also of what is passed
    tables: Callable[[int, dict, str], list] = lambda i, m, k: []  # tables that go with such an item in the explanatory statement
    work: Callable[[int, dict, str], dict] = lambda i, m, k: {}  # words of an item that comes from a share transfer or an appointment

    @property
    def fy(self) -> str:
        return fy(self.year)

    @property
    def begin(self) -> date:
        return max(date(self.year, 4, 1), self.inc)

    @property
    def end(self) -> date:
        return date(self.year + 1, 3, 31)

    @property
    def last_agm_day(self) -> date:
        return date(self.year + 1, 12, 31) if self.year == first_fy(self.inc) else date(self.year + 1, 9, 30)

    @property
    def agm_no(self) -> int:
        return self.year - first_fy(self.inc) + 1

    @property
    def full(self) -> bool:
        return not self.small or self.answers.get("format") != "short"

    @property
    def agm(self) -> dict | None:
        return next((m for m in self.meetings if m["type"] == "AGM" and m["fy"] == self.fy), None)

    @property
    def accounts(self) -> dict | None:
        """The Board meeting that approves the accounts."""
        return next((m for m in self.meetings if m["type"] == "Board" and m["fy"] == self.fy), None)

    def boards(self) -> list[dict]:
        """Board meetings held in the year itself."""
        return sorted((m for m in self.meetings if m["type"] == "Board" and m["held"] and self.begin <= m["on"] <= self.end), key=lambda m: m["on"])

    def who(self, i) -> str:
        return self.people[i]["name"] if i in self.people else "[name]"

    def post(self, i, on: date) -> str:
        s = self.at(on)
        return next((d["post"] for d in s.sitting() if d["who"] == i), None) or next((d["post"] for d in s.directors if d["who"] == i and d["to"] == on), "Director")  # the last day counts

    def board(self, on: date) -> list[dict]:
        return [d for d in self.at(on).sitting() if "director" in d["post"].lower()]

    def room(self, m: dict) -> list[dict]:
        """The Directors of a Board meeting: one it appointed from the same day was not there as a Director, and one who left at the close of the day was."""
        there, now = {x["who"] for x in m["present"]}, self.board(m["on"])
        have = {d["who"] for d in now}
        gone = {d["who"]: d for d in self.at(m["on"]).directors if d["to"] == m["on"] and d["who"] in there - have and "director" in d["post"].lower()}
        return [d for d in now if not there or d["who"] in there or d["from"] != m["on"]] + list(gone.values())

    def signer(self, i, on: date) -> list[str]:
        if i not in self.people:
            return ["[who signs]", "Director", "DIN: [DIN]"]
        return [self.people[i]["name"], self.post(i, on), f"DIN: {self.people[i]['din'] or '[DIN of ' + self.people[i]['name'] + ']'}"]

    def yes(self, k) -> bool | None:
        v = self.answers.get(k)
        return None if v in (None, "") else v != "no"

    def num(self, k) -> D | None:
        v = self.answers.get(k)
        return None if v in (None, "") else D(v)

    def dividend_total(self) -> D | None:
        each = self.num("dividend")
        return None if each is None else each * sum(x.b - x.a + 1 for x in self.at(min(self.end, self.today)).lots)


def top(*es: E) -> list[E]:
    for e in es:
        e.top = True
    return list(es)


def letterhead(f: File, on: date) -> list[E]:
    more = "   ".join(x for x in (f"Email: {f.email}" if f.email else "", f"Phone: {f.phone}" if f.phone else "") if x)
    return top(E("logo"), c(f.name.upper(), 15, after=1), c(f"CIN: {f.cin or '[CIN]'}", 10, False, 0), c(f"Registered office: {f.office(on) or '[registered office]'}", 10, False, 0 if more else 12), *([c(more, 10, False, 12)] if more else []))


def place(f: File, m: dict) -> str:
    return m.get("place") or f"the registered office of the Company, {f.office(m['on']) or '[address]'}"


def _for(f: File) -> str:
    return f"For {f.name}"


# ---- the business of a meeting: the app's own words --------------------------------------------------------------------------------------
def words(f: File, m: dict, x: dict) -> dict[str, str]:
    """{title, note, minutes, resolution} the app writes for an item. What staff typed takes its place."""
    k, a, end, on = x["key"], f.answers, day(f.end), m["on"]
    s = sums(f.fig["cur"]) if f.fig else None
    b = sums(f.fig["pri"]) if f.fig else None
    agm, board = f.agm, m["type"] == "Board"
    profit = lambda v: f"profit after tax {rs(v)}" if v >= 0 else f"loss after tax {rs(-v)}"
    signers = [i for i in (a.get("sign1"), a.get("sign2")) if i]
    sig = joined([f"{f.who(i)} (DIN {f.people[i]['din'] or '[DIN]'})" for i in signers if i in f.people]) or "[the Directors who sign]"
    each, whole = f.num("dividend"), f.dividend_total()
    div = f"{rs(each)} on each share, amounting to {rs(whole)}," if each else "[dividend for each share]"
    aud = f"{a.get('aud_name') or '[name of the Auditors]'}, Chartered Accountants (Firm Registration No. {a.get('aud_frn') or '[number]'})"
    until = a.get("aud_until") or "[the Annual General Meeting until which they hold office]"
    form = "MGT-7A" if f.small else "MGT-7"
    out = {"title": "", "note": "", "minutes": "", "resolution": ""}

    def give(title, note="", minutes="", resolution="") -> dict[str, str]:
        return {**out, "title": title, "note": note, "minutes": minutes, "resolution": resolution}

    if x.get("work"):
        return {**out, **f.work(x["work"], m, k)}
    if board:
        last = next((y for y in sorted(f.meetings, key=lambda y: y["on"], reverse=True) if y["type"] == "Board" and y["on"] < on), None)
        prev = f"Meeting No. {last['no']} held on {day(last['on'])}" if last else "[the last meeting, with its number and date]"
        if k == "last":
            return give("Minutes of the last meeting", f"The minutes of {prev} are enclosed, to be noted.", f"The minutes of {prev}, which had been sent to the Directors, were noted and signed by the Chairperson.")
        if k == "interest":
            return give("Interest of Directors and declaration of no disqualification", "Notices in Form MBP-1 and declarations in Form DIR-8 received from the Directors are to be noted.", "The notices of interest in Form MBP-1 under section 184(1) and the declarations in Form DIR-8 under section 164(2), received from all the Directors, were placed before the Board and noted.", f"RESOLVED THAT the notices of interest given by the Directors in Form MBP-1 and their declarations in Form DIR-8, for the financial year {fy(on.year if on.month >= 4 else on.year - 1)}, as placed before the meeting, are noted and taken on record.")
        if k == "accounts":
            fig = f"Revenue from operations was {rs(s['revenue'])} against {rs(b['revenue'])} in the previous year, and the {profit(s['pat'])} against {profit(b['pat'])}." if s else "[The figures of the year: bring in the accounts.]"
            return give(f"Financial statements for the year ended {end}", f"The draft is enclosed. {fig} To be approved and signed, and given to the Auditors for their report.", f"The Chairperson placed before the Board the draft Balance Sheet, the Statement of Profit and Loss and the notes for the year ended {end}. {fig} The Board discussed them and was satisfied with the explanations given.",
                        f"RESOLVED THAT under section 134 of the Companies Act, 2013, the Balance Sheet as at {end}, the Statement of Profit and Loss for the year ended on that date and the notes forming part of them, as placed before the meeting, are approved.\nRESOLVED FURTHER THAT {sig}, are authorised to sign them on behalf of the Board and to give them to the Statutory Auditors for their report.")
        if k == "dividend":
            return give("Dividend", f"To consider a final dividend of {div} for the year ended {end}.", "The Board considered the profit for the year and the money needed for the business, and recommended a final dividend.", f"RESOLVED THAT a final dividend of {div} is recommended to the members for the year ended {end}, to be paid out of the profits of the Company.")
        if k == "report":
            r = f.yes("remark")
            say = "[Say whether the Auditors' report has a remark.]" if r is None else "It has a remark, and the explanation of the Board is given in the Board's Report." if r else "It has no qualification, reservation, adverse remark or disclaimer."
            return give("Auditors' report and Board's Report", "The draft Board's Report is enclosed with its annexures. To be approved and signed.", f"The Auditors' report on the financial statements for the year ended {end} was placed before the Board. {say} The draft Board's Report with its annexures was then discussed.",
                        f"RESOLVED THAT the Board's Report for the year ended {end}, with its annexures, as placed before the meeting, is approved, and that {sig}, are authorised to sign it on behalf of the Board.")
        if k == "agm":
            when = f"on {day(agm['on'], True)} at {clock(agm['start'])} at {place(f, agm)}" if agm else "on [day and date of the AGM] at [time] at [place]"
            by = f.who(m.get("notice_by") or m.get("chair")) if m.get("notice_by") or m.get("chair") else "[name]"
            return give(f"{nth(f.agm_no)} Annual General Meeting", "To fix the day, time and place, and approve the notice.", f"The Chairperson told the Board that the Annual General Meeting for the year ended {end} has to be held by {day(f.last_agm_day)}. The draft notice was discussed.",
                        f"RESOLVED THAT the {nth(f.agm_no)} Annual General Meeting of the Company be held {when}, and that the notice placed before the meeting is approved.\nRESOLVED FURTHER THAT {by}, Director, is authorised to sign the notice and to send it to the members, the Directors and the Auditors.")
        if k == "filing":
            i = signers[0] if signers else None
            return give("Filing with the Registrar of Companies", f"To authorise a Director to sign and file AOC-4 and {form}.", "The Board discussed the forms to be filed for the year.", f"RESOLVED THAT {f.who(i) if i else '[name of the Director]'} (DIN {(f.people[i]['din'] if i in f.people else '') or '[DIN]'}), Director, is authorised to sign and file Form AOC-4 with its linked forms and Form {form} for the year ended {end} with the Registrar of Companies, and to do all that is needed for this.")
        if k == "auditor":
            return give("Appointment of Auditors", f"To recommend {aud} to the members. Their consent and certificate are enclosed.", f"The Chairperson told the Board that the term of the Statutory Auditors ends at the coming Annual General Meeting. The written consent and the certificate under section 139 of the Companies Act, 2013 received from {aud} were placed before the meeting.",
                        f"RESOLVED THAT under section 139 of the Companies Act, 2013, the Board recommends to the members the appointment of {aud}, as Statutory Auditors of the Company, to hold office from the conclusion of the coming Annual General Meeting till the conclusion of {until}, at a remuneration to be fixed by the Board.")
        if k == "related":
            return give("Contracts with related parties", "To approve the contracts listed in the draft enclosed.", "The Chairperson placed before the Board the particulars of the contracts proposed with related parties, their terms, value and the interest of the Directors in them.", "RESOLVED THAT under section 188 of the Companies Act, 2013, the contracts with [name of the related party] for [what the contract is for], up to [value], on the terms placed before the meeting, are approved.")
    else:
        if k == "adopt":
            return give("Adoption of the financial statements", f"To receive, consider and adopt the audited financial statements of the Company for the year ended {end}, with the reports of the Board of Directors and the Auditors.", "The Chairperson explained the results of the year and invited questions from the members. The questions asked were answered.",
                        f"RESOLVED THAT the audited financial statements of the Company for the year ended {end}, with the reports of the Board of Directors and the Auditors, as placed before the meeting, are received, considered and adopted.")
        if k == "dividend":
            return give("Final dividend", f"To declare a final dividend of {div} for the year ended {end}.", "", f"RESOLVED THAT a final dividend of {div} as recommended by the Board of Directors, is declared for the year ended {end}, to be paid to the members whose names are in the register of members on {day(on)}.")
        if k == "auditor":
            return give("Appointment of Auditors", f"To appoint {aud}, as Statutory Auditors, and to authorise the Board to fix their remuneration.", "", f"RESOLVED THAT under section 139 of the Companies Act, 2013, {aud}, who have given their written consent and a certificate that they are eligible, are appointed as Statutory Auditors of the Company, to hold office from the conclusion of this meeting till the conclusion of {until}, at a remuneration to be fixed by the Board of Directors.")
        if k == "director":
            new = [d for d in f.at(min(on, f.today)).sitting() if "additional" in d["post"].lower()]
            x_ = new[0] if new else None
            name = f.who(x_["who"]) if x_ else "[name of the Director]"
            return give(f"Appointment of {name} as Director" if x_ else "Appointment of a Director", f"{name} was appointed as Additional Director by the Board on {day(x_['from']) if x_ else '[date]'}, and holds office until this meeting. The Board recommends the appointment. Except {name}, no Director, key managerial personnel or their relatives are interested in this resolution.", "",
                        f"RESOLVED THAT under section 152 of the Companies Act, 2013, {name} (DIN {(f.people[x_['who']]['din'] if x_ else '') or '[DIN]'}), who was appointed as Additional Director and holds office until this meeting, is appointed as Director of the Company.")
        return give("[what the item is]", resolution="RESOLVED THAT [the resolution]")
    return give("[what the item is]")


BOARD_ITEMS = {"last": "Minutes of the last meeting", "interest": "Interest of Directors, forms MBP-1 and DIR-8", "accounts": "Approve the financial statements", "dividend": "Recommend a dividend", "report": "Approve the Board's Report", "auditor": "Recommend the Auditors", "agm": "Call the Annual General Meeting", "filing": "Authorise a Director to file", "related": "Approve a related party contract", "own": "Something else, in your own words"}
AGM_ITEMS = {"adopt": "Adopt the accounts and reports", "dividend": "Declare the final dividend", "auditor": "Appoint the Auditors", "director": "Make an Additional Director a Director", "own": "Something else, in your own words"}


WORKS = ("transfer", "appoint", "appoint_note", "appoint_call", "leave", "leave_call", "leave_sign", "pass", "pass_call", "pass_note", "place", "place_value", "place_bank", "place_call", "place_money", "place_allot", "call", "call_warn", "call_take", "call_after")  # items put on the agenda from the page of a work


def usual(f: File, type_: str, on: date, accounts: bool) -> list[dict]:
    """The items a new meeting starts with."""
    pays, ends = bool(f.num("dividend")), f.answers.get("aud_ends") == "yes"
    if type_ == "Board":
        first = not any(m["type"] == "Board" and m["on"] < on and (m["on"].year if m["on"].month >= 4 else m["on"].year - 1) == (on.year if on.month >= 4 else on.year - 1) for m in f.meetings)
        keys = ["last", *(["interest"] if first else []), *(["accounts", *(["dividend"] if pays else []), "report", *(["auditor"] if ends else []), "agm", "filing"] if accounts else [])]
    else:
        keys = ["adopt", *(["dividend"] if pays else []), *(["auditor"] if ends else [])] if type_ == "AGM" else ["own"]
    return [Item(key=k).model_dump(mode="json") for k in keys]


def told(f: File, m: dict, x: dict) -> dict:
    """An item with its words: those typed, or else those of the app."""
    auto = words(f, m, x)
    return {**x, **{k: x.get(k) if x.get(k) is not None else auto[k] for k in auto}}


# ---- papers of a Board meeting ----------------------------------------------------------------------------------------------------------------
HOW = {"person": "In person", "video": "By video conferencing", "proxy": "By proxy", "representative": "By representative", "absent": "Absent"}


def quoted(text: str) -> list[E]:
    """A resolution: RESOLVED THAT in bold, inside quotation marks."""
    ps = [x.strip().strip("“”\"") for x in (text or "").split("\n") if x.strip()]
    out = []
    for i, x in enumerate(ps):
        for lead in ("RESOLVED FURTHER THAT", "RESOLVED THAT"):
            if x.upper().startswith(lead):
                x = f"**{lead}**{x[len(lead):]}"
                break
        out.append(p(("“" if i == 0 else "") + x + ("”" if i + 1 == len(ps) else ""), 1))
    return out


def board_notice(f: File, m: dict) -> list[E]:
    on, items = m["on"], [told(f, m, x) for x in m["items"]]
    rows = [["No.", "Item", "Note for the Directors"], ["1", "Chairperson of the meeting", "To elect one of the Directors present."], ["2", "Leave of absence", "To be granted to a Director who cannot attend."]]
    rows += [[str(i), x["title"], x["note"]] for i, x in enumerate(items, 3)] + [[str(len(items) + 3), "Any other business", "With the permission of the Chairperson."]]
    by = m.get("notice_by") or m.get("chair")
    return [*letterhead(f, m["notice_on"] or on), p(day(m["notice_on"]) if m["notice_on"] else "[date of the notice]", align="R"), p("To\nThe Board of Directors"), c("NOTICE OF BOARD MEETING"),
            p(f"Notice is given that Meeting No. {m['no'] or '[number]'} of the Board of Directors of the Company will be held on **{day(on, True)} at {clock(m['start'])}** at {place(f, m)}, to transact the business in the agenda below."),
            *([p("The meeting is called at shorter notice, to transact urgent business.")] if m["shorter"] else []),
            p(f"A Director may take part by video conferencing. To do so, please write to {f.email or '[email]'} before the meeting, and the link will be sent to you."), p("Please confirm your attendance."), p(f"By order of the Board\n{_for(f)}", after=0), sign(f.signer(by, on)),
            BR, c("AGENDA AND NOTES"), t(rows, [1.2, 5.3, 9.5])]


def sheet(f: File, m: dict) -> list[E]:
    """The attendance sheet, to be signed at the meeting."""
    head = [*top(c(f.name.upper(), 14, after=0), c(f"CIN: {f.cin or '[CIN]'}", 10, False, 10)), c("ATTENDANCE SHEET")]
    if m["type"] == "Board":
        rows = [["No.", "Director", "DIN", "How present", "Signature"]] + [[str(i), f.who(d["who"]), f.people[d["who"]]["din"], "", "\n"] for i, d in enumerate(f.room(m), 1)]
        what, widths = f"Meeting No. {m['no'] or '[number]'} of the Board of Directors", [1.2, 5.3, 2.8, 3, 3.7]
    else:
        rows = [["No.", "Folio", "Member", "Shares", "Name of the proxy, if any", "Signature"]] + [[str(n), f.people[i]["folio"] or "", f.who(i), inr(v), "", "\n"] for n, (i, v) in enumerate(members(f, m["on"]).items(), 1)]
        what, widths = title_of(f, m), [1.2, 1.5, 4.5, 2, 3.4, 3.4]
    others = [["No.", "Others who attended", "As", "Signature"]] + [[str(i), *(x.split(",", 1) + [""])[:2], "\n"] for i, x in enumerate([x for x in m["others"].split("\n") if x.strip()], 1)]
    return [*head, p(f"{what}, held on {day(m['on'], True)} at {clock(m['start'])} at {place(f, m)}."), t(rows, widths, right=(3,) if m["type"] != "Board" else ()), *([t(others, [1.2, 6, 5, 3.8])] if len(others) > 1 else []),
            p("The signature of a person who took part by video conferencing is not needed. The Chairperson or the Secretary notes the attendance.") if m["type"] == "Board" else p("Serial numbers and proxies were checked with the register of members."), sign(["Chairperson", f.who(m["chair"]) if m["chair"] else "[name]"])]


def _vote(f: File, x: dict) -> str:
    who = joined([f.who(i) for i in x["interested"]])
    return f" {who}, being interested, did not take part in the discussion and did not vote on this item." if who else ""


def _stamp(f: File, m: dict) -> E:
    i = m["chair"]
    return sign(["Date of entry in the minutes book:", "", "Date of signing:", "Place:"], ["Chairperson", f.who(i) if i else "[name]", *([f"DIN: {f.people[i]['din']}"] if i in f.people and f.people[i]["din"] else [])])


def minutes(f: File, m: dict) -> list[E]:
    board = m["type"] == "Board"
    return _board_minutes(f, m) if board else _general_minutes(f, m)


def _numbered(out: list[E], parts: list[tuple[str, list[E]]]) -> list[E]:
    for i, (title, es) in enumerate(parts, 1):
        out += [h(f"{i}.  {title}"), *es]
    return out


def _board_minutes(f: File, m: dict) -> list[E]:
    on = m["on"]
    came = [x for x in m["present"] if x["how"] != "absent"]
    away = [x["who"] for x in m["present"] if x["how"] == "absent"]
    post = lambda i: f.post(i, on) + (", Chairperson of the meeting" if i == m["chair"] else "")
    out = [*top(c(f.name.upper(), 14, after=0), c(f"CIN: {f.cin or '[CIN]'}", 10, False, 10)), c(f"MINUTES OF MEETING NO. {m['no'] or '[number]'} OF THE BOARD OF DIRECTORS"),
           p(f"Held on **{day(on, True)}** at {place(f, m)}. The meeting started at {clock(m['start'])} and ended at {clock(m['end'], 'time it ended').rstrip('.')}."), h("Directors present"),
           t([["Name", "DIN", "Designation", "How present"]] + [[f.who(x["who"]), f.people[x["who"]]["din"] if x["who"] in f.people else "", post(x["who"]), HOW[x["how"]]] for x in came] if came else [["Name"], ["[who was present]"]], [4, 2.6, 6, 3.4] if came else [16])]
    if m["others"].strip():
        out += [h("In attendance"), *paras(m["others"])]
    chair = f.who(m["chair"]) if m["chair"] else "[name]"
    n, need = len(came), max(2, -(-(len(m["present"]) or 2) // 3))
    quorum = f"The Chairperson noted that {'all the Directors were' if not away else f'{n} of {len(m["present"])} Directors were'} present and that the quorum required by section 174 of the Companies Act, 2013 was there throughout the meeting." if n >= need else "[The quorum was not there: a meeting without quorum has to be adjourned.]"
    gone = f" Leave of absence was granted to {joined([f.who(i) for i in away])}." if away else " No leave of absence was asked for."
    parts = [("Chairperson", [p(f"{chair} was elected Chairperson of the meeting and took the chair.")]), ("Quorum and leave of absence", [p(quorum + gone)])]
    for x in (told(f, m, y) for y in m["items"]):
        es = paras(x["minutes"] + _vote(f, x) if x["minutes"] else _vote(f, x).strip())
        if x["resolution"].strip():
            says = {"unanimous": "The following resolution was passed unanimously:", "majority": "The following resolution was passed by majority:", "lost": "The following resolution was put to vote and was not passed:"}[x["result"]]
            es += [p(says), *quoted(x["resolution"]), *([p(x["dissent"])] if x["dissent"] else [])]
        parts.append((x["title"], es))
    parts.append(("Close of the meeting", [p(f"There being no other business, the meeting ended at {clock(m['end'], 'time it ended')} with a vote of thanks to the Chairperson.")]))
    return [*_numbered(out, parts), _stamp(f, m)]


def extract(f: File, m: dict, which: list[int], by: int | None, on: date | None) -> list[E]:
    """Certified true copy of the resolutions chosen."""
    what = f"Meeting No. {m['no'] or '[number]'} of the Board of Directors" if m["type"] == "Board" else f"the {title_of(f, m)} of the members"
    es = [*letterhead(f, on or m["on"]), c("CERTIFIED TRUE COPY", 13, after=3), p(f"**Extract of the minutes of {what} of {f.name}, held on {day(m['on'], True)} at {clock(m['start'])} at {place(f, m)}.**")]
    for n in which:
        x = told(f, m, m["items"][n])
        es += [h(x["title"] + (f" ({x['kind']} resolution)" if m["type"] != "Board" else "")), *quoted(x["resolution"])]
    return [*es, p(f"Certified to be a true copy.\n{_for(f)}", after=0), sign(f.signer(by, on or m["on"]), [f"Date: {day(on) if on else ''}", "Place:"])]


# ---- papers of a general meeting ------------------------------------------------------------------------------------------------------------------
def members(f: File, on: date) -> dict[int, int]:
    out: dict[int, int] = {}
    for x in f.at(on).lots:
        out[x.who] = out.get(x.who, 0) + x.b - x.a + 1
    return dict(sorted(out.items(), key=lambda y: (int(f.people[y[0]]["folio"]) if (f.people[y[0]]["folio"] or "").isdigit() else 10**9, f.who(y[0]))))


def title_of(f: File, m: dict) -> str:
    return f"{nth(int(m['fy'][:4]) - first_fy(f.inc) + 1)} Annual General Meeting" if m["type"] == "AGM" else "Extraordinary General Meeting"


def general_notice(f: File, m: dict) -> list[E]:
    on, sent, what = m["on"], m["notice_on"], title_of(f, m)
    items = [told(f, m, x) for x in m["items"]]
    usual_, special = ([x for x in items if x["key"] in ("adopt", "dividend", "auditor")], [x for x in items if x["key"] not in ("adopt", "dividend", "auditor")]) if m["type"] == "AGM" else ([], items)
    es = [*letterhead(f, sent or on), c(f"{'SHORTER ' if m['shorter'] else ''}NOTICE OF THE {what.upper()}" if m["type"] == "AGM" else f"{'SHORTER ' if m['shorter'] else ''}NOTICE OF EXTRAORDINARY GENERAL MEETING"),
          p(f"Notice is given that the {what} of the members of {f.name} will be held on **{day(on, True)} at {clock(m['start'])}** at {place(f, m)}, to transact the following business:")]
    n = 0
    for head, xs in (("Ordinary business", usual_), ("Special business", special)):
        if not xs:
            continue
        es.append(h(head))
        for x in xs:
            n += 1
            if head == "Ordinary business":
                es.append(p(f"{n}.  {x['note']}", .6))
                if x["key"] == "auditor":
                    es += [p("To consider and, if thought fit, to pass the following as an ordinary resolution:", .6), *quoted(x["resolution"])]
            else:
                es += [p(f"{n}.  {x['title']}", .6), p(f"To consider and, if thought fit, to pass the following as {'a special' if x['kind'] == 'special' else 'an ordinary'} resolution:", .6), *quoted(x["resolution"])]
    if not special:
        es.append(p("There is no special business, so an explanatory statement under section 102 of the Companies Act, 2013 is not needed."))
    by = m.get("notice_by") or m.get("chair")
    es += [p(f"By order of the Board\n{_for(f)}", after=0), sign(f.signer(by, sent or on), [f"Date: {day(sent) if sent else '[date of the notice]'}", "Place:"]), h("Notes")]
    notes = ["A member entitled to attend and vote may appoint a proxy to attend and vote on a poll in the member's place. A proxy need not be a member. Form MGT-11 is attached, and must reach the registered office at least 48 hours before the meeting.",
             "A body corporate that is a member should send a certified copy of its Board resolution authorising its representative.",
             *(["The financial statements, the Auditors' report and the Board's Report are enclosed.", "The register of directors and key managerial personnel and the register of contracts in which directors are interested will be open to members at the meeting."] if m["type"] == "AGM" else []),
             *([f"Dividend, if declared, will be paid within 30 days to those whose names are in the register of members on {day(on)}, after deducting tax where it applies."] if any(x["key"] == "dividend" for x in items) else []),
             *(["The meeting is called at shorter notice, with the consent of the members under section 101(1) of the Companies Act, 2013."] if m["shorter"] else []),
             "Please bring the attendance slip. A map to the venue is attached."]
    es += [p(f"{i}.  {x}", .6, after=4) for i, x in enumerate(notes, 1)]
    if special:
        es += [BR, c("EXPLANATORY STATEMENT"), c("Under section 102 of the Companies Act, 2013", 10.5, False)]
        for i, x in enumerate(special, len(usual_) + 1):
            es += [h(f"Item {i}.  {x['title']}"), *(paras(x["note"]) or [p("[Why the resolution is proposed, and the interest of each Director, key manager and their relatives in it.]")]), *(f.tables(x["work"], m, x["key"]) if x.get("work") else [])]
    return [*es, BR, c("MAP TO THE VENUE"), c(place(f, m), 11, False), t([["\n\n\n\n\nPaste the map here\n\n\n\n\n"]], [16], head=False)]


def proxy(f: File, m: dict) -> list[E]:
    on, what = m["on"], title_of(f, m)
    return [c(f.name.upper(), 13, after=2), c("ATTENDANCE SLIP"), c(f"{what}, {day(on)}, {clock(m['start'])}", 11, False), t([["Name of the member", ""], ["Folio no.", ""], ["Number of shares", ""], ["Name of the proxy, if any", ""], ["Signature of the member or proxy", "\n"]], [7, 9], head=False),
            BR, c("FORM NO. MGT-11", after=0), c("PROXY FORM", after=0), c("Section 105(6) of the Companies Act, 2013 and rule 19(3) of the Companies (Management and Administration) Rules, 2014", 9.5, False),
            p(f"CIN: {f.cin or '[CIN]'}\nName of the company: {f.name}\nRegistered office: {f.office(on) or '[registered office]'}"), t([["Name of the member", ""], ["Registered address", ""], ["E-mail Id", ""], ["Folio No. / Client Id", ""], ["DP ID", ""]], [7, 9], head=False),
            p("I/We, being the member(s) of ____________ shares of the above named company, hereby appoint", after=4), t([["", "Name and address", "E-mail Id", "Signature"], ["1, or failing them", "\n", "", ""], ["2, or failing them", "\n", "", ""], ["3", "\n", "", ""]], [3.2, 6, 3.6, 3.2]),
            p(f"as my/our proxy to attend and vote (on a poll) for me/us and on my/our behalf at the {what} of the company, to be held on {day(on)} at {clock(m['start'])} at {place(f, m)}, and at any adjournment thereof in respect of such resolutions as are indicated below:", after=4),
            t([["No.", "Resolution"]] + [[str(i), told(f, m, x)["title"]] for i, x in enumerate(m["items"], 1)], [1.5, 14.5]), p("Signed this ______ day of ______________ 20____"), p("Signature of shareholder ________________   Signature of proxy holder(s) ________________\n(Affix revenue stamp)"),
            p("Note: This form of proxy in order to be effective should be duly completed and deposited at the Registered Office of the Company, not less than 48 hours before the commencement of the Meeting.")]


def shorter(f: File, m: dict) -> list[E]:
    """Consent of a member to a shorter notice, a page for each."""
    es: list[E] = []
    for i, v in members(f, m["on"]).items():
        es += [*([BR] if es else []), c("CONSENT TO SHORTER NOTICE"), c("Section 101(1) of the Companies Act, 2013", 10, False), p(f"To\nThe Board of Directors\n{f.name}\n{f.office(m['on']) or '[registered office]'}"),
               p(f"I, {f.who(i)}, holding {inr(v)} shares of the Company under folio {f.people[i]['folio'] or '____'}, give my consent to hold the {title_of(f, m)} on {day(m['on'], True)} at {clock(m['start'])} at {place(f, m)}, at a notice shorter than twenty-one clear days."), sign([f.who(i), "Member"], ["Date:", "Place:"])]
    return es or [p("[the shareholders]")]


def _general_minutes(f: File, m: dict) -> list[E]:
    on, what, own = m["on"], title_of(f, m), members(f, m["on"])
    came = [x for x in m["present"] if x["how"] != "absent" and x["who"] in own]
    sitting = {d["who"] for d in f.board(on)}
    role = lambda x: ("Director and member" if x["who"] in sitting else "Member") + (", in the chair" if x["who"] == m["chair"] else "") + (f", {HOW[x['how']].lower()} {x['by']}".rstrip() if x["how"] in ("proxy", "representative") else ", by video conferencing" if x["how"] == "video" else "")
    body = [x for x in came if x["how"] != "proxy"]
    got, total = sum(own[x["who"]] for x in came), sum(own.values())
    rows = [["Name", "As", "Shares"]] + [[f.who(x["who"]), role(x), inr(own[x["who"]])] for x in came] + [[a.strip(), b.strip() or "In attendance", "-"] for a, _, b in (x.partition(",") for x in m["others"].split("\n") if x.strip())]
    proxies = sum(x["how"] == "proxy" for x in came)
    out = [*top(c(f.name.upper(), 14, after=0), c(f"CIN: {f.cin or '[CIN]'}", 10, False, 10)), c(f"MINUTES OF THE {what.upper()}"), p(f"Held on **{day(on, True)}** at {place(f, m)}. The meeting started at {clock(m['start'])} and ended at {clock(m['end'], 'time it ended').rstrip('.')}."), h("Present"),
           t(rows, [6.3, 6.9, 2.8], right=(2,)) if came else p("[the members present]"),
           p(f"{len(body)} {'member was' if len(body) == 1 else 'members were'} present in person, by representative or by video conferencing. {f'{proxies} valid proxies were received.' if proxies > 1 else 'One valid proxy was received.' if proxies else 'No proxy was received.'} They held {inr(got)} shares of {inr(total)}, which is {got * 100 / total if total else 0:.2f}% of the shares.")]
    chair, need = f.who(m["chair"]) if m["chair"] else "[name]", 2
    parts = [("Chairperson", [p(f"{chair} was elected as Chairperson of the meeting, took the chair and welcomed the members.")]),
             ("Quorum", [p("The quorum required by section 103 of the Companies Act, 2013 was present, and the Chairperson called the meeting to order. It was present throughout the meeting." if len(body) >= need else "[The quorum was not there: two members have to be present in person.]")])]
    if m["type"] == "AGM":
        r = f.yes("remark")
        say = "[Say whether the Auditors' report has a remark.]" if r is None else "The qualifications, observations or remarks in the Auditors' report were read out, and the explanation of the Board was given." if r else "The Chairperson said that the Auditors' report has no qualification, observation or adverse remark, so it was not required to be read."
        parts.append(("Documents at the meeting", [p("The Chairperson said that the register of directors and key managerial personnel, the register of contracts in which directors are interested, and the proxy register were open to members during the meeting.")]))
        parts.append(("Notice and Auditors' report", [p(f"The notice, which had been sent to all the members on {day(m['notice_on']) if m['notice_on'] else '[date]'}, was taken as read with the consent of the members. {say}")]))
    else:
        parts.append(("Notice", [p(f"The notice, which had been sent to all the members on {day(m['notice_on']) if m['notice_on'] else '[date]'}, was taken as read with the consent of the members.")]))
    for x in (told(f, m, y) for y in m["items"]):
        kind = "a **special resolution**" if x["kind"] == "special" else "an **ordinary resolution**"
        es = paras(x["minutes"] + _vote(f, x) if x["minutes"] else _vote(f, x).strip())
        es += [p(f"The following was put to the meeting as {kind}, proposed by {f.who(x['by'])} and seconded by {f.who(x['second'])}:"), *quoted(x["resolution"])]
        es.append(p({"unanimous": "The resolution was voted on by a show of hands and passed unanimously.", "majority": f"The resolution was voted on by a show of hands and passed by {'the majority required for a special resolution' if x['kind'] == 'special' else 'majority'}.", "lost": "The resolution was voted on by a show of hands and was not passed."}[x["result"]] + (f" {x['dissent']}" if x["dissent"] else "")))
        parts.append((x["title"], es))
    parts.append(("Close of the meeting", [p(f"There being no other business, the meeting ended at {clock(m['end'], 'time it ended')} with a vote of thanks to the Chairperson.")]))
    return [*_numbered(out, parts), _stamp(f, m)]


# ---- the Board's Report ---------------------------------------------------------------------------------------------------------------------------
SHORT = ("financial", "dividend", "affairs", "nature", "material", "directors", "meetings", "responsibility", "fraud", "related", "orders", "auditors", "return", "posh", "maternity", "thanks", "employees")


def report_day(f: File) -> date:
    return f.accounts["on"] if f.accounts else min(f.today, f.last_agm_day)


def contracts(f: File) -> list[dict]:
    return [x for x in f.at(min(f.end, f.today)).contracts if f.begin <= x["on"] <= f.end]


def loans(f: File) -> list[dict]:
    return [x for x in f.at(min(f.end, f.today)).loans.values() if f.begin <= x["on"] <= f.end]


def moved(f: File) -> list[str]:
    """Directors and key managers who joined or left in the year."""
    out = []
    for d in f.at(min(f.end, f.today)).directors:
        if f.begin <= d["from"] <= f.end and d["from"] != f.inc:
            out.append(f"{f.who(d['who'])} became {d['post']} on {day(d['from'])}")
        if d["to"] and f.begin <= d["to"] <= f.end and not (d["reason"] or "").startswith("Became "):
            out.append(f"{f.who(d['who'])} ceased to be {d['post']} on {day(d['to'])}" + (f" ({d['reason']})" if d["reason"] else ""))
    return out


def sections(f: File) -> list[dict]:
    """The report part by part: {key, title, text, table, tail}. text can be changed by staff; a table comes from the record or the answers."""
    a, n = f.answers, f.num
    s, b = (sums(f.fig["cur"]), sums(f.fig["pri"])) if f.fig else (None, None)
    now, on = f.at(min(f.end, f.today)), report_day(f)
    then = f.at(min(on, f.today))
    out: list[dict] = []

    def say(key: str, title: str, text: str, table: E | None = None, tail: str = "") -> None:
        if f.full or key in SHORT:
            typed = f.words.get(key)
            out.append({"key": key, "title": title, "text": text if typed is None else typed, "changed": typed is not None, "table": table, "tail": tail})

    def why(k: str, none: str, lead: str = "") -> str:
        v = a.get(k)
        return f"[{BY[k].ask.rstrip('?')}]" if v in (None, "") else none if v == "no" else f"{lead}{v}"

    num = lambda k: inr(n(k)) if n(k) is not None else f"[{BY[k].ask}]"
    if s:
        r = lambda label, k, sg=1: [label, paise(sg * s[k]), paise(sg * b[k])]
        rows = [["Particulars", "Current year", "Previous year"], r("Revenue from Operations", "revenue"), r("Other Income", "other_income"), r("Total Income", "income"), r("Less: Operating and Other Expenses", "expenses"), r("Profit/loss before Depreciation, Finance Costs, Exceptional items and Tax Expense", "before_dep"), r("Less: Depreciation/ Amortization/ Impairment", "depreciation"), r("Less: Finance Costs", "finance"),
                r("Profit/loss before Exceptional items and Tax Expense", "before_exc"), r("Add/(less): Exceptional items", "exceptional", -1), r("Profit/loss before Tax Expense", "pbt"), r("Less: Current Tax", "current_tax"), r("Less: Deferred Tax charge / (credit)", "deferred_tax"), r("Profit/loss for the year", "pat")]
        table = t(rows, [8.4, 3.8, 3.8], right=(1, 2), strong=(3, 5, 8, 10, 13))
    else:
        table = t([["Particulars", "Current year", "Previous year"], ["[Bring in the accounts of the year]", "", ""]], [8.4, 3.8, 3.8])
    say("financial", "Financial summary and highlights", "Amount in Rs.", table)
    res, pat = n("reserve"), s["pat"] if s else None
    kept = "" if pat is None else f" The {'profit' if pat >= 0 else 'loss'} for the year of {rs(abs(pat))} {'has been retained in' if pat >= 0 else 'has been carried to'} the Statement of Profit and Loss." if not res else ""
    say("reserves", "Transfer to reserves in terms of section 134(3)(j) of the Companies Act, 2013", ("[Amount to be moved to the General Reserve]" if res is None else f"The Company proposes to transfer {rs(res)} to the General Reserve." if res else "The Company does not propose to transfer any amount to the General Reserve.") + kept + (f" Reserves and Surplus as on {day(f.end)} stood at {rs(s['reserves'])}." if s else ""))
    each = n("dividend")
    say("dividend", "Final dividend", "[Final dividend for each share]" if each is None else f"The Board of Directors recommends a final dividend of {rs(each)} on each share, amounting to {rs(f.dividend_total())}, for the year under review, subject to the approval of the Members at the Annual General Meeting." if each else "The Board of Directors does not recommend any dividend for the year under review.")
    did = a.get("business")
    grew = "" if not s else f" During the year under review, the revenue from operations was {rs(s['revenue'])} against {rs(b['revenue'])} in the previous year{change(s['revenue'], b['revenue'])}. The {'profit' if s['pat'] >= 0 else 'loss'} after tax was {rs(abs(s['pat']))} against {'a loss of ' if b['pat'] < 0 <= s['pat'] else 'a profit of ' if s['pat'] < 0 <= b['pat'] else ''}{rs(abs(b['pat']))} in the previous year{change(s['pat'], b['pat'])}."
    say("affairs", "State of Company's affairs", f"The Company is engaged in {did.rstrip('.')}." + grew + (f"\n{a['words']}" if a.get("words") else "") if did else "[What the company does]" + grew)
    say("nature", "Change in the nature of business", why("new_business", "There was no change in the nature of the business of the Company during the financial year under review."))
    say("material", "Material changes and commitments", why("material", "There have been no material changes and commitments affecting the financial position of the Company which have occurred between the end of the financial year to which the financial statements relate and the date of this Report."))
    say("revised", "Details of revision of financial statement or annual report", why("revised", "Neither the financial statements nor the Board's Report of any earlier year was revised during the financial year."))
    cap = [["Capital", "Shares", "Amount in Rs."]]
    for k, v in now.classes.items():
        cap += [["Authorized", f"{inr(v['shares'])} {k} Shares of {rs(v['face'])} each", inr(v["shares"] * v["face"])], ["Issued", f"{inr(now.issued(k))} {k} Shares of {rs(v['face'])} each", inr(now.issued(k) * v["face"])],
                ["Subscribed and Paid-up", f"{inr(now.issued(k))} {k} Shares of {rs(v['face'])} each", inr(sum(((x.b - x.a + 1) * x.paid for x in now.lots if x.cls == k), D(0)))]]
    new = [x for x in now.rows if f.begin <= x.on <= f.end and x.on > f.inc and x.other is None and x.shares]
    say("capital", "Share capital structure of the company", "There was no change in the share capital during the year." if not new else "During the year, " + joined([f"{inr(x.shares)} {x.cls} shares were {'given back to' if x.how == 'Forfeiture cancelled' else 'issued to' if x.got else 'forfeited, which were held by' if x.how == 'Forfeited' else 'taken back from'} {f.who(x.who)} on {day(x.on)}" for x in new]) + ".", t(cap if len(cap) > 1 else [*cap, ["[share capital]", "", ""]], [4.5, 8, 3.5], right=(2,)))
    say("rating", "Credit rating of securities", why("rating", "The Company has not obtained a credit rating for any security."))
    say("iepf", "Transfer of amounts to Investor Education and Protection Fund", why("iepf", "The Company did not have any funds lying unpaid or unclaimed for a period of seven years. Therefore, no funds were required to be transferred to the Investor Education and Protection Fund (IEPF)."))
    people = joined([f"{f.who(d['who'])} (DIN: {f.people[d['who']]['din'] or '[DIN]'}), {d['post']}" for d in now.sitting()])
    ch = moved(f)
    say("directors", "Board of Directors", f"The Board of Directors of the Company is duly constituted. On {day(f.end)} it had {people or '[the Directors]'}. " + ("During the year, " + joined(ch) + "." if ch else "No Director or Key Managerial Personnel was appointed or resigned during the year."))
    say("committees", "Independent Directors, Audit Committee and Nomination and Remuneration Committee", "The provisions of sections 149(4), 177 and 178(1) of the Companies Act, 2013 on Independent Directors, the Audit Committee and the Nomination and Remuneration Committee do not apply to the Company. Accordingly, no declaration under section 149(6) and no policy under section 178(3) is required.")
    bs = f.boards()
    say("meetings", "Meetings of the Board of Directors", f"The following Meetings of the Board of Directors were held during the Financial Year {f.fy}:" if bs else "[the Board meetings held in the year]",
        t([["SN", "Date of Meeting", "Board Strength", "No. of Directors Present"]] + [[str(i), f"{m['on']:%d/%m/%Y}", str(len(m["present"]) or len(f.board(m["on"]))), str(sum(x["how"] != "absent" for x in m["present"])) if m["present"] else f"[attendance of {dmy(m['on'])}]"] for i, m in enumerate(bs, 1)], [1.2, 5, 4.4, 5.4], right=(2, 3)) if bs else None)
    att = attendance(f)
    say("attendance", "Attendance of Directors in the meetings", "The Company has no Committee of the Board.", t([["SN", "Name of Director", "Board Meetings held", "Attended", "%"]] + [[str(i), f.who(w), str(hd), str(at), f"{at * 100 / hd:.2f}"] for i, (w, hd, at) in enumerate(att, 1)], [1.2, 6, 4, 2.6, 2.2], right=(2, 3, 4)) if att else None)
    say("evaluation", "Board evaluation", "The requirement of a formal annual evaluation of the Board under section 134(3)(p) of the Companies Act, 2013 read with Rule 8(4) of the Companies (Accounts) Rules, 2014 does not apply to the Company.")
    emp = [n(k) for k in ("emp_f", "emp_m", "emp_t")]
    say("employees", "Particulars of employees", "The Company is not a listed company. Hence the disclosures under section 197(12) of the Companies Act, 2013 read with Rule 5 of the Companies (Appointment and Remuneration of Managerial Personnel) Rules, 2014 do not apply." + f"\nNumber of employees as on {day(f.end)}:", t([["Female", "Male", "Transgender", "Total"], [*(num(k) for k in ("emp_f", "emp_m", "emp_t")), inr(sum(emp)) if None not in emp else ""]], [4, 4, 4, 4]))
    say("responsibility", "Directors' responsibility statement", "Pursuant to Section 134(5) of the Companies Act, 2013 the Board of Directors of the Company confirms that:\n"
        "(a)  In the preparation of the annual accounts, the applicable accounting standards had been followed along with proper explanation relating to material departures;\n(b)  The directors had selected such accounting policies and applied them consistently and made judgments and estimates that are reasonable and prudent so as to give a true and fair view of the state of affairs of the company at the end of the financial year and of the profit and loss of the company for that period;\n"
        "(c)  The directors had taken proper and sufficient care for the maintenance of adequate accounting records in accordance with the provisions of this Act for safeguarding the assets of the company and for preventing and detecting fraud and other irregularities;\n(d)  The directors had prepared the annual accounts on a going concern basis;\n"
        "(e)  Clause (e) of section 134(5) on internal financial controls applies to listed companies, and hence does not apply to the Company; and\n(f)  The directors had devised proper systems to ensure compliance with the provisions of all applicable laws and that such systems were adequate and operating effectively.")
    ok = f.yes("controls")
    say("controls", "Internal financial controls", f"[{BY['controls'].ask.rstrip('?')}]" if ok is None else "The Company has internal financial controls with reference to the financial statements which are adequate for the size and nature of its operations. During the year, no material weakness in their design or operation was observed." if ok else "[Describe the weakness in the internal financial controls, and what is being done]")
    say("fraud", "Reporting of frauds by auditors", why("fraud", f"For the Financial Year {f.fy}, the Statutory Auditors have not reported any fraud under section 143(12) of the Companies Act, 2013 committed in the Company by its Officers or Employees."))
    say("subs", "Information about subsidiary / joint ventures / associate company", why("subs", "The Company does not have any Subsidiary, Joint Venture or Associate Company, and none became or ceased to be one during the year."))
    dep, dl = a.get("deposits"), a.get("dir_loan")
    say("deposits", "Deposits", (why("deposits", "The Company has not accepted deposits covered under Chapter V of the Companies Act, 2013, and no deposit was unpaid or unclaimed at the end of the year.") + " " + why("dir_loan", "It has not received any loan from its Directors or their relatives.", "Loans received from Directors or their relatives: ")) if dep and dl else f"{why('deposits', '')} {why('dir_loan', '')}".strip())
    gave, lo = f.yes("s186"), loans(f)
    say("loans", "Loans, guarantees and investments", f"[{BY['s186'].ask.rstrip('?')}]" if gave is None else "The Company has not given any loan or guarantee, provided any security or made any investment covered under section 186 of the Companies Act, 2013 during the financial year." if not gave else "The particulars of loans, guarantees, securities and investments under section 186 of the Companies Act, 2013 are given below:" if lo else "[Add the loans and investments of the year in the company record]",
        t([["Date", "Nature", "Given to, or company invested in", "Amount in Rs.", "Purpose"]] + [[dmy(x["on"]), x["nature"], x["party"], inr(x["amount"]), x["purpose"]] for x in lo], [2.3, 2.4, 4.8, 3, 3.5], right=(3,)) if gave and lo else None)
    rp, cs = f.yes("rpt"), contracts(f)
    say("related", "Related party transactions", f"[{BY['rpt'].ask.rstrip('?')}]" if rp is None else "The Company did not enter into any contract or arrangement with related parties referred to in section 188(1) of the Companies Act, 2013 during the financial year." if not rp else "[Add the related party contracts of the year in the company record]" if not cs
        else ("All related party transactions entered into during the financial year were on an arm's length basis and in the ordinary course of business." if all(x["arms_length"] for x in cs) else "Some of the related party transactions entered into during the financial year were not on an arm's length basis.") + " The particulars are given in the notes to the Financial Statements and in Form AOC-2, annexed as **Annexure 1**.")
    say("csr", "Corporate Social Responsibility (CSR)", why("csr", "The Company does not meet the criteria of Section 135 of the Companies Act, 2013. Hence the provisions on Corporate Social Responsibility do not apply."))
    nil = lambda k: inr(n(k)) if n(k) else "Nil" if n(k) is not None else f"[{BY[k].ask}]"
    say("energy", "Energy conservation, technology absorption and foreign exchange earnings and outgo", "", t([["Particulars", "Remarks"], ["A) CONSERVATION OF ENERGY", ""], ["Steps taken, alternate sources used and capital investment", why("energy", "None. No capital investment on energy conservation equipment was made during the year.")], ["B) TECHNOLOGY ABSORPTION", ""], ["Efforts made, benefits derived, imported technology and expenditure on Research and Development", why("tech", "None. No technology was imported in the last three years, and nothing was spent on Research and Development.")],
        ["C) FOREIGN EXCHANGE", "Rs."], ["Foreign Exchange earned, actual inflows", nil("fx_in")], ["Foreign Exchange outgo, actual outflows", nil("fx_out")]], [8, 8], strong=(1, 3, 5)))
    say("risk", "Risk management", f"The Directors review the main risks of the business, such as {a['risk'].rstrip('.')}, and take steps to reduce them. In the opinion of the Board, there is no risk at present which may threaten the existence of the Company." if a.get("risk") else "[Main risks of the business]")
    say("vigil", "Vigil mechanism / whistle blower policy", "The provisions of section 177(9) of the Companies Act, 2013 do not apply to the Company.")
    say("orders", "Regulatory action", why("orders", "There are no significant and material orders passed by the regulators or courts or tribunals that could impact the going concern status and operations of the Company in future."))
    au = then.auditors[-1] if then.auditors else None
    say("auditors", "Statutory auditors and their report", (f"M/s. {au['name']}, Chartered Accountants (FRN {au['frn'] or '[number]'}) were appointed as Statutory Auditors of the Company on {day(au['on'])}, to hold office till the conclusion of the {(au['until'] or '[AGM until which they hold office]').removeprefix('the ')}." if au else "[Add the Auditors in the company record]")
        + (f" Their term ends at the coming Annual General Meeting, and the Board recommends the appointment of M/s. {a.get('aud_name') or '[name]'}." if a.get("aud_ends") == "yes" else "")
        + "\n" + why("remark", "There is no qualification, reservation, adverse remark or disclaimer of the Auditors in their Report that calls for any explanation from the Directors. The notes to accounts referred to in the Auditors' Report are self-explanatory."))
    say("secretarial", "Secretarial auditors", "The Secretarial Audit under section 204 of the Companies Act, 2013 does not apply to the Company.")
    cost = f.yes("cost")
    say("cost", "Cost records", f"[{BY['cost'].ask.rstrip('?')}]" if cost is None else "The Company is required to maintain cost records under section 148(1) of the Companies Act, 2013, and such accounts and records are made and maintained." if cost else "The maintenance of cost records under section 148(1) of the Companies Act, 2013 is not applicable to the Company.")
    say("ibc", "Proceedings under the Insolvency and Bankruptcy Code, 2016 (IBC)", why("ibc", "No application was made and no proceeding was pending under the Insolvency and Bankruptcy Code, 2016 during the year."))
    say("ots", "One time settlement with banks or financial institutions", why("ots", "There was no one time settlement with any bank or financial institution. Hence there is no difference in valuation to be reported."))
    say("failed", "Failure to implement any corporate action", why("failed", f"There was no failure to complete any corporate action within the specified time limit during the financial year {f.fy}."))
    say("return", "Annual return", why("site", "The Company does not place its annual return on a website. Hence the web address of the annual return under section 92(3) read with section 134(3)(a) of the Companies Act, 2013 is not given.", "The annual return under section 92(3) of the Companies Act, 2013 is placed on the website of the Company at: "))
    icc, few = f.yes("icc"), None not in emp and sum(emp) < 10
    say("posh", "Disclosure under the Sexual Harassment of Women at Workplace (Prevention, Prohibition and Redressal) Act, 2013", ("[Is there an Internal Committee]" if icc is None else "The Company has complied with the provisions on the constitution of the Internal Committee under the Act." if icc else "The Company has fewer than ten employees, so it is not required to constitute an Internal Committee under the Act." if few else "[The company has ten or more employees and no Internal Committee. Write what is being done]") + " The details of complaints during the year are:",
        t([["Complaints", "Number"], ["Received during the year", num("posh_in")], ["Disposed of during the year", num("posh_out")], ["Pending for more than ninety days", num("posh_left")]], [11, 5], right=(1,)))
    mat = f.yes("maternity")
    say("maternity", "Maternity Benefit Act, 1961", f"[{BY['maternity'].ask.rstrip('?')}]" if mat is None else "The Company has complied with the provisions relating to maternity benefit that apply to it." if mat else "[Write what was not followed, and what is being done]")
    say("hr", "Human resources and industrial relations", "Relations with the employees were cordial throughout the year.")
    say("safety", "Health, safety and environment protection", "The Company complies with the applicable legal requirements on health, safety and environment, and provides a safe place of work to its employees.")
    say("standards", "Secretarial standards", "The Company has complied with the applicable Secretarial Standards issued by the Institute of Company Secretaries of India on Meetings of the Board and General Meetings.")
    say("thanks", "Appreciation and acknowledgement", "Your Directors place on record their appreciation of the hard work of the employees at all levels, and thank the customers, suppliers, banks, Government and regulatory authorities for their continued support.")
    return out


def attendance(f: File) -> list[tuple[int, int, int]]:
    """(director, meetings held while on the Board, attended)"""
    out: dict[int, list[int]] = {}
    for m in f.boards():
        for x in m["present"]:
            y = out.setdefault(x["who"], [0, 0])
            y[0] += 1
            y[1] += x["how"] != "absent"
    return [(k, *v) for k, v in out.items()]


def _signed(f: File, on: date) -> list[E]:
    def one(i) -> list[str]:
        where = f.people[i]["address"] if i in f.people else ""
        return [*f.signer(i, on), *([where] if where else [])]
    return [p("**For & on behalf of the Board of Directors**", after=0), sign(one(f.answers.get("sign1")), one(f.answers.get("sign2")))]


def report(f: File) -> list[E]:
    on = report_day(f)
    office = f.office(on) or "[registered office]"
    es = [c("DIRECTORS' REPORT", 14, after=10), p(f"To,\nThe Members of\n**{f.name.upper()}**\n{office}"),
          p(f"Your Directors have pleasure in presenting the {nth(f.agm_no)} Annual Report of your Company together with the Audited Financial Statements and the Auditors' Report of your Company for the year ended {day(f.end)}." + ("" if f.full else " The Company is a small company, so this report is in the abridged form of rule 8A of the Companies (Accounts) Rules, 2014."))]
    for x in sections(f):
        text = paras(x["text"])
        if x["key"] == "financial":
            text = [p(x["text"], align="R", after=2)]
        elif x["key"] == "responsibility":
            text = [text[0], *(p(y.text, .8) for y in text[1:])] if text else []
        first = x["key"] in ("attendance", "capital")  # the table, then the words
        es += [H(x["title"]), *([x["table"]] if x["table"] and first else []), *text, *([x["table"]] if x["table"] and not first else [])]
    es += [*_signed(f, on), p(f"Date: {day(on) if f.accounts else '[date of the Board meeting]'}\nPlace:"), p("**Contact Us:**\n" + "\n".join(y for y in (f.name.upper(), office, f"CIN: {f.cin or '[CIN]'}", f"e-Mail: {f.email}" if f.email else "") if y))]
    return [*es, *([BR, *aoc2(f)] if f.yes("rpt") and contracts(f) else [])]


def aoc2(f: File) -> list[E]:
    cs = contracts(f)
    es = [c("ANNEXURE 1", after=0), c("FORM NO. AOC-2", after=0), c("(Pursuant to clause (h) of sub-section (3) of section 134 of the Act and Rule 8(2) of the Companies (Accounts) Rules, 2014)", 10, False), p("Form for disclosure of particulars of contracts/arrangements entered into by the company with related parties referred to in sub-section (1) of section 188 of the Companies Act, 2013 including certain arm's length transactions under third proviso thereto.")]
    for title, xs in (("1.  Details of contracts or arrangements or transactions not at arm's length basis", [x for x in cs if not x["arms_length"]]), ("2.  Details of material contracts or arrangement or transactions at arm's length basis", [x for x in cs if x["arms_length"]])):
        es.append(h(title))
        if not xs:
            es.append(p("None."))
        for x in xs:
            es.append(t([["Particulars", "Details"], ["Name(s) of the related party and nature of relationship", ", ".join(y for y in (x["party"], x["relation"] or f"interest of {f.who(x['director'])}, Director") if y)], ["Nature of contracts/arrangements/transactions", x["interest"] or "[nature of the contract]"], ["Duration of the contracts/arrangements/transactions", f"From {day(x['on'])}"],
                         ["Salient terms of the contracts or arrangements or transactions including the value, if any", ". ".join(y for y in (x["terms"], rs(x["amount"]) if x["amount"] is not None else "") if y) or "[terms and value]"], *([] if x["arms_length"] else [["Justification for entering into such contracts or arrangements or transactions", "[justification]"]]),
                         ["Date(s) of approval by the Board, if any", day(x["board_on"]) if x["board_on"] else "-"], ["Amount paid as advances, if any", f.answers.get("rpt_adv") or "[advances paid for related party contracts]"], *([] if x["arms_length"] else [["Date on which the resolution was passed in general meeting, if needed", day(x["members_on"]) if x["members_on"] else "-"]])], [7, 9]))
    return [*es, *_signed(f, report_day(f))]


# ---- forms of the directors and the auditor ---------------------------------------------------------------------------------------------------------------
def _board_then(f: File) -> tuple[date, list[dict]]:
    on = f.boards()[0]["on"] if f.boards() else min(f.begin, f.today)
    return on, f.board(on)


def mbp1(f: File) -> list[E]:
    """Notice of interest of each Director, for the first Board meeting of the year."""
    on, who = _board_then(f)
    s, es = f.at(on), []
    for d in who:
        x = f.people[d["who"]]
        rows = [[str(i), y["firm"], y["nature"], y["holding"] or "-", dmy(y["on"])] for i, y in enumerate([y for y in s.interests if y["director"] == d["who"]], 1)]
        es += [*([BR] if es else []), c("FORM MBP - 1", after=0), c("Notice of interest by director", after=0), c("[Pursuant to section 184 (1) and rule 9(1)]".replace("[", "(").replace("]", ")"), 10, False), p(f"To\nThe Board of Directors\n{f.name}"), p("Dear Sir(s)"),
               p(f"I, {x['name']}, son/daughter/spouse of {x['father'] or '[name of the father, mother or spouse of ' + x['name'] + ']'}, resident of {x['address'] or '[address of ' + x['name'] + ']'}, being a director in the company hereby give notice of my interest or concern in the following company or companies, bodies corporate, firms or other association of individuals:"),
               t([["Sl. No.", "Names of the Companies/ bodies corporate/ firms/ association of individuals", "Nature of interest or concern / Change in interest or concern", "Shareholding", "Date on which interest or concern arose / changed"]] + (rows or [["1", "Nil", "-", "-", "-"]]), [1.4, 5.2, 4, 2.7, 2.7]), sign(f.signer(d["who"], on), ["Date:", "Place:"])]
    return es or [p("[the Directors]")]


def dir8(f: File) -> list[E]:
    """Declaration of each Director that they are not disqualified."""
    on, who = _board_then(f)
    s, es = f.at(on), []
    for d in who:
        x = f.people[d["who"]]
        since = next((y["from"] for y in s.directors if y["who"] == d["who"]), None)
        es += [*([BR] if es else []), c("FORM DIR-8", after=0), c("Intimation by Director", after=0), c("(Pursuant to Section 164(2) and rule 14(1) of Companies (Appointment and Qualification of Directors) Rules, 2014)", 10, False),
               t([["Registration No. of Company", f.cin or "[CIN]"], ["Nominal Capital", rs(sum((v["shares"] * v["face"] for v in s.classes.values()), D(0)))], ["Paid-up Capital", rs(s.paid_up())], ["Name of Company", f.name], ["Address of its Registered Office", f.office(on) or "[registered office]"]], [6, 10], head=False), p(f"To\nThe Board of Directors of {f.name}"),
               p(f"I, {x['name']}, son/daughter/wife of {x['father'] or '[name of the father, mother or spouse of ' + x['name'] + ']'}, resident of {x['address'] or '[address of ' + x['name'] + ']'}, {d['post'].lower()} in the company hereby give notice that I am/was a director in the following companies during the last three years:"),
               t([["Name of the Company", "Date of Appointment", "Date of Cessation"], [f.name, dmy(since), "-"], ["\n", "", ""], ["\n", "", ""]], [8.4, 3.8, 3.8]), p("I further confirm that I have not incurred disqualification under section 164(2) of the Companies Act, 2013 in any of the above companies, in the previous financial year, and that I, at present, stand free from any disqualification from being a director."), sign(f.signer(d["who"], on), ["Date:", "Place:"])]
    return es or [p("[the Directors]")]


def auditor_papers(f: File) -> list[E]:
    """Consent and certificate to the company, and the letter of the company after the AGM."""
    a, agm = f.answers, f.agm
    name, frn, until = a.get("aud_name") or "[name of the Auditors]", a.get("aud_frn") or "[number]", a.get("aud_until") or "[AGM until which they hold office]"
    when = f"{day(agm['on'])}" if agm else "[date of the AGM]"
    return [c("CONSENT AND CERTIFICATE OF THE AUDITORS"), c("Sections 139 and 141 of the Companies Act, 2013 and rule 4 of the Companies (Audit and Auditors) Rules, 2014", 10, False), p(f"To\nThe Board of Directors\n{f.name}"),
            p(f"We, {name}, Chartered Accountants (Firm Registration No. {frn}), consent to act as Statutory Auditors of {f.name}, if appointed at the {nth(f.agm_no)} Annual General Meeting, to hold office till the conclusion of {until}."), p("We certify that:"),
            *(p(x, .8) for x in ("(a)  the firm is eligible for appointment and is not disqualified for appointment under the Act, the Chartered Accountants Act, 1949 and the rules or regulations made thereunder;", "(b)  the proposed appointment is as per the term provided under the Act;", "(c)  the proposed appointment is within the limits laid down by or under the authority of the Act; and", "(d)  the list of proceedings against the firm or any partner of the firm pending with respect to professional matters of conduct, as disclosed here, is true and correct: ______________________ (write None, or the list).")),
            sign([f"For {name}", "Chartered Accountants", "Partner", "Membership No.:"], ["Date:", "Place:"]), BR, *letterhead(f, agm["on"] if agm else f.today), p(f"To\n{name}\nChartered Accountants"), c("INTIMATION OF APPOINTMENT"),
            p(f"We are glad to inform you that at the {nth(f.agm_no)} Annual General Meeting of the Company held on {when}, the members appointed you as Statutory Auditors of the Company under section 139 of the Companies Act, 2013, to hold office till the conclusion of {until}. Form ADT-1 will be filed with the Registrar of Companies within 15 days of the meeting."), p(_for(f), after=0), sign(f.signer(a.get("sign1"), agm["on"] if agm else f.today), ["Date:", "Place:"])]


# ---- checks and dates -------------------------------------------------------------------------------------------------------------------------------------------
def checks(f: File, m: dict) -> list[dict]:
    """What the Secretarial Standards and the Act ask of a meeting. ok None: to be looked at later."""
    out, on = [], m["on"]
    add = lambda ok, text: out.append({"ok": ok, "text": text})
    sent = m["notice_on"]
    gap = (on - sent).days if sent else None
    if m["type"] == "Board":
        if gap is None:
            add(False, "Type the date the notice was sent. 7 days are needed")
        elif gap >= 7:
            add(True, f"Notice sent {gap} days before. 7 are needed")
        elif gap < 0:
            add(False, "The notice is dated after the meeting")
        else:
            add(bool(m["shorter"]), f"Notice sent {gap} days before. 7 are needed, " + ("so it is marked as shorter notice for urgent business" if m["shorter"] else "or mark it as shorter notice for urgent business"))
        came, all_ = [x for x in m["present"] if x["how"] != "absent"], f.room(m)
        need = max(2, -(-len(all_) // 3))
        free = [x for x in came if not any(x["who"] in i["interested"] for i in m["items"])]
        if on <= f.today or m["held"]:
            add(len(came) >= need, f"Quorum: {len(came)} of {len(all_)} Directors present, {need} needed")
            if len(came) >= need > len(free) and any(i["interested"] for i in m["items"]):
                add(False, "An interested Director can take part in a private company only after telling the interest. Without them the quorum is short, so see that the minutes say so")
            if {d["who"] for d in all_} != {x["who"] for x in m["present"]}:
                add(False, "The list of Directors is not the same as in the company record on this day")
        else:
            add(None, f"Quorum: {need} Directors will be needed")
        for i in range(len(m["items"])):
            if m["items"][i]["key"] == "related" and not m["items"][i]["interested"]:
                add(False, "Choose the Director who is interested in the related party contract")
    else:
        clear = gap - 1 if gap is not None else None
        if m["type"] == "AGM":
            add(on <= f.last_agm_day, f"Held by {day(f.last_agm_day)}, the last day" if on <= f.last_agm_day else f"Held after {day(f.last_agm_day)}, the last day. The papers and forms give the true date, and the forms ask for the reason")
        if clear is None:
            add(False, "Type the date the notice was sent. 21 clear days are needed")
        elif clear >= 21:
            add(True, f"{clear} clear days of notice. 21 are needed, and 2 more when it goes by post or courier")
        else:
            add(bool(m["shorter"]) and gap >= 0, f"{max(clear, 0)} clear days of notice. 21 are needed, " + ("so every member's consent to shorter notice is kept. 95% must agree" if m["shorter"] else "or mark it as shorter notice and take the consent of 95% of the members"))
        body = [x for x in m["present"] if x["how"] not in ("absent", "proxy")]
        if on <= f.today or m["held"]:
            add(len(body) >= 2, f"Quorum: {len(body)} members present in person, 2 needed")
            if {x["who"] for x in m["present"]} != set(members(f, on)):
                add(False, "The list of members is not the same as in the register on this day")
            lack = [told(f, m, x)["title"] for x in m["items"] if not x["by"] or not x["second"]]
            if lack:
                add(False, f"Choose who proposed and seconded: {joined(lack)}")
            if any(x["by"] and x["by"] == x["second"] for x in m["items"]):
                add(False, "The same member can't propose and second a resolution")
        else:
            add(None, "Quorum: 2 members in person will be needed")
        b = f.accounts
        if m["type"] == "AGM" and b and sent and sent < b["on"]:
            add(False, f"The notice is dated before the Board meeting of {day(b['on'])} that approves it")
        if m["type"] == "AGM" and not b:
            add(False, "The Board meeting that approves the accounts is not here yet")
        if any(x["kind"] == "special" for x in m["items"]):
            add(False, "A special resolution: file MGT-14 within 30 days")
    if on > f.today:
        add(None, "The meeting is still to come. Record it as held after that day")
    return out


def by_days(m: dict) -> list[dict]:
    """The dates after a meeting."""
    on = m["on"]
    if m["type"] == "Board":
        return [{"text": "Draft minutes sent to the Directors", "by": on + timedelta(days=15)}, {"text": "Entered in the minutes book", "by": on + timedelta(days=30)}]
    return [{"text": "Minutes entered and signed", "by": on + timedelta(days=30)}]


def year_checks(f: File) -> list[dict]:
    """The Board meetings of the year, and figures that decide which rules apply."""
    out, bs = [], f.boards()
    add = lambda ok, text: out.append({"ok": ok, "text": text})
    days = [m["on"] for m in bs]
    if f.small:
        a, b = [d for d in days if d <= date(f.year, 9, 30)], [d for d in days if d > date(f.year, 9, 30)]
        fine = bool(a and b) and any((y - x).days >= 90 for x in a for y in b)
        part = f.begin > date(f.year, 9, 30)
        add(fine or part and bool(b), f"{len(days)} Board {'meeting' if len(days) == 1 else 'meetings'} held. A small company needs one in each half of the year, 90 days apart")
    else:
        gaps = [(y - x).days for x, y in pairwise(days)]
        add(len(days) >= 4 and max(gaps, default=0) <= 120, f"{len(days)} Board {'meeting' if len(days) == 1 else 'meetings'} held" + (f", the longest gap {max(gaps)} days" if gaps else "") + ". 4 are needed, with no gap over 120 days")
    s, paid = sums(f.fig["cur"]) if f.fig else None, f.at(min(f.end, f.today)).paid_up()
    turnover = s["revenue"] if s else D(0)
    last = sums(f.fig["pri"])["revenue"] if f.fig else D(0)
    if f.small and (paid > D(10**8) or last > D(10**9)):
        add(False, "Marked as a small company, but the capital is over Rs. 10 crore or the turnover over Rs. 100 crore. Check it in the company record")
    if paid >= D(10**8) or turnover >= D(50 * 10**7):
        add(False, "Capital of Rs. 10 crore or turnover of Rs. 50 crore: MGT-7 needs the certificate MGT-8 of a company secretary in practice")
    if s and f.num("dividend") and f.dividend_total() > s["pat"]:
        add(False, f"The dividend of {rs(f.dividend_total())} is more than the profit of the year")
    if s and f.answers.get("subs") not in (None, "", "no"):
        add(False, "There is a subsidiary, associate or joint venture: AOC-1 and consolidated accounts may be needed. The app does not make them")
    if f.answers.get("csr") not in (None, "", "no"):
        add(False, "CSR applies: its annual report and CSR-2 are needed. The app does not make them")
    if f.answers.get("rpt") == "no" and contracts(f):
        add(False, "You answered that there were no related party contracts, but the company record has some in this year")
    if f.answers.get("s186") == "no" and loans(f):
        add(False, "You answered that no loans or investments were made, but the company record has some in this year")
    if f.fig and f.fig.get("source") == "draft":
        add(False, "The figures came from financial statements that were not final. Take them again once they are")
    return out


# ---- what the forms ask for ------------------------------------------------------------------------------------------------------------------------------------------
def aoc4_fields(f: File) -> list[dict]:
    a, s, b, agm = f.answers, sums(f.fig["cur"]) if f.fig else None, sums(f.fig["pri"]) if f.fig else None, f.agm
    then = f.at(min(report_day(f), f.today))
    au = then.auditors[-1] if then.auditors else None
    out: list[dict] = []

    def add(part: str, label: str, v, src: str) -> None:
        out.append({"part": part, "label": label, "value": "" if v is None else str(v), "from": src})

    R, T, M, A = "Company record", "This page", "Meetings", "Accounts"
    add("The company", "CIN", f.cin, R)
    add("The company", "Name", f.name, R)
    add("The company", "Registered office", f.office(f.today), R)
    add("The company", "Email", f.email, R)
    add("The year", "Financial year from", f"{f.begin:%d/%m/%Y}", T)
    add("The year", "Financial year to", f"{f.end:%d/%m/%Y}", T)
    add("The year", "Board meeting that approved the accounts", f"{f.accounts['on']:%d/%m/%Y}" if f.accounts else "", M)
    add("The year", "Board meeting that approved the Board's Report", f"{f.accounts['on']:%d/%m/%Y}" if f.accounts else "", M)
    add("The year", "Date the Auditors signed their report", "", "Auditors' report")
    for i in ("sign1", "sign2"):
        if a.get(i) in f.people:
            add("The year", "Signed by", ", ".join(x for x in (f.who(a[i]), f.people[a[i]]["din"]) if x), T)
    add("The AGM", "Was the AGM held", "Yes" if agm and agm["held"] else "No", M)
    add("The AGM", "Date of the AGM", f"{agm['on']:%d/%m/%Y}" if agm and agm["held"] else "", M)
    add("The AGM", "Last day for the AGM", f"{f.last_agm_day:%d/%m/%Y}", T)
    add("The company", "Is there a subsidiary, associate or joint venture", {None: "", "no": "No"}.get(a.get("subs"), "Yes"), T)
    add("Auditors", "Name", au["name"] if au else "", R)
    add("Auditors", "Firm registration number", au["frn"] if au else "", R)
    add("Auditors", "Qualification, reservation or adverse remark", {None: "", "no": "No"}.get(a.get("remark"), a.get("remark")), T)
    add("Auditors", "Fraud reported", {None: "", "no": "No"}.get(a.get("fraud"), a.get("fraud")), T)
    now = f.at(min(f.end, f.today))
    add("Figures", "Paid-up capital", inr(now.paid_up()), R)
    for x in (f.fig or {}).get("lines") or []:
        add(x["of"], x["label"], f"{paise(x['cur'])}   (previous year {paise(x['pri'])})", A)
    if s and not f.fig.get("lines"):
        for label, k in (("Revenue from operations", "revenue"), ("Other income", "other_income"), ("Total income", "income"), ("Depreciation", "depreciation"), ("Finance costs", "finance"), ("Profit before tax", "pbt"), ("Current tax", "current_tax"), ("Deferred tax", "deferred_tax"), ("Profit after tax", "pat"), ("Reserves and surplus", "reserves")):
            add("Figures", label, f"{paise(s[k])}   (previous year {paise(b[k])})", A)
    E_ = "Extract of Board's Report"
    yn = lambda k: {None: "", "no": "No"}.get(a.get(k), a.get(k))
    add(E_, "Web address of the annual return", {None: "", "no": "None"}.get(a.get("site"), a.get("site")), T)
    add(E_, "Number of Board meetings", len(f.boards()), M)
    add(E_, "Amount moved to reserves", a.get("reserve"), T)
    add(E_, "Dividend recommended", inr(f.dividend_total()) if f.dividend_total() is not None else "", T)
    for k, label in (("material", "Material changes after the year"), ("orders", "Orders of regulators, courts or tribunals"), ("new_business", "Change in the nature of business"), ("deposits", "Deposits"), ("csr", "CSR"), ("ibc", "Cases under the Insolvency and Bankruptcy Code"), ("ots", "One time settlement")):
        if f.full or BY[k].short:
            add(E_, label, yn(k), T)
    add(E_, "Related party contracts at arm's length, number", sum(x["arms_length"] for x in contracts(f)), R)
    add(E_, "Related party contracts not at arm's length, number", sum(not x["arms_length"] for x in contracts(f)), R)
    add(E_, "Changes of directors in the year", "; ".join(moved(f)) or "None", R)
    for k, label in (("posh_in", "Sexual harassment complaints received"), ("posh_out", "Complaints disposed of"), ("posh_left", "Complaints pending over 90 days"), ("maternity", "Maternity benefit followed"), ("emp_f", "Female employees"), ("emp_m", "Male employees"), ("emp_t", "Transgender employees")):
        add(E_, label, (a.get(k) or "").capitalize(), T)
    return sorted(out, key=lambda x: ["The company", "The year", "The AGM", "Auditors", "Figures", "Balance sheet", "Profit and loss", E_].index(x["part"]))


def mgt7_fields(f: File) -> list[dict]:
    a, agm = f.answers, f.agm
    s, now, was = sums(f.fig["cur"]) if f.fig else None, f.at(min(f.end, f.today)), f.at(max(f.begin - timedelta(days=1), f.inc))
    out: list[dict] = []
    R, T, M, A = "Company record", "This page", "Meetings", "Accounts"

    def add(part: str, label: str, v, src: str) -> None:
        out.append({"part": part, "label": label, "value": "" if v is None else str(v), "from": src})

    add("The company", "CIN", f.cin, R)
    add("The company", "Name", f.name, R)
    add("The company", "Registered office", f.office(f.end), R)
    add("The company", "Email", f.email, R)
    add("The company", "Date of incorporation", f"{f.inc:%d/%m/%Y}", R)
    add("The company", "Financial year", f"{f.begin:%d/%m/%Y} to {f.end:%d/%m/%Y}", T)
    add("The AGM", "Was the AGM held", "Yes" if agm and agm["held"] else "No", M)
    add("The AGM", "Date of the AGM", f"{agm['on']:%d/%m/%Y}" if agm and agm["held"] else "", M)
    add("The AGM", "Last day for the AGM", f"{f.last_agm_day:%d/%m/%Y}", T)
    add("Business", "Main activities and share of turnover", a.get("turnover"), T)
    add("Business", "Subsidiary, associate or joint venture", {None: "", "no": "None"}.get(a.get("subs"), a.get("subs")), T)
    for k, v in now.classes.items():
        add("Share capital", f"{k}, authorised", f"{inr(v['shares'])} shares of {inr(v['face'])}, {inr(v['shares'] * v['face'])}", R)
        add("Share capital", f"{k}, issued and paid up", f"{inr(now.issued(k))} shares, {inr(sum(((x.b - x.a + 1) * x.paid for x in now.lots if x.cls == k), D(0)))}", R)
        add("Share capital", f"{k}, in paper and in demat", f"{inr(sum(x.b - x.a + 1 for x in now.lots if x.cls == k and x.cert))} and {inr(sum(x.b - x.a + 1 for x in now.lots if x.cls == k and not x.cert))}", R)
    year = lambda how: sum(x.shares for x in now.rows if x.how == how and f.begin <= x.on <= f.end)  # noqa: E731
    for how, name in (("Forfeited", "Shares forfeited in the year"), ("Re-issue of forfeited shares", "Forfeited shares re-issued in the year")):
        if year(how):
            add("Share capital", name, inr(year(how)), R)
    add("Share capital", "Transfers of shares in the year", len(transfers(f)) or "None", R)
    add("Share capital", "Debentures and other securities", "", "The accounts")
    add("Money", "Turnover", paise(s["revenue"]) if s else "", A)
    add("Money", "Net worth", paise(s["reserves"] + now.paid_up()) if s else "", A)
    add("Money", "Loans with a charge, still open", inr(sum((x["now"] for x in now.charges.values() if not x["ended"]), D(0))), R)
    bodies = {x.who for x in now.lots if f.people[x.who]["kind"] == "body"}
    hold = {x.who for x in now.lots}
    on_board = {d["who"] for d in now.sitting()}
    part = lambda ids: f"{len(ids)}, holding {inr(sum(now.held(i) for i in ids))} shares"
    add("Shareholders", "Persons", part(hold - bodies), R)
    add("Shareholders", "Companies and other bodies", part(bodies), R)
    add("Shareholders", "Members at the beginning of the year", len({x.who for x in was.lots}), R)
    add("Shareholders", "Members at the end of the year", len(hold), R)
    add("Directors", "Directors at the beginning of the year", len([d for d in was.sitting() if "director" in d["post"].lower()]), R)
    add("Directors", "Directors at the end of the year", len([d for d in now.sitting() if "director" in d["post"].lower()]), R)
    add("Directors", "Shares held by directors", inr(sum(now.held(i) for i in on_board)), R)
    for d in now.sitting():
        add("Directors", f"{f.who(d['who'])}, {d['post']}", f"DIN or PAN {f.people[d['who']]['din'] or ''}, {inr(now.held(d['who']))} shares", R)
    add("Directors", "Joined or left in the year", "; ".join(moved(f)) or "None", R)
    gm = [m for m in f.meetings if m["type"] != "Board" and m["held"] and f.begin <= m["on"] <= f.end]
    for m in gm:
        own = members(f, m["on"])
        came = [x for x in m["present"] if x["how"] != "absent" and x["who"] in own]
        add("Meetings", f"{m['type']} of {m['on']:%d/%m/%Y}", f"{len(own)} members, {len(came)} attended, {sum(own[x['who']] for x in came) * 100 / sum(own.values()) if own else 0:.2f}% of the shares" if m["present"] else f"{len(own)} members", M)
    for m in f.boards():
        add("Meetings", f"Board meeting of {m['on']:%d/%m/%Y}", f"{len(m['present']) or len(f.board(m['on']))} Directors, {sum(x['how'] != 'absent' for x in m['present'])} attended" if m["present"] else f"{len(f.board(m['on']))} Directors", M)
    for i, hd, at in attendance(f):
        add("Meetings", f"Attendance of {f.who(i)}", f"{at} of {hd}, {at * 100 / hd:.2f}%", M)
    add("Pay", "Pay of directors and key managers", a.get("pay"), T)
    for k, label in (("emp_f", "Female employees"), ("emp_m", "Male employees"), ("emp_t", "Transgender employees")):
        add("Pay", label, a.get(k), T)
    add("Law", "Penalties or compounding in the year", "", "Your file")
    return out


def transfers(f: File) -> list[list]:
    s = f.at(min(f.end, f.today))
    return [[dmy(x.on), x.how, x.cls, f.who(x.other), f.who(x.who), x.shares, inr(x.amount) if x.amount is not None else ""] for x in s.rows if x.got and x.other is not None and f.begin <= x.on <= f.end]


def lists(f: File) -> list[E]:
    """Shareholders, directors and transfers, kept with the annual return."""
    on = min(f.end, f.today)
    s = f.at(on)
    rows = [["Folio", "Name and address", "Class", "Shares", "%"]]
    total = sum(x.b - x.a + 1 for x in s.lots)
    for (who, cls), n in sorted(s.holders().items(), key=lambda x: (int(f.people[x[0][0]]["folio"]) if (f.people[x[0][0]]["folio"] or "").isdigit() else 10**9, x[0][1])):
        rows.append([f.people[who]["folio"] or "", "\n".join(x for x in (f.who(who), f.people[who]["address"]) if x), cls, inr(n), f"{n * 100 / total:.2f}"])
    rows.append(["", "Total", "", inr(total), "100.00" if total else "0.00"])
    es = [*letterhead(f, on), c(f"LIST OF SHAREHOLDERS AS ON {day(on).upper()}"), t(rows, [1.5, 7.5, 2.4, 2.6, 2], right=(3, 4), strong=(len(rows) - 1,)),
          c(f"LIST OF DIRECTORS AND KEY MANAGERIAL PERSONNEL AS ON {day(on).upper()}"), t([["Name", "DIN", "Post", "From", "Shares held"]] + [[f.who(d["who"]), f.people[d["who"]]["din"], d["post"], dmy(d["from"]), inr(s.held(d["who"]))] for d in s.sitting()], [5, 2.6, 3.6, 2.5, 2.3], right=(4,)), c("TRANSFERS OF SHARES DURING THE YEAR")]
    ts = transfers(f)
    es.append(t([["Date", "From", "To", "Class", "Shares", "Amount in Rs."]] + [[x[0], x[3], x[4], x[2], inr(x[5]), x[6]] for x in ts], [2.4, 4, 4, 1.8, 1.8, 2], right=(4, 5)) if ts else p("There was no transfer of shares during the year."))
    return [*es, p(_for(f), after=0), sign(f.signer(f.answers.get("sign1"), on), ["Date:", "Place:"])]


# ---- the whole set --------------------------------------------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Paper:
    key: str
    name: str
    group: str
    make: Callable[[], list[E]]
    own: bool = True  # may take the firm's own format; a form of the rules does not
    later: str = ""  # why it can wait


def papers_of(f: File, m: dict) -> list[Paper]:
    """The papers of one meeting."""
    board, k = m["type"] == "Board", f"m{m['id']}"
    what = f"Board meeting {dmy(m['on'])}" if board else f"{m['type']} {dmy(m['on'])}"
    wait = "" if m["held"] else "After the meeting is held"
    if board:
        return [Paper(f"{k}-notice", "Notice with agenda and notes", what, lambda: board_notice(f, m)), Paper(f"{k}-attendance", "Attendance sheet", what, lambda: sheet(f, m), False), Paper(f"{k}-minutes", "Full minutes", what, lambda: minutes(f, m), later=wait)]
    return [Paper(f"{k}-notice", "Notice" + (" with explanatory statement" if m["type"] == "EGM" or any(x["key"] not in ("adopt", "dividend", "auditor") for x in m["items"]) else ""), what, lambda: general_notice(f, m)), Paper(f"{k}-proxy", "Attendance slip and proxy form MGT-11", what, lambda: proxy(f, m), False),
            *([Paper(f"{k}-shorter", "Consent to shorter notice, one for each member", what, lambda: shorter(f, m), False)] if m["shorter"] else []), Paper(f"{k}-attendance", "Attendance sheet", what, lambda: sheet(f, m), False), Paper(f"{k}-minutes", "Full minutes", what, lambda: minutes(f, m), later=wait)]


def of_year(f: File, m: dict) -> bool:
    return m["fy"] == f.fy if m["fy"] else f.begin <= m["on"] <= f.end


def papers(f: File) -> list[Paper]:
    year = "The year"
    out = [Paper("report", "Board's Report" + (" with AOC-2" if f.yes("rpt") and contracts(f) else ""), year, lambda: report(f)), Paper("lists", "Lists of shareholders, directors and transfers", year, lambda: lists(f)),
           Paper("mbp1", "Form MBP-1 of each Director", year, lambda: mbp1(f), False), Paper("dir8", "Form DIR-8 of each Director", year, lambda: dir8(f), False)]
    if f.answers.get("aud_ends") == "yes":
        out.append(Paper("auditor", "Auditors' consent and certificate, and the letter of appointment", year, lambda: auditor_papers(f), False))
    for m in sorted((m for m in f.meetings if m["id"] and (of_year(f, m) or m["type"] == "Board" and f.begin <= m["on"] <= f.end)), key=lambda m: m["on"]):
        out += papers_of(f, m)
    return out
