"""Private placement of shares: what is typed, the order of the steps, the checks, the words for its three meetings, and the papers.

Read on 2 January 2027: sections 42 and 62(1)(c) of the Companies Act, 2013, rule 14 of the Prospectus and Allotment Rules, rules 9 and 13 of the Share Capital Rules, and Forms PAS-3, PAS-4 and PAS-5. What isn't known stays as a [mark]."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP
from typing import Annotated, Literal

from pydantic import Field, field_validator

from app.roc.deals import Deal
from app.roc.due import fy, fy_of
from app.roc.paper import BR, E, c, h, p, sign, t
from app.roc.record import D, Money, Pid, State, Text, Typed, dmy, inr, said, spans
from app.roc.yearly import File, Item, Long, Paper, _for, clock, day, joined, letterhead, rs

KEPT = {"value": "Report of the registered valuer", "apply": "Signed applications, Part B of Form PAS-4", "bank": "Statement of the separate bank account", "mgt14": "Form MGT-14 as filed, with its challan", "pas3": "Form PAS-3 as filed, with its challan", "other": "Other papers"}
ASIDE = ("place_value", "place_bank", "place_money")  # items that only go along with another one
WORD = "the private placement"
LETTER, ALLOT, BACK, PAS3, MOST = 30, 60, 15, 15, 200  # days, days, days, days, persons
STAMP, INTEREST = D("0.00005"), D("0.12")
FORM165 = D(1000000)
PART_NAMES = {"board": "the Board", "general": "the members", "allot": "the Board, on the allotment"}


class Line(Typed):
    who: Pid
    shares: Annotated[int, Field(gt=0, le=10**11)] | None = None
    abroad: bool = False  # lives outside India
    border: bool = False  # of a country that shares a land border with India


class Offer(Typed):
    """What is typed of the offer. Nothing is needed to save it; the checks tell what is missing."""
    cls: Text = ""
    paid_in: Literal["money", "asset", "loan"] = "money"
    given: Annotated[Text, Field(max_length=300)] = ""  # what the company gets, when it is not money
    to: Literal["new", "members"] = "new"
    lines: list[Line] = Field(default=[], max_length=200)
    price: Money | None = None  # each
    article: Annotated[Text, Field(max_length=100)] = ""
    opens: date | None = None
    closes: date | None = None
    objects: Long = ""
    bank: Annotated[Text, Field(max_length=300)] = ""  # the separate account
    by: Pid | None = None  # signs the letters and the forms
    promoters: list[Pid] = Field(default=[], max_length=50)
    link: Annotated[Text, Field(max_length=300)] = ""  # what the persons have to do with the Directors
    demat: bool = False
    valuer: Annotated[Text, Field(max_length=200)] = ""
    valuer_no: Annotated[Text, Field(max_length=60)] = ""
    valuer_address: Annotated[Text, Field(max_length=300)] = ""
    value: Money | None = None  # each
    value_on: date | None = None
    report_on: date | None = None
    method: Annotated[Text, Field(max_length=100)] = ""
    rate: Annotated[D, Field(ge=0, le=100, max_digits=7, decimal_places=4)] | None = None  # of preference shares
    cumulative: bool = True
    participating: bool = False
    convertible: bool = False
    redeem_on: date | None = None
    redeem_how: Annotated[Text, Field(max_length=300)] = ""  # at what price, and from what
    convert: Annotated[Text, Field(max_length=500)] = ""  # the terms of conversion, and the part of the equity after it

    @field_validator("article")
    @classmethod
    def _article(cls, v: str) -> str:
        return Deal(article=v).article


Num = Annotated[D, Field(max_digits=17, decimal_places=2)]


class Year(Typed):
    """One of the last three years, for the offer letter."""
    fy: str = Field(pattern=r"^20\d\d-\d\d$")
    pbt: Num | None = None
    pat: Num | None = None
    dividend: Num | None = None
    interest: Num | None = None
    capital: Num | None = None
    reserves: Num | None = None
    borrowings: Num | None = None
    others: Num | None = None  # trade payables and others
    fixed: Num | None = None
    stock: Num | None = None
    receivables: Num | None = None  # and other assets
    cash: Num | None = None


# answers that only the offer letter asks: key: (what is asked, a hint)
ASKS = {
    "business": ("Business of the Company, and its branches or units", "making and packing of food products, one unit in Bengaluru"),
    "management": ("Experience of the Directors", "Asha Rao, 12 years in the food business"),
    "risks": ("Risk factors, as the management sees them", "prices of raw material may rise"),
    "defaults": ("Default in statutory dues, debentures, deposits, or loans of banks", "None, or the amount, how long, and where it stands"),
    "filings": ("Default in annual filing under the Companies Act", "None, or which"),
    "subscribes": ("Promoters, Directors or key managers who subscribe, or contribute", "None, or who and how much"),
    "interest": ("Interest of Directors, promoters or key managers in the offer", "None, or which"),
    "legal": ("Legal action by a Ministry or authority against a promoter, last 3 years", "None, or which"),
    "pay": ("Pay of Directors, this year and the last 3 years", "₹21,60,000 in 2025-26, ₹18,00,000 in 2024-25"),
    "related": ("Related party transactions, last 3 years", "None, or with whom and how much"),
    "remarks": ("Remarks of the Auditors, last 5 years", "None, or which, and what was done"),
    "inquiries": ("Inquiries, inspections, prosecutions or fines under company law, last 3 years", "None, or which"),
    "frauds": ("Material frauds against the Company, last 3 years", "None, or which, and what was done"),
    "orders": ("Orders of courts, tribunals or regulators that affect the Company", "None, or which"),
    "policies": ("Change in accounting policies, last 3 years", "None, or which, and the effect"),
    "security": ("Assets charged as security for this issue", "None, or which"),
    "control": ("Change in control after the issue", "None, or what changes"),
}


class Letter(Typed):
    """The rest of Form PAS-4."""
    answers: dict[str, Annotated[str, Field(max_length=2000)]] = {}
    phone: Annotated[Text, Field(max_length=60)] = ""
    website: Annotated[Text, Field(max_length=200)] = ""
    years: list[Year] = Field(default=[], max_length=3)

    @field_validator("answers")
    @classmethod
    def _known(cls, v: dict) -> dict:
        return {k: x.strip() for k, x in v.items() if k in ASKS and x.strip()}


class Sent(Typed):
    who: Pid
    on: date
    how: Literal["Email", "By hand", "Post or courier"] = "Email"


class Receipt(Typed):
    who: Pid
    on: date
    amount: Annotated[Money, Field(gt=0)]
    own: bool = True  # came from the bank account of that person
    signed: bool = True  # Part B is signed
    ref: Annotated[Text, Field(max_length=60)] = ""


class Return_(Typed):
    who: Pid
    on: date
    ref: Annotated[Text, Field(max_length=60)] = ""


def _years_on(on: date, n: int) -> date:
    return date(on.year + n, 3, 1) if (on.month, on.day) == (2, 29) else on.replace(year=on.year + n)


@dataclass
class Case:
    id: int
    x: Offer
    f: File
    before: State
    board: dict | None = None
    general: dict | None = None
    allot: dict | None = None
    marks: dict[str, dict] = field(default_factory=dict)  # board, general, allot: {result, event}
    filed: dict[str, dict] = field(default_factory=dict)  # general: MGT-14; allot: PAS-3; certs: the certificates
    letter: Letter = field(default_factory=Letter)
    sent: list[Sent] = field(default_factory=list)
    money: list[Receipt] = field(default_factory=list)
    back: list[Return_] = field(default_factory=list)
    gone: dict | None = None  # the offer was withdrawn: {on, why}
    rows: list[dict] = field(default_factory=list)  # {to, folio, shares, nos, cert} of the allotment
    past: list[dict] = field(default_factory=list)  # allotments before this one: {on, how, cls, shares, face, price, for}
    bad: str | None = None  # why the shares can't be allotted
    mates: int = 0  # persons who got a letter for the same kind of share this year, from other offers
    busy: str | None = None  # another offer that is still open
    book: dict | None = None  # {fy, each}: book value of a share
    key = "place"
    keys = ("place", "place_allot")
    main = "board"
    asks = "special"

    @property
    def pref(self) -> bool:
        return "pref" in self.x.cls.lower()

    @property
    def face(self) -> D | None:
        k = self.before.classes.get(self.x.cls)
        return D(str(k["face"])) if k else None

    @property
    def share(self) -> str:
        return f"{self.x.cls.lower() or '[class]'} share{'' if self.number == 1 else 's'}"

    @property
    def number(self) -> int:
        return sum(y.shares or 0 for y in self.x.lines)

    @property
    def total(self) -> D | None:
        return self.x.price * self.number if self.x.price is not None and self.number else None

    @property
    def premium(self) -> D | None:
        return self.x.price - self.face if self.x.price is not None and self.face is not None else None

    @property
    def begins(self) -> date | None:
        """The day the work turns on: the allotment, and until then its first meeting."""
        m = self.allot or self.general or self.board
        return m["on"] if m else None

    def done(self, part: str) -> str | None:
        return (self.marks.get(part) or {}).get("result")

    @property
    def title(self) -> str:
        return f"Issue of {self.x.cls.lower() or '[class]'} shares by private placement"

    @property
    def cash(self) -> bool:
        return self.x.paid_in == "money"

    def paid(self, who: int) -> D:
        return sum((y.amount for y in self.money if y.who == who), D(0))

    @property
    def alloc(self) -> dict[int, int]:
        """{who: shares} to allot: what each has paid for, never more than offered."""
        out = {}
        for y in self.x.lines:
            n = y.shares or 0
            if self.cash:
                n = int(self.paid(y.who) // self.x.price) if self.x.price else 0
            if n:
                out[y.who] = min(n, y.shares or 0)
        return out

    @property
    def first(self) -> date | None:
        return min((y.on for y in self.money), default=None)

    @property
    def allot_by(self) -> date | None:
        return self.first + timedelta(days=ALLOT) if self.first else None

    @property
    def back_by(self) -> date | None:
        return self.allot_by + timedelta(days=BACK) if self.allot_by else None

    @property
    def letters_by(self) -> date | None:
        """30 days from the day the Board recorded the names."""
        return self.board["on"] + timedelta(days=LETTER) if self.board else None

    @property
    def refunds(self) -> bool:
        """Money came, and no shares go out for it."""
        return bool(self.money) and (self.done("allot") == "lost" or bool(self.gone))

    def man(self, i: int, key: str, ask: str) -> str:
        return (self.f.people.get(i) or {}).get(key) or f"[{ask}]"


def lacks(k: Case, part: str = "board") -> list[str]:
    """Without these the meeting can't be recorded."""
    x = k.x
    need = [("the class of shares", x.cls), ("the persons", x.lines), ("the number of shares for each person", x.lines and all(y.shares for y in x.lines) or None), ("the price of each share", x.price), ("the article that allows it", x.article), ("what the money is for" if k.cash else "what the Company gets", x.objects if k.cash else x.given),
            ("the registered valuer", x.valuer), ("the value of each share", x.value), ("the day of the value", x.value_on), ("the date of the valuation report", x.report_on), ("who signs", x.by)]
    if k.pref:
        need += [("the rate of dividend", x.rate), ("the day of redemption", x.redeem_on)]
    if part == "allot" and k.cash:
        need.append(("the money received", k.money or None))
    return [text for text, v in need if v in (None, "", [])]


