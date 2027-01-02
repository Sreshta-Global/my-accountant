"""Calls on shares and their forfeiture: what is typed, the order of the steps, the checks, the words for its Board meetings, and the papers.

Read on 2 January 2027: sections 49, 50 and 179(3)(a) of the Companies Act, 2013, and Table F of its Schedule I, regulations 13 to 18, 28 to 34 and 55. Forfeiture stands only on the articles of the company. What isn't known stays as a [mark]."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP
from typing import Annotated, Literal

from pydantic import Field, field_validator

from app.roc.paper import BR, E, c, h, p, sign, t
from app.roc.record import D, Money, Pid, State, Text, Typed, dmy, inr, join, said
from app.roc.yearly import File, Item, Long, Paper, _for, day, joined, letterhead, rs

KEPT = {"call": "Resolution of the earlier call, or the terms of issue", "proof": "Proof that the letters and notices were delivered", "bank": "Bank statement that shows what was paid", "declaration": "Signed declaration of forfeiture", "certificate": "Old share certificate, given back", "transfer": "Signed transfer of the forfeited shares", "other": "Other papers"}
ASIDE = ()
WORD = "the call, the notice, the forfeiture or what was done after it"
DAYS = 14
PARTS = ("board", "warn", "take", "after")  # its Board meetings: the call, the notice, the forfeiture, and what is done with the shares
ITEM = {"board": "call", "warn": "call_warn", "take": "call_take", "after": "call_after"}
PART_NAMES = {"board": "the call", "warn": "the notice", "take": "the forfeiture", "after": "the forfeited shares"}
#    what the article is on: (its number in Table F, what it says)
ARTICLES = {"call": ("13", "Calls on shares"), "interest": ("16", "Interest on a late call"), "fixed": ("17 and 34", "Money due on a fixed day"), "notice": ("28 and 29", "Notice before forfeiture"), "take": ("30", "Forfeiture by the Board"), "dispose": ("31", "Re-issue, or cancelling a forfeiture"), "owes": ("32", "What the former holder still owes"), "declare": ("33", "Declaration, and transfer to the new holder")}
LATE = D(10)


class Call(Typed):
    """What is typed of the call. Nothing is needed to save it; the checks tell what is missing."""
    why: Literal["call", "made", "fixed"] = "call"  # the Board will make it, it was made before, or the day was fixed by the terms of issue
    cls: Text = ""
    now: Money | None = None  # paid on each share till now
    each: Money | None = None  # asked on each
    name: Annotated[Text, Field(max_length=40)] = "first call"
    made_on: date | None = None  # when the Board made it, for one made before
    pay_by: date | None = None
    rate: Annotated[D, Field(ge=0, le=10, max_digits=5, decimal_places=2)] = LATE
    purpose: Long = ""
    only: list[Pid] = Field(default=[], max_length=500)  # those who have not paid, for money asked before
    table_f: bool = True
    articles: dict[str, Annotated[Text, Field(max_length=60)]] = {}
    read: bool = False  # the articles were read, and allow this
    bank: Annotated[Text, Field(max_length=300)] = ""
    by: Pid | None = None  # signs the letters

    @field_validator("articles")
    @classmethod
    def _known(cls, v: dict) -> dict:
        return {k: x for k, x in v.items() if k in ARTICLES and x}


class Went(Typed):
    """A letter or a notice, and when it got there."""
    who: Pid
    on: date
    how: Literal["Speed post", "Registered post", "Courier", "By hand", "Email"] = "Speed post"
    ref: Annotated[Text, Field(max_length=60)] = ""
    got: date | None = None


class Receipt(Typed):
    who: Pid
    on: date
    amount: Annotated[Money, Field(gt=0)]  # of the call itself
    interest: Money = D(0)
    ref: Annotated[Text, Field(max_length=60)] = ""


class Fate(Typed):
    """What becomes of the forfeited shares of one holder."""
    who: Pid
    what: Literal["reissue", "keep", "cancel"]
    to: Pid | None = None
    price: Money | None = None  # each
    paid: Money | None = None  # counted as paid up on each
    on: date | None = None  # when the price came


@dataclass
class Case:
    id: int
    x: Call
    f: File
    before: State  # when the call was made
    board: dict | None = None
    warn: dict | None = None
    take: dict | None = None
    after: dict | None = None
    marks: dict[str, dict] = field(default_factory=dict)
    filed: dict[str, dict] = field(default_factory=dict)  # {certificate number: it was given}
    last: date | None = None  # the day in the notice
    more: list[dict] = field(default_factory=list)  # more time given: {on, until}
    letters: list[Went] = field(default_factory=list)
    notices: list[Went] = field(default_factory=list)
    money: list[Receipt] = field(default_factory=list)
    fates: list[Fate] = field(default_factory=list)
    lost: list[dict] = field(default_factory=list)  # {who, shares, nos, paid, certs, rest, demat} forfeited, or that would be
    went: list[dict] = field(default_factory=list)  # {who, what, to, shares, nos, cert} re-issued or given back, or that would be
    bad: dict[str, str] = field(default_factory=dict)  # take, after: why it can't be entered
    entered: dict[int, int] = field(default_factory=dict)  # {who: the entry of the payment}
    others: list[dict] = field(default_factory=list)  # other calls of the company: {name, pay_by}
    general = None
    key = "call"
    keys = ("call", "call_warn", "call_take", "call_after")
    asks = ""
    parts = PARTS

    @property
    def main(self) -> str:
        return "board" if self.x.why == "call" else "warn"

    @property
    def face(self) -> D | None:
        k = self.before.classes.get(self.x.cls)
        return D(str(k["face"])) if k else None

    @property
    def lines(self) -> dict[int, dict]:
        """{who: {shares, nos, due}}: everyone who holds shares with so much paid, and who has to pay."""
        out: dict[int, list] = {}
        for y in self.before.lots:
            if y.cls == self.x.cls and y.paid == self.x.now and (self.x.why == "call" or y.who in self.x.only):
                out.setdefault(y.who, []).append((y.a, y.b))
        return {i: {"shares": (n := sum(b - a + 1 for a, b in z)), "nos": join(z), "due": n * (self.x.each or D(0))} for i, z in out.items()}

    @property
    def number(self) -> int:
        return sum(y["shares"] for y in self.lines.values())

    @property
    def total(self) -> D:
        return sum((y["due"] for y in self.lines.values()), D(0))

    @property
    def share(self) -> str:
        return f"{self.x.cls.lower() or '[class]'} share{'' if self.number == 1 else 's'}"

    @property
    def title(self) -> str:
        what = {"call": self.x.name.capitalize(), "made": self.x.name.capitalize(), "fixed": "Money due"}[self.x.why]
        return f"{what} on {self.x.cls.lower() or '[class]'} shares"

    @property
    def begins(self) -> date | None:
        m = self.take or self.warn or self.board
        return m["on"] if m else None

    def done(self, part: str) -> str | None:
        return (self.marks.get(part) or {}).get("result")

    def stands(self, part: str) -> bool:
        """Its meeting was held, and did not say no. While a passed work is changed the decisions are entered again, one after the other."""
        m = getattr(self, part)
        return bool(m and m["held"] and self.done(part) != "lost")

    def came(self, who: int, until: date | None = None) -> D:
        return sum((y.amount for y in self.money if y.who == who and (until is None or y.on <= until)), D(0))

    def full(self, who: int, until: date | None = None) -> bool:
        y = self.lines.get(who)
        return bool(y and y["due"] and self.came(who, until) >= y["due"])

    def owing(self, until: date | None = None) -> list[int]:
        return [i for i in self.lines if not self.full(i, until)]

    def paid_on(self, who: int) -> date | None:
        """The day the last part of it came."""
        sum_ = D(0)
        for y in sorted((y for y in self.money if y.who == who), key=lambda y: y.on):
            sum_ += y.amount
            if sum_ >= self.lines[who]["due"]:
                return y.on
        return None

    @property
    def taken(self) -> set[int]:
        return {y["who"] for y in self.lost} if self.done("take") == "passed" else set()

    @property
    def to_enter(self) -> list[int]:
        """Paid in full, and not in the register yet."""
        return [i for i in self.lines if i not in self.taken and i not in self.entered and self.full(i)]

    @property
    def until(self) -> date | None:
        """The last day to pay, with the time given later."""
        return date.fromisoformat(self.more[-1]["until"]) if self.more else self.last

    def interest(self, who: int, on: date) -> D:
        """Simple interest on what was not paid, from the day it was due."""
        y, due, out = self.lines.get(who), self.x.pay_by, D(0)
        if not y or not due:
            return out
        at, left = due, y["due"]
        for z in sorted((z for z in self.money if z.who == who), key=lambda z: z.on):
            if z.on > on:
                break
            if z.on > at:
                out += left * self.x.rate * (z.on - at).days / 36500
                at = z.on
            left = max(D(0), left - z.amount)
        out += left * self.x.rate * max(0, (on - at).days) / 36500
        return out.quantize(D("0.01"), ROUND_HALF_UP)

    def art(self, key: str) -> str:
        n = ARTICLES[key][0] if self.x.table_f else self.x.articles.get(key) or f"[article on {ARTICLES[key][1][0].lower() + ARTICLES[key][1][1:]}]"
        return n if not n[:1].isdigit() else f"article{'s' if ' ' in n or ',' in n else ''} {n}"

    def man(self, i: int, key: str, ask: str) -> str:
        return (self.f.people.get(i) or {}).get(key) or f"[{ask}]"

    def folio(self, i: int) -> str:
        return (self.f.people.get(i) or {}).get("folio") or "[folio]"

    def fate(self, who: int) -> Fate | None:
        return next((y for y in self.fates if y.who == who), None)

    @property
    def moving(self) -> list[Fate]:
        return [y for y in self.fates if y.what != "keep" and (not self.lost or y.who in {z["who"] for z in self.lost})]


def lacks(k: Case, part: str = "") -> list[str]:
    """Without these the meeting can't be recorded."""
    x = k.x
    need = [("the class of shares", x.cls), ("how much is paid on each share till now", x.now), ("how much is asked on each share", x.each or None), ("the last day to pay", x.pay_by), ("who signs", x.by), ("that the articles were read and allow this", x.read or None)]
    if x.why == "made":
        need.append(("the day the Board made the call", x.made_on))
    if x.cls and x.now is not None:
        need.append(("the members who have to pay", k.lines or None))
    if not x.table_f:
        need += [(f"the article on {v[1][0].lower() + v[1][1:]}", x.articles.get(n)) for n, v in ARTICLES.items() if n != "fixed" or x.why == "fixed"]
    if part == "warn":
        need.append(("the last day to pay under the notice", k.last))
    if part == "after":
        for y in k.fates:
            if y.what == "reissue":
                need += [(f"{text} for the shares of {k.f.who(y.who)}", v) for text, v in (("the new holder", y.to), ("the price", y.price), ("how much is counted as paid", y.paid))]
    return [text for text, v in need if v in (None, "", [], {})]


