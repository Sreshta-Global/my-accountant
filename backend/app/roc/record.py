"""The company record: what is true of a company or an LLP on a day, worked out from its confirmed changes alone.

Shares, directors, charges and the rest are never stored as they stand. replay() goes through the changes from the first to the last
and gives the position and every line of the registers, so the two can't differ. A change that doesn't fit raises Bad, in words for staff."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

D = Decimal
COMPANY = ("cin", "incorporated", "roc", "office", "email", "phone", "isin", "signs_name", "signs_as")
PERSON = ("kind", "din", "cin", "father", "dob", "occupation", "nationality", "address", "email", "mobile", "former", "joint", "guardian", "nominee", "nominee_on", "others")
LLP, COMPANIES = "llp", ("private_company", "opc")


class Bad(ValueError):
    """Why a change can't be made, as staff read it."""


# ---- what is typed for each change ------------------------------------------------------------------------------------------
Text = Annotated[str, BeforeValidator(lambda v: " ".join(v.split()) if isinstance(v, str) else v), Field(max_length=600)]
Money = Annotated[Decimal, Field(ge=0, le=D("1e13"), max_digits=17, decimal_places=2)]
Count = Annotated[int, Field(gt=0, le=10**11)]
Pid = Annotated[int, Field(gt=0)]


class Typed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CapitalRow(Typed):
    cls: Annotated[Text, Field(min_length=1, max_length=60)]
    face: Annotated[Money, Field(gt=0)]
    shares: Count


class Capital(Typed):
    rows: list[CapitalRow] = Field(min_length=1, max_length=10)


class AllotLine(Typed):
    to: Pid
    shares: Count
    nos: str = Field("", max_length=300)
    cert: Annotated[Text, Field(max_length=20)] = ""
    paid: Money | None = None  # a share; the whole face value when left out
    noncash: Text = ""


class Allot(Typed):
    how: Literal["subscribed", "private", "rights", "bonus", "other", "opening"]
    cls: Text
    price: Money | None = None
    lines: list[AllotLine] = Field(min_length=1, max_length=500)
    demat: bool = False
    lock_in: Text = ""


class Transfer(Typed):
    how: Literal["transfer", "gift", "transmission"] = "transfer"
    cls: Text
    giver: Pid
    to: Pid
    shares: Count
    nos: str = Field("", max_length=300)
    price: Money | None = None  # for all of them
    sh4_date: date | None = None
    sh4_received: date | None = None
    demat: bool = False
    endorse: bool = False  # the old certificate goes to the new holder with the transfer written on its back
    cert: Annotated[Text, Field(max_length=20)] = ""
    balance_cert: Annotated[Text, Field(max_length=20)] = ""
    new_certs: dict[str, str] = {}  # old certificate: the one for what is left of it. Filled by the app


class Reduce(Typed):
    how: Literal["bought back", "forfeited", "redeemed", "surrendered", "cancelled"]
    cls: Text
    giver: Pid
    shares: Count
    nos: str = Field("", max_length=300)
    new_certs: dict[str, str] = {}


class CallPaid(Typed):
    """Money that came on a call: these shares are paid up by that much more."""
    cls: Text
    who: Pid
    shares: Count
    nos: str = Field("", max_length=300)
    each: Annotated[Money, Field(gt=0)]
    name: Annotated[Text, Field(max_length=60)] = "Call"


class Reissue(Typed):
    """Forfeited shares given to another person. The numbers stay as they are."""
    cls: Text
    to: Pid
    shares: Count
    nos: str = Field("", max_length=300)
    price: Money  # for all of them
    paid: Money | None = None  # credited as paid up on each; the whole face value when left out
    demat: bool = False
    cert: Annotated[Text, Field(max_length=20)] = ""


class Restore(Typed):
    """A forfeiture that the Board cancelled."""
    cls: Text
    who: Pid
    shares: Count
    nos: str = Field("", max_length=300)
    paid: Money | None = None  # on each, after what came since; as before when left out
    demat: bool = False
    cert: Annotated[Text, Field(max_length=20)] = ""


class Certificate(Typed):
    cls: Text
    old: Annotated[Text, Field(min_length=1, max_length=20)]
    new: Annotated[Text, Field(max_length=20)] = ""
    why: Literal["lost or destroyed", "torn or defaced", "split or joined"]
    approved_on: date | None = None


class Demat(Typed):
    cls: Text
    who: Pid


class DirectorIn(Typed):
    who: Pid
    post: Annotated[Text, Field(min_length=1, max_length=80)]
    approved_on: date | None = None


class DirectorOut(Typed):
    who: Pid
    reason: Text = ""
    told_on: date | None = None  # when the letter of resignation was received: Form DIR-12 is due by it


class Auditor(Typed):
    name: Annotated[Text, Field(min_length=1, max_length=200)]
    frn: Annotated[Text, Field(max_length=20)] = ""
    until: Annotated[Text, Field(max_length=60)] = ""


class Office(Typed):
    address: Annotated[Text, Field(min_length=5)]