def bad(k: Case, on: date, part: str = "board") -> str | None:
    """Why it can't be entered for a meeting of this day."""
    x = k.x
    if part != "allot":
        if x.report_on and x.report_on > on:
            return f"The valuation report is of {dmy(x.report_on)}, after the meeting of {dmy(on)}"
        if x.value is not None and x.price is not None and x.price < x.value:
            return f"The price of {rs(x.price)} is lower than the value of {rs(x.value)} in the valuation report. Rule 13 does not allow that"
        if k.premium is not None and k.premium < 0:
            return "The price is lower than the face value. Shares can't be issued at a discount"
        if k.pref and x.redeem_on and x.redeem_on > _years_on(on, 20):
            return "Preference shares have to be redeemed within 20 years"
        return None
    for y in k.money:
        if y.on > on:
            return f"The money of {k.f.who(y.who)} came on {dmy(y.on)}, after the meeting of {dmy(on)}"
    for y in x.lines:
        got = k.paid(y.who)
        if k.cash and got and x.price and (got % x.price or got / x.price > (y.shares or 0)):
            return f"{k.f.who(y.who)} paid {rs(got)}. That is not the price of a whole number of the shares offered"
    return k.bad if k.alloc else "Nobody has paid for a share yet"


def _when(k: Case, part: str) -> str:
    m = getattr(k, part)
    return day(m["on"]) if m else "[date]"


def checks(k: Case) -> list[dict]:
    x, f, out, today = k.x, k.f, [], k.f.today
    add = lambda ok, text: out.append({"ok": ok, "text": text})
    over = k.done("allot")
    if miss := lacks(k):
        add(None, f"Still to type: {joined(miss)}")
    if x.price is not None and x.value is not None and not over:
        why = bad(k, k.board["on"] if k.board else today)
        add(not why, why or f"{rs(x.price)} is not lower than the value of {rs(x.value)}")
    elif not x.price:
        add(None, "The price can't be lower than the value in the report of a registered valuer")
    if x.lines and not over:
        n = len(x.lines) + k.mates
        add(n <= MOST, f"{n} person{'s' if n > 1 else ''} this year. The limit is {MOST} for each kind of share")
        own = {y.who for y in k.before.lots}
        m = len(own | {y.who for y in x.lines})
        add(m <= MOST, f"{m} shareholder{'s' if m > 1 else ''} after this. The limit is {MOST}")
        if x.to == "members" and (out_ := [f.who(y.who) for y in x.lines if y.who not in own]):
            add(False, f"{joined(out_)} {'holds' if len(out_) == 1 else 'hold'} no shares yet, so this is not an offer only to present shareholders")
    cl = k.before.classes.get(x.cls)
    if cl and k.number and not over:
        n = k.before.issued(x.cls) + k.number
        add(n <= cl["shares"], f"Authorised capital: {inr(n)} of {inr(cl['shares'])} {x.cls} shares used after this" + ("" if n <= cl["shares"] else ". Increase it first, under Resolutions"))
    if k.busy:
        add(False, f"Another offer is still open: {k.busy}. A new one can be made only after that is allotted or withdrawn")
    elif not over:
        add(True, "No earlier offer is still open")
    if f.small:
        add(True, "Small company, so paper certificates are allowed")
    else:
        add(x.demat or None, "Not a small company: the new shares have to be in demat, and the holdings of promoters, Directors and key managers before that (rule 9B)")
    for y in x.lines:
        who = f.people.get(y.who) or {}
        need = [name for key, name in (("pan", "PAN"), ("father", "father's name"), ("address", "address"), ("email", "email")) if not who.get(key) and not (key == "father" and who.get("kind") == "body")]
        if need:
            add(False, f"{f.who(y.who)}: add {joined(need)}")
        if y.border:
            add(False, f"{f.who(y.who)}: approval of the Government is needed before the offer letter goes, and is attached to it. The country shares a land border with India")
        if y.abroad:
            add(None, f"{f.who(y.who)} lives outside India. The Reserve Bank rules on price and sector apply" + (f", and Form FC-GPR is due by {day(k.allot['on'] + timedelta(days=30))}" if over == "passed" and k.allot else ", and Form FC-GPR is due 30 days after the allotment"))
    if not over and not x.to == "members":
        add(None, "Look at the articles: do they ask to offer new shares to the present shareholders first?")
    if x.redeem_on and k.pref:
        add(None, "The explanatory statement also gives the particulars of rule 9. Look that they are complete")
    if k.done("board") == "passed" and not k.sent and k.letters_by and not k.gone and k.done("general") != "lost":
        add(None if k.letters_by >= today else False, f"The offer letters have to go within {LETTER} days of recording the names, by {day(k.letters_by)}" + ("" if k.letters_by >= today else ". The Board has to record the names again"))
    if late := [f.who(y.who) for y in k.sent if k.letters_by and y.on > k.letters_by]:
        add(False, f"The letter of {joined(late)} went more than {LETTER} days after the names were recorded")
    for y in k.money:
        if not y.own:
            add(False, f"The money of {f.who(y.who)} has to come from that person's own bank account")
        if not y.signed:
            add(None, f"Part B of the offer letter is not signed by {f.who(y.who)} yet")
        if x.closes and y.on > x.closes:
            add(False, f"The money of {f.who(y.who)} came after the offer closed on {dmy(x.closes)}")
    if k.allot_by and not over and not k.gone:
        on = k.allot["on"] if k.allot else today
        add(on <= k.allot_by, f"{max(0, (on - k.first).days)} days since the first money. The limit is {ALLOT}" if on <= k.allot_by else f"More than {ALLOT} days have passed since the first money. It has to be paid back by {day(k.back_by)}, and after that with interest at 12% a year")
    if over == "passed" and not (k.filed.get("allot") or {}).get("done"):
        add(None, "Do not use the money until Form PAS-3 is filed")
    for part in k.filed.values():
        if not part["done"] and part["by"] < today:
            add(False, f"{part['form']} was due by {day(part['by'])}" + (". The penalty is ₹1,000 a day, for the company, its promoters and Directors" if part["form"] == "PAS-3" else ""))
    return out