def _served(k: Case, who: int) -> Went | None:
    return next((y for y in k.notices if y.who == who), None)


def bad(k: Case, on: date, part: str = "") -> str | None:
    """Why it can't be entered for a meeting of this day."""
    x, part = k.x, part or k.main
    if x.each is not None and x.now is not None and k.face is not None and x.now + x.each > k.face:
        return f"{rs(x.now)} is paid and {rs(x.each)} is asked. That is more than the face value of {rs(k.face)}"
    if part == "board":
        if x.pay_by and x.table_f and x.pay_by < on + timedelta(days=DAYS):
            return f"The members need at least {DAYS} days to pay. For a call of {dmy(on)} the last day can't be before {dmy(on + timedelta(days=DAYS))}"
    elif part == "warn":
        if x.why == "call" and not k.stands("board"):
            return "The Board makes the call first"
        if x.pay_by and on <= x.pay_by:
            return f"The money can be paid until {dmy(x.pay_by)}. The notice comes after that day"
        if k.last and k.last < on + timedelta(days=DAYS):
            return f"The notice gives at least {DAYS} more days. For a meeting of {dmy(on)} the last day can't be before {dmy(on + timedelta(days=DAYS))}"
        if not k.owing(on):
            return "Everyone has paid, so no notice is needed"
    elif part == "take":
        if not k.stands("warn"):
            return "The Board approves the notice first"
        if not k.owing(on):
            return "Everyone has paid, so nothing can be forfeited"
        for i in k.owing(on):
            y = _served(k, i)
            if y is None:
                return f"Type first when the notice to {k.f.who(i)} was sent, under Notice"
            if y.got is None:
                return f"Type first when the notice reached {k.f.who(i)}, under Notice. Without that a forfeiture does not stand"
            if k.last and y.got + timedelta(days=DAYS) > k.last:
                return f"The notice reached {k.f.who(i)} on {dmy(y.got)}, less than {DAYS} days before {dmy(k.last)}. A new notice is needed"
        if k.until and on <= k.until:
            return f"The money can be paid until {dmy(k.until)}. The Board can forfeit only after that day"
        return k.bad.get("take")
    elif part == "after":
        if not k.stands("take"):
            return "The Board forfeits the shares first"
        if k.take and on < k.take["on"]:
            return f"The shares were forfeited on {dmy(k.take['on'])}. This meeting comes after that"
        if not k.moving:
            return "Choose first what is done with the shares"
        for y in k.moving:
            if y.what == "reissue" and y.on and y.on > on:
                return f"The price for the shares of {k.f.who(y.who)} came on {dmy(y.on)}, after the meeting of {dmy(on)}"
            if y.what == "cancel" and y.to:
                return "A cancelled forfeiture gives the shares back to the same holder"
        return k.bad.get("after")
    return None


def floor(k: Case, y: Fate) -> D | None:
    """The lowest price on each: with what the former holder paid it has to reach what is counted as paid."""
    return None if y.paid is None or k.x.now is None else max(D(0), y.paid - k.x.now)