class Charge(Typed):
    holder: Annotated[Text, Field(min_length=1)]
    holder_address: Text = ""
    charge_id: Annotated[Text, Field(max_length=30)] = ""
    amount: Money
    period: Text = ""
    property: Text = ""
    terms: Text = ""
    instrument: Text = ""
    registered_on: date | None = None


class ChargeChange(Typed):
    charge: Pid
    what: Annotated[Text, Field(min_length=1)]
    amount: Money | None = None
    instrument: Text = ""
    registered_on: date | None = None


class ChargePaid(Typed):
    charge: Pid
    registered_on: date | None = None


class Loan(Typed):
    nature: Literal["Loan", "Guarantee", "Security", "Investment"]
    party: Annotated[Text, Field(min_length=1)]
    address: Text = ""
    listed: bool = False
    amount: Money
    purpose: Text = ""
    period: Text = ""
    rate: Text = ""
    details: Text = ""
    percent: Text = ""
    board_on: date | None = None
    special_on: date | None = None


class LoanEnd(Typed):
    loan: Pid
    what: Annotated[Text, Field(min_length=1)]


class Contract(Typed):
    party: Annotated[Text, Field(min_length=1)]
    director: Pid
    relation: Text = ""
    interest: Text = ""
    terms: Text = ""
    arms_length: bool = True
    amount: Money | None = None
    item: Annotated[Text, Field(max_length=40)] = ""
    board_on: date | None = None
    present: int | None = Field(None, ge=0, le=50)
    for_: int | None = Field(None, ge=0, le=50)
    against: int | None = Field(None, ge=0, le=50)
    neutral: int | None = Field(None, ge=0, le=50)
    members_on: date | None = None
    signed_on: date | None = None


class Interest(Typed):
    director: Pid
    firm: Annotated[Text, Field(min_length=1)]
    nature: Text = ""
    holding: Text = ""


class Sbo(Typed):
    who: Pid
    interest: Text = ""


class SboOut(Typed):
    who: Pid


class TermRow(Typed):
    who: Pid
    contribution: Money
    share: Annotated[Decimal, Field(ge=0, le=100, decimal_places=4)]
    designated: bool = False
    form: Annotated[Text, Field(max_length=100)] = "Cash"


class Terms(Typed):
    rows: list[TermRow] = Field(min_length=2, max_length=200)
    reason: Text = ""  # why someone left


class Declared(Typed):
    who: Pid  # in the register of partners
    owner: Pid  # has the benefit
    amount: Money
    nature: Text = ""


class Meeting(Typed):
    type: Literal["Board", "AGM", "EGM"]
    fy: str | None = Field(None, pattern=r"^20\d\d-\d\d$")  # the year whose accounts an AGM took
    place: Text = ""
    note: Text = ""


class Note(Typed):
    title: Annotated[Text, Field(min_length=1, max_length=200)]
    text: Annotated[str, Field(max_length=4000)] = ""


class Resolution(Typed):
    """A resolution that is filed with the Registrar in Form MGT-14, recorded from the page of the resolution."""
    title: Annotated[Text, Field(min_length=1, max_length=300)]
    by: Annotated[Text, Field(max_length=60)] = "Members"
    section: Annotated[Text, Field(max_length=200)] = ""


#      kind: (what is typed, its name, what the date is, who has it)
BOTH = (*COMPANIES, LLP)
KINDS: dict[str, tuple[type[Typed], str, str, tuple]] = {
    "capital": (Capital, "Authorised capital", "Date of the change", COMPANIES),
    "allot": (Allot, "Allotment of shares", "Date of allotment", COMPANIES),
    "transfer": (Transfer, "Transfer of shares", "Board approval", COMPANIES),
    "reduce": (Reduce, "Shares bought back or cancelled", "Date", COMPANIES),
    "call_paid": (CallPaid, "Call paid on shares", "Date of the payment", COMPANIES),
    "reissue": (Reissue, "Forfeited shares re-issued", "Board approval", COMPANIES),
    "restore": (Restore, "Forfeiture cancelled", "Board resolution", COMPANIES),
    "certificate": (Certificate, "Share certificate replaced", "Date of the new certificate", COMPANIES),
    "demat": (Demat, "Shares changed to demat", "Date", COMPANIES),
    "director_in": (DirectorIn, "Director or manager joins, or changes post", "From", COMPANIES),
    "director_out": (DirectorOut, "Director or manager leaves", "Last day", COMPANIES),
    "auditor": (Auditor, "Auditor appointed", "Date of appointment", BOTH),
    "office": (Office, "Registered office", "From", BOTH),
    "charge": (Charge, "Charge created", "Date of the charge", BOTH),
    "charge_change": (ChargeChange, "Charge changed", "Date of the change", BOTH),
    "charge_paid": (ChargePaid, "Charge paid off", "Date of satisfaction", BOTH),
    "loan": (Loan, "Loan, guarantee or investment given", "Date", COMPANIES),
    "loan_end": (LoanEnd, "Loan or investment ended", "Date", COMPANIES),
    "contract": (Contract, "Contract a director is interested in", "Date of the contract", COMPANIES),
    "interest": (Interest, "Director's interest in another firm", "From", COMPANIES),
    "sbo": (Sbo, "Significant beneficial owner", "Date of the declaration", COMPANIES),
    "sbo_out": (SboOut, "Significant beneficial owner ceases", "Date", COMPANIES),
    "terms": (Terms, "Partners, contribution or profit share", "From", (LLP,)),
    "declared": (Declared, "Declaration of beneficial interest", "Date the LLP received it", (LLP,)),
    "meeting": (Meeting, "Meeting held", "Date of the meeting", BOTH),
    "resolution": (Resolution, "Resolution to file", "Date it was passed", COMPANIES),
    "note": (Note, "Something else", "Date", BOTH),
}
BY_WORK = ("resolution", "call_paid", "reissue", "restore")  # recorded from the page of a work, never typed by hand
ALLOT_HOW = {"subscribed": "Subscribers to the memorandum", "private": "Private placement", "rights": "Rights issue", "bonus": "Bonus shares", "other": "Allotment", "opening": "Holding brought in"}