def steps(k: Case, files: dict[str, list]) -> list[dict]:
    """In order: {text, note, by, done, tab}."""
    x, out, today = k.x, [], k.f.today
    add = lambda text, done, note="", by=None, tab="details": out.append({"text": text, "done": bool(done), "note": note, "by": by, "tab": tab, "late": bool(by and not done and by < today)})
    said_ = lambda part: (f"Meeting of {_when(k, part)}" + ("" if k.done(part) or not getattr(k, part)["held"] else ", held. Its decision is to be recorded")) if getattr(k, part) else ""
    value = ("the registered valuer", "the value of each share", "the day of the value", "the date of the valuation report")
    add("The offer, and the persons", not [y for y in lacks(k) if y not in value], f"{inr(k.number)} {k.share}" + (f" at {rs(x.price)}, for {rs(k.total)}" if k.total else "") if k.number else "")
    add("Report of the registered valuer", not [y for y in lacks(k) if y in value], f"{rs(x.value)} a share on {day(x.value_on)}" if x.value is not None and x.value_on else "The price can't be lower than this value")
    lost = k.done("board") == "lost"
    add("Not approved by the Board" if lost else "Approved by the Board" if k.done("board") else "Board meeting", k.done("board"), said_("board") or "Approves the offer, the persons, a separate bank account and the members’ meeting", None, "board")
    if lost:
        return out
    lost = k.done("general") == "lost"
    add("Not approved by the members" if lost else "Approved by the members" if k.done("general") else "Members’ meeting", k.done("general"), said_("general") or "Special resolution", None, "members")
    if lost:
        return out
    form = k.filed.get("general")
    add("File Form MGT-14", form and form["done"], f"SRN {form['done']['srn']}" if form and form["done"] else "Before any offer letter goes. Both resolutions are filed", form["by"] if form else None, "forms")
    if k.gone and not k.sent:
        add(f"Offer withdrawn on {day(date.fromisoformat(k.gone['on']))}", True, k.gone["why"], None, "offer")
        return out
    have = {y.who for y in k.sent}
    add("Offer letters sent, Form PAS-4", x.lines and all(y.who in have for y in x.lines), f"{len(have)} of {len(x.lines)} sent. Form PAS-5 is written by the app", k.letters_by if k.done("board") else None, "offer")
    if k.gone:
        add(f"Offer withdrawn on {day(date.fromisoformat(k.gone['on']))}", True, k.gone["why"], None, "offer")
    if k.cash and not (k.gone and not k.money):
        got = sum((y.amount for y in k.money), D(0))
        full = bool(k.alloc) and all(k.alloc.get(y.who) == y.shares for y in x.lines)
        add("Money in the separate bank account", full or k.done("allot") or k.money and (k.gone or k.allot), (f"{rs(got)} of {rs(k.total)} received" if k.total and got else "From the own account of each person, never in cash. It can't be used yet"), x.closes if not got else None, "money")
    if not k.gone:
        lost = k.done("allot") == "lost"
        add("Not allotted" if lost else "Shares allotted" if k.done("allot") else "Board meeting for the allotment", k.done("allot"), said_("allot") or (f"Within {ALLOT} days of the first money" if k.cash else "Within 12 months of the special resolution"), k.allot_by, "money")
    if k.refunds:
        paid = {y.who for y in k.back}
        add("Money paid back", all(y.who in paid for y in k.money), "To the same bank accounts. Late money carries interest at 12% a year", k.back_by, "money")
    if k.gone or k.done("allot") == "lost":
        return out
    form = k.filed.get("allot")
    add("File Form PAS-3", form and form["done"], f"SRN {form['done']['srn']}" if form and form["done"] else f"Within {PAS3} days of the allotment. After it is filed, the Company can use the money", form["by"] if form else None, "forms")
    if not x.demat:
        form = k.filed.get("certs")
        add("Share certificates given", form and form["done"], "With stamp duty" + (f" of {rs(stamp(k))}" if stamp(k) else ""), form["by"] if form else None, "forms")
    return out


def state(k: Case, files: dict[str, list]) -> dict:
    left = next((s for s in steps(k, files) if not s["done"]), None)
    if left is None:
        return {"text": "Not approved" if "lost" in (k.done("board"), k.done("general")) else "Money paid back" if k.refunds else "Withdrawn" if k.gone else "Not allotted" if k.done("allot") == "lost" else "Finished", "by": None, "late": False, "open": False}
    return {"text": left["text"], "by": left["by"], "late": left["late"], "open": True}


def stamp(k: Case) -> D | None:
    """0.005% of what the shares are issued for."""
    n = sum(k.alloc.values()) or k.number
    return (k.x.price * n * STAMP).quantize(D("0.01"), ROUND_HALF_UP) if k.x.price is not None and n else None


def interest(k: Case, who: int, on: date) -> D:
    """12% a year from the end of the 60th day, for money paid back after the 15 days that follow."""
    out = D(0)
    for y in k.money:
        late = (on - y.on).days - ALLOT
        if y.who == who and late > BACK:
            out += y.amount * INTEREST * late / 365
    return out.quantize(D("0.01"), ROUND_HALF_UP)


def agenda(k: Case, part: str) -> list[Item]:
    """What goes on the agenda of each of its meetings."""
    sit = {d["who"] for d in k.f.board(k.f.today)}
    own = [y.who for y in k.x.lines if y.who in sit]
    if part == "general":
        return [Item(key="place", work=k.id, kind="special")]
    if part == "allot":
        return [*([Item(key="place_money", work=k.id)] if k.cash else []), Item(key="place_allot", work=k.id, interested=own)]
    return [Item(key="place_value", work=k.id), Item(key="place", work=k.id, interested=own), *([Item(key="place_bank", work=k.id)] if k.cash else []), *([Item(key="place_call", work=k.id)] if k.general else [])]


def entry(k: Case) -> dict:
    """The allotment for the company record."""
    cost = {} if k.cash else {"noncash": k.x.given}
    told = {y["to"]: y for y in k.rows}
    return {"how": "private", "cls": k.x.cls, "price": str(k.x.price) if k.x.price is not None else None, "demat": k.x.demat, "lines": [{"to": i, "shares": n, **{w: told[i][w] for w in ("nos", "cert") if i in told and told[i].get(w)}, **cost} for i, n in k.alloc.items()]}


# ---- words for the meetings ---------------------------------------------------------------------------------------------------------------
def _law(k: Case) -> str:
    return f"sections 42, {'55 and ' if k.pref else 'and '}62(1)(c)".replace("42, and", "42 and") + " of the Companies Act, 2013, rule 14 of the Companies (Prospectus and Allotment of Securities) Rules, 2014, " + ("rules 9 and 13" if k.pref else "rule 13") + f" of the Companies (Share Capital and Debentures) Rules, 2014, and {k.x.article or '[article number] of the articles of association'} of the Company"


def _what(k: Case, n: int | None = None) -> str:
    """5,000 equity shares of Rs. 10 each at a price of ..."""
    n = k.number if n is None else n
    extra = f", including a premium of {rs(k.premium)} each" if k.premium else ""
    total = rs(k.x.price * n) if k.x.price is not None and n else "[amount]"
    return f"{inr(n) if n else '[number]'} {_kind(k)} shares of {rs(k.face) if k.face is not None else '[face value]'} each at a price of {rs(k.x.price) if k.x.price is not None else '[price]'} each{extra}, for {total} in all"


def _kind(k: Case) -> str:
    if not k.pref:
        return k.x.cls.lower() or "[class]"
    x = k.x
    return f"{x.rate.normalize():f}% {'cumulative' if x.cumulative else 'non-cumulative'} redeemable preference" if x.rate is not None else "[rate]% redeemable preference"


def _to(k: Case, got: dict[int, int] | None = None) -> str:
    rows = got if got is not None else {y.who: y.shares for y in k.x.lines}
    return joined([f"{k.f.who(i)} ({inr(n) if n else '[number]'} shares)" for i, n in rows.items()]) or "[the persons]"


def _terms(k: Case) -> str:
    x = k.x
    return "" if not k.pref else f"the preference shares be redeemed on {day(x.redeem_on) if x.redeem_on else '[date]'}, be {'participating' if x.participating else 'non-participating'} in surplus profit, be {'convertible' if x.convertible else 'not convertible'} into equity shares, and carry voting rights as in section 47(2) of the Companies Act, 2013"


def _signs(k: Case, on: date) -> str:
    who = [d["who"] for d in k.f.board(min(on, k.f.today))][:2]
    return joined([f"{k.f.who(i)} (DIN {k.f.people[i]['din'] or '[DIN]'})" for i in who if i in k.f.people]) or "[two Directors]"


