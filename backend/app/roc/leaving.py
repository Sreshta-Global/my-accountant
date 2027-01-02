"""A Director leaves: the cases, what is typed, the checks, the words for the meetings, and the papers. The shape is that of app.roc.seats, the appointment.

Read on 2 January 2027: sections 115, 152, 161, 167, 168, 169 and 170 of the Companies Act, 2013, and rules 15 and 16 on Directors. What isn't known stays as a [mark].
In most cases the office ends by law, and the Board only notes it. So the entry in the register ("entry" among the marks) stands apart from the decisions of the meetings."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import Field, field_validator

from app.roc.deals import Deal
from app.roc.paper import E, c, h, p, sign, t
from app.roc.record import Pid, State, Text, Typed, dmy, inr
from app.roc.seats import entry
from app.roc.yearly import File, Item, Long, Paper, _for, clock, day, joined, letterhead, members, quoted, rs

HOW = {"resign": "Resignation", "death": "Death", "removal": "Removal by the members", "absent": "Absent from all Board meetings for 12 months", "disqualified": "Disqualified, or another ground of section 167", "rotation": "Retires by turn at the AGM", "additional": "Additional Director not appointed by the members", "nominee": "Nomination taken back", "post": "Gives up the post of Managing or Whole-time Director only"}
WHY = {"resign": "Resignation", "death": "Death", "removal": "Removed by the members", "absent": "Absent from all Board meetings for 12 months", "disqualified": "Vacated under section 167", "rotation": "Retired by turn", "additional": "Not appointed by the members", "nominee": "Nomination taken back"}  # for the register
GROUNDS = {"a": "disqualified under section 164", "c": "contract or arrangement in breach of section 184", "d": "interest in a contract not told to the Board, section 184", "e": "disqualified by an order of a court or the Tribunal", "f": "convicted of an offence and sentenced to prison for six months or more", "g": "removed under the Act", "h": "ceased to hold the post in the company by which the person was appointed"}
KEPT = {"letter": "Letter of the Director, or of the one who named the Director", "receipt": "Receipt by the Company", "proof": "Evidence of the end of the office", "notice": "Special notice of the member", "reply": "Reply of the Director", "dir12": "Form DIR-12 as filed, with its challan", "other": "Other papers"}
SETTLE = {"bank": "Signing at the bank", "portals": "GST, income tax, provident fund and other portals", "guarantee": "Personal guarantees given for the Company", "loan": "Loans and money due, to or from", "handover": "Papers, keys, devices and passwords"}
ASIDE = ("leave_sign",)  # items that only go along with another one
WORD = "the leaving of a Director"
FILE = 30


class Leave(Typed):
    """What is typed. Nothing is needed to save it; the checks tell what is missing."""
    how: Literal["resign", "death", "removal", "absent", "disqualified", "rotation", "additional", "nominee", "post"] = "resign"
    who: Pid | None = None
    by: Pid | None = None  # signs the letters and the form
    letter_on: date | None = None  # of the Director, the member, or the one who named the Director
    received_on: date | None = None
    ends: date | None = None  # the last day in office. None for what the members decide: the day of their meeting
    reason: Long = ""
    member: Pid | None = None  # who gave the special notice
    copy_on: date | None = None  # sent to the Director
    reply: Literal["no", "yes"] | None = None
    ground: Literal["a", "c", "d", "e", "f", "g", "h"] | None = None
    since: date | None = None  # absent from
    article: Annotated[Text, Field(max_length=100)] = ""
    named_by: Annotated[Text, Field(max_length=200)] = ""
    bank: Literal["yes", "no"] | None = None  # signs there
    portals: Literal["yes", "no"] | None = None
    guarantee: Annotated[Text, Field(max_length=300)] = ""
    loan: Annotated[Text, Field(max_length=300)] = ""

    @field_validator("article")
    @classmethod
    def _article(cls, v: str) -> str:
        return Deal(article=v).article


@dataclass
class Case:
    id: int
    x: Leave
    f: File
    before: State
    board: dict | None = None
    general: dict | None = None
    marks: dict[str, dict] = field(default_factory=dict)  # board, general: {result}; entry: {event}
    filed: dict[str, dict] = field(default_factory=dict)  # entry: {key, by, done}
    settled: list[str] = field(default_factory=list)
    key = "leave"

    @property
    def man(self) -> dict:
        return self.f.people.get(self.x.who) or {}

    @property
    def name(self) -> str:
        return self.man.get("name") or "[name of the Director]"

    @property
    def din(self) -> str:
        return f"{self.name} (DIN {self.man.get('din') or '[DIN]'})"

    @property
    def born(self) -> date | None:
        return date.fromisoformat(str(self.man["dob"])) if self.man.get("dob") else None

    def ask(self, key: str, text: str) -> str:
        return self.man.get(key) or f"[{text}]"

    @property
    def seat(self) -> dict | None:
        return next((d for d in self.before.sitting() if d["who"] == self.x.who and "director" in d["post"].lower()), None)

    @property
    def post(self) -> str:
        return self.seat["post"] if self.seat else "Director"

    @property
    def main(self) -> str:
        """The meeting that decides or notes it."""
        return "general" if self.x.how in ("removal", "rotation") else "board"

    @property
    def asks(self) -> str | None:
        return "ordinary" if self.main == "general" else None

    @property
    def free(self) -> bool:
        """The office ends by law or by the letter, whatever the Board does."""
        return self.main == "board" and self.x.how != "post"

    @property
    def begins(self) -> date | None:
        """The last day in office."""
        if self.main == "general":
            return self.general["on"] if self.general else None
        if self.x.how == "resign" and self.x.ends and self.x.received_on:
            return max(self.x.ends, self.x.received_on)
        return self.x.ends

    def done(self, part: str) -> str | None:
        return (self.marks.get(part) or {}).get("result")

    @property
    def title(self) -> str:
        return {"resign": f"Resignation of {self.name} as {self.post}", "death": f"Death of {self.name}, {self.post}", "removal": f"Removal of {self.name} as Director", "rotation": f"Retirement of {self.name} by rotation", "post": f"{self.name} gives up the post of {self.post}"}.get(self.x.how, f"End of the office of {self.name} as {self.post}")

    @property
    def left(self) -> list[int]:
        """The Directors who stay."""
        return [d["who"] for d in self.before.sitting() if "director" in d["post"].lower() and (d["who"] != self.x.who or self.x.how == "post")]


def lacks(k: Case) -> list[str]:
    """Without these it can't be entered in the register."""
    x = k.x
    need = [("the Director", x.who)]
    if k.main == "board":
        need.append(({"resign": "the last day in office", "death": "the date of death", "additional": "the date of the AGM", "post": "the last day in the post"}.get(x.how, "the day the office ended"), x.ends))
    if x.how in ("resign", "post", "nominee", "removal"):
        what = {"removal": "the special notice", "nominee": "the letter that takes back the nomination"}.get(x.how, "the letter")
        need += [(f"the date of {what}", x.letter_on), (f"when the Company received {what}", x.received_on)]
    if x.how == "nominee":
        need.append(("who takes back the nomination", x.named_by))
    if x.how == "removal":
        need += [("the member who gave the special notice", x.member), ("when its copy was sent to the Director", x.copy_on)]
    if x.how == "disqualified":
        need += [("the ground", x.ground), ("the facts", x.reason)]
    if x.how == "absent":
        need.append(("from when the Director was absent", x.since))
    if x.how == "rotation":
        need.append(("the article on retirement by turn", x.article))
    return [text for text, v in need if v in (None, "")]