# ---- share numbers ------------------------------------------------------------------------------------------------------------
Span = tuple[int, int]


def spans(text: str) -> list[Span]:
    """“5,001 to 7,000; 9001-9100” as pairs. A comma inside a number is not a separator."""
    out = []
    for part in re.split(r";|\band\b|,\s+|\n", text or ""):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d[\d,]*)(?:\s*(?:to|-|–)\s*(\d[\d,]*))?", part)
        if not m:
            raise Bad(f"Share numbers “{part[:40]}” can't be read. Write them as 5001 to 7000.")
        a = int(m[1].replace(",", ""))
        b = int((m[2] or m[1]).replace(",", ""))
        if not 0 < a <= b <= 10**12:
            raise Bad(f"Share numbers “{part[:40]}” are not in order")
        out.append((a, b))
    out.sort()
    if any(x[1] >= y[0] for x, y in zip(out, out[1:])):
        raise Bad("The same share number is there twice")
    return out


def size(xs) -> int:
    return sum(b - a + 1 for a, b in xs)


def join(xs) -> list[Span]:
    out: list[Span] = []
    for a, b in sorted(xs):
        if out and out[-1][1] + 1 == a:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def said(xs) -> str:
    return "; ".join(f"{inr(a)} to {inr(b)}" if b > a else inr(a) for a, b in join(xs))


def inr(v) -> str:
    """12,34,567, with paise only where there are any."""
    v = D(v)
    whole, _, rest = f"{abs(v):f}".partition(".")
    if len(whole) > 3:
        whole = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", whole[:-3]) + "," + whole[-3:]
    rest = f"{rest:0<2}"[:2] if rest.strip("0") else ""
    return ("-" if v < 0 else "") + whole + (f".{rest}" if rest else "")


def dmy(d) -> str:
    return f"{d:%d-%m-%Y}" if d else ""


# ---- the position --------------------------------------------------------------------------------------------------------------
@dataclass
class Lot:
    who: int
    cls: str
    a: int
    b: int
    cert: str | None  # None when in demat
    paid: Decimal


@dataclass
class Row:
    """A line of the register of members."""
    event: int
    on: date
    who: int
    cls: str
    got: bool
    shares: int
    nos: list
    other: int | None  # the transferor or transferee
    how: str
    certs: list[str]
    left: int = 0  # the balance after it
    amount: Decimal | None = None  # payable for shares allotted
    paid: Decimal | None = None
    noncash: str = ""
    lock_in: str = ""
    note: str = ""


@dataclass
class State:
    llp: bool = False
    classes: dict = field(default_factory=dict)  # {class: {face, shares}}
    lots: list[Lot] = field(default_factory=list)
    used: dict = field(default_factory=dict)  # {class: numbers ever given}
    forfeited: list[Lot] = field(default_factory=list)  # with the company since; who: the former holder
    rows: list[Row] = field(default_factory=list)
    certs: list[dict] = field(default_factory=list)
    swaps: list[dict] = field(default_factory=list)  # renewed and duplicate certificates
    directors: list[dict] = field(default_factory=list)
    auditors: list[dict] = field(default_factory=list)
    offices: list[dict] = field(default_factory=list)
    charges: dict = field(default_factory=dict)
    loans: dict = field(default_factory=dict)
    contracts: list[dict] = field(default_factory=list)
    interests: list[dict] = field(default_factory=list)
    sbos: list[dict] = field(default_factory=list)
    partners: dict = field(default_factory=dict)  # {person: {since, rows, left}}
    declared: list[dict] = field(default_factory=list)
    meetings: list[dict] = field(default_factory=list)

    def held(self, who: int, cls: str | None = None) -> int:
        return sum(x.b - x.a + 1 for x in self.lots if x.who == who and cls in (None, x.cls))

    def holders(self) -> dict[tuple[int, str], int]:
        out: dict = {}
        for x in self.lots:
            out[x.who, x.cls] = out.get((x.who, x.cls), 0) + x.b - x.a + 1
        return out

    def issued(self, cls: str) -> int:
        return sum(x.b - x.a + 1 for x in self.lots if x.cls == cls)

    def paid_up(self) -> Decimal:
        return sum(((x.b - x.a + 1) * x.paid for x in self.lots), D(0))

    def sitting(self) -> list[dict]:
        return [d for d in self.directors if d["to"] is None]

    def now_partners(self) -> dict[int, dict]:
        return {i: p["rows"][-1] for i, p in self.partners.items() if p["left"] is None}