def words(k: Case, m: dict, key: str) -> dict[str, str]:
    """{title, note, minutes, resolution} of an item on the agenda."""
    x, f = k.x, k.f
    give = lambda title, note="", minutes="", resolution="": {"title": title, "note": note, "minutes": minutes, "resolution": resolution}
    sig = _signs(k, m["on"])
    both = f"{sig}, Directors, are severally authorised to"
    d = lambda v, ask="date": day(v) if v else f"[{ask}]"
    val = rs(x.value) if x.value is not None else "[value]"
    price = rs(x.price) if x.price is not None else "[price]"
    cls = x.cls.lower() or "[class]"
    get = "" if k.cash else f", in consideration of {x.given or '[what the Company gets]'}"
    if key == "place_value":
        who = (x.valuer or "[name of the registered valuer]") + ", registered valuer" + (f" (registration no. {x.valuer_no or '[registration number]'})")
        how = f", by the {x.method}" if x.method else ""
        return give("Valuation report", f"To note the report of the registered valuer on the value of the {cls} shares.", f"The report of {who}, dated {d(x.report_on)}, was placed before the Board. It values one {cls} share at {val} on the relevant date, {d(x.value_on)}{how}." + ("" if k.cash else f" It also covers the value of {x.given or '[what the Company gets]'}."),
                    f"RESOLVED THAT the valuation report of {x.valuer or '[name of the registered valuer]'} dated {d(x.report_on)}, which values one {cls} share of the Company at {val}, is noted, and that {price} is fixed as the price of each new {cls} share.")
    if key == "place_bank":
        return give("Separate bank account", "To open a separate account for the application money.", "The Board noted that the application money has to be kept in a separate account with a scheduled bank, and cannot be used until the shares are allotted and Form PAS-3 is filed.",
                    f"RESOLVED THAT a separate current account be {'kept' if x.bank else 'opened'} to receive the application money, {x.bank or '[bank, branch and account number]'}, and that {sig}, Directors, are authorised to operate it jointly.\nRESOLVED FURTHER THAT the money in this account be used only to adjust it against allotted shares, or to pay it back where shares are not allotted.")
    if key == "place_call":
        g = k.general
        when = f"on {day(g['on'], True)}" if g else "on [date]"
        what = "the Annual General Meeting" if g and g["type"] == "AGM" else "an Extraordinary General Meeting"
        by = f"{f.who(g['notice_by'])} (DIN {f.people[g['notice_by']]['din'] or '[DIN]'})" if g and g.get("notice_by") in f.people else sig.split(" and ")[0]
        return give("Calling a meeting of the members", f"To call {what} {when}, for the special resolution on the private placement.", "The draft notice with the explanatory statement was placed before the Board.",
                    f"RESOLVED THAT {what} of the members be held {when} at {clock(g['start'] if g else None)} at {g['place'] if g and g['place'] else 'the registered office of the Company'}, to consider the special resolution for the private placement, and that the draft notice is approved and {by}, Director, is authorised to sign and send it.")
    if key == "place_money":
        paid = "; ".join(f"{rs(y.amount)} from {f.who(y.who)} on {day(y.on)}" for y in sorted(k.money, key=lambda y: y.on)) or "[amount, name and date of each]"
        none = [f.who(y.who) for y in x.lines if not k.paid(y.who)]
        own = "from their own bank accounts " if all(y.own for y in k.money) else ""
        return give("Applications and money received", "To note the applications and the money in the separate bank account.", f"The Board noted the applications received under the offer letters in Form PAS-4, and the money that came {own}through banking channels into the separate account: {paid}. The statement of the bank account was placed before the meeting." + (f" {joined(none)} did not apply." if none and k.money else ""))
    if key == "place_allot":
        rows = k.rows or [{"to": i, "folio": "", "shares": n, "nos": "", "cert": ""} for i, n in k.alloc.items()]
        n = sum(y["shares"] for y in rows)
        one = lambda y: f"{inr(y['shares'])} shares" + ("" if x.demat else f", distinctive numbers {_nos(y['nos'])},") + f" to {f.who(y['to'])} (Folio {y['folio'] or '[folio]'})"
        give_ = joined([f"share certificate no. {y['cert'] or '[number]'} be issued to {f.who(y['to'])}" for y in rows])
        last = f" The last date is {day(k.allot_by)}, {ALLOT} days from the first receipt." if k.allot_by else ""
        mgt = (k.filed.get("general") or {}).get("done")
        days = f", and that less than {ALLOT} days have passed since the money came" if k.first and (m["on"] - k.first).days < ALLOT else ""
        return give(f"Allotment of {cls} shares", f"To allot {inr(n) if n else '[number]'} {cls} shares to {'the applicants' if k.cash else joined([f.who(y['to']) for y in rows])}.{last}", f"The Board noted that the special resolution was passed on {_when(k, 'general')}, that Form MGT-14 was filed on {day(mgt['on']) if mgt else '[date]'}{' before the offer letters were sent' if k.cash else ''}{days}.",
                    f"RESOLVED THAT under {_law(k)}, and the special resolution passed by the members on {_when(k, 'general')}, {inr(n) if n else '[number]'} {_kind(k)} shares of {rs(k.face) if k.face is not None else '[face value]'} each, {'fully paid' if k.cash else 'credited as fully paid' + get}, are allotted at {price} each{f', including a premium of {rs(k.premium)} each' if k.premium else ''}, as follows: {joined([one(y) for y in rows]) or '[number of shares and name of each]'}."
                    + ("\nRESOLVED FURTHER THAT the shares be credited in demat form to the accounts of the allottees." if x.demat else f"\nRESOLVED FURTHER THAT {give_ or '[certificates]'}, and that the stamp duty on the issue be paid.")
                    + ("\nRESOLVED FURTHER THAT the money in the separate account be used only after the return of allotment in Form PAS-3 is filed." if k.cash else "") + f"\nRESOLVED FURTHER THAT {both} {'do all that the depository needs' if x.demat else 'sign the share certificates'}, to file Form PAS-3 within {PAS3} days, to enter the allotment in the register of members, and to do all that is needed for this.")
    why = f"The Company needs {rs(k.total) if k.total else '[amount]'}: {x.objects or '[what the money is for]'}" if k.cash else f"The Company gets {x.given or '[what the Company gets]'}, and issues shares for it"
    why = why.rstrip(".") + "."
    if m["type"] == "Board":
        link = x.link.rstrip(".") or "[what they have to do with the Directors]"
        cl = k.before.classes.get(x.cls)
        room = f"the authorised capital of {inr(cl['shares'])} {cls} shares is enough" if cl and k.before.issued(x.cls) + k.number <= cl["shares"] else "[that the authorised capital is enough]"
        return give(k.title, f"To offer {_what(k)}, to {_to(k)}, subject to the approval of the members by special resolution.", f"The Chairperson informed the Board: {why} {_to(k)} may take the shares. The Board identified {'these persons' if len(x.lines) != 1 else 'this person'}: {link}.\nThe Board noted that {room}, that {x.article or '[article number]'} allows the issue, and that {"[whether the earlier offer is closed]" if k.busy else "no earlier offer is open"}.",
                    f"RESOLVED THAT under section 179(3)(c), {_law(k)}, and subject to the approval of the members by special resolution, {_what(k)}, be offered by private placement{get} to {_to(k)}, the {'persons' if len(x.lines) != 1 else 'person'} identified by the Board and whose {'names are' if len(x.lines) != 1 else 'name is'} recorded today.\nRESOLVED FURTHER THAT the draft private placement offer cum application letter in Form PAS-4, placed before the Board, is approved, and that it be sent only after the resolutions are filed with the Registrar of Companies.\nRESOLVED FURTHER THAT {both} sign and send Form PAS-4, to keep the record in Form PAS-5, to sign and file Form MGT-14, and to do all that is needed for this.")
    when = f" on {_when(k, 'board')}"
    sits = {y["who"] for y in f.board(min(m["on"], f.today))}
    ins = [f.who(y.who) for y in x.lines if y.who in sits]
    own_ = k.letter.answers.get("interest", "").rstrip(". ")
    own = own_.lower()
    has = f"{joined(ins)}, being {'a proposed allottee' if len(ins) == 1 else 'proposed allottees'}, and relatives of {'that Director' if len(ins) == 1 else 'these Directors'} have an interest in this resolution. No other Director, key manager or relative of theirs has an interest in it," if ins else "No Director, key manager or relative of theirs has an interest in this resolution," if own == "none" else f"Interest of Directors, key managers or their relatives: {own_ or '[none, or which]'}. Nobody else of them has an interest in it,"
    need = "Section 62(1)(c) of the Companies Act, 2013 needs" if x.to == "members" else "Section 62(1)(c) of the Companies Act, 2013 and rule 14(1) of the Companies (Prospectus and Allotment of Securities) Rules, 2014 need"
    terms = _terms(k)
    return give(k.title, f"{why} The Board decided{when} to offer {_what(k)}, by private placement to {_to(k)}. {need} the approval of the members by special resolution.\n{has} except to the extent of the shares they hold in the Company. The valuation report, the draft Form PAS-4 and the articles of association are open to members at the registered office during business hours up to the date of the meeting. The Board recommends the resolution to the members. The particulars required by the rules are in the table below.",
                "The Chairperson explained why the shares are issued, and how the price was arrived at. The valuation report was open to the members at the meeting.",
                f"RESOLVED THAT under {_law(k)}, the approval of the members is given to the Board to offer, issue and allot {_what(k)}, by private placement{get} to {_to(k)}, on the terms in the explanatory statement.\nRESOLVED FURTHER THAT " + (terms if terms else f"the new shares rank equally with the present {cls} shares of the Company in all respects, including dividend, from the date of allotment") + f".\nRESOLVED FURTHER THAT the allotment be completed {'within sixty days of receiving the application money, and in any case ' if k.cash else ''}within twelve months from the date of this resolution.\nRESOLVED FURTHER THAT {both} file Form MGT-14 with the Registrar of Companies, to send the offer letters in Form PAS-4, and to do all that is needed for this.")


def _nos(text: str) -> str:
    return said(spans(text)).replace(",", "") if text else "[numbers]"


# ---- tables --------------------------------------------------------------------------------------------------------------------------------------
kv = lambda rows, a=6, b=10: t(rows, [a, b], head=False)  # noqa: E731


def _then(k: Case) -> State:
    """The position before the new shares, as it was told to the members."""
    if k.general and k.general["held"]:
        return k.f.at(k.general["on"])
    return k.before