def checks(k: Case) -> list[dict]:
    x, f, out, today = k.x, k.f, [], k.f.today
    add = lambda ok, text: out.append({"ok": ok, "text": text})
    if miss := lacks(k):
        add(None, f"Still to type: {joined(miss)}")
    if k.face is not None and not any(y.cls == x.cls and y.paid < k.face for y in k.before.lots):
        add(False, f"All {x.cls.lower()} shares are fully paid in the company record. Fully paid shares can't be called on or forfeited. If money is still due, correct the allotment there, with what was paid on each share")
    elif k.lines:
        add(True, "These shares are not fully paid. Fully paid shares can't be forfeited")
    add(x.read or None, f"The articles allow calls and forfeiture{', with the numbers of Table F' if x.table_f else ''}" if x.read else "Read the articles first. Shares can be forfeited only if they allow it")
    part = next((n for n in PARTS if (n != "board" or x.why == "call") and not k.done(n)), None)
    if part and part != "after" and (m := getattr(k, part)) and (why := bad(k, m["on"], part)):
        add(False, why)
    if x.each and k.face:
        if x.why == "call" and not k.done("board"):
            quarter = x.each * 4 <= k.face
            add(quarter or (False if x.table_f else None), f"{rs(x.each)} is {'not ' if quarter else ''}more than one-fourth of {rs(k.face)}, the most for one call under Table F" + ("" if quarter else ". Use a smaller call, or an article that allows more"))
            near = [y for y in k.others if y["pay_by"] and x.pay_by and abs((x.pay_by - y["pay_by"]).days) < 30]
            add(not near, "No other call within a month" if not near else f"Another call is to be paid by {dmy(near[0]['pay_by'])}. Table F asks for a month between two calls")
            rest = sorted({y.paid for y in k.before.lots if y.cls == x.cls and y.paid < k.face and y.paid != x.now})
            add(True, f"The same call for every {x.cls.lower()} share with {rs(x.now or 0)} paid, as section 49 asks") if not rest else add(None, f"Other {x.cls.lower()} shares have {joined([rs(v) for v in rest])} paid. A call has to be uniform for shares of the same class, section 49. Look if they need a call too")
        if k.done("board") == "passed" and x.why == "call":
            late = [f.who(y.who) for y in k.letters if x.pay_by and y.on + timedelta(days=DAYS) > x.pay_by]
            if late:
                add(False, f"The call letter of {joined(late)} went less than {DAYS} days before the last day")
    if any(y.cert is None and y.cls == x.cls and y.who in k.lines for y in k.before.lots):
        add(False, "Some of these shares are in demat. The depository moves them on an instruction of the company. Record it here on the day its statement shows")
    own = {d["who"] for d in f.board(today)}
    if k.lines:
        sit = [f.who(i) for i in (k.owing() or k.lines) if i in own]
        add(None if sit else True, f"{joined(sit)} {'is a Director' if len(sit) == 1 else 'are Directors'} and interested, so {'does' if len(sit) == 1 else 'do'} not count or vote on this at the Board meeting" if sit else "No Director holds the shares that are not paid")
    if k.lost and not k.done("after"):
        stay = {y.who for y in f.at(today).lots} - (set() if k.done("take") else {y["who"] for y in k.lost if f.at(today).held(y["who"]) <= y["shares"]})
        if k.done("take") or k.warn:
            add(len(stay) >= 2, f"{len(stay)} member{'' if len(stay) == 1 else 's'} {'stays' if len(stay) == 1 else 'stay'} after the forfeiture. A private company needs 2")
    for y in k.notices:
        if k.last and y.got and not k.done("take"):
            n = (k.last - y.got).days
            add(n >= DAYS, f"{f.who(y.who)} had {n} days from the delivery of the notice. At least {DAYS} are needed")
        elif not y.got:
            add(False, f"Type when the notice reached {f.who(y.who)}, and keep the proof. Without it a forfeiture can be set aside")
    if part := [f.who(i) for i in k.owing() if k.came(i)]:
        add(None, f"{joined(part)} paid only a part. The notice and the forfeiture then speak of what is left")
    if k.done("take") == "passed" and not k.done("after"):
        for y in k.fates:
            if y.what == "reissue" and y.price is not None and (low := floor(k, y)) is not None:
                add(y.price >= low, f"{rs(y.price)} is {'not ' if y.price >= low else ''}below the lowest price of {rs(low)} for the shares of {f.who(y.who)}")
                add(None, "Compare the price with the fair value. The new holder may have to pay income tax on the difference, if it is above Rs. 50,000")
                add(None, "A sale of old shares, not a new allotment, so Form PAS-3 is usually not filed. Ask about the stamp duty on the transfer")
                if y.to and len({z.who for z in f.at(today).lots} | {y.to}) > 200:
                    add(False, "The company would have more than 200 members")
            if y.what == "cancel":
                add(k.full(y.who) or False, f"{f.who(y.who)} has {'paid the call' if k.full(y.who) else 'not paid the call in full. Add the money first, under Money'}")
    if k.taken:
        add(None, "The forfeiture needs no ROC form. It is shown in the annual return, and in the balance sheet as forfeited shares until they are re-issued")
    if any(not y["done"] and y["by"] < today for y in k.filed.values()):
        add(False, f"The new share certificate was due by {day(min(y['by'] for y in k.filed.values() if not y['done']))}")
    return out


def steps(k: Case, files: dict[str, list]) -> list[dict]:
    """In order: {text, note, by, done, tab}."""
    x, f, out, today = k.x, k.f, [], k.f.today
    add = lambda text, done, note="", by=None, tab="details": out.append({"text": text, "done": bool(done), "note": note, "by": by, "tab": tab, "late": bool(by and not done and by < today)})

    def at(part: str, ask: str) -> str:
        m = getattr(k, part)
        return ask if not m else f"Meeting of {day(m['on'])}" + ("" if k.done(part) or not m["held"] else ", held. Its decision is to be recorded")

    add("The shares, and the money that is due", not lacks(k), f"{inr(k.number)} {k.share}, {rs(x.each)} on each" if k.number and x.each else "")
    if x.why == "call":
        lost = k.done("board") == "lost"
        add("The Board did not make the call" if lost else "Call made by the Board" if k.done("board") else "Board meeting for the call", k.done("board"), at("board", "Only a meeting can make a call, section 179(3)(a)"), None, "call")
        if lost:
            return out
        have = {y.who for y in k.letters}
        add("Call letters sent", k.lines and all(i in have for i in k.lines), f"{len(have)} of {len(k.lines)} sent. At least {DAYS} days before the last day", x.pay_by - timedelta(days=DAYS) if x.pay_by and k.done("board") else None, "call")
    owe, warned = k.owing(), k.done("warn")
    got = sum((y.amount for y in k.money), D(0))
    over = bool(x.pay_by and today > x.pay_by)
    add("Money received" if not (owe and warned) else "Money not received in full", not owe and k.lines or warned, f"{rs(got)} of {rs(k.total)}" + (f". Not paid by {joined([f.who(i) for i in owe])}" if owe and over and k.lines else "") if k.total else "", x.pay_by if not warned else None, "money")
    if k.to_enter or k.entered:
        add("Payments in the register of members", not k.to_enter, f"{joined([f.who(i) for i in (k.to_enter or k.entered)])}. The amount paid on each share goes up", None, "money")
    if not owe and not k.done("take") and k.lines:
        return out
    lost = warned == "lost"
    add("The Board decided on no notice" if lost else "Notice approved by the Board" if warned else "Board meeting for the notice", warned, at("warn", "After the last day to pay"), None, "notice")
    if lost:
        return out
    need = [y["who"] for y in k.lost] if k.taken else owe
    have = {y.who for y in k.notices if y.got}
    add("Notice delivered", need and all(i in have for i in need), f"{len(have)} of {len(need)}. With the amount, the last day and the warning" + (f". Last day to pay: {day(k.until)}" if k.until else ""), k.last - timedelta(days=DAYS) if k.last and warned else None, "notice")
    lost = k.done("take") == "lost"
    add("Not forfeited" if lost else "Shares forfeited" if k.done("take") else "Board meeting for the forfeiture", k.done("take"), at("take", f"After {day(k.until)}, only if the money has not come" if k.until else "Only if the money has not come"), None, "forfeiture")
    if lost:
        return out
    known = bool(k.fates) and all(k.fate(y["who"]) for y in k.lost)
    add("What is done with the shares", k.taken and known, "Re-issue them, keep them for now, or cancel the forfeiture", None, "reissue")
    if k.moving or k.done("after"):
        lost = k.done("after") == "lost"
        add("Not approved by the Board, so the company keeps them" if lost else {1: "Shares re-issued", 2: "Forfeiture cancelled"}.get(1 if any(y.what == "reissue" for y in k.moving) else 2, "") if k.done("after") else "Board meeting for the forfeited shares", k.done("after"), at("after", "After the forfeiture"), None, "reissue")
        if lost:
            return out
        if k.filed:
            add("New share certificate given", all(y["done"] for y in k.filed.values()), "With the same distinctive numbers", min(y["by"] for y in k.filed.values()), "reissue")
    return out