def typed(kind: str, data: dict) -> Typed:
    return KINDS[kind][0].model_validate(data)


def _cls(s: State, cls: str) -> dict:
    if cls not in s.classes:
        raise Bad(f"Add the authorised capital for “{cls}” shares first" if cls else "Choose the class of shares")
    return s.classes[cls]


def _certs(s: State, cls: str) -> set[str]:
    return {c["no"] for c in s.certs if c["cls"] == cls}


def _issue(s: State, ev, cls: str, no: str, who: int, nos: list, why: str) -> None:
    if no in _certs(s, cls):
        raise Bad(f"Certificate {no} is already used")
    s.certs.append({"event": ev.id, "cls": cls, "no": no, "who": who, "nos": join(nos), "on": ev.on, "why": why, "ended": None, "end_why": ""})


def _end(s: State, ev, cls: str, no: str, why: str) -> None:
    for c in s.certs:
        if c["cls"] == cls and c["no"] == no and c["ended"] is None:
            c["ended"], c["end_why"] = ev.on, why


def _take(s: State, who: int, cls: str, nos: list[Span]) -> list[Lot]:
    """Cuts these numbers out of what someone holds, and gives the pieces."""
    got, keep = [], []
    for x in s.lots:
        if x.who != who or x.cls != cls:
            keep.append(x)
            continue
        at = x.a
        for a, b in nos:
            lo, hi = max(a, x.a), min(b, x.b)
            if lo > hi:
                continue
            if at < lo:
                keep.append(Lot(x.who, cls, at, lo - 1, x.cert, x.paid))
            got.append(Lot(x.who, cls, lo, hi, x.cert, x.paid))
            at = hi + 1
        if at <= x.b:
            keep.append(Lot(x.who, cls, at, x.b, x.cert, x.paid))
    if size([(x.a, x.b) for x in got]) != size(nos):
        raise Bad(f"The holder doesn't have all of the shares {said(nos)}")
    s.lots = keep
    return got


def _free(s: State, cls: str, nos: list[Span], who: int | None = None) -> list[Lot]:
    """Takes these numbers out of the forfeited shares, and gives the pieces."""
    rest, mine = s.lots, [x for x in s.forfeited if x.cls == cls and who in (None, x.who)]
    s.lots, got = mine, []
    try:
        for i in dict.fromkeys(x.who for x in mine):
            part = [(max(a, x.a), min(b, x.b)) for a, b in nos for x in mine if x.who == i and max(a, x.a) <= min(b, x.b)]
            got += _take(s, i, cls, part) if part else []
        left = s.lots
    finally:
        s.lots = rest
    if size([(x.a, x.b) for x in got]) != size(nos):
        raise Bad(f"The shares {said(nos)} are not all forfeited and still with the company")
    s.forfeited = [x for x in s.forfeited if x not in mine] + left
    return got


def _renumber(s: State, ev, who: int, cls: str, took: list[Lot], new: dict[str, str], why: str, kept: bool = False) -> list[str]:
    """Certificates that lost shares end, and what is left of each gets a new one."""
    given = []
    for old in dict.fromkeys(x.cert for x in took if x.cert):
        rest = [x for x in s.lots if x.who == who and x.cls == cls and x.cert == old]
        if kept and not rest:
            continue
        _end(s, ev, cls, old, why)
        if rest:
            if old not in new:
                raise Bad(f"Certificate {old} has changed since. Cancel the later entries first.")
            _issue(s, ev, cls, new[old], who, [(x.a, x.b) for x in rest], f"Balance of certificate {old}")
            for x in rest:
                x.cert = new[old]
            given.append(new[old])
    return given


def _find(box: dict, key: int, what: str) -> dict:
    if key not in box:
        raise Bad(f"The {what} is not in the record on this date")
    if box[key]["ended"]:
        raise Bad(f"This {what} has already ended")
    return box[key]