def pattern(k: Case) -> E:
    """Shareholding before and after, as rule 13 and Form PAS-4 ask."""
    x, f, s = k.x, k.f, _then(k)
    was: dict[int, int] = {}
    for y in s.lots:
        if y.cls == x.cls or k.pref:  # rule 9 asks the whole shareholding
            was[y.who] = was.get(y.who, 0) + y.b - y.a + 1
    new = {y.who: y.shares or 0 for y in x.lines}
    sit = {d["who"] for d in f.board(min(f.today, k.general["on"]) if k.general else f.today)}

    def kind(i: int) -> str:
        v = f.people.get(i) or {}
        out = bool(v.get("nationality")) and v["nationality"].strip().lower() not in ("indian", "india")
        if i in x.promoters:
            return "A3" if out else "A2" if v.get("kind") == "body" else "A1"
        return "B5" if out else "B2" if v.get("kind") == "body" else "B3" if i in sit else "B4"

    sums = {n: [0, 0] for n in ("A1", "A2", "A3", "B1", "B2", "B3", "B4", "B5")}
    for i in {*was, *new}:
        sums[kind(i)][0] += was.get(i, 0)
        sums[kind(i)][1] += was.get(i, 0) + new.get(i, 0)
    all_ = [sum(v[n] for v in sums.values()) for n in (0, 1)]
    row = lambda label, v: [label, inr(v[0]), f"{v[0] * 100 / all_[0]:.2f}" if all_[0] else "0.00", inr(v[1]), f"{v[1] * 100 / all_[1]:.2f}" if all_[1] else "0.00"]
    sub = lambda a: [sum(v[n] for q, v in sums.items() if q[0] == a) for n in (0, 1)]
    return t([["Category", "Shares before", "% before", "Shares after", "% after"], ["A. Promoters’ holding", "", "", "", ""], row("Indian individuals", sums["A1"]), row("Bodies corporate", sums["A2"]), row("Foreign promoters", sums["A3"]), row("Sub-total (A)", sub("A")), ["B. Non-promoters’ holding", "", "", "", ""], row("Institutional investors", sums["B1"]), row("Private corporate bodies", sums["B2"]), row("Directors and relatives", sums["B3"]), row("Indian public", sums["B4"]), row("Others, including non-resident Indians", sums["B5"]), row("Sub-total (B)", sub("B")), row("Grand total (A + B)", all_)],
             [6.4, 2.5, 2.2, 2.6, 2.3], right=(1, 2, 3, 4), strong=(1, 5, 6, 12, 13))


def group(k: Case) -> list[list]:
    """[name, before, new, after, % after] of each proposed allottee."""
    s = _then(k)
    whole = s.issued(k.x.cls) + k.number
    out = []
    for y in k.x.lines:
        was, n = s.held(y.who, k.x.cls), y.shares or 0
        out.append([k.f.who(y.who), inr(was), inr(n), inr(was + n), f"{(was + n) * 100 / whole:.2f}" if whole else "0.00"])
    return out


def _ans(k: Case, key: str) -> str:
    return k.letter.answers.get(key) or f"[{ASKS[key][0][0].lower() + ASKS[key][0][1:]}]"


def _given_this_year(k: Case) -> str:
    """Shares allotted on preferential basis, by private placement or rights in the year, before this."""
    on = k.general["on"] if k.general else k.f.today
    a = date(fy_of(on), 4, 1)
    rows = [y for y in k.past if a <= y["on"] <= on and y["how"] in ("private", "rights", "other")]
    return "; ".join(f"{inr(y['shares'])} {y['cls']} shares at {rs(y['price']) if y['price'] is not None else '[price]'} on {day(y['on'])}" for y in rows) or "None"


def facts(k: Case) -> list[list[str]]:
    """The particulars of rules 13 and 14, for the explanatory statement."""
    x = k.x
    d = lambda v: day(v) if v else "[date]"
    last = k.general["on"] if k.general else None
    until = f", and not later than {day(_years_on(last, 1) - timedelta(days=1))}" if last else ""
    return [["Particulars of the offer, and date of the Board resolution", f"Private placement of {_kind(k)} shares {'for cash' if k.cash else 'for other than cash'}. Board resolution of {_when(k, 'board')}"], ["Objects of the issue", x.objects or (f"To pay for {x.given}" if x.given else "[what the money is for]")], ["Kind and number of securities", f"{inr(k.number) if k.number else '[number]'} {_kind(k)} shares of {rs(k.face) if k.face is not None else '[face value]'} each"],
            ["Price", f"{rs(x.price) if x.price is not None else '[price]'} each" + (f", including a premium of {rs(k.premium)}" if k.premium else "")], ["Basis of the price", f"Value of {rs(x.value) if x.value is not None else '[value]'} a share{f' by the {x.method}' if x.method else ''}, in the report of the registered valuer dated {d(x.report_on)}"], ["Name and address of the valuer", f"{x.valuer or '[name of the registered valuer]'}, {x.valuer_address or '[address of the valuer]'}, registration no. {x.valuer_no or '[registration number]'}"],
            ["Relevant date for the price", d(x.value_on)], ["Amount to be raised", rs(k.total) if k.total else "[amount]"], ["Class of persons to whom shares are offered", _class(k)], ["Promoters, Directors or key managers who will subscribe", _ans(k, "subscribes")], ["Time to complete the allotment", ("60 days from receipt of the application money" if k.cash else "12 months from the special resolution") + until], ["Change in control", _ans(k, "control")],
            ["Shares allotted on preferential basis, private placement or rights in the year", _given_this_year(k)], ["Issue for other than cash", "Not applicable" if k.cash else f"{x.given or '[what the Company gets]'}. Its value is in the report of the registered valuer"], ["Material terms", f"Redeemed on {d(x.redeem_on)}. {'Participating' if x.participating else 'Not participating'} in surplus profit, {'convertible' if x.convertible else 'not convertible'} into equity shares, with voting rights as in section 47(2) of the Companies Act, 2013" if k.pref else "Equal to the present shares from the date of allotment. Full price payable with the application, by bank" if k.cash else "Equal to the present shares from the date of allotment"],
            *([["Terms of redemption", f"On {d(x.redeem_on)}, {x.redeem_how or '[at what price, and from what]'}"], ["Expected dilution of the equity capital", (x.convert or "[terms of conversion, and the part of the equity after it]") if x.convertible else "None, as the shares can’t become equity shares"]] if k.pref else []), ["Assets charged as security", _ans(k, "security")]]


def _class(k: Case) -> str:
    far, bodies = any(y.abroad for y in k.x.lines), any((k.f.people.get(y.who) or {}).get("kind") == "body" for y in k.x.lines)
    who = "Present members" if k.x.to == "members" else ("Individuals" + (" and bodies corporate" if bodies else "") + (", some of them outside India" if far else ", resident in India"))
    return who + (f". {k.x.link}" if k.x.link else "")


def tables(k: Case, m: dict, key: str) -> list[E]:
    """What the explanatory statement has beside its words."""
    if key != "place" or m["type"] == "Board":
        return []
    return [h("Particulars under rule 13 and rule 14"), kv(facts(k)), h("Proposed allottees"), t([["Proposed allottee", "Shares before", "New shares", "Shares after", "% after"], *group(k)], [5.4, 2.7, 2.7, 2.7, 2.5], right=(1, 2, 3, 4)), h("Shareholding before and after the issue"), pattern(k)]


# ---- papers -------------------------------------------------------------------------------------------------------------------------------------
def _top(k: Case, title: str, sub: str = "") -> list[E]:
    return [c(k.f.name.upper(), 14, after=1), c(title, after=1), *([c(sub, 10, False, 10)] if sub else [])]


def _by(k: Case, on: date | None) -> E:
    return sign([*k.f.signer(k.x.by, on or k.f.today)], [f"Date: {day(on) if on else ''}", "Place:"])


def _num(v) -> str:
    return "[amount]" if v is None else f"({inr(-v)})" if v < 0 else "Nil" if v == 0 else inr(v)


def _years(k: Case) -> list[E]:
    ys = sorted(k.letter.years, key=lambda y: y.fy, reverse=True)
    if not ys:
        return [h("(vi) to (viii)  Profit, dividend, interest cover and balance sheets of the last three years"), p("[Figures of the last three years]")]
    row = lambda label, get: [label, *(get(y) for y in ys)]
    cover = lambda y: "[amount]" if y.pbt is None or y.interest is None else f"{(y.pbt + y.interest) / y.interest:.2f}" if y.interest > 0 else "No interest"
    total = lambda y, names: None if any(getattr(y, n) is None for n in names) else sum(getattr(y, n) for n in names)
    L, A = ("capital", "reserves", "borrowings", "others"), ("fixed", "stock", "receivables", "cash")
    w = [6.4, *[9.6 / len(ys)] * len(ys)]
    num = tuple(range(1, len(ys) + 1))
    return [h("(vi) and (vii)  Profit, dividend and interest cover"), t([["Rs.", *(y.fy for y in ys)], row("Profit before tax", lambda y: _num(y.pbt)), row("Profit after tax", lambda y: _num(y.pat)), row("Dividend", lambda y: _num(y.dividend)), row("Interest coverage ratio", cover)], w, right=num),
            h("(viii)  Summary of the last three audited balance sheets"), t([["Rs. at 31 March", *(str(int(y.fy[:4]) + 1) for y in ys)], row("Share capital", lambda y: _num(y.capital)), row("Reserves", lambda y: _num(y.reserves)), row("Borrowings", lambda y: _num(y.borrowings)), row("Trade payables and others", lambda y: _num(y.others)), row("Total", lambda y: _num(total(y, L))), row("Fixed assets", lambda y: _num(y.fixed)), row("Stock", lambda y: _num(y.stock)), row("Trade receivables and others", lambda y: _num(y.receivables)), row("Cash and bank", lambda y: _num(y.cash)), row("Total", lambda y: _num(total(y, A)))], w, right=num, strong=(5, 10))]