def _months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    for last in (d.day, 30, 29, 28):
        try:
            return date(y, m + 1, last)
        except ValueError:
            continue
    raise AssertionError


def bad(k: Case, on: date) -> str | None:
    """Why it can't be recorded for a meeting of this day."""
    x = k.x
    if x.who and k.seat is None and not k.marks:
        return f"{k.name} is not a Director now"
    if x.letter_on and x.received_on and x.received_on < x.letter_on:
        return "The letter is received before it was written. Check the dates"
    if x.how == "post" and k.seat and k.post not in ("Managing Director", "Whole-time Director"):
        return f"{k.name} is not a Managing or Whole-time Director now"
    if x.how == "additional" and k.seat and k.post != "Additional Director":
        return f"{k.name} is not an Additional Director now"
    if x.how == "absent" and x.since and x.ends and x.ends < _months(x.since, 12) - timedelta(days=1):
        return "The absence is for less than 12 months"
    if x.how == "removal" and x.received_on:
        if (on - x.received_on).days - 1 < 14:
            return f"The special notice came on {dmy(x.received_on)}. The meeting can be held from {dmy(x.received_on + timedelta(days=15))}, after 14 clear days"
        if x.letter_on and on > _months(x.letter_on, 3):
            return f"The special notice is of {dmy(x.letter_on)}. It is good for a meeting within three months, up to {dmy(_months(x.letter_on, 3))}"
    if x.received_on and x.received_on > on and (x.how != "resign" or k.main == "general"):
        return f"The letter came on {dmy(x.received_on)}, after the meeting of {dmy(on)}"
    if k.main == "board" and x.how in ("resign", "post") and x.received_on and x.received_on > on:
        return f"The letter came on {dmy(x.received_on)}, after the meeting of {dmy(on)}"
    if x.how in ("death", "absent", "disqualified", "additional") and x.ends and x.ends > on:
        return f"The office ended on {dmy(x.ends)}, after the meeting of {dmy(on)}"
    return None


def missed(k: Case) -> tuple[int, int]:
    """(Board meetings of the 12 months here in the app, those the Director came to)."""
    if not k.x.since or not k.x.ends:
        return 0, 0
    ms = [m for m in k.f.meetings if m["type"] == "Board" and m["held"] and m["id"] and k.x.since <= m["on"] <= k.x.ends]
    return len(ms), sum(any(y["who"] == k.x.who and y["how"] != "absent" for y in m["present"]) for m in ms)