def state(k: Case, files: dict[str, list]) -> dict:
    left = next((s for s in steps(k, files) if not s["done"]), None)
    if left is None:
        if "lost" in (k.done("board"), k.done("warn"), k.done("take")):
            text = "No call" if k.done("board") == "lost" else "No notice" if k.done("warn") == "lost" else "Not forfeited"
        else:
            text = "All paid" if not k.taken else "Kept by the company" if k.done("after") != "passed" else "Finished"
        return {"text": text, "by": None, "late": False, "open": False}
    return {"text": left["text"], "by": left["by"], "late": left["late"], "open": True}


def agenda(k: Case, part: str) -> list[Item]:
    sit = {d["who"] for d in k.f.board(k.f.today)}
    who = {"board": list(k.lines), "warn": k.owing(), "take": k.owing(), "after": [i for y in k.moving for i in (y.who, y.to) if i]}[part]
    return [Item(key=ITEM[part], work=k.id, interested=[i for i in dict.fromkeys(who) if i in sit])]


# ---- entries for the company record ---------------------------------------------------------------------------------------------------------------
def _typed(xs) -> str:
    return "; ".join(f"{a}-{b}" for a, b in xs)


def paid_entry(k: Case, who: int) -> dict:
    y = k.lines[who]
    return {"cls": k.x.cls, "who": who, "shares": y["shares"], "nos": _typed(y["nos"]), "each": str(k.x.each), "name": k.x.name if k.x.why != "fixed" else "Money due on a fixed day"}


def take_entry(k: Case, who: int) -> dict:
    y = k.lines[who]
    return {"how": "forfeited", "cls": k.x.cls, "giver": who, "shares": y["shares"], "nos": _typed(y["nos"])}


def after_entry(k: Case, y: Fate, cert: str = "") -> tuple[str, dict]:
    z = k.lines[y.who]
    base = {"cls": k.x.cls, "shares": z["shares"], "nos": _typed(z["nos"]), "demat": any(a.cert is None and a.who == y.who and a.cls == k.x.cls for a in k.before.lots), "cert": cert}
    if y.what == "cancel":
        return "restore", {**base, "who": y.who, "paid": str(k.x.now + k.x.each if k.full(y.who) else k.x.now)}
    return "reissue", {**base, "to": y.to, "price": str((y.price or D(0)) * z["shares"]), "paid": str(y.paid)}


def facts(k: Case) -> tuple:
    """What the company record has of it. While this stays, only papers change."""
    ok = k.x.each and k.x.now is not None
    return (k.x.why, [paid_entry(k, i) | {"on": k.paid_on(i)} for i in k.entered if i in k.lines] if ok else [], [take_entry(k, i) for i in (k.owing(k.take["on"]) if k.take and k.done("take") == "passed" else [])] if ok else [], [after_entry(k, y) for y in k.moving if y.who in k.lines] if ok and k.done("after") == "passed" and not lacks(k, "after") else [])


# ---- words for the meetings ---------------------------------------------------------------------------------------------------------------
def _signs(k: Case, on: date) -> str:
    who = [d["who"] for d in k.f.board(min(on, k.f.today))][:2]
    return joined([f"{k.f.who(i)} (DIN {k.f.people[i]['din'] or '[DIN]'})" for i in who if i in k.f.people]) or "[two Directors]"


def nos(xs) -> str:
    return said(xs).replace(",", "") or "[numbers]"


def _each(v: D | None, ask="amount") -> str:
    return rs(v) if v is not None else f"[{ask}]"


def _money_name(k: Case) -> str:
    return f"the {k.x.name}" if k.x.why != "fixed" else "the money that the terms of issue made payable on a fixed day"


def _due(k: Case, i: int, until: date | None = None) -> str:
    """Rs. 5,000, the first call of Rs. 2.50 on each of 2,000 shares"""
    y = k.lines[i]
    left = y["due"] - k.came(i, until)
    part = f"{rs(left)}, left of {rs(y['due'])} for" if k.came(i, until) else f"{rs(left)},"
    return f"{part} {_money_name(k)} of {_each(k.x.each)} on each of {inr(y['shares'])} shares" if k.x.why != "fixed" else f"{part} {_each(k.x.each)} on each of {inr(y['shares'])} shares, due by the terms of issue"