def pas4(k: Case, i: int) -> list[E]:
    """The offer cum application letter of one person, in the order of Form PAS-4."""
    x, f, L, s = k.x, k.f, k.letter, _then(k)
    line = next(y for y in x.lines if y.who == i)
    no = [y.who for y in x.lines].index(i) + 1
    went = next((y.on for y in k.sent if y.who == i), None)
    d = lambda v: day(v) if v else "[date]"
    office = f.office(f.today) or "[registered office]"
    phone = L.phone or f.phone or "[phone]"
    mail = f.email or "[email]"
    sit = f.board(f.today)
    aud = s.auditors[-1] if s.auditors else None
    valuer = f"{x.valuer or '[name of the registered valuer]'}, {x.valuer_address or '[address of the valuer]'}, registration no. {x.valuer_no or '[registration number]'}"
    cl = s.classes.get(x.cls)
    caps = [[f"Authorised capital, {n} shares of {rs(v['face'])} each", inr(v["shares"]), inr(v["shares"] * v["face"])] for n, v in s.classes.items()]
    paid = [[f"Issued, subscribed and paid-up capital, {n}", inr(s.issued(n)), inr(sum(((y.b - y.a + 1) * y.paid for y in s.lots if y.cls == n), D(0)))] for n in s.classes if s.issued(n)]
    face = k.face or D(0)
    prem = (k.premium or D(0)) * k.number
    past = k.past
    amount = rs(x.price * line.shares) if x.price is not None and line.shares else "[amount]"
    each = f"{inr(line.shares) if line.shares else '[number]'} shares"
    say = lambda n, text, key: p(f"({n})  {text}: {_ans(k, key)}", .6, after=4)
    gave = {y.who: n for y, n in zip(x.lines, [g[4] for g in group(k)])}
    pay = [h("3.  Mode of payment"), p(f"Only by cheque, demand draft or other banking channel, **not in cash**, from your own bank account. Pay {amount} to: {x.bank or '[name, number and IFSC of the separate bank account]'}.")] if k.cash else [h("3.  Mode of payment"), p(f"Not in money. The shares are issued for {x.given or '[what the Company gets]'}.")]
    return [c("FORM PAS-4", 13, after=1), c("PRIVATE PLACEMENT OFFER CUM APPLICATION LETTER", after=1), c("(Pursuant to section 42 and rule 14(3) of the Companies (Prospectus and Allotment of Securities) Rules, 2014)", 10, False), p(f"Serial No. {no}\nDate: {day(went) if went else '[date it is sent]'}", align="R"), p(f"To\n{f.who(i)}\n{k.man(i, 'address', 'address')}"),
            p("This letter is only for the person named above. It is not an offer to the public, and nobody else can apply with it. The offer cannot be passed on to another person."), c("PART A"), h("1.  General information"),
            kv([["(i) Name, address, website and contact", f"{f.name}, {office}. Phone {phone}, {mail}. Website: {L.website or 'none'}"], ["(ii) Date of incorporation", day(f.inc)], ["(iii) Business, and subsidiaries, branches or units", _ans(k, "business")], ["(iv) Management", _ans(k, "management")], ["(v) Directors: name, address, DIN and occupation", "\n".join(f"{f.who(v['who'])}, {k.man(v['who'], 'address', 'address')}, {k.man(v['who'], 'din', 'DIN')}, {k.man(v['who'], 'occupation', 'occupation')}" for v in sit) or "[the Directors]"],
                ["(vi) Risk factors, as the management sees them", _ans(k, "risks")], ["(vii) Default in statutory dues, debentures, deposits, or loans of banks and financial institutions", _ans(k, "defaults")], ["(viii) Nodal or compliance officer for the offer", f"{f.who(x.by) if x.by else '[name]'}, {f.post(x.by, f.today) if x.by else '[post]'}, {office}, {phone}, {mail}"], ["(ix) Registrar of the issue", "None appointed"], ["(x) Valuation agency", f"{x.valuer or '[name of the registered valuer]'}, registration no. {x.valuer_no or '[registration number]'}"],
                ["(xi) Auditors", f"{aud['name']}, Chartered Accountants" + (f" (Firm Registration No. {aud['frn']})" if aud["frn"] else "") if aud else "[name and address of the Auditors]"], ["(xii) Default in annual filing under the Companies Act, 2013", _ans(k, "filings")]], 5.6, 10.4),
            h("2.  Particulars of the offer"),
            kv([["(i) Financial position, last 3 years", "See part 5 of this letter"], ["(ii) Date of the Board resolution", _when(k, "board")], ["(iii) Date of the members’ resolution", f"{_when(k, 'general')}, special resolution"], ["(iv) Kind and class of securities, and total number", f"{_kind(k)[0].upper() + _kind(k)[1:]} shares of {rs(k.face) if k.face is not None else '[face value]'} each. {inr(k.number) if k.number else '[number]'} in all, of which {inr(line.shares) if line.shares else '[number]'} are offered to you"],
                ["(v) Price, premium and justification", f"{rs(x.price) if x.price is not None else '[price]'} each" + (f", including a premium of {rs(k.premium)}" if k.premium else "") + f". The value in the valuation report is {rs(x.value) if x.value is not None else '[value]'}"], ["(vi) Valuer and basis of the price", f"{valuer}. {rs(x.value) if x.value is not None else '[value]'}{f' by the {x.method}' if x.method else ''}. Report dated {d(x.report_on)}"], ["(vii) Relevant date", d(x.value_on)], ["(viii) Class of persons", _class(k)], ["(ix) Promoters, Directors or key managers who will subscribe", _ans(k, "subscribes")],
                ["(x) Time to complete the allotment", "Within 60 days of receipt of the money" if k.cash else "Within 12 months of the special resolution"], ["(xi) Proposed allottees, and % after the offer", ". ".join(f"{f.who(v)} {n}%" for v, n in gave.items())], ["(xii) Change in control", _ans(k, "control")], ["(xiii) Allotments already made this year on preferential basis, private placement or rights", _given_this_year(k)], ["(xiv) Issue for other than cash", "Not applicable" if k.cash else f"{x.given or '[what the Company gets]'}, valued by the registered valuer"],
                ["(xv) Amount to be raised", rs(k.total) if k.total else "[amount]"], ["(xvi) Terms", f"Redeemed on {d(x.redeem_on)}. Dividend {_kind(k).split(' ')[0]} a year, {'cumulative' if x.cumulative else 'non-cumulative'}. {'Participating' if x.participating else 'Non-participating'}, {'convertible' if x.convertible else 'not convertible'}" if k.pref else "Equity shares: no fixed duration, rate of dividend or repayment." + (" Full price payable with the application" if k.cash else "")], ["(xvii) Time for which this offer is open", f"{d(x.opens)} to {d(x.closes)}"], ["(xviii) Objects", x.objects or (f"To pay for {x.given}" if x.given else "[what the money is for]")],
                ["(xix) Contribution by promoters or Directors", _ans(k, "subscribes")], ["(xx) Assets charged as security", _ans(k, "security")], ["(xxi) Orders of regulators, courts or tribunals that affect the going concern", _ans(k, "orders")]], 5.6, 10.4),
            h("(xxii)  Shareholding before and after the issue"), pattern(k), *pay, h("4.  Interest of Directors, litigation and other matters"),
            say("i", "Interest of Directors, promoters or key managers in the offer", "interest"), say("ii", "Legal action by a Ministry, Department or statutory authority against a promoter in the last three years", "legal"), say("iii", "Pay of Directors in this year and the last three years", "pay"), say("iv", "Related party transactions in the last three years", "related"), say("v", "Reservations, qualifications or adverse remarks of the Auditors in the last five years", "remarks"),
            say("vi", "Inquiry, inspection or investigation under company law in the last three years, prosecutions, fines or compounding", "inquiries"), say("vii", "Material frauds against the Company in the last three years", "frauds"),
            BR, h("5.  Financial position of the Company"), h("(i) to (iii)  Capital"), t([["", "Number", "Rs."], *caps, *paid, ["Size of this offer, at face value", inr(k.number), inr(face * k.number)], ["Paid-up capital after the offer", inr(sum(s.issued(n) for n in s.classes) + k.number), inr(s.paid_up() + face * k.number)], ["Share premium account before the offer", "-", _premium(k, past)], ["Added to it by this offer", "-", inr(prem) if prem else "Nil"]], [9.4, 3, 3.6], right=(1, 2)) if cl else p("[The class of shares in the authorised capital]"),
            h("(iv) and (v)  Shares allotted till now"), t([["Date", "Class", "Number", "Face value Rs.", "Price Rs.", "Consideration"], *([dmy(y["on"]), y["cls"], inr(y["shares"]), inr(y["face"]), inr(y["price"]) if y["price"] is not None else "-", y["for"]] for y in past)], [2.4, 2.4, 2.4, 2.6, 2.2, 4], right=(2, 3, 4)) if past else p("[Date, number and price of each allotment]"),
            *_years(k), p("**(ix)  Cash flow statements:** " + ("the Company is a small company and does not have to prepare them, section 2(40)." if f.small else "those of the last three years are attached.")), p(f"**(x)  Change in accounting policies in the last three years:** {_ans(k, 'policies')}"),
            BR, c("PART B"), c("(To be filled by the applicant)", 10, False), kv([["(i) Name", f.who(i)], ["(ii) Father’s name", (f.people.get(i) or {}).get("father") or ""], ["(iii) Complete address, with flat or house number, street, locality and PIN code", (f.people.get(i) or {}).get("address") or ""], ["(iv) Phone number, if any", (f.people.get(i) or {}).get("mobile") or ""], ["(v) Email id, if any", (f.people.get(i) or {}).get("email") or ""], ["(vi) PAN", ""], ["(vii) Bank account details", "\n"], ["Number of shares applied for, and amount", f"{each}, {amount}"]], 7, 9),
            p("(viii)  Tick the one that applies:\n[  ]  The applicant is not required to obtain Government approval under the Foreign Exchange Management (Non-debt Instruments) Rules, 2019 before subscribing to the shares.\n[  ]  The applicant is required to obtain that approval, has obtained it, and it is enclosed.", align="L"), sign(["Signature of the applicant"], ["Initials of the officer of the Company", "who keeps the record"]),
            BR, c("DECLARATION BY THE DIRECTORS"), p("We declare that:", after=3), p("(a)  the Company has complied with the provisions of the Companies Act, 2013 and the rules made under it;", .6, after=4), p("(b)  the compliance with the Act and the rules does not imply that payment of dividend or interest or repayment of preference shares or debentures, if applicable, is guaranteed by the Central Government;", .6, after=4), p("(c)  the money received under the offer shall be used only for the purposes and objects given in this private placement offer cum application letter.", .6, after=4),
            p(f"I am authorised by the Board of Directors of the Company by resolution dated {_when(k, 'board')} to sign this form and declare that all the requirements of the Companies Act, 2013 and the rules made under it on the subject matter of this form have been complied with. Whatever is stated in this form and in the attachments is true, correct and complete, and no information material to the subject matter has been suppressed or concealed, and is as per the original records maintained by the promoters subscribing to the memorandum and articles of association."),
            _by(k, went), p("**Attachments**\n1. Copy of the Board resolution\n2. Copy of the special resolution\n3. Valuation report\n4. Application form, Part B" + ("\n5. Cash flow statements" if not f.small else "") + ("\n6. Approval of the Government" if line.border else ""), align="L")]