def apply(s: State, ev) -> None:
    """One change on top of the position. ev has id, kind, on and data (complete, see complete())."""
    d, on = typed(ev.kind, ev.data), ev.on
    k = ev.kind
    if k == "capital":
        new = {r.cls: {"face": r.face, "shares": r.shares} for r in d.rows}
        if len(new) != len(d.rows):
            raise Bad("The same class is there twice")
        for cls, was in s.classes.items():
            have = s.issued(cls)
            if have and (cls not in new or new[cls]["shares"] < have):
                raise Bad(f"{inr(have)} {cls} shares are already issued, more than the authorised capital typed")
            if have and new[cls]["face"] != was["face"]:
                raise Bad("The face value of shares already issued can't be changed here. Splitting or joining shares is not built yet.")
        s.classes = new
    elif k == "allot":
        c, before = _cls(s, d.cls), s.issued(d.cls)
        if before + sum(x.shares for x in d.lines) > c["shares"]:
            raise Bad(f"This goes over the authorised capital of {inr(c['shares'])} {d.cls} shares. Change the authorised capital first.")
        for x in d.lines:
            nos, paid = spans(x.nos), c["face"] if x.paid is None else x.paid
            if size(nos) != x.shares:
                raise Bad(f"Share numbers {said(nos) or '(none)'} are {inr(size(nos))}, not {inr(x.shares)}")
            if paid > c["face"]:
                raise Bad(f"Paid up can't be more than the face value of ₹{inr(c['face'])}. Type the premium in the price.")
            if any(a <= q and b >= p for a, b in nos for p, q in s.used.get(d.cls, [])):
                raise Bad(f"Some of the share numbers {said(nos)} are already given")
            s.used.setdefault(d.cls, []).extend(nos)
            if not d.demat:
                _issue(s, ev, d.cls, x.cert, x.to, nos, ALLOT_HOW[d.how])
            s.lots += [Lot(x.to, d.cls, a, b, None if d.demat else x.cert, paid) for a, b in nos]
            each = D(0) if d.how == "bonus" else c["face"] if d.price is None else d.price
            s.rows.append(Row(ev.id, on, x.to, d.cls, True, x.shares, nos, None, ALLOT_HOW[d.how], [] if d.demat else [x.cert], s.held(x.to, d.cls), each * x.shares, None if d.how == "bonus" else (each - c["face"] + paid) * x.shares if each >= c["face"] else paid * x.shares, x.noncash, d.lock_in, "In demat" if d.demat else ""))
    elif k in ("transfer", "reduce"):
        _cls(s, d.cls)
        nos = spans(d.nos)
        if size(nos) != d.shares:
            raise Bad(f"Share numbers {said(nos) or '(none)'} are {inr(size(nos))}, not {inr(d.shares)}")
        if k == "transfer" and d.giver == d.to:
            raise Bad("Choose two different shareholders")
        took = _take(s, d.giver, d.cls, nos)
        old = list(dict.fromkeys(x.cert for x in took if x.cert))
        word = {"transfer": "Transfer", "gift": "Gift", "transmission": "Transmission"}.get(d.how, d.how.capitalize())
        endorse = k == "transfer" and d.endorse and not d.demat
        if endorse and (not old or any(x.who == d.giver and x.cert in old and x.cls == d.cls for x in s.lots)):
            raise Bad("The old certificate can be endorsed only when all of its shares are transferred")
        left = _renumber(s, ev, d.giver, d.cls, took, d.new_certs, f"{word} on {dmy(on)}", endorse)
        note = ". ".join(x for x in (f"Certificate {', '.join(old)} {'endorsed' if endorse else 'cancelled'}" if old else "", f"Certificate {', '.join(left)} given for the balance" if left else "") if x)
        if d.how == "forfeited":
            s.forfeited += took
        s.rows.append(Row(ev.id, on, d.giver, d.cls, False, d.shares, nos, d.to if k == "transfer" else None, word, left, s.held(d.giver, d.cls), note=note))
        if k == "transfer":
            if endorse:
                for c in s.certs:
                    if c["cls"] == d.cls and c["no"] in old:
                        c["who"] = d.to
            elif not d.demat:
                _issue(s, ev, d.cls, d.cert, d.to, nos, f"{word} from certificate {', '.join(old)}" if old else word)
            for x in took:
                s.lots.append(Lot(d.to, d.cls, x.a, x.b, None if d.demat else x.cert if endorse else d.cert, x.paid))
            s.rows.append(Row(ev.id, on, d.to, d.cls, True, d.shares, nos, d.giver, word, [] if d.demat else old if endorse else [d.cert], s.held(d.to, d.cls), d.price, d.price, note="In demat" if d.demat else ""))
    elif k == "call_paid":
        c, nos = _cls(s, d.cls), spans(d.nos)
        if size(nos) != d.shares:
            raise Bad(f"Share numbers {said(nos) or '(none)'} are {inr(size(nos))}, not {inr(d.shares)}")
        took = _take(s, d.who, d.cls, nos)
        for x in took:
            x.paid += d.each
            if x.paid > c["face"]:
                raise Bad(f"More would be paid on a share than its face value of ₹{inr(c['face'])}")
        s.lots += took
        now = sorted({x.paid for x in took})
        s.rows.append(Row(ev.id, on, d.who, d.cls, True, 0, nos, None, f"{d.name[:1].upper()}{d.name[1:]} paid", [], s.held(d.who, d.cls), d.each * d.shares, d.each * d.shares, note=f"₹{' and ₹'.join(inr(v) for v in now)} paid on each share"))
    elif k in ("reissue", "restore"):
        c, nos, who = _cls(s, d.cls), spans(d.nos), d.to if k == "reissue" else d.who
        if size(nos) != d.shares:
            raise Bad(f"Share numbers {said(nos) or '(none)'} are {inr(size(nos))}, not {inr(d.shares)}")
        if s.issued(d.cls) + d.shares > c["shares"]:
            raise Bad(f"This goes over the authorised capital of {inr(c['shares'])} {d.cls} shares")
        took = _free(s, d.cls, nos, None if k == "reissue" else who)
        paid = d.paid if d.paid is not None else c["face"] if k == "reissue" else None
        if paid is not None and paid > c["face"]:
            raise Bad(f"Paid up can't be more than the face value of ₹{inr(c['face'])}")
        had = sum(((x.b - x.a + 1) * x.paid for x in took), D(0))
        if k == "reissue" and d.price + had < paid * d.shares:
            raise Bad(f"The price is too low. With the ₹{inr(had)} that the former holder paid, it has to come to ₹{inr(paid * d.shares)}")
        if not d.demat:
            _issue(s, ev, d.cls, d.cert, who, nos, "Re-issue of forfeited shares" if k == "reissue" else "Forfeiture cancelled")
        s.lots += [Lot(who, d.cls, x.a, x.b, None if d.demat else d.cert, x.paid if paid is None else paid) for x in took]
        was = took[0].who if k == "reissue" and len({x.who for x in took}) == 1 else None
        s.rows.append(Row(ev.id, on, who, d.cls, True, d.shares, nos, was, "Re-issue of forfeited shares" if k == "reissue" else "Forfeiture cancelled", [] if d.demat else [d.cert], s.held(who, d.cls), d.price if k == "reissue" else None, d.price if k == "reissue" else None, note="In demat" if d.demat else f"₹{inr(paid)} paid on each share" if paid is not None and paid < c["face"] else ""))
    elif k == "certificate":
        now = next((c for c in s.certs if c["cls"] == d.cls and c["no"] == d.old and c["ended"] is None), None)
        if now is None:
            raise Bad(f"Certificate {d.old} is not in use on this date")
        _end(s, ev, d.cls, d.old, d.why.capitalize())
        _issue(s, ev, d.cls, d.new, now["who"], now["nos"], f"In place of certificate {d.old}, {d.why}")
        for x in s.lots:
            if x.cls == d.cls and x.cert == d.old:
                x.cert = d.new
        s.swaps.append({"event": ev.id, "on": on, "who": now["who"], "cls": d.cls, "nos": now["nos"], "old": d.old, "old_on": now["on"], "new": d.new, "why": d.why, "approved_on": d.approved_on})
    elif k == "demat":
        mine = [x for x in s.lots if x.who == d.who and x.cls == d.cls and x.cert]
        if not mine:
            raise Bad("This shareholder has no paper certificates of this class")
        for x in mine:
            _end(s, ev, d.cls, x.cert, "Changed to demat")
            x.cert = None
    elif k == "director_in":
        was = next((x for x in s.sitting() if x["who"] == d.who), None)
        if was and was["post"] == d.post:
            raise Bad("This person already holds this post")
        if was:
            was["to"], was["reason"] = on, f"Became {d.post}"
        s.directors.append({"event": ev.id, "who": d.who, "post": d.post, "from": on, "approved_on": d.approved_on, "to": None, "reason": ""})
    elif k == "director_out":
        was = next((x for x in s.sitting() if x["who"] == d.who), None)
        if was is None:
            raise Bad("This person is not a director or manager on this date")
        was["to"], was["reason"], was["out"] = on, d.reason, ev.id
    elif k == "auditor":
        s.auditors.append({"event": ev.id, "on": on, **d.model_dump()})
    elif k == "office":
        s.offices.append({"event": ev.id, "on": on, "address": d.address})
    elif k == "charge":
        s.charges[ev.id] = {"on": on, **d.model_dump(), "changes": [], "ended": None, "ended_registered": None, "now": d.amount}
    elif k == "charge_change":
        c = _find(s.charges, d.charge, "charge")
        c["changes"].append({"on": on, **d.model_dump()})
        c["now"] = c["now"] if d.amount is None else d.amount
    elif k == "charge_paid":
        c = _find(s.charges, d.charge, "charge")
        c["ended"], c["ended_registered"] = on, d.registered_on
    elif k == "loan":
        s.loans[ev.id] = {"on": on, **d.model_dump(), "ended": None, "end": ""}
    elif k == "loan_end":
        x = _find(s.loans, d.loan, "loan or investment")
        x["ended"], x["end"] = on, d.what
    elif k == "contract":
        s.contracts.append({"event": ev.id, "on": on, **d.model_dump()})
    elif k == "interest":
        s.interests.append({"event": ev.id, "on": on, **d.model_dump()})
    elif k == "sbo":
        if any(x["who"] == d.who and x["to"] is None for x in s.sbos):
            raise Bad("This person is already in the register of beneficial owners")
        s.sbos.append({"event": ev.id, "on": on, "to": None, **d.model_dump()})
    elif k == "sbo_out":
        x = next((x for x in s.sbos if x["who"] == d.who and x["to"] is None), None)
        if x is None:
            raise Bad("This person is not in the register of beneficial owners on this date")
        x["to"] = on
    elif k == "terms":
        ids = [r.who for r in d.rows]
        if len(set(ids)) != len(ids):
            raise Bad("The same partner is there twice")
        if sum(r.share for r in d.rows) != 100:
            raise Bad(f"The profit shares add up to {inr(sum(r.share for r in d.rows))}%, not 100%")
        if sum(r.designated for r in d.rows) < 2:
            raise Bad("An LLP needs at least two designated partners")
        total = sum(r.contribution for r in d.rows)
        for i, p in s.partners.items():
            if p["left"] is None and i not in ids:
                p["left"], p["reason"], p["out"] = on, d.reason, ev.id
        for r in d.rows:
            p = s.partners.get(r.who)
            if p is None or p["left"]:
                p = s.partners[r.who] = {"since": on, "event": ev.id, "rows": [], "left": None, "reason": "", "before": p}
            x = {"on": on, "contribution": r.contribution, "share": r.share, "designated": r.designated, "form": r.form, "percent": r.contribution * 100 / total if total else D(0)}
            if not p["rows"] or {k: v for k, v in p["rows"][-1].items() if k not in ("on", "event")} != {k: v for k, v in x.items() if k != "on"}:
                p["rows"].append({**x, "event": ev.id})
    elif k == "declared":
        if d.who not in s.now_partners():
            raise Bad("The first person must be a partner on this date")
        if d.who == d.owner:
            raise Bad("Choose two different persons")
        s.declared.append({"event": ev.id, "on": on, **d.model_dump()})
    elif k == "meeting":
        if d.type == "AGM" and not d.fy:
            raise Bad("Choose the year whose accounts the AGM took")
        if d.type == "AGM" and any(m["type"] == "AGM" and m["fy"] == d.fy for m in s.meetings):
            raise Bad(f"The AGM for FY {d.fy} is already recorded")
        s.meetings.append({"event": ev.id, "on": on, **d.model_dump()})