def words(k: Case, m: dict, key: str) -> dict[str, str]:
    """{title, note, minutes, resolution} of an item on the agenda."""
    x, f = k.x, k.f
    give = lambda title, note="", minutes="", resolution="": {"title": title, "note": note, "minutes": minutes, "resolution": resolution}
    do = f"{_signs(k, m['on'])}, Directors, are severally authorised to"
    d = lambda v, ask="date": day(v) if v else f"[{ask}]"
    cls, face, each = x.cls.lower() or "[class]", _each(k.face, "face value"), _each(x.each, "amount of the call")
    n = inr(k.number) if k.number else "[number]"
    every = join([z for y in k.lines.values() for z in y["nos"]])
    rate = f"{x.rate.normalize():f}% a year"
    arts = "the articles of association of the Company"
    if key == "call":
        who = joined([f"{inr(y['shares'])} held by {f.who(i)}" for i, y in k.lines.items()][:12]) + (f" and {len(k.lines) - 12} other members" if len(k.lines) > 12 else "")
        why = f" The money is needed for {x.purpose.strip().rstrip('.')}." if x.purpose.strip() else " [What the money is needed for.]"
        late = f"RESOLVED FURTHER THAT under {k.art('interest')}, interest at {rate} be charged on any amount not paid by that day, from that day to the day of payment.\n" if x.rate else ""
        return give(f"{x.name.capitalize()} on partly paid {cls} shares", f"To make a call of {each} on each of the {n} {cls} shares on which {_each(x.now)} is paid.",
                    f"The Chairperson informed the Board that {n} {cls} shares of {face} each are paid up to {_each(x.now)} each: {who or '[the holders]'}.{why}\nThe Board noted that {k.art('call')} of {arts} allows this call, and that it is the same for all shares of this class on which {_each(x.now)} is paid, as section 49 of the Companies Act, 2013 requires.",
                    f"RESOLVED THAT under section 179(3)(a) and section 49 of the Companies Act, 2013, and {k.art('call')} of {arts}, a {x.name} of {each} on each of the {n} {cls} shares of {face} each with distinctive numbers {nos(every)}, for {rs(k.total) if k.total else '[amount]'} in all, is made on the members who hold them, to be paid on or before {d(x.pay_by)} by bank transfer to the account of the Company.\n{late}RESOLVED FURTHER THAT the draft call letter is approved, and that {do} sign it and send it to each of these members at least fourteen days before the day of payment.")
    if key == "call_warn":
        owe, last = k.owing(m["on"]), d(k.last, "last day to pay")
        paid = [f"{f.who(i)} paid {rs(k.came(i, m['on']))}" for i in k.lines if i not in owe]
        who = joined([f"{f.who(i)} (Folio {k.folio(i)})" for i in owe]) or "[the member]"
        what = "; ".join(f"{f.who(i)} (Folio {k.folio(i)}) has not paid {_due(k, i, m['on'])}, distinctive numbers {nos(k.lines[i]['nos'])}" for i in owe) or "[who has not paid, and how much]"
        law = f"{k.art('notice')}" + (f", with {k.art('fixed')}," if x.why == "fixed" else "")
        each_ = [f"{f.who(i)} (Folio {k.folio(i)}) to pay {_due(k, i, m['on'])}, distinctive numbers {nos(k.lines[i]['nos'])}" for i in owe]
        ask = f"a notice be served on {each_[0] if each_ else '[the member, the amount and the shares]'}" if len(each_) < 2 else f"a notice be served on each of the following, to pay what is due: {'; '.join(each_)}"
        return give("Money not paid on shares, and notice before forfeiture", f"To note the money received, and to decide on a notice to {who}, who {'has' if len(owe) < 2 else 'have'} not paid.",
                    (f"The Board noted that {joined(paid)}. " if paid else "") + f"{what}. It was due on {d(x.pay_by)}." + (f" The Board made this call on {d(x.made_on)}." if x.why == "made" else ""),
                    f"RESOLVED THAT under {law} of {arts}, {ask}" + (f", with interest at {rate} from {d(x.pay_by)}," if x.rate else "") + f" on or before {last}, which is not earlier than fourteen days from the day the notice is served.\nRESOLVED FURTHER THAT the notice state that if the money is not paid on or before that day, the shares on which it is due will be liable to be forfeited.\nRESOLVED FURTHER THAT {do} sign the notice and to serve it with proof of delivery.")
    if key == "call_take":
        owe = k.owing(m["on"])
        by = {y["who"]: y for y in k.lost}
        told = joined([f"{f.who(i)} on {d(y.got if (y := _served(k, i)) else None, 'day of delivery')}" for i in owe]) or "[the member, and the day]"
        sent = sorted({y.on for i in owe if (y := _served(k, i))})
        more = f" The Board gave more time until {d(k.until)}." if k.more else ""
        line = lambda i: f"{inr(k.lines[i]['shares'])} {cls} shares of {face} each, distinctive numbers {nos(k.lines[i]['nos'])}" + (f", share certificate no. {joined(by[i]['certs'])}" if i in by and by[i]["certs"] else "") + f", held by {f.who(i)} (Folio {k.folio(i)})"  # noqa: E731
        certs = [n_ for y in by.values() for n_ in y["certs"]]
        rest = [f"share certificate no. {new} be issued to {f.who(y['who'])} for what is left of certificate no. {old}" for y in by.values() for old, new in y["rest"].items()]
        each_ = f"on which {_each(x.now)} each is paid"
        return give("Forfeiture of shares", f"To decide on the forfeiture of {inr(sum(k.lines[i]['shares'] for i in owe)) if owe else '[number]'} {cls} shares held by {joined([f.who(i) for i in owe]) or '[the member]'}, for money not paid.",
                    f"The Board noted that the notice dated {joined([day(v) for v in sent]) or '[date of the notice]'} was delivered to {told}, and that it asked for payment on or before {d(k.last, 'last day in the notice')}.{more} The proof of delivery and the bank account of the Company were placed before the meeting. {joined([f'{f.who(i)} has not paid {_due(k, i, m["on"])}' for i in owe]) or '[who has not paid]'}.\nThe Board noted that {arts} allow the forfeiture.",
                    f"RESOLVED THAT under {k.art('take')} of {arts}, " + (";\n".join(line(i) for i in owe).replace(";\n", "; and ") or "[the shares and the holder]") + f", {each_}, are forfeited from today for non-payment of {_money_name(k)} of {each} on each, with all dividends declared on them and not paid before today.\n"
                    + (f"RESOLVED FURTHER THAT share certificate no. {joined(certs)} {'are' if len(certs) > 1 else 'is'} cancelled, and that {joined([f.who(i) for i in owe])} be asked to return {'them' if len(certs) > 1 else 'it'}" + (f", and that {joined(rest)}" if rest else "") + ".\n" if certs else "")
                    + f"RESOLVED FURTHER THAT {joined([f'{f.who(i)} remains liable to pay {rs(k.lines[i]["due"] - k.came(i, m["on"]))}' for i in owe]) or '[the former holder] remains liable'} under {k.art('owes')}" + (f", with interest at {rate} from {d(x.pay_by)}" if x.rate else "") + f".\nRESOLVED FURTHER THAT {do} sign the declaration under {k.art('declare')}, to inform the former holder{'s' if len(owe) > 1 else ''}, to enter the forfeiture in the register of members, and to do all that is needed for this.")
    new, back = [y for y in k.moving if y.what == "reissue"], [y for y in k.moving if y.what == "cancel"]
    cert = {y["who"]: y["cert"] for y in k.went}
    what = lambda y: f"{inr(k.lines[y.who]['shares'])} {cls} shares of {face} each, distinctive numbers {nos(k.lines[y.who]['nos'])}, forfeited on {d(k.take['on'] if k.take else None)}" if y.who in k.lines else "[the forfeited shares]"  # noqa: E731
    whom = lambda y: f"{f.who(y.to)}" + (f" (Folio {k.folio(y.to)})" if y.to and (f.people.get(y.to) or {}).get("folio") else "") if y.to else "[the new holder]"  # noqa: E731
    full = lambda y: "fully paid" if y.paid is not None and y.paid == k.face else f"paid up to {_each(y.paid)} each"  # noqa: E731
    title = "Re-issue of forfeited shares" if new and not back else "Cancelling a forfeiture" if back and not new else "Forfeited shares: re-issue, and cancelling" if new else "Forfeited shares"
    note, says, res = [], [], []
    for y in new:
        n_ = k.lines[y.who]["shares"] if y.who in k.lines else 0
        note.append(f"To dispose of {inr(n_)} forfeited {cls} shares to {whom(y)} at {_each(y.price, 'price')} each.")
        says.append(f"The Board noted that the {inr(n_)} {cls} shares that {f.who(y.who)} held, forfeited on {d(k.take['on'] if k.take else None)}, are not disposed of yet, and that {whom(y)} has offered {_each(y.price, 'price')} for each. {_each(x.now)} each was received on them before. The lowest price is {_each(floor(k, y), 'lowest price')} each." + (f" {rs(y.price * n_)} was received from {f.who(y.to)} on {day(y.on)}." if y.on and y.price is not None and y.to else " [When the price was received.]"))
        res.append(f"RESOLVED THAT under {k.art('dispose')} of {arts}, the {what(y)}, be disposed of to {whom(y)} at {_each(y.price, 'price')} each, for {rs(y.price * n_) if y.price is not None else '[amount]'} in all, credited as {full(y)}.")
        res.append(f"RESOLVED THAT under {k.art('declare')}, {do} execute the transfer of these shares in favour of {f.who(y.to) if y.to else '[the new holder]'}, who be entered in the register of members as their holder" + (f", and that share certificate no. {cert[y.who]} be issued for them" if cert.get(y.who) else "") + ", and that any stamp duty on the transfer be paid.")
    for y in back:
        full_ = k.full(y.who)
        got = f"has paid {rs(k.came(y.who))}" + (f" on {day(k.paid_on(y.who))}" if full_ else "")
        note.append(f"To cancel the forfeiture of the shares of {f.who(y.who)}.")
        says.append(f"The Board noted that {f.who(y.who)} {got if k.came(y.who) else '[what the holder paid, and when]'}, and that the shares are not disposed of yet.")
        res.append(f"RESOLVED THAT under {k.art('dispose')} of {arts}, as {f.who(y.who)} {got if k.came(y.who) else '[what the holder paid, and when]'}, the forfeiture of {what(y).replace(', forfeited on', ', decided on')}, is cancelled, and that {f.who(y.who)} be entered again in the register of members as their holder" + (f", with share certificate no. {cert[y.who]}" if cert.get(y.who) else "") + ".")
    res = [r if i == 0 else r.replace("RESOLVED THAT", "RESOLVED FURTHER THAT", 1) for i, r in enumerate(res)] or ["RESOLVED THAT [what is done with the forfeited shares]."]
    return give(title, " ".join(note), "\n".join(says), "\n".join(res))