def checks(k: Case) -> list[dict]:
    x, f, out = k.x, k.f, []
    add = lambda ok, text: out.append({"ok": ok, "text": text})
    entered, n = k.done("entry"), len(k.left)
    if miss := lacks(k):
        add(None, f"Still to type: {joined(miss)}")
    m = k.general if k.main == "general" else k.board
    if not entered and x.who and (why := bad(k, m["on"] if m else max(f.today, x.ends or f.today))):
        add(False, why)
    if x.how == "resign" and x.ends and x.received_on:
        if x.ends < x.received_on:
            add(None, f"The last day in the letter is before the Company received it. The office ends on {day(x.received_on)}, the day it was received")
        else:
            add(True, "The last day is not before the day the letter was received")
        if x.ends > x.received_on + timedelta(days=FILE):
            add(None, f"The last day is more than 30 days after the letter was received. File Form DIR-12 on {day(x.ends)} itself")
    if x.who and not entered and x.how != "post":
        if n >= 2:
            add(True, f"{n} Directors remain. A private company needs 2")
        else:
            add(False, f"Only {n} Director{' remains' if n == 1 else 's remain'}, and a private company needs 2. Appoint another Director first, from Appointment of directors")
    if x.who and x.by:
        add(x.by != x.who or x.how == "post", f"{f.who(x.by)} can sign Form DIR-12" if x.by != x.who or x.how == "post" else f"{k.name} leaves, so another Director has to sign Form DIR-12")
    if x.how == "absent" and x.since and x.ends:
        all_, came = missed(k)
        if came:
            add(False, f"The minutes here show {k.name} at {came} of the {all_} Board meetings of these months. Then this ground does not apply")
        else:
            add(None if all_ else False, f"{all_} Board meeting{'s' if all_ != 1 else ''} held in these months with minutes here, and {k.name} came to none. Look that every meeting of the year is counted" if all_ else "No Board meeting of these months is here. Without meetings there was no absence. Look at the minutes book")
    if x.how == "removal":
        s = k.before
        if x.member and (total := sum(y.b - y.a + 1 for y in s.lots)):
            mine = [y for y in s.lots if y.who == x.member]
            own, paid = sum(y.b - y.a + 1 for y in mine), sum((y.b - y.a + 1) * y.paid for y in mine)
            ok = own * 100 >= total or paid >= 500000
            add(ok, f"{f.who(x.member)} holds {own * 100 / total:.2f}% of the shares, {rs(paid)} paid up. " + ("1% of the votes, or Rs. 5 lakh paid up, is enough" if ok else "1% of the votes, or Rs. 5 lakh paid up, is needed. Members can give the notice together: keep the signed notice of all"))
        if x.received_on and m and not bad(k, m["on"]):
            add(True, "The special notice came at least 14 clear days before the meeting, and not more than 3 months before")
        if x.copy_on and x.received_on:
            gap = (x.copy_on - x.received_on).days
            add(0 <= gap <= 2, "The copy went to the Director at once" if 0 <= gap <= 2 else f"The copy went to the Director after {gap} days. The Act asks for it at once" if gap > 2 else "The copy to the Director is dated before the notice came")
        if not k.done("general"):
            add(None, "The Director has to be heard at the meeting, whether a member or not")
        if x.reply == "yes":
            add(None, "Send the reply of the Director to the members with the notice, or read it at the meeting if it came too late")
        add(None, "The Board can never appoint a removed Director again. The members can fill the place at the same meeting only if special notice of that was given too")
    if x.how == "rotation":
        add(None, "For a private company only if its articles ask for retirement by turn. If the members choose the Director again, nothing changes and no form is needed")
        add(None, "If the members neither fill the place nor decide to leave it empty, the meeting is adjourned by a week, and the Director may then stay. So the resolution says both")
        if k.general and k.general["type"] != "AGM":
            add(False, "Directors retire by turn only at an Annual General Meeting")
    if x.how == "death":
        add(None, "The date of death in Form DIR-12 has to be the same as in the record of the DIN. Keep the death certificate. Shares go to the heirs by a share transfer after death")
    if x.how == "resign" and n == 0 and x.who:
        add(False, "No Director would remain. A resigning Director stays until the promoter or the Government appoints others, so appoint two first")
    if x.who and x.bank == "yes" and "bank" not in k.settled:
        add(None, f"{k.name} signs at the bank. Change it")
    if x.who and not entered and x.how != "post":
        add(None, "At least one Director who remains has to stay in India for 182 days of the year")
    for part in k.filed.values():
        if not part["done"] and part["by"] < f.today:
            add(False, f"Form DIR-12 was due by {day(part['by'])}. A late fee applies")
    return out