def _premium(k: Case, past: list[dict]) -> str:
    if any(y["price"] is None for y in past):
        return "[share premium]"
    v = sum(((y["price"] - y["face"]) * y["shares"] for y in past if y["price"] > y["face"]), D(0))
    return inr(v) if v else "Nil"


def pas5(k: Case) -> list[E]:
    f = k.f
    went = sorted({y.on for y in k.sent})
    rows = [[str(n), f.who(y.who), k.man(y.who, "father", "father’s name") if (f.people.get(y.who) or {}).get("kind") != "body" else "-", k.man(y.who, "address", "address"), k.man(y.who, "mobile", "phone"), k.man(y.who, "email", "email"), "\n"] for n, y in enumerate(k.x.lines, 1)]
    out = [c("FORM PAS-5", 13, after=1), c("Record of a private placement offer to be kept by the company", after=1), c("(Pursuant to section 42(3) and rule 14(4) of the Companies (Prospectus and Allotment of Securities) Rules, 2014)", 10, False),
           kv([["Name of the Company", f.name], ["Registered office", f.office(f.today) or "[registered office]"], ["CIN", f.cin or "[CIN]"], ["Date of approval of the offer letter", f"Board, {_when(k, 'board')}. Members, {_when(k, 'general')}"], ["Amount of the offer", rs(k.total) if k.total else "[amount]"], ["Date of circulation of the offer letter", joined([day(y) for y in went]) or "[date]"]]), h("Persons to whom the offer letter was sent"),
           t([["No.", "Name", "Father’s name", "Complete address", "Phone", "Email", "Initials of the officer"], *rows], [1, 2.1, 2.2, 3.6, 1.9, 3.3, 1.9])]
    if k.cash:
        out += [h("Kept with this record, rule 14(5)"), t([["No.", "Paid from, bank account of", "Reference", "Received on", "Amount Rs."], *([str(n), f.who(y.who), y.ref or "[bank reference]", day(y.on), inr(y.amount)] for n, y in enumerate(sorted(k.money, key=lambda y: y.on), 1))], [1, 5, 4.6, 2.9, 2.5], right=(4,)) if k.money else p("[The bank account from which each person paid]")]
    year = fy(fy_of(went[0] if went else f.today))
    return [*out, p(f"Persons offered {'preference' if k.pref else 'equity'} shares by private placement in {year}: {len(k.x.lines) + k.mates}. The limit is {MOST} in a year for each kind of security.")]


def allottees(k: Case) -> list[E]:
    x, f = k.x, k.f
    out = [*_top(k, "LIST OF ALLOTTEES", "Attachment to Form PAS-3, rule 14(6) of the Companies (Prospectus and Allotment of Securities) Rules, 2014"), kv([["CIN", f.cin or "[CIN]"], ["Date of allotment", _when(k, "allot")], ["Class of security", f"{_kind(k)[0].upper() + _kind(k)[1:]} shares of {rs(k.face) if k.face is not None else '[face value]'} each"], ["Nominal value and premium of each", f"{rs(k.face or 0)} and {rs(k.premium) if k.premium else 'Nil'}"], ["Allotted for", f"{'Cash' if k.cash else 'Other than cash: ' + x.given}, private placement"], ["Number of allottees", str(len(k.rows))]])]
    for at in range(0, len(k.rows), 2):
        two = k.rows[at:at + 2]
        row = lambda label, get, two=two: [label, *(get(y) for y in two)]
        body = lambda y: (f.people.get(y["to"]) or {}).get("kind") == "body"
        out += [t([["", *(str(at + n + 1) for n in range(len(two)))], row("Name", lambda y: f.who(y["to"])), row("Father’s name", lambda y: "-" if body(y) else k.man(y["to"], "father", "father’s name")), row("Occupation", lambda y: "-" if body(y) else k.man(y["to"], "occupation", "occupation")), row("Nationality", lambda y: k.man(y["to"], "nationality", "nationality")), row("Address", lambda y: k.man(y["to"], "address", "address")), row("Email and mobile", lambda y: f"{k.man(y['to'], 'email', 'email')}, {k.man(y['to'], 'mobile', 'mobile')}"), row("PAN", lambda y: k.man(y["to"], "pan", "PAN")), row("Shares allotted", lambda y: inr(y["shares"])),
                   *([] if x.demat else [row("Distinctive numbers", lambda y: _nos(y["nos"]))]), row("Total amount paid, with premium" if k.cash else "Value, other than cash", lambda y: rs((x.price or 0) * y["shares"])), row("Amount still due", lambda y: "Nil")], [4.6, *[11.4 / len(two)] * len(two)]), p("", after=4)]
    return [*out, p(_for(f), after=0), _by(k, None)]


def signs_digital(k: Case) -> str:
    i = k.x.by
    return f"{k.f.who(i)}, DIN {k.f.people[i]['din'] or '[DIN]'}, with digital signature" if i in k.f.people else "[a Director]"