def order(events: list) -> list:
    return sorted((e for e in events if e.cancelled_at is None), key=lambda e: (e.on, e.pos or 10**9, e.id or 10**9))


def replay(events: list, llp: bool = False, until: date | None = None) -> State:
    s = State(llp=llp)
    for e in order(events):
        if until is None or e.on <= until:
            try:
                apply(s, e)
            except Bad as x:
                raise Bad(f"{KINDS[e.kind][1]} of {dmy(e.on)}: {x}") from x
    return s


# ---- what the app fills in by itself --------------------------------------------------------------------------------------------
class _Numbers:
    """The next certificate numbers, above every number the class has used."""

    def __init__(self, s: State, cls: str, typed_: list[str]):
        self.used = _certs(s, cls) | {x for x in typed_ if x}
        self.at = max((int(x) for x in self.used if x.isdigit()), default=0)

    def next(self) -> str:
        self.at += 1
        return str(self.at)


def complete(before: State, after: State, kind: str, data: dict) -> dict:
    """The change with its share and certificate numbers, which are then kept. before: the position on its day; after: with all later changes too."""
    d = typed(kind, data)
    if kind == "allot":
        _cls(before, d.cls)
        at, no = max((b for _, b in after.used.get(d.cls, [])), default=0), _Numbers(after, d.cls, [x.cert for x in d.lines])
        at = max([at, *(b for x in d.lines for _, b in spans(x.nos))])
        for x in d.lines:
            if not x.nos.strip():
                x.nos = f"{at + 1}-{at + x.shares}"
                at += x.shares
            x.cert = "" if d.demat else x.cert or no.next()
    elif kind in ("transfer", "reduce"):
        _cls(before, d.cls)
        mine = sorted((x.a, x.b) for x in before.lots if x.who == d.giver and x.cls == d.cls)
        if size(mine) < d.shares:
            raise Bad(f"The holder has {inr(size(mine))} {d.cls} shares on this date, fewer than {inr(d.shares)}")
        if not d.nos.strip():
            left, got = d.shares, []
            for a, b in mine:
                n = min(left, b - a + 1)
                if n:
                    got.append((a, a + n - 1))
                    left -= n
            d.nos = "; ".join(f"{a}-{b}" for a, b in got)
        nos = spans(d.nos)
        probe = State(lots=[Lot(x.who, x.cls, x.a, x.b, x.cert, x.paid) for x in before.lots])
        took = _take(probe, d.giver, d.cls, nos)
        no = _Numbers(after, d.cls, [getattr(d, "cert", ""), getattr(d, "balance_cert", "")])
        if kind == "transfer":
            d.cert = "" if d.demat or d.endorse else d.cert or no.next()
        first, d.new_certs = getattr(d, "balance_cert", ""), {}
        for old in dict.fromkeys(x.cert for x in took if x.cert):
            if any(x.who == d.giver and x.cls == d.cls and x.cert == old for x in probe.lots):
                d.new_certs[old], first = first or no.next(), ""
    elif kind == "call_paid":
        c = _cls(before, d.cls)
        d.nos = d.nos.strip() or "; ".join(f"{x.a}-{x.b}" for x in sorted(before.lots, key=lambda x: x.a) if x.who == d.who and x.cls == d.cls and x.paid < c["face"])
    elif kind in ("reissue", "restore"):
        d.cert = "" if d.demat else d.cert or _Numbers(after, d.cls, []).next()
    elif kind == "certificate" and not d.new:
        d.new = _Numbers(after, d.cls, []).next()
    return d.model_dump(mode="json")