def steps(k: Case, files: dict[str, list]) -> list[dict]:
    """In order: {text, note, by, done, tab}."""
    x, out, today = k.x, [], k.f.today
    add = lambda text, done, note="", by=None, tab="details": out.append({"text": text, "done": bool(done), "note": note, "by": by, "tab": tab, "late": bool(by and not done and by < today)})
    add("Who leaves, and why", not lacks(k), f"{k.name}, {HOW[x.how]}" if x.who else "")
    if x.who and x.how != "post" and len(k.left) < 2 and not k.done("entry"):
        add("Appoint another Director", False, "A private company needs 2. Do it from Appointment of directors", k.begins)
    if x.how in ("resign", "post", "nominee", "removal"):
        what = {"removal": "Special notice of the member", "nominee": "Letter that takes back the nomination"}.get(x.how, "Letter of the Director")
        key = "notice" if x.how == "removal" else "letter"
        add(f"{what}, signed", files.get(key), f"Received on {day(x.received_on)}. Keep the signed copy here" if x.received_on else "Keep the signed copy here")
    if x.how == "removal":
        add("Copy sent to the Director", x.copy_on, f"On {day(x.copy_on)}" if x.copy_on else "At once, with the right to be heard")
    if x.how == "death":
        add("Death certificate", files.get("proof"), "It goes with Form DIR-12")
    said = lambda part, m: (f"Meeting of {day(m['on'])}" + ("" if k.done(part) or not m["held"] else ", held. What it decided is to be recorded")) if m else ""
    lost = k.done("general") == "lost" or k.done("board") == "lost"
    if k.main == "general":
        if k.general is None or k.general["type"] == "EGM" or k.board:
            add("Board meeting that calls the members’ meeting", k.board and k.board["held"], said("board", k.board), None, "board")
        add(("Not removed by the members" if x.how == "removal" else "The Director stays") if lost else "Decided by the members" if k.done("general") else "Members’ meeting", k.done("general"), said("general", k.general) or ("At the AGM" if x.how == "rotation" else "21 clear days of notice"), None, "members")
    else:
        add("Not agreed by the Board" if lost else "Noted by the Board" if k.done("board") else "Board meeting", k.done("board"), said("board", k.board) or ("The Board only notes it. The office ends without its approval" if k.free else ""), None, "board")
    if lost:
        return out
    last = k.begins
    add("Entry in the register of Directors", k.done("entry"), f"Last day {day(last)}" if k.done("entry") else f"On {day(last)} or later" if last and last > today else "Written by the app when the members decide" if k.main == "general" else "Record it on the page of the Board meeting" if last else "", None, "general" if k.main == "general" else "board")
    d = k.filed.get("entry")
    by = d["by"] if d else max(last, (x.received_on or last) + timedelta(days=FILE) if x.how == "resign" else last + timedelta(days=FILE)) if last else None
    add("File Form DIR-12", d and d["done"], f"SRN {d['done']['srn']}" if d and d["done"] else "You file it on the MCA site, and type the SRN here", by, "form")
    if x.how != "post":
        left = [SETTLE[y].split(",")[0] for y in open_ends(k)]
        add("Settle what is open with the Director" if x.how != "death" else "Settle what is open", not left, "To do: " + joined([y[0].lower() + y[1:] if not y.startswith("GST") else y for y in left]) if left else "", None, "details")
    return out


def open_ends(k: Case) -> list[str]:
    x = k.x
    need = {"bank": x.bank != "no", "portals": x.portals != "no", "guarantee": x.guarantee.strip().lower() not in ("none", "nil", "no"), "loan": x.loan.strip().lower() not in ("none", "nil", "no"), "handover": True}
    return [y for y, v in need.items() if v and y not in k.settled]


def state(k: Case, files: dict[str, list]) -> dict:
    left = next((s for s in steps(k, files) if not s["done"]), None)
    if left is None:
        return {"text": "Not decided, the Director stays" if "lost" in (k.done("board"), k.done("general")) else "Finished", "by": None, "late": False, "open": False}
    due = next((s for s in steps(k, files) if s["by"] and not s["done"]), left)
    return {"text": left["text"], "by": due["by"], "late": due["late"], "open": True}


# ---- words for the meetings ---------------------------------------------------------------------------------------------------------------
def agenda(k: Case, part: str) -> list[Item]:
    """What goes on the agenda of its Board or members' meeting."""
    main = Item(key="leave", work=k.id)
    if part == "general":
        return [main]
    lead = [Item(key="leave_call", work=k.id)] if k.main == "general" else [main]
    return [*lead, *([Item(key="leave_sign", work=k.id)] if k.main == "board" and k.x.how != "post" and "yes" in (k.x.bank, k.x.portals) else [])]