def time_words(k: Case, until: date) -> dict[str, str]:
    """More time to pay, in place of the forfeiture."""
    owe = k.owing(k.take["on"])
    who, sum_ = joined([k.f.who(i) for i in owe]), joined([rs(k.lines[i]["due"] - k.came(i, k.take["on"])) for i in owe])
    sent = sorted({y.on for i in owe if (y := _served(k, i))})
    return {"title": "More time to pay on shares", "note": f"To decide on more time for {who} to pay what is due on the shares.", "minutes": f"The Board noted that {who} {'has' if len(owe) == 1 else 'have'} not paid {sum_}, and decided to give more time.",
            "resolution": f"RESOLVED THAT the time for {who} to pay {sum_}" + (" with interest" if k.x.rate else "") + f" is extended to {day(until)}, and that the notice dated {joined([day(v) for v in sent]) or '[date of the notice]'} remains in force in all other respects."}


# ---- papers -------------------------------------------------------------------------------------------------------------------------------------
def kv(rows: list, a=6.0, b=10.0) -> E:
    return t(rows, [a, b], head=False)


def _top(k: Case, title: str, sub: str = "") -> list[E]:
    return [c(k.f.name.upper(), 14, after=1), c(title, after=1), *([c(sub, 10, False, 10)] if sub else [])]


def _letter(k: Case, i: int, on: date | None, how: str, subject: str, *body: E) -> list[E]:
    f, at = k.f, on or k.f.today
    return [*letterhead(f, at), p(day(at), align="R"), *([p(how, align="L")] if how else []), p(f"To\n{f.who(i)}\n{k.man(i, 'address', 'address')}"), p(f"**Subject: {subject}**", align="L"), p(f"Dear {f.who(i)},", align="L"), *body, p(_for(f), after=0), sign(f.signer(k.x.by, at))]


def _all(parts: list[list[E]]) -> list[E]:
    return [e for n, es in enumerate(parts) for e in ([BR, *es] if n else es)]


def _shares(k: Case, i: int) -> str:
    y = k.lines[i]
    return f"{inr(y['shares'])} {k.x.cls.lower()} shares of {_each(k.face, 'face value')} each, distinctive numbers {nos(y['nos'])}"


def _certs(k: Case, i: int) -> list[str]:
    own = k.lines[i]["nos"]
    return sorted({y.cert for y in k.before.lots if y.who == i and y.cls == k.x.cls and y.cert and any(a <= y.b and y.a <= b for a, b in own)}, key=lambda v: (len(v), v))


def call_letter(k: Case, i: int) -> list[E]:
    x, y = k.x, k.lines[i]
    sent = next((z for z in k.letters if z.who == i), None)
    left = k.face - x.now - x.each if k.face is not None and x.now is not None and x.each is not None else None
    certs = _certs(k, i)
    return _letter(k, i, sent.on if sent else None, "" if not sent else f"By {sent.how.lower().removeprefix('by ')}", f"{x.name.capitalize()} of {_each(x.each)} a share on your {inr(y['shares'])} {x.cls.lower()} shares",
                   p(f"The Board of Directors of {k.f.name} decided on {day(k.board['on']) if k.board else '[date of the meeting]'} to make a {x.name} on the {x.cls.lower()} shares on which {_each(x.now)} is paid. Please pay the amount for your shares:"),
                   kv([["Folio" + (", and share certificate" if certs else ""), k.folio(i) + (f", no. {joined(certs)}" if certs else "")], ["Shares", _shares(k, i)], ["Paid till now", f"{_each(x.now)} each, {rs((x.now or 0) * y['shares'])}"], ["This call", f"{_each(x.each)} each, **{rs(y['due'])}**"], ["Pay on or before", f"**{day(x.pay_by) if x.pay_by else '[last day to pay]'}**"], ["Pay to", x.bank or "[name, number and IFSC of the bank account of the Company]"], *([["Not called yet", f"{rs(left)} each, {rs(left * y['shares'])}"]] if left else [])]),
                   p((f"If the call is not paid by this day, interest at {x.rate.normalize():f}% a year is payable from that day under {k.art('interest')}. " if x.rate else "") + ("You also cannot vote on these shares at a general meeting until it is paid." if x.table_f else "")) if x.rate or x.table_f else p(""),
                   *([p("After the payment, please send the share certificate to us, so that we can write the payment on it.")] if certs else []))