def fields(k: Case, part: str) -> list[list[str]]:
    """What Form MGT-14 (general) or Form PAS-3 (allot) asks."""
    x, f = k.x, k.f
    done = k.filed.get(part)
    lead = [["CIN", f.cin or "[CIN]"], ["Company and registered office", f"{f.name}, {f.office(f.today) or '[registered office]'}"]]
    if part == "general":
        g = k.general
        return [*lead, ["Date of the notice", day(g["notice_on"]) if g and g["notice_on"] else "[date]"], ["Resolution 1", f"Board, {_when(k, 'board')}, section 179(3)(c). A private company files it too, rule 14(8)"], ["Resolution 2", f"Members, special resolution, {_when(k, 'general')}, sections 42 and 62(1)(c)"], ["Subject", k.title], ["Last date", (f"{day(done['by'])} by section 117" if done else "30 days from the special resolution") + ", but before the offer letters go"],
                ["Signed by", signs_digital(k)]]
    got = k.rows or [{"to": i, "shares": n} for i, n in k.alloc.items()]
    n = sum(y["shares"] for y in got)
    mgt = (k.filed.get("general") or {}).get("done")
    s = k.f.at(k.f.today) if k.done("allot") == "passed" else k.before
    after = sum(s.issued(v) for v in s.classes) + (0 if k.done("allot") == "passed" else n)
    money = s.paid_up() + (D(0) if k.done("allot") == "passed" else (k.face or D(0)) * n)
    return [*lead, ["Date of allotment", _when(k, "allot")], ["Date of the members’ resolution", _when(k, "general")], ["SRN of Form MGT-14", mgt["srn"] if mgt else "[SRN]"], ["Kind of allotment", f"Private placement, {'for cash' if k.cash else 'for other than cash: ' + (x.given or '[what the Company gets]')}"], ["Class, and number of shares", f"{x.cls}, {inr(n)}"], ["Nominal amount of each", rs(k.face) if k.face is not None else "[face value]"], ["Nominal amount in all", rs((k.face or 0) * n)],
            ["Premium on each", rs(k.premium) if k.premium else "Nil"], ["Premium in all", rs(k.premium * n) if k.premium else "Nil"], ["Number of allottees", str(len(got))], ["Valuation report", f"{day(x.report_on) if x.report_on else '[date]'}, {x.valuer or '[name of the registered valuer]'}, {x.valuer_no or '[registration number]'}"], ["Paid-up capital after the allotment", f"{inr(after)} shares, {rs(money)}"], ["Signed by", signs_digital(k)], ["Certificate of a CA, CS or CMA", "Optional for a small company" if f.small else "Needed"]]


def attach(k: Case, part: str) -> list[str]:
    return ["Certified copy of the Board resolution", "Certified copy of the special resolution", "Notice with the explanatory statement"] if part == "general" else ["List of allottees", "Certified copy of the allotment resolution", "Valuation report"]


def later(k: Case) -> list[list[str]]:
    """What is still to be done after the allotment, in words: [what, when]."""
    on = k.allot["on"] if k.allot else None
    out = [["Stamp duty, 0.005%", (rs(stamp(k)) if stamp(k) else "") + (", taken by the depository" if k.x.demat else ", before the certificates are given")]]
    if k.cash and on:
        y = fy_of(k.first or on)
        whole: dict[int, D] = {}
        for r in k.money:
            whole[r.who] = whole.get(r.who, D(0)) + r.amount
        if big := [k.f.who(i) for i, v in whole.items() if v >= FORM165]:
            out.append([f"Form 165, income tax, for {joined(big)}", f"By {day(date(y + 1, 5, 31))}"])
    if on and any(y.abroad for y in k.x.lines if y.who in k.alloc):
        out.append(["Form FC-GPR to the Reserve Bank", f"By {day(on + timedelta(days=30))}"])
    return out


def forms(k: Case) -> list[E]:
    by = k.filed.get("allot")
    return [*_top(k, "DETAILS FOR FORMS MGT-14 AND PAS-3", "To copy into the forms on the MCA site. The app does not file them"), h("Form MGT-14. Before any offer letter is sent"), kv(fields(k, "general")), p("**To attach:** " + "; ".join(attach(k, "general")), align="L"), h("Form PAS-3" + (f". By {day(by['by'])}, {PAS3} days from the allotment" if by else f". Within {PAS3} days of the allotment")), kv(fields(k, "allot")), p("**To attach:** " + "; ".join(attach(k, "allot")), align="L"),
            h("After that"), p("\n".join(f"{n}. {y}" for n, y in enumerate([*(["The money in the separate account can be used after Form PAS-3 is filed."] if k.cash else []), *(f"{a}: {b[0].lower() + b[1:] if b.startswith('By') else b}." for a, b in later(k))], 1)), align="L")]


def _letter(k: Case, i: int, subject: str, *body: E) -> list[E]:
    f = k.f
    return [*letterhead(f, f.today), p(day(f.today), align="R"), p(f"To\n{f.who(i)}\n{k.man(i, 'address', 'address')}"), p(f"**Subject: {subject}**", align="L"), p(f"Dear {f.who(i)},", align="L"), *body, p(_for(f), after=0), sign(f.signer(k.x.by, f.today))]


def _all(parts: list[list[E]]) -> list[E]:
    return [e for n, es in enumerate(parts) for e in ([BR, *es] if n else es)]


def allotted(k: Case) -> list[E]:
    x = k.x
    by = k.filed.get("certs")

    def one(y: dict) -> list[E]:
        got = [r for r in k.money if r.who == y["to"]]
        return _letter(k, y["to"], f"Allotment of {inr(y['shares'])} {x.cls.lower()} shares", p(f"We refer to your application under our offer letter no. {[v.who for v in x.lines].index(y['to']) + 1} in Form PAS-4. The Board of Directors of {k.f.name} has allotted you the following shares on {_when(k, 'allot')}:"),
                       kv([["Shares", f"{inr(y['shares'])} {_kind(k)} shares of {rs(k.face or 0)} each, fully paid"], *([] if x.demat else [["Distinctive numbers", _nos(y["nos"])]]), ["Folio", y["folio"] or "[folio]"], ["Price", f"{rs(x.price or 0)} each" + (f", including a premium of {rs(k.premium)}" if k.premium else "")], *([["Amount received", "; ".join(f"{rs(r.amount)} on {day(r.on)}" for r in got)]] if got else [["For", x.given]])]),
                       p("The shares will be credited to your demat account." if x.demat else f"The share certificate will be given to you{f' by {day(by["by"])}' if by else ' within two months of the allotment'}."), *([] if k.pref else [p(f"The new shares rank equally with the present {x.cls.lower()} shares from the date of allotment.")]))

    return _all([one(y) for y in k.rows])


def paid_back(k: Case) -> list[E]:
    why = k.gone["why"] if k.gone else "[the reason of the Board]"

    def one(i: int) -> list[E]:
        r = next((y for y in k.back if y.who == i), None)
        got = [y for y in k.money if y.who == i]
        sum_ = sum((y.amount for y in got), D(0))
        more = interest(k, i, r.on if r else k.f.today)
        return _letter(k, i, "Your application money is paid back", p(f"We received your application for {k.x.cls.lower()} shares and {joined([f'{rs(y.amount)} on {day(y.on)}' for y in got])}. The shares were not allotted, for this reason: {why.rstrip('.')}."),
                       p(f"We have paid back {rs(sum_)} to the same bank account on {day(r.on) if r else '[date of payment]'}, reference {(r.ref if r else '') or '[bank reference]'}."), *([p(f"Interest at 12% a year from the end of the 60th day, {rs(more)}, is paid with it under section 42(6) of the Companies Act, 2013.")] if more else []))

    return _all([one(i) for i in dict.fromkeys(y.who for y in k.money)])


def register(k: Case) -> list[E]:
    f, x = k.f, k.x
    out = _top(k, "REGISTER OF MEMBERS, FORM MGT-1", "Section 88(1)(a) of the Companies Act, 2013 and rule 3 of the Companies (Management and Administration) Rules, 2014")
    for y in k.rows:
        i = y["to"]
        was = k.before.held(i, x.cls)
        out += [h(f"Folio {y['folio'] or '[folio]'}"), kv([["Name", f.who(i)], ["Address", k.man(i, "address", "address")], ["Father’s name", k.man(i, "father", "father’s name") if (f.people.get(i) or {}).get("kind") != "body" else "-"], ["PAN, email, occupation, nationality", ", ".join(k.man(i, n, ask) for n, ask in (("pan", "PAN"), ("email", "email"), ("occupation", "occupation"), ("nationality", "nationality")))], *([] if was else [["Became a member on", _when(k, "allot")]])]),
                t([["Date", "How", "Number", "Distinctive numbers", "Certificate", "Balance"], [dmy(k.allot["on"]) if k.allot else "", "Allotment, private placement", inr(y["shares"]), "Demat" if x.demat else _nos(y["nos"]), "-" if x.demat else y["cert"], inr(was + y["shares"])]], [2.4, 3.8, 1.9, 3.3, 2.5, 2.1], right=(2, 5))]
    return out


def papers(k: Case) -> list[Paper]:
    offer, after = "Offer", "After the allotment"
    out = [Paper(f"pas4-{y.who}", f"Offer letter no. {n}, Form PAS-4, {k.f.who(y.who)}", offer, lambda i=y.who: pas4(k, i), False) for n, y in enumerate(k.x.lines, 1)]
    if "lost" in (k.done("board"), k.done("general")):
        return []
    out.append(Paper("pas5", "Record of the offer, Form PAS-5", offer, lambda: pas5(k), False, later="" if k.sent else "After the letters are sent"))
    if k.refunds:
        return [*out, Paper("back", "Letters with the money paid back, one for each", "Money paid back", lambda: paid_back(k))]
    if k.gone:
        return out
    wait = "" if k.done("allot") == "passed" else "After the allotment is recorded"
    return [*out, Paper("forms", "Details for Forms MGT-14 and PAS-3", after, lambda: forms(k), later="" if k.done("general") == "passed" else "After the special resolution"), Paper("allottees", "List of allottees, for Form PAS-3", after, lambda: allottees(k), False, later=wait), Paper("letters", "Letters of allotment, one for each", after, lambda: allotted(k), later=wait), Paper("entry", "Entry in the register of members", after, lambda: register(k), False, later=wait)]


def parts(k: Case) -> list[str]:
    return ["general", "allot"]