def words(k: Case, m: dict, key: str) -> dict[str, str]:
    x, f = k.x, k.f
    give = lambda title, note="", minutes="", resolution="": {"title": title, "note": note, "minutes": minutes, "resolution": resolution}
    dt = lambda d, what="date": day(d) if d else f"[{what}]"
    stay = [f"{f.who(i)} (DIN {f.people[i]['din'] or '[DIN]'})" for i in k.left if i != x.who and i in f.people]
    signs = stay[:2] if x.by not in k.left or x.by == x.who else [f"{f.who(x.by)} (DIN {f.people[x.by]['din'] or '[DIN]'})", *[y for y in stay if not y.startswith(f.who(x.by) + " (")][:1]]
    sig, one = joined(signs) or "[a Director who stays]", signs[0] if signs else "[a Director who stays]"
    both = f"{sig}, Directors, are severally authorised" if len(signs) > 1 else f"{sig}, Director, is authorised"
    file = f"RESOLVED FURTHER THAT {both} to sign and file Form DIR-12 with the Registrar of Companies, to enter this in the register of directors, and to do all that is needed for this."
    last, why, n = dt(k.begins, "last day"), x.reason.strip().rstrip("."), len(k.left)
    remain = f"The Board noted that {n} Director{'s remain' if n != 1 else ' remains'}" + (", which is enough for a private company." if n > 2 else ", which is the least a private company needs." if n == 2 else ", and that a private company needs two, so another Director has to be appointed.")
    since = k.seat["from"] if k.seat else None
    thanks = f"The Board thanked {k.name} for the work done{f' since {day(since)}' if since else ''}."
    if key == "leave_sign":
        where = joined([y for y, v in (("operate the bank accounts of the Company", x.bank == "yes"), ("sign for it on the GST, income tax, provident fund and other portals", x.portals == "yes")) if v]) or "sign for the Company"
        return give("Signing at the bank and on the portals", f"To end the signing of {k.name}.", f"The Board noted that {k.name} signs for the Company at the bank or on its portals, and that this has to end with the office.",
                    f"RESOLVED THAT the authority of {k.name} to {where} ends at the close of {last}.\nRESOLVED FURTHER THAT {one}, Director, is authorised to give this resolution to the banks and to change the authorised person on the portals.")
    if key == "leave_call":
        g = k.general
        when = f"on {day(g['on'], True)}" if g else "on [date]"
        what = "the Annual General Meeting" if g and g["type"] == "AGM" else "an Extraordinary General Meeting"
        by = f"{f.who(g['notice_by'])}" if g and g.get("notice_by") in f.people else one
        place = g["place"] if g and g["place"] else "the registered office of the Company"
        if x.how == "rotation":
            return give("Calling a meeting of the members", f"To call {what} {when}.", f"The Chairperson said that {k.name} retires by rotation. The draft notice was placed before the Board.", f"RESOLVED THAT {what} of the members be held {when} at {clock(g['start'] if g else None)} at {place}, and that the draft notice is approved and {by}, Director, is authorised to sign and send it.")
        return give("Special notice to remove a Director, and calling a meeting of the members", f"The special notice of {f.who(x.member) if x.member else '[member]'} to remove {k.name} is enclosed.", f"The special notice dated {dt(x.letter_on)} of {f.who(x.member) if x.member else '[member]'}, which the Company received on {dt(x.received_on)}, to remove {k.din} from the office of Director under section 169 of the Companies Act, 2013, was placed before the Board. The Board noted that its copy was sent to {k.name} on {dt(x.copy_on)}, and that {k.name} has the right to be heard at the meeting.",
                    f"RESOLVED THAT the special notice is noted, and that {what} of the members be held {when} at {clock(g['start'] if g else None)} at {place}, to consider the resolution given in it.\nRESOLVED FURTHER THAT the draft notice is approved and {by}, Director, is authorised to sign it and to send it to the members and to {k.name}, with the reply of {k.name}, if one is received in time.")
    if x.how == "removal":
        own = members(f, min(m["on"], f.today))
        total = sum(own.values())
        part = f"who holds {inr(own.get(x.member, 0))} shares, {own.get(x.member, 0) * 100 / total:.2f}% of the voting power," if x.member and total else "who holds [number] shares,"
        answer = {"yes": f"{k.name} sent a reply, which is enclosed, and has the right to be heard at the meeting.", "no": f"{k.name} has the right to be heard at the meeting. No reply was received till the date of this notice."}.get(x.reply or "", f"{k.name} has the right to be heard at the meeting, and may send a reply and ask that it be told to the members.")
        mine = own.get(x.who or 0, 0)
        return give(k.title, f"The Company received a special notice dated {dt(x.letter_on)} from {f.who(x.member) if x.member else '[member]'}, {part} to remove {k.din} from the office of Director under section 169 of the Companies Act, 2013. A copy was sent to {k.name} on {dt(x.copy_on)}.\nThe reason given in the notice is: {why or '[the reason in the notice]'}.\n{answer}\nThe special notice is open to members at the registered office. {k.name} is interested in this resolution, and holds {inr(mine) if mine else 'no'} shares in the Company. No other Director, key manager or relative of theirs has an interest in it.",
                    f"The Chairperson read the special notice of {f.who(x.member) if x.member else '[member]'} dated {dt(x.letter_on)}. {k.name} was given the opportunity to be heard. The members considered the matter.",
                    f"RESOLVED THAT under section 169 and other applicable provisions of the Companies Act, 2013, and as proposed in the special notice received under section 115, {k.din} is removed from the office of Director of the Company from the close of this meeting.\nRESOLVED FURTHER THAT any Director of the Company is authorised to file Form DIR-12 with the Registrar of Companies and to do all that is needed for this.")
    if x.how == "rotation":
        art = x.article or "article [number]"
        return give(k.title, f"{k.din} retires by rotation at this meeting under {art} of the articles of association, and does not seek to be appointed again. It is proposed not to fill the place now. Except {k.name}, no Director, key manager or relative of theirs has an interest in this resolution. The Board recommends it to the members.", f"The Chairperson said that {k.name} retires by rotation and does not seek to be appointed again.",
                    f"RESOLVED THAT {k.din}, Director, who retires by rotation at this Annual General Meeting under {art} of the articles of association and does not seek to be appointed again, is not re-appointed, and that the vacancy is not filled.\nRESOLVED FURTHER THAT any Director of the Company is authorised to file Form DIR-12 with the Registrar of Companies and to do all that is needed for this.")
    out = lambda note, says, first: give(k.title, note, says, f"{first}\n{file}")
    letter = f"the letter dated {dt(x.letter_on)}, which the Company received on {dt(x.received_on)}"
    if x.how == "resign":
        early = f"{last}, the day it was received" if x.ends and x.received_on and x.ends < x.received_on else f"{last}, the date given in the letter"
        return out(f"To note the resignation of {k.name}. The letter dated {dt(x.letter_on)}, received on {dt(x.received_on)}, is enclosed.",
                   f"The letter of resignation of {k.din} dated {dt(x.letter_on)}, which the Company received on {dt(x.received_on)}, was placed before the Board.{f' The reason given is: {why}.' if why else ''} The Board noted that the resignation takes effect at the close of {early}. {remain}\n{thanks}",
                   f"RESOLVED THAT the resignation of {k.din} as {k.post} of the Company, by the letter received on {dt(x.received_on)}, is noted under section 168 of the Companies Act, 2013, with effect from the close of {last}.")
    if x.how == "death":
        return out(f"To note the death of {k.name} on {last}.", f"The Chairperson told the Board with deep sorrow of the death of {k.din}, {k.post}, on {last}. The Board stood in silence for a minute. {remain}", f"RESOLVED THAT the Board records with deep sorrow the death of {k.din}, {k.post}, on {last}, and places on record its thanks for the work done for the Company.")
    if x.how == "absent":
        return out(f"To note the end of the office of {k.name} under section 167(1)(b).", f"The Board noted from the minutes that {k.name} did not attend any Board meeting held from {dt(x.since)} to {last}. {remain}", f"RESOLVED THAT the Board notes that {k.din}, {k.post}, did not attend any of the meetings of the Board held during the twelve months from {dt(x.since)} to {last}, with or without leave of absence, and that the office of Director became vacant on {last} under section 167(1)(b) of the Companies Act, 2013.")
    if x.how == "disqualified":
        return out(f"To note the end of the office of {k.name} under section 167.", f"The facts were placed before the Board: {why or '[facts]'}. {remain}", f"RESOLVED THAT the Board notes that the office of {k.din}, {k.post}, became vacant on {last} under section 167(1)({x.ground or '[clause]'}) of the Companies Act, 2013, because of the following: {why or '[facts]'}.")
    if x.how == "additional":
        return out(f"To note that the office of {k.name} ended at the AGM of {last}.", f"The Chairperson said that the members did not appoint {k.name} as Director at the Annual General Meeting of {last}. {remain}\n{thanks}", f"RESOLVED THAT the Board notes that {k.din}, Additional Director, was not appointed as Director at the Annual General Meeting of {last}, and that the office ended on that date under section 161(1) of the Companies Act, 2013.")
    if x.how == "nominee":
        by = x.named_by or "[who named the Director]"
        return out(f"{by} took back the nomination of {k.name}. Its letter is enclosed.", f"{letter[0].upper() + letter[1:]}, of {by}, which takes back the nomination of {k.name}, was placed before the Board. {remain}\n{thanks}", f"RESOLVED THAT the letter of {by} dated {dt(x.letter_on)}, which takes back the nomination of {k.din}, is noted, and {k.name} ceases to be {k.post} of the Company from the close of {last}.")
    return out(f"{k.name} asks to give up the post of {k.post}, and stays as Director. The letter is enclosed.", f"{letter[0].upper() + letter[1:]}, of {k.name}, asking to give up the post of {k.post} from {last}, was placed before the Board.{f' The reason given is: {why}.' if why else ''}\n{thanks}", f"RESOLVED THAT the request of {k.din} to give up the post of {k.post} from the close of {last} is accepted, and that {k.name} continues as Director of the Company, not in full-time service.")