def notice(k: Case, i: int) -> list[E]:
    x, y, z = k.x, k.lines[i], _served(k, i)
    on, last = z.on if z else (k.warn["on"] if k.warn else k.f.today), k.last
    left = y["due"] - k.came(i, on)
    more = k.interest(i, last) if last else None
    certs = _certs(k, i)
    daily = (left * x.rate / 36500).quantize(D("0.01"), ROUND_HALF_UP)
    law = k.art("notice") + (f", with {k.art('fixed')}" if x.why == "fixed" else "")
    return _letter(k, i, on, f"By {z.how.lower().removeprefix('by ')}" + (" with proof of delivery" if "post" in z.how.lower() or z.how == "Courier" else "") if z else "", f"Notice under {law}: pay what is due, or the shares will be liable to be forfeited",
                   p(f"You have not paid {_due(k, i, on)}, which was due on {day(x.pay_by) if x.pay_by else '[the day it was due]'}. The Board of Directors has decided on {day(k.warn['on']) if k.warn else '[date of the meeting]'} to send you this notice under {law} of the articles of association of the Company."),
                   kv([["Folio" + (", and share certificate" if certs else ""), k.folio(i) + (f", no. {joined(certs)}" if certs else "")], ["Shares", _shares(k, i)], ["Not paid", f"{rs(left)}"], *([[f"Interest at {x.rate.normalize():f}% a year, from {day(x.pay_by)} to {day(last)}, {(last - x.pay_by).days} days", rs(more)]] if x.rate and last and x.pay_by else []), ["Total to pay", f"**{rs(left + (more or 0)) if last or not x.rate else '[amount with interest]'}**"], ["Pay on or before", f"**{day(last) if last else '[last day to pay]'}**"], ["Pay to", x.bank or "[name, number and IFSC of the bank account of the Company]"]], 7, 9),
                   *([p(f"If you pay earlier, the interest is counted only up to the day of payment, {rs(daily)} a day.")] if x.rate and daily else []),
                   p(f"**If this amount is not paid on or before {day(last) if last else '[last day to pay]'}, the shares on which it is due will be liable to be forfeited.** After a forfeiture you are no longer a member for these shares, the {rs((x.now or 0) * y['shares'] + k.came(i, on))} you have paid on them is not paid back, and you still have to pay what is due."))


def former(k: Case, i: int) -> list[E]:
    x, z, y = k.x, _served(k, i), next(y for y in k.lost if y["who"] == i)
    on = k.take["on"]
    return _letter(k, i, None, "", f"Your {inr(y['shares'])} {x.cls.lower()} shares are forfeited", p(f"By our notice dated {day(z.on) if z else '[date of the notice]'} we asked you to pay what was due on your shares on or before {day(k.last) if k.last else '[last day]'}." + (f" The Board gave you more time until {day(k.until)}." if k.more else "") + f" It was not paid. The Board of Directors of {k.f.name} has therefore forfeited these shares on {day(on)}:"),
                   kv([["Shares", _shares(k, i)], ["Folio" + (", and share certificate" if y["certs"] else ""), k.folio(i) + (f", no. {joined(y['certs'])}, now cancelled" if y["certs"] else "")], ["Still to be paid by you", rs(k.lines[i]["due"] - k.came(i, on)) + (f", and interest at {x.rate.normalize():f}% a year from {day(x.pay_by)}" if x.rate else "")]]),
                   p(f"From {day(on)} you are not a member of the Company for these shares." + (f" Please return share certificate no. {joined(y['certs'])} within 7 days. It cannot be used any more." if y["certs"] else "")), *([p(f"We enclose share certificate no. {joined(list(y['rest'].values()))} for the shares that you still hold.")] if y["rest"] else []),
                   p("Until the shares are given to another person, the Board may cancel the forfeiture if you pay the full amount with interest. Please write to us soon if you want this."))


def declaration(k: Case) -> list[E]:
    x, f, by = k.x, k.f, k.x.by
    on, n = k.take["on"], 0

    def say(text: str) -> E:
        nonlocal n
        n += 1
        return p(f"{n}.  {text}", .6, after=5)

    es = [*_top(k, "DECLARATION OF FORFEITURE", f"Under {k.art('declare')} of the articles of association"), p(f"I, {f.who(by)}, DIN {k.man(by or 0, 'din', 'DIN')}, residing at {k.man(by or 0, 'address', 'address')}, {f.post(by, on) if by in f.people else 'Director'} of {f.name} (CIN {f.cin or '[CIN]'}), with its registered office at {f.office(on) or '[registered office]'}, solemnly declare:"), say("I make this declaration from the records of the Company.")]
    for y in k.lost:
        i, z = y["who"], _served(k, y["who"])
        es.append(say(f"{_shares(k, i)}" + (f", share certificate no. {joined(y['certs'])}," if y["certs"] else ",") + f" were held by {f.who(i)} (Folio {k.folio(i)}). {_each(x.now)} was paid on each."))
        es.append(say((f"The Board made a {x.name} of {_each(x.each)} on each share on {day(k.board['on'] if k.board else x.made_on)}, payable" if x.why != "fixed" else f"{_each(x.each)} on each share became payable by the terms of issue") + f" on or before {day(x.pay_by)}. " + ("Only a part of it was paid." if k.came(i, on) else "It was not paid.")))
        es.append(say(f"A notice dated {day(z.on) if z else '[date]'} under {k.art('notice')} was delivered on {day(z.got) if z and z.got else '[day of delivery]'}. It asked for payment on or before {day(k.last)}, and said that the shares would be liable to be forfeited if it was not paid." + (f" The Board gave more time until {day(k.until)}." if k.more else "") + " It was not paid in full by then."))
    return [*es, say(f"**These shares were duly forfeited on {day(on)}** by a resolution of the Board."), h("Verification"), p(f"What is stated in paragraphs 1 to {n} is true to my knowledge and from the records of the Company, and nothing material is hidden."), sign(f.signer(by, on), ["Date:", "Place:"]), p("Sign it before a notary or an oath commissioner, on stamp paper of the value needed in the State.")]


def transfer(k: Case, y: Fate) -> list[E]:
    f, z, got = k.f, k.lines[y.who], next((w for w in k.went if w["who"] == y.who), {"cert": ""})
    old = _certs(k, y.who)
    full = "fully paid" if y.paid == k.face else f"{rs(k.face - y.paid)} each still to be called"
    return [*_top(k, "TRANSFER OF FORFEITED SHARES", f"Executed by the Company under {k.art('declare')} of the articles of association"), p(f"{f.name} (CIN {f.cin or '[CIN]'}), with its registered office at {f.office(k.after['on']) or '[registered office]'}, has forfeited the shares below on {day(k.take['on'])}. For {rs(y.price * z['shares'])} received from {f.who(y.to)}, the Company transfers them to {f.who(y.to)}, who agrees to hold them on the terms of the memorandum and articles of association."),
            kv([["Shares", _shares(k, y.who)], ["Former holder", f"{f.who(y.who)}, Folio {k.folio(y.who)}"], *([["Certificate cancelled", f"No. {joined(old)}"]] if old else []), ["New holder", f"{f.who(y.to)}, Folio {k.folio(y.to)}, {k.man(y.to, 'address', 'address')}"], *([["New certificate", f"No. {got['cert']}"]] if got["cert"] else []), ["Price", f"{rs(y.price)} each, {rs(y.price * z['shares'])}"], ["Counted as paid up", f"{rs(y.paid)} each, {full}"], ["Board resolution", day(k.after["on"])]]),
            p(f"Under {k.art('declare')}, {f.who(y.to)} does not have to see how the money is used, and the title is not affected by any irregularity in the forfeiture or the sale."), p("Date:\nPlace:", align="L"), sign([_for(f), "", *f.signer(k.x.by, k.after["on"])], ["New holder", "", f.who(y.to)]), sign(["Witness 1", "Name, address and signature"], ["Witness 2", "Name, address and signature"])]