def line(e, names: dict[int, str]) -> tuple[str, str]:
    """A change in words: what happened, and the detail under it."""
    d, who = typed(e.kind, e.data), lambda i: names.get(i, "?")
    k, title = e.kind, KINDS[e.kind][1]
    if k == "capital":
        return title, "; ".join(f"{inr(r.shares)} {r.cls} shares of ₹{inr(r.face)}, ₹{inr(r.shares * r.face)}" for r in d.rows)
    if k == "allot":
        return f"{ALLOT_HOW[d.how]}, {inr(sum(x.shares for x in d.lines))} {d.cls} shares", ", ".join(f"{who(x.to)} {inr(x.shares)}" for x in d.lines[:6]) + (f" and {len(d.lines) - 6} more" if len(d.lines) > 6 else "")
    if k == "transfer":
        certs = [f"certificate {d.cert}" if d.cert else "", *(f"certificate {n} for the balance of {o}" for o, n in d.new_certs.items())]
        return f"{d.how.capitalize()}, {who(d.giver)} to {who(d.to)}", f"{inr(d.shares)} {d.cls} shares, {said(spans(d.nos)) or 'numbers by the app'}" + "".join(f", {c}" for c in certs if c)
    if k == "reduce":
        return f"Shares {d.how}, {who(d.giver)}", f"{inr(d.shares)} {d.cls} shares, {said(spans(d.nos)) or 'numbers by the app'}"
    if k == "call_paid":
        return f"{d.name[:1].upper()}{d.name[1:]} paid by {who(d.who)}", f"₹{inr(d.each)} on each of {inr(d.shares)} {d.cls} shares, {said(spans(d.nos))}"
    if k in ("reissue", "restore"):
        return f"{title}, {who(d.to if k == 'reissue' else d.who)}", f"{inr(d.shares)} {d.cls} shares, {said(spans(d.nos))}" + (f", certificate {d.cert}" if d.cert else "")
    if k == "certificate":
        return title, f"{d.old} replaced by {d.new or 'a new one'}, {d.why}"
    if k == "demat":
        return title, f"{who(d.who)}, {d.cls}"
    if k == "director_in":
        return f"{who(d.who)}, {d.post}", "Appointed"
    if k == "director_out":
        return f"{who(d.who)} left the Board or post", d.reason
    if k == "resolution":
        return d.title, f"Passed by: {d.by}"
    if k == "auditor":
        return f"{title}, {d.name}", f"Until {d.until}" if d.until else ""
    if k == "office":
        return title, d.address
    if k == "charge":
        return f"{title}, {d.holder}", f"₹{inr(d.amount)}"
    if k in ("charge_change", "loan_end"):
        return title, d.what
    if k == "loan":
        return f"{d.nature} to {d.party}" if d.nature == "Loan" else f"{d.nature}, {d.party}", f"₹{inr(d.amount)}"
    if k == "contract":
        return f"Contract with {d.party}", f"{who(d.director)} is interested"
    if k == "interest":
        return f"{who(d.director)}, interest in {d.firm}", d.nature
    if k in ("sbo", "sbo_out"):
        return title, who(d.who)
    if k == "terms":
        return title, ", ".join(f"{who(r.who)} {inr(r.share)}%" for r in d.rows[:8]) + (" and others" if len(d.rows) > 8 else "")
    if k == "declared":
        return title, f"{who(d.who)} holds for {who(d.owner)}, ₹{inr(d.amount)}"
    if k == "meeting":
        return f"{d.type} meeting" if d.type == "Board" else d.type, " · ".join(x for x in (f"FY {d.fy}" if d.fy else "", d.place, d.note) if x)
    if k == "note":
        return d.title, d.text
    return title, ""


def people_in(kind: str, data: dict) -> set[int]:
    """Everyone a change names."""
    d = typed(kind, data)
    out = {v for f in ("to", "giver", "who", "owner", "director") if isinstance(v := getattr(d, f, None), int)}
    for x in getattr(d, "lines", []):
        out.add(x.to)
    for x in getattr(d, "rows", []) if kind == "terms" else []:
        out.add(x.who)
    return out