def report(k: Case) -> str:
    """The line for the Board's Report of the year."""
    return f"During the year, {k.din} ceased to be {k.post if k.x.how == 'post' else 'a Director'} from {day(k.begins) if k.begins else '[date]'} because of {WHY.get(k.x.how, 'own request').lower()}. The Board places on record its thanks for the work done."


# ---- papers -------------------------------------------------------------------------------------------------------------------------------------
def _home(k: Case) -> str:
    return k.ask("address", "address")


def resignation(k: Case) -> list[E]:
    f, x = k.f, k.x
    on = day(x.letter_on) if x.letter_on else "[date of the letter]"
    last = day(x.ends) if x.ends else "[last day]"
    what = f"give up the post of {k.post}, and stay as Director," if x.how == "post" else f"resign from the office of {k.post}"
    return [p(on, align="R"), p(f"From\n{k.name}\n{_home(k)}"), p(f"To\nThe Board of Directors\n{f.name}\n{f.office(f.today) or '[registered office]'}"), p(f"**Subject: {'Giving up the post of ' + k.post if x.how == 'post' else 'Resignation as ' + k.post}**", align="L"), p("Dear Sir or Madam,", align="L"),
            p(f"I, {k.din}, {what} of {f.name}{'' if x.how == 'post' else ' under section 168 of the Companies Act, 2013'}, with effect from the close of {last}. The reason is: {x.reason.strip().rstrip('.') or '[reason]'}."),
            p("Please place this letter before the Board, file Form DIR-12 with the Registrar of Companies within the time allowed, and send me a receipt of this letter and a copy of the form filed."), p("I thank the Board for its support."),
            p("Yours faithfully,", align="L", after=0), sign([k.name, f"DIN: {k.ask('din', 'DIN')}"], [f"Date: {on}", "Place:"])]


def _letter(k: Case, on: date, subject: str, *text: str) -> list[E]:
    f = k.f
    return [*letterhead(f, min(on, f.today)), p(day(on), align="R"), p(f"To\n{k.name}\n{_home(k)}"), p(f"**Subject: {subject}**", align="L"), p(f"Dear {k.name},", align="L"), *(p(y) for y in text), p(_for(f), after=0), sign(f.signer(k.x.by if k.x.by != k.x.who else None, min(on, f.today)))]