def new_holder(k: Case, y: Fate) -> list[E]:
    f, x, z, got = k.f, k.x, k.lines[y.who], next((w for w in k.went if w["who"] == y.who), {"cert": ""})
    back = y.what == "cancel"
    i = y.who if back else y.to
    have = f.at(f.today).held(i, x.cls)
    n = f"{inr(z['shares'])} {x.cls.lower()} shares"
    first = f"The Board of Directors of {f.name} has cancelled the forfeiture of your shares on {day(k.after['on'])}, and you are entered again in the register of members as their holder:" if back else f"The Board of Directors of {f.name} has disposed of these forfeited shares to you on {day(k.after['on'])}, and you are entered in the register of members as their holder:"
    paid = (x.now + x.each if k.full(i) else x.now) if back else y.paid
    return _letter(k, i, None, "", f"The forfeiture of your {n} is cancelled" if back else f"{n} in your name", p(first), kv([["Shares", _shares(k, y.who)], ["Paid up", "Fully paid" if paid == k.face else f"{rs(paid)} each"], ["Folio" + (", and new share certificate" if got["cert"] else ""), k.folio(i) + (f", no. {got['cert']}" if got["cert"] else "")], *([] if back else [["Price", f"{rs(y.price)} each, {rs(y.price * z['shares'])}" + (f" received on {day(y.on)}" if y.on else "")]]), [f"Your {x.cls.lower()} shares now", inr(have)]]),
                   *([p("The new share certificate comes with this letter.")] if got["cert"] else [p("The shares are credited to your demat account.")]))


def register(k: Case) -> list[E]:
    """The lines of the register of members for everyone in this work."""
    f, s = k.f, k.f.at(k.f.today)
    who = [i for i in dict.fromkeys([*k.lines, *(y.to for y in k.moving if y.to)])]
    out = _top(k, "REGISTER OF MEMBERS, FORM MGT-1", "Section 88(1)(a) of the Companies Act, 2013 and rule 3 of the Companies (Management and Administration) Rules, 2014")
    for i in who:
        mine = [r for r in s.rows if r.who == i and r.cls == k.x.cls]
        if not mine:
            continue
        out += [h(f"Folio {k.folio(i)}, {f.who(i)}"), t([["Date", "What", "Received", "Given up", "Distinctive numbers", "Certificate", "Balance"], *([dmy(r.on), r.how + (f". {r.note}" if r.note else ""), inr(r.shares) if r.got and r.shares else "", "" if r.got else inr(r.shares), nos(r.nos), ", ".join(r.certs), inr(r.left)] for r in mine)], [2.4, 3.6, 1.9, 1.5, 2.7, 2.1, 1.8], right=(2, 3, 6))]
        if not s.held(i):
            out.append(p(f"Ceased to be a member on {day(mine[-1].on)}."))
    return out


def books(k: Case) -> list[E]:
    """Entries for the accountant."""
    x, cap = k.x, "Equity share capital" if "pref" not in k.x.cls.lower() else "Preference share capital"
    acc = f"{x.name.capitalize()} account" if x.why != "fixed" else "Share money due account"
    out = [*_top(k, "ENTRIES FOR THE ACCOUNTS", "For the accountant. The app does not post them")]

    def je(what: str, rows: list) -> None:
        out.extend([h(what), t([["Account", "Debit Rs.", "Credit Rs."], *[[a if d_ else f"To {a}", inr(d_) if d_ else "", inr(c_) if c_ else ""] for a, d_, c_ in rows if d_ or c_]], [9.6, 3.2, 3.2], right=(1, 2))])

    due = (k.board or {}).get("on") if x.why == "call" else x.made_on if x.why == "made" else x.pay_by
    je(f"{'Call made' if x.why != 'fixed' else 'Money due'}, {day(due) if due else '[date]'}", [(acc, k.total, 0), (cap, 0, k.total)])
    for y in sorted(k.money, key=lambda y: y.on):
        je(f"Received from {k.f.who(y.who)}, {day(y.on)}", [("Bank", y.amount + y.interest, 0), (acc, 0, y.amount), ("Interest on calls", 0, y.interest)])
    if not k.taken:
        return out
    on = k.take["on"]
    for y in k.lost:
        n, part = y["shares"], k.came(y["who"], on)
        je(f"Forfeiture of the shares of {k.f.who(y['who'])}, {day(on)}", [(f"{cap}, {inr(n)} shares, {rs(x.now + x.each)} called up", (x.now + x.each) * n, 0), (f"{acc}, not paid", 0, k.lines[y["who"]]["due"] - part), ("Forfeited shares, what was received on them", 0, x.now * n + part)])
    if k.done("after") == "passed":
        for y in k.moving:
            n, when, part = k.lines[y.who]["shares"], day(k.after["on"]), k.came(y.who, on)
            had = x.now * n + part
            if y.what == "cancel":
                je(f"Forfeiture of the shares of {k.f.who(y.who)} cancelled, {when}", [("Forfeited shares", had, 0), (acc, k.lines[y.who]["due"] - part, 0), (cap, 0, (x.now + x.each) * n)])
                continue
            off = max(D(0), y.paid - y.price) * n
            je(f"Re-issue to {k.f.who(y.to)}, {when}", [("Bank", y.price * n, 0), ("Forfeited shares, the discount", off, 0), (f"{cap}, {inr(n)} shares, {rs(y.paid)} paid up", 0, y.paid * n), ("Securities premium", 0, max(D(0), y.price - y.paid) * n)])
            if had > off:
                je("What is left of the forfeited shares goes to capital reserve", [("Forfeited shares", had - off, 0), ("Capital reserve", 0, had - off)])
    return [*out, p("Until the shares are re-issued, the balance sheet shows what was received on them as forfeited shares, under share capital.")]


def papers(k: Case) -> list[Paper]:
    if lacks(k) or "lost" in (k.done("board"),):
        return []
    f, out = k.f, []
    if k.x.why == "call":
        out += [Paper(f"letter-{i}", f"Call letter, {f.who(i)}", "Call", lambda i=i: call_letter(k, i)) for i in k.lines]
    need = [y["who"] for y in k.lost] if k.taken else k.owing() if k.x.pay_by and (f.today > k.x.pay_by or k.warn) else []
    if k.done("warn") != "lost":
        out += [Paper(f"notice-{i}", f"Notice before forfeiture, {f.who(i)}", "Notice", lambda i=i: notice(k, i)) for i in need]
    if need and k.done("warn") != "lost" and k.done("take") != "lost":
        wait = "" if k.taken else "After the forfeiture is recorded"
        out += [Paper("former", "Letter to the former holder" + ("s, one for each" if len(need) > 1 else ""), "After the forfeiture", lambda: _all([former(k, y["who"]) for y in k.lost]), later=wait), Paper("declaration", f"Declaration of forfeiture, {k.art('declare')}", "After the forfeiture", lambda: declaration(k), False, later=wait)]
    if k.taken:
        new, wait = [y for y in k.moving if y.what == "reissue"], "" if k.done("after") == "passed" else "After the decision of the Board is recorded"
        if new and k.done("after") != "lost":
            out.append(Paper("transfer", "Transfer by the Company", "Forfeited shares", lambda: _all([transfer(k, y) for y in new]), False, later=wait))
        if k.moving and k.done("after") != "lost":
            out.append(Paper("holder", "Letter to the new holder" if new else "Letter to the holder, forfeiture cancelled", "Forfeited shares", lambda: _all([new_holder(k, y) for y in k.moving]), later=wait))
    if k.entered or k.taken:
        out.append(Paper("entry", "Entries in the register of members", "Register and accounts", lambda: register(k), False))
    if k.money or k.taken or k.done("board") == "passed":
        out.append(Paper("books", "Entries for the accounts", "Register and accounts", lambda: books(k), False))
    return out