def receipt(k: Case) -> list[E]:
    x = k.x
    at = f" at the meeting on {day(k.board['on'])}" if k.board else " at its next meeting"
    law = [] if x.how == "post" else [f"By the letter, you cease to be a Director at the close of {day(k.begins) if k.begins else '[last day]'}. Under section 168(2) of the Companies Act, 2013, a Director who resigned stays liable for offences that took place during the time in office."]
    return _letter(k, k.f.today, "Receipt of your letter", f"The Company received your letter dated {day(x.letter_on) if x.letter_on else '[date]'} on {day(x.received_on) if x.received_on else '[date]'}. It will be placed before the Board{at}." if not k.done("board") else f"The Company received your letter dated {day(x.letter_on)} on {day(x.received_on)}. It was placed before the Board at the meeting on {day(k.board['on'])}.", *law)


def farewell(k: Case) -> list[E]:
    f, x = k.f, k.x
    own = members(f, f.today).get(x.who or 0, 0)
    d = k.filed.get("entry")
    how = {"removal": "The members removed you from the office of Director at their meeting on", "rotation": "You retired by rotation at the Annual General Meeting on"}.get(x.how)
    first = f"{how} {day(k.begins)}." if how else f"You ceased to be a Director at the close of {day(k.begins)}." + (f" The Board noted it at its meeting on {day(k.board['on'])}." if k.board and k.done("board") else "")
    rows = [["Papers, files and passwords of the Company", ""], ["Cheque books, bank cards and tokens", ""], ["Laptop, phone, keys and the seal, if any", ""], [f"Money due to you, or from you: {x.loan or '[amount, or none]'}", ""], [f"Personal guarantees given to banks for the Company: {x.guarantee or '[list, or none]'}. The bank has to release them. They do not end with the office", ""], *([[f"Your shares stay yours: {inr(own)} shares, folio {k.man.get('folio') or '[folio]'}", ""]] if own else [])]
    es = _letter(k, f.today, "End of your office as Director", f"{first} The Company will file Form DIR-12{f' by {day(d["by"])}' if d and not d['done'] else ''} and send you a copy.",
                 *(["You may also send your letter to the Registrar in Form DIR-11, with the reasons, within 30 days from the resignation. This is your choice. It is not a duty."] if x.how == "resign" else []), "Please hand over the following:", "We thank you for your work for the Company.")
    at = next(i for i, e in enumerate(es) if e.text.startswith("Please hand over"))
    return [*es[:at + 1], t([["No.", "To hand over or settle", "Done"], *([str(i), *y] for i, y in enumerate(rows, 1))], [1.2, 12.3, 2.5]), *es[at + 1:]]


def special(k: Case) -> list[E]:
    f, x = k.f, k.x
    who, own = f.people.get(x.member) or {}, members(f, f.today)
    n, total = own.get(x.member or 0, 0), sum(own.values())
    on = day(x.letter_on) if x.letter_on else "[date of the notice]"
    name = who.get("name") or "[name of the member]"
    return [p(on, align="R"), p(f"From\n{name}\nFolio {who.get('folio') or '[folio]'}, {inr(n) if n else '[number]'} shares\n{who.get('address') or '[address]'}"), p(f"To\nThe Board of Directors\n{f.name}\n{f.office(f.today) or '[registered office]'}"), p("**Subject: Special notice under sections 115 and 169 of the Companies Act, 2013**", align="L"),
            p(f"I hold {inr(n) if n else '[number]'} shares of the Company, which is {f'{n * 100 / total:.2f}%' if n and total else '[percentage]'} of the voting power. I give special notice that I intend to move the following ordinary resolution at the next general meeting of the Company, to be held not earlier than 14 clear days after this notice:"),
            *quoted(f"RESOLVED THAT under section 169 and other applicable provisions of the Companies Act, 2013, {k.din} is removed from the office of Director of the Company."), p(f"The reason is: {x.reason.strip().rstrip('.') or '[reason]'}."), p(f"Please send a copy of this notice to {k.name} at once, and give notice of the resolution to the members as the law asks."), sign([name, f"Folio {who.get('folio') or '[folio]'}"], [f"Date: {on}", "Place:"])]


def copy(k: Case) -> list[E]:
    x, f = k.x, k.f
    when = f"at a general meeting on {day(k.general['on'])}" if k.general else "at the next general meeting"
    return _letter(k, x.copy_on or f.today, "Special notice to remove you as Director", f"The Company received on {day(x.received_on) if x.received_on else '[date]'} a special notice from {f.who(x.member) if x.member else '[member]'}, a member, of a resolution to remove you from the office of Director. A copy is enclosed, as section 169(3) of the Companies Act, 2013 asks.",
                   f"The resolution will be placed before the members {when}. You have the right to be heard at the meeting, whether or not you are a member.", "You may also send a written representation of reasonable length and ask that it be told to the members. If it reaches us before the notice of the meeting is sent, it will go with the notice. If it comes later, it will be sent to the members if there is time, and otherwise you may ask that it be read out at the meeting.")


def _proof(k: Case) -> list[str]:
    extra = {"resign": ["Letter of resignation", "Evidence of cessation: the receipt of the letter by the Company"], "post": ["Letter of the Director"], "death": ["Death certificate"], "nominee": ["Letter that takes back the nomination"], "removal": ["Special notice of the member", "Proof that its copy was sent to the Director"], "absent": ["List of the Board meetings of the twelve months, with who came"], "disqualified": ["Order or other proof of the ground"], "additional": ["Minutes of the AGM, or its extract"]}.get(k.x.how, [])
    return [*extra, f"Certified copy of the {'resolution of the members' if k.main == 'general' else 'Board resolution'}"]


def fields(k: Case, part: str = "entry") -> list[list[str]]:
    f, x = k.f, k.x
    m = k.general if k.main == "general" else k.board
    who = [["CIN", f.cin or "[CIN]"], ["Company and registered office", f"{f.name}, {f.office(f.today) or '[registered office]'}"]]
    last = day(k.begins) if k.begins else "[date]"
    if part == "dir11":
        return [["DIN", k.ask("din", "DIN")], ["Name", k.name], ["Nationality", k.ask("nationality", "nationality")], *who, ["Date of appointment", day(k.seat["from"]) if k.seat else "[date]"], ["Designation", k.post], ["Resignation given to the Company on", day(x.received_on) if x.received_on else "[date]"], ["Takes effect on", last], ["Reasons", x.reason.strip() or "[reason]"], ["Signed by", f"{k.name}, with digital signature"]]
    law = {"resign": "Resignation under section 168", "death": "Death", "removal": "Removal under section 169", "absent": "Vacation of office under section 167", "disqualified": "Vacation of office under section 167", "rotation": "Retired by rotation, section 152(6)", "additional": "End of term under section 161(1)", "nominee": "Withdrawal of nomination"}.get(x.how)
    return [*who, ["DIN", k.ask("din", "DIN")], ["Name", k.name], *([["Reason", "Change in designation"], ["From", k.post], ["Designation", "Director"], ["Executive or not", "Non-executive"], ["Date of the change", last]] if x.how == "post" else [["Reason", "Cessation"], ["Designation", k.post], ["How the office ended", law or ""], *([["Letter received on", day(x.received_on)]] if x.how == "resign" and x.received_on else []), ["Date of death" if x.how == "death" else "Date of cessation", last]]),
            ["Resolution", f"{'Members' if k.main == 'general' else 'Board of Directors'}, {day(m['on']) if m else '[date]'}"], ["Signed by", (f"{f.who(x.by)}, DIN {f.people[x.by]['din'] or '[DIN]'}, with digital signature" if x.by in f.people and (x.by != x.who or x.how == "post") else "[a Director who stays]") + ("" if x.how == "post" else ". The one who left cannot sign it")], ["Certificate of a CA, CS or CMA", "Not needed for a small company" if f.small else "Needed"]]


def dir11_by(k: Case) -> date | None:
    return max(k.begins, (k.x.received_on or k.begins)) + timedelta(days=FILE - 1) if k.begins else None


def form(k: Case, part: str = "entry") -> list[E]:
    own = part == "dir11"
    d = k.filed.get("entry")
    by = dir11_by(k) if own else d["by"] if d else None
    ready = ["Letter of resignation", "Proof that it was sent", "Receipt by the Company, if it was given"] if own else _proof(k)
    return [*([] if own else [c(k.f.name.upper(), 14, after=1)]), c(f"DETAILS FOR FORM {'DIR-11' if own else 'DIR-12'}", after=1), c("Filed by the Director who resigned, not by the Company. It is a choice, not a duty" if own else "To copy into the form on the MCA site. The app does not file it", 10, False, 10),
            *([h(f"Last date {day(by)}")] if by else []), t(fields(k, part), [6, 10], head=False), h("To keep ready as PDF"), p("\n".join(f"{i}. {y}" for i, y in enumerate(ready, 1)), align="L")]


def line(k: Case) -> list[E]:
    return [c("FOR THE BOARD'S REPORT OF THE YEAR"), *quoted(report(k)), p("The app adds the change of Directors to the report of the year by itself. Use this line if you want to give thanks too.")]


def papers(k: Case) -> list[Paper]:
    x, out = k.x, []
    lost = "lost" in (k.done("board"), k.done("general"))
    wait = "" if k.done("entry") else "After the entry in the register"
    if x.how in ("resign", "post"):
        out += [Paper("letter", "Letter of resignation" if x.how == "resign" else "Letter to give up the post", "From the Director", lambda: resignation(k), False), Paper("receipt", "Receipt of the letter by the Company", "From the Company", lambda: receipt(k))]
    if x.how == "removal":
        out += [Paper("notice", "Special notice by a member", "Before the meeting", lambda: special(k), False), Paper("copy", "Copy of the notice sent to the Director", "Before the meeting", lambda: copy(k))]
    if lost:
        return out
    if x.how not in ("death", "post"):
        out.append(Paper("end", "Letter to the Director who left, with handover list", "After the office ends", lambda: farewell(k), later=wait))
    out += [Paper("dir12", "Details for Form DIR-12", "After the office ends", lambda: form(k), later=wait), Paper("entry", "Entry in the register of Directors", "After the office ends", lambda: entry(k), False, later=wait), Paper("line", "Line for the Board's Report", "After the office ends", lambda: line(k), False, later=wait)]
    if x.how == "resign":
        out.append(Paper("dir11", "Details for Form DIR-11, if the Director wants to file it", "After the office ends", lambda: form(k, "dir11"), False, later=wait))
    return out
