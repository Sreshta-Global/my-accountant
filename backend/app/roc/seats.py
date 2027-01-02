"""The appointment of a Director: the kinds, what is typed, the checks, the words for both meetings, and the papers.

Read on 2 January 2027: sections 149, 152, 161, 164, 165, 184 and 196 of the Companies Act, 2013, and the rules on Directors. What isn't known stays as a [mark]."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import Field, field_validator

from app.roc.deals import Deal
from app.roc.paper import BR, E, c, h, p, sign, t
from app.roc.record import D, Money, Pid, State, Text, Typed, dmy, inr
from app.roc.yearly import (
    File,
    Item,
    Long,
    Paper,
    _for,
    clock,
    day,
    joined,
    letterhead,
    members,
    quoted,
    rs,
)

HOW = {"additional": "Additional Director", "members": "Director, by the members", "vacancy": "Place of a Director who left", "md": "Managing Director", "wtd": "Whole-time Director", "nominee": "Nominee Director", "alternate": "Alternate Director"}
POST = {"additional": "Additional Director", "members": "Director", "vacancy": "Director (casual vacancy)", "md": "Managing Director", "wtd": "Whole-time Director", "nominee": "Nominee Director", "alternate": "Alternate Director"}
KEPT = {"dir2": "Signed Form DIR-2, with proof of identity and address", "dir8": "Signed Form DIR-8", "mbp1": "Signed Form MBP-1", "letter": "Letter of appointment, accepted", "dir12": "Form DIR-12 as filed, with its challan", "other": "Other papers"}
ASIDE = ("appoint_note",)  # items that only go along with another one
WORD = "the appointment"
FILE, MOST, SEATS = 30, 15, 20  # days for DIR-12; Directors without a special resolution; companies one person may be a Director of


class Firm(Typed):
    """Another company or firm of the new Director."""
    name: Annotated[Text, Field(min_length=1, max_length=200)]
    director: bool = False
    nature: Annotated[Text, Field(max_length=100)] = ""
    holding: Annotated[Text, Field(max_length=60)] = ""
    since: date | None = None
    until: date | None = None

    @property
    def what(self) -> str:
        return " and ".join(y for y in ("Director" if self.director else "", self.nature) if y) or "[nature of interest]"


class Seat(Typed):
    """What is typed. Nothing is needed to save it; the checks tell what is missing."""
    how: Literal["additional", "members", "vacancy", "md", "wtd", "nominee", "alternate"] = "additional"
    who: Pid | None = None
    start: date | None = None  # none: the day of the meeting
    article: Annotated[Text, Field(max_length=100)] = ""
    fulltime: bool = False
    category: Literal["Professional", "Promoter", "Independent"] | None = None
    by: Pid | None = None  # signs the letter and the form
    why: Long = ""  # experience, for the minutes and the members
    relative: Annotated[Text, Field(max_length=300)] = ""  # relation with other Directors
    dir2_on: date | None = None
    dir8_on: date | None = None
    mbp_on: date | None = None
    clearance: Literal["yes", "no"] | None = None  # of the Ministry of Home Affairs
    institute: Annotated[Text, Field(max_length=200)] = ""
    firms: list[Firm] = Field(default=[], max_length=40)
    years: Annotated[int, Field(ge=1, le=5)] | None = None
    pay: Money | None = None  # a month; 0 is none
    place_of: Pid | None = None  # the one who left, or who is absent
    left_on: date | None = None  # or: absent from
    left_why: Annotated[Text, Field(max_length=100)] = ""
    term: date | None = None  # until when the one who left would have stayed
    named_by: Annotated[Text, Field(max_length=200)] = ""
    named_on: date | None = None

    @field_validator("article")
    @classmethod
    def _article(cls, v: str) -> str:
        return Deal(article=v).article


@dataclass
class Case:
    id: int
    x: Seat
    f: File
    before: State
    board: dict | None = None
    general: dict | None = None
    marks: dict[str, dict] = field(default_factory=dict)  # board, general: {result, event}
    filed: dict[str, dict] = field(default_factory=dict)  # part: {key, by, done}
    key = "appoint"

    @property
    def man(self) -> dict:
        return self.f.people.get(self.x.who) or {}

    @property
    def name(self) -> str:
        return self.man.get("name") or "[name of the person]"

    @property
    def din(self) -> str:
        return f"{self.name} (DIN {self.man.get('din') or '[DIN]'})"

    @property
    def born(self) -> date | None:
        return date.fromisoformat(str(self.man["dob"])) if self.man.get("dob") else None

    def ask(self, key: str, text: str) -> str:
        return self.man.get(key) or f"[{text}]"

    @property
    def sits(self) -> str | None:
        """The post the person had before this."""
        return next((d["post"] for d in self.before.sitting() if d["who"] == self.x.who and "director" in d["post"].lower()), None)

    @property
    def new(self) -> bool:
        return self.x.how not in ("md", "wtd")

    @property
    def main(self) -> str:
        """The meeting that appoints."""
        return "general" if self.x.how == "members" else "board"

    @property
    def old_age(self) -> bool:
        return bool(not self.new and self.born and _age(self.born, self.begins or self.f.today) >= 70)

    @property
    def asks(self) -> str | None:
        """The resolution the members pass, if any."""
        return "special" if self.old_age else "ordinary" if self.x.how in ("additional", "members", "vacancy") else None

    @property
    def begins(self) -> date | None:
        m = self.general if self.main == "general" else self.board
        return self.x.start or (m["on"] if m else None)

    def done(self, part: str) -> str | None:
        return (self.marks.get(part) or {}).get("result")

    @property
    def title(self) -> str:
        return f"Appointment of {self.name} as {POST[self.x.how] if self.x.how != 'vacancy' else 'Director in a casual vacancy'}"


def _age(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def agm_by(f: File, on: date) -> date:
    """The last day for the next AGM after this day."""
    first = f.inc.year if f.inc.month >= 4 else f.inc.year - 1
    y = max(first, (on.year if on.month >= 4 else on.year - 1) - 1)
    while True:
        last = date(y + 1, 12, 31) if y == first else date(y + 1, 9, 30)
        held = any(m["type"] == "AGM" and m["held"] and m["fy"] == f"{y}-{(y + 1) % 100:02d}" and m["on"] <= on for m in f.meetings)
        if last >= on and not held:
            return last
        y += 1


def lacks(k: Case) -> list[str]:
    """Without these it can't be entered in the register."""
    x = k.x
    need = [("the person", x.who)]
    if x.who:
        need += [("the DIN of the person", k.man.get("din"))]
    if k.new and not k.sits:
        need += [("the date of Form DIR-2", x.dir2_on), ("the date of Form DIR-8", x.dir8_on)]
    if x.how in ("additional", "nominee", "alternate"):
        need += [("the article that allows it", x.article)]
    if not k.new:
        need += [("for how many years", x.years), ("the pay, or 0", x.pay)]
    if x.how == "vacancy":
        need += [("who left", x.place_of), ("when that Director left", x.left_on), ("why that Director left", x.left_why)]
    if x.how == "nominee":
        need += [("who names the Director", x.named_by), ("the date of the letter that names the Director", x.named_on)]
    if x.how == "alternate":
        need += [("the Director who is absent", x.place_of), ("from when that Director is absent", x.left_on)]
    return [text for text, v in need if v in (None, "")]


def bad(k: Case, on: date) -> str | None:
    """Why it can't be entered for a meeting of this day."""
    x = k.x
    if x.start and x.start < on:
        return f"The appointment is from {dmy(x.start)}, before the meeting of {dmy(on)}. An appointment is never dated back"
    if k.sits and k.new and not (x.how == "members" and k.sits != "Director"):
        return f"{k.name} is already {k.sits}"
    for d, name in ((x.dir2_on, "DIR-2"), (x.dir8_on, "DIR-8")):
        if d and k.new and d > on:
            return f"Form {name} is dated {dmy(d)}, after the meeting of {dmy(on)}"
    return None


def checks(k: Case) -> list[dict]:
    x, f, out = k.x, k.f, []
    add = lambda ok, text: out.append({"ok": ok, "text": text})
    over = k.done(k.main)
    if miss := lacks(k):
        add(None, f"Still to type: {joined(miss)}")
    if x.who and not k.man.get("din"):
        add(False, "No DIN yet. Nobody can be appointed without it: get it first with Form DIR-3. The words for the Board are under Documents")
    m = k.general if k.main == "general" else k.board
    if not over and x.who:
        if why := bad(k, m["on"] if m else max(f.today, x.start or f.today)):
            add(False, why)
        elif k.new and x.dir2_on and x.dir8_on:
            add(True, "Form DIR-2 and Form DIR-8 are dated before the appointment")
    if x.who:
        need = [name for key, name in (("pan", "PAN"), ("dob", "date of birth"), ("father", "father's name"), ("nationality", "nationality"), ("occupation", "occupation"), ("address", "address"), ("email", "email"), ("mobile", "mobile")) if not k.man.get(key)]
        if need:
            add(False, f"{k.name}: add {joined(need)}")
        if k.born and k.begins:
            age = _age(k.born, k.begins)
            if age < (18 if k.new else 21):
                add(False, f"{k.name} is {age} years old. The least age is {18 if k.new else 21}")
            elif k.old_age:
                add(False, f"{k.name} is {age} years old. From the age of 70, the members have to pass a special resolution that gives the reason")
        add(None, "Look on the MCA site that the DIN is active, its KYC is done, and the person is not disqualified")
    board = {d["who"] for d in k.before.sitting() if "director" in d["post"].lower()} - ({x.place_of} if x.how == "vacancy" else set())
    if x.who and not over:
        n = len(board | {x.who})
        add(2 <= n <= MOST, f"{n} Director{'s' if n > 1 else ''} after this. A private company needs 2, and can have {MOST}" + ("" if n <= MOST else " unless the members pass a special resolution"))
    if x.who and not k.new and k.sits is None and not over:
        add(False, f"{k.name} is not a Director yet. Record the appointment as Additional Director or Director first. It can be at the same meeting")
    seats = sum(y.director and not y.until for y in x.firms)
    if k.new and x.who:
        add(seats < SEATS, f"Director in {seats + 1} compan{'ies' if seats else 'y'} with this one, as typed. The limit is {SEATS}, of which 10 may be public")
        add(None, "At least one Director has to stay in India for 182 days of the year")
        if x.clearance is None:
            add(None, "Choose whether clearance of the Ministry of Home Affairs is needed. It is for citizens of countries that share a land border with India")
        elif x.clearance == "yes":
            add(False, "Keep the clearance of the Ministry of Home Affairs before the appointment, and attach it to Form DIR-2")
    if x.who and k.new and not over and any(d["who"] == x.who and d["reason"] == "Removed by the members" for d in k.before.directors):
        add(k.main == "general", f"{k.name} was removed by the members. The Board can't appoint a removed Director again" + (", and the members can" if k.main == "general" else ""))
    if x.how in ("additional", "nominee", "alternate") and not x.article:
        add(None, "Look at the articles: the Board can appoint this way only if they allow it" + (", or the members have passed a resolution" if x.how == "alternate" else ""))
    if x.how == "alternate":
        add(None, "Only for a Director who is outside India for at least 3 months. The post ends when that Director returns")
        if x.who and x.who == x.place_of or k.sits:
            add(False, "An Alternate Director can't already be a Director of this Company")
    if x.how == "vacancy" and x.place_of and any(d["who"] == x.place_of for d in k.before.sitting()):
        add(False, f"{f.who(x.place_of)} is still shown as a Director. Record the leaving first, under Company record")
    if x.how == "vacancy":
        add(None, "For the place of a Director whom the members had appointed, and whose term had not ended")
    if not k.new:
        add(None, "Members' approval and Form MR-1 are not needed for a private company, as long as its accounts and annual returns are filed (exemption of 5 June 2015, as changed on 13 June 2017)")
        if any(d["post"] == ("Manager" if x.how == "md" else "") for d in k.before.sitting()):
            add(False, "A company can't have a Managing Director and a Manager at the same time")
    if k.main == "board" and k.done("board") == "passed" and x.how == "additional" and k.done("general") != "passed" and k.begins:
        late = next((y for y in f.meetings if y["type"] == "AGM" and y["held"] and y["on"] >= k.begins), None)
        if late and late is not k.general:
            add(False, f"The AGM of {day(late['on'])} was held without this appointment, so the post of Additional Director ended that day. Record the leaving, or a new appointment")
        else:
            add(None, f"The post lasts up to the next AGM, which has to be held by {day(agm_by(f, k.begins))}. The members have to appoint {k.name} by then")
    if k.general and k.general["type"] == "EGM" and not k.done("general") and not any(y["type"] == "Board" and any(i.get("work") == k.id and i["key"] == "appoint_call" for i in y["items"]) for y in f.meetings):
        add(None, "A Board meeting has to call the members' meeting. Put that on its agenda")
    for part in k.filed.values():
        if not part["done"] and part["by"] < f.today:
            add(False, f"Form DIR-12 was due by {day(part['by'])}. A late fee applies")
    return out


def steps(k: Case, files: dict[str, list]) -> list[dict]:
    """In order: {text, note, by, done, tab}."""
    x, out, today = k.x, [], k.f.today
    add = lambda text, done, note="", by=None, tab="details": out.append({"text": text, "done": bool(done), "note": note, "by": by, "tab": tab, "late": bool(by and not done and by < today)})
    add("Who, and which post", x.who and not [y for y in lacks(k) if "Form DIR" not in y], f"{k.name}, {HOW[x.how]}" if x.who else "")
    if x.who and not k.man.get("din"):
        add("Get a DIN with Form DIR-3", False, "Then type it in the details of the person")
    if k.new and not k.sits:
        add("Consent DIR-2 and declaration DIR-8 signed", x.dir2_on and x.dir8_on, f"DIR-2 of {day(x.dir2_on)}, DIR-8 of {day(x.dir8_on)}" if x.dir2_on and x.dir8_on else "Before the appointment")
    said = lambda part, m: (f"Meeting of {day(m['on'])}" + ("" if k.done(part) or not m["held"] else ", held. Its decision is to be recorded")) if m else ""

    def form(part: str, what: str) -> None:
        d = k.filed.get(part)
        add(what, d and d["done"], f"SRN {d['done']['srn']}" if d and d["done"] else "You file it on the MCA site, and type the SRN here", d["by"] if d else None, "form")

    if k.main == "board":
        lost = k.done("board") == "lost"
        add("Not appointed by the Board" if lost else "Appointed by the Board" if k.done("board") else "Board meeting", k.done("board"), said("board", k.board), None, "board")
        if lost:
            return out
        add("Entry in the register of Directors", k.done("board"), "Written by the app when the decision is recorded", None, "documents")
        form("board", "File Form DIR-12")
    elif k.general is None or k.general["type"] == "EGM" or k.board:
        add("Board meeting that calls the members’ meeting", k.board and k.board["held"], said("board", k.board), None, "board")
    if k.asks:
        by = agm_by(k.f, k.begins) if x.how == "additional" and k.begins else None
        lost = k.done("general") == "lost"
        add("Not approved by the members" if lost else "Approved by the members" if k.done("general") else "Members’ meeting", k.done("general"), said("general", k.general) or ("At the next general meeting" if x.how == "vacancy" else ""), by, "members")
        if lost:
            return out
        if k.main == "general":
            add("Entry in the register of Directors", k.done("general"), "Written by the app when the decision is recorded", None, "documents")
        if k.main == "general" or x.how == "additional":
            form("general", "File Form DIR-12" if k.main == "general" else "File Form DIR-12 again, for the change to Director")
    if k.new:
        add("Letter of appointment given", files.get("letter"), "Keep the accepted copy under Documents", None, "documents")
    return out


def state(k: Case, files: dict[str, list]) -> dict:
    left = next((s for s in steps(k, files) if not s["done"]), None)
    if left is None:
        return {"text": "Not appointed" if "lost" in (k.done("board"), k.done("general")) else "Finished", "by": None, "late": False, "open": False}
    return {"text": left["text"], "by": left["by"], "late": left["late"], "open": True}


def agenda(k: Case, part: str) -> list[Item]:
    """What goes on the agenda of its Board or members' meeting."""
    sit = {d["who"] for d in k.f.board(k.f.today)}
    main = Item(key="appoint", work=k.id, kind=k.asks or "ordinary") if part == "general" else Item(key="appoint", work=k.id, interested=[k.x.who] if k.x.who in sit else [])
    if part == "general":
        return [main]
    if k.main == "general":
        return [Item(key="appoint_call", work=k.id)]
    return [main, *([Item(key="appoint_note", work=k.id)] if k.new else []), *([Item(key="appoint_call", work=k.id)] if k.general else [])]


# ---- words for the meetings ---------------------------------------------------------------------------------------------------------------
def words(k: Case, m: dict, key: str) -> dict[str, str]:
    x, f = k.x, k.f
    give = lambda title, note="", minutes="", resolution="": {"title": title, "note": note, "minutes": minutes, "resolution": resolution}
    signs = [d["who"] for d in f.board(min(m["on"], f.today)) if d["who"] != x.who][:2]
    sig = joined([f"{f.who(i)} (DIN {f.people[i]['din'] or '[DIN]'})" for i in signs]) or "[two Directors]"
    fits = "who has given consent in Form DIR-2 and a declaration in Form DIR-8 and is not disqualified from being a Director,"
    start = day(x.start or m["on"])
    forms = f"The Board noted the consent in Form DIR-2 dated {day(x.dir2_on) if x.dir2_on else '[date]'} and the declaration in Form DIR-8 dated {day(x.dir8_on) if x.dir8_on else '[date]'}, and that {k.din} is not disqualified under section 164 of the Companies Act, 2013."
    art = x.article or "[article number] of the articles of association"
    why = x.why.strip()
    if key == "appoint_note":
        on = f", dated {day(x.mbp_on)}," if x.mbp_on else ""
        return give("Interest of the new Director", f"Form MBP-1 of {k.name} is to be noted.", f"The notice of interest of {k.name} in Form MBP-1 under section 184(1) of the Companies Act, 2013 was placed before the Board and noted.", f"RESOLVED THAT the notice of interest of {k.name} in Form MBP-1{on} is noted and be kept with the records of the Company.")
    if key == "appoint_call":
        g = k.general
        when = f"on {day(g['on'], True)}" if g else "on [date]"
        what = "the Annual General Meeting" if g and g["type"] == "AGM" else "an Extraordinary General Meeting"
        by = f"{f.who(g['notice_by'])} (DIN {f.people[g['notice_by']]['din'] or '[DIN]'})" if g and g.get("notice_by") in f.people else sig.split(" and ")[0]
        return give("Calling a meeting of the members", f"To call {what} {when}, for the appointment of {k.name}.", f"The Chairperson said that the appointment of {k.name} needs the approval of the members. The draft notice was placed before the Board.",
                    f"RESOLVED THAT {what} of the members be held {when} at [time] at {g['place'] if g and g['place'] else 'the registered office of the Company'}, for the appointment of {k.name} as Director, and that the draft notice is approved and {by}, Director, is authorised to sign and send it.".replace("[time]", clock(g["start"] if g else None)))
    if m["type"] == "Board":
        file = f"RESOLVED FURTHER THAT {sig}, Directors, are severally authorised to sign and file Form DIR-12 with the Registrar of Companies, to enter the appointment in the register of directors, and to do all that is needed for this."
        out = lambda says, note, first: give(k.title, note, says, f"{first}\n{file}")
        talk = f"The Chairperson placed before the Board the proposal to appoint {k.name}{' as ' + POST[x.how] if x.how != 'vacancy' else ''}." + (f" {why}" if why else "")
        enclosed = "The consent in Form DIR-2 and the declaration in Form DIR-8 are received."
        if x.how == "additional":
            return out(f"{talk} Under {art}, the Board may appoint an Additional Director.\n{forms}", f"To appoint {k.name} as Additional Director under {art}. {enclosed}",
                       f"RESOLVED THAT under section 161(1) of the Companies Act, 2013, the rules made under it, and {art} of the Company, {k.din}, {fits} is appointed as Additional Director of the Company from {start}, to hold office up to the date of the next Annual General Meeting, or the last date on which it should have been held, whichever is earlier.")
        if x.how == "vacancy":
            gone = f.who(x.place_of) if x.place_of else "[name of the one who left]"
            left, by = day(x.left_on) if x.left_on else "[date]", x.left_why or "[reason]"
            return out(f"The Chairperson said that {gone} left the Board on {left} by {by}, before the end of the term. The Board may fill the vacancy under section 161(4) of the Companies Act, 2013.\n{talk}\n{forms}", f"To fill the place of {gone}, who left on {left}. {enclosed}",
                       f"RESOLVED THAT under section 161(4) of the Companies Act, 2013 and the articles of association of the Company, {k.din}, {fits} is appointed as Director from {start} to fill the casual vacancy caused by the {by} of {gone} on {left}, to hold office up to {day(x.term) if x.term else 'the date up to which ' + gone + ' would have held office'}, subject to the approval of the members at the next general meeting.")
        if x.how == "nominee":
            named, on = x.named_by or "[who names the Director]", day(x.named_on) if x.named_on else "[date]"
            return out(f"The Chairperson placed before the Board the letter of {named} dated {on}, naming {k.name} as its nominee.{' ' + why if why else ''}\n{forms}", f"{named} named {k.name} by its letter dated {on}. {enclosed}",
                       f"RESOLVED THAT under section 161(3) of the Companies Act, 2013 and {art} of the Company, {k.din}, {fits} nominated by {named} by its letter dated {on}, is appointed as Nominee Director of the Company from {start}, until the nomination is withdrawn.")
        if x.how == "alternate":
            gone, on = f.who(x.place_of) if x.place_of else "[name of the absent Director]", day(x.left_on) if x.left_on else "[date]"
            return out(f"The Chairperson said that {gone} will be outside India for not less than three months from {on}.\n{talk}\n{forms}", f"{gone} will be outside India for at least three months. {enclosed}",
                       f"RESOLVED THAT under section 161(2) of the Companies Act, 2013 and {art} of the Company, {k.din}, {fits} is appointed as Alternate Director to {gone}, who will be outside India for not less than three months from {on}, from {start} until {gone} returns to India.")
        span = f"{x.years} year{'s' if x.years != 1 else ''}" if x.years else "[number] years"
        pay = "without remuneration" if x.pay == 0 else f"on a remuneration of {rs(x.pay) if x.pay is not None else '[amount]'} a month"
        return out(f"{talk}\nThe Board noted that the appointment is for {span} from {start}, {pay}, and that {k.name} meets the conditions of section 196(3) of the Companies Act, 2013.", f"To appoint {k.name} as {POST[x.how]} for {span} from {start}, {pay}.",
                   f"RESOLVED THAT under section 196 and other applicable provisions of the Companies Act, 2013 and the articles of association of the Company, {k.din}, Director, is appointed as {POST[x.how]} of the Company for {span} from {start}, {pay}" + (", subject to the approval of the members by a special resolution." if k.old_age else "."))
    first = (k.board or {}).get("on")
    told = f"The Board appointed {k.din} as Additional Director on {day(first) if first else '[date]'} under section 161(1) of the Companies Act, 2013. The office lasts only up to the next Annual General Meeting, so the appointment as Director needs the approval of the members under section 152."
    was = f"who was appointed as Additional Director by the Board of Directors on {day(first) if first else '[date]'} and who holds office up to the next Annual General Meeting,"
    res = f"RESOLVED THAT under section 152 and other applicable provisions of the Companies Act, 2013 and the rules made under it, {k.din}, {was} is appointed as Director of the Company."
    if x.how == "members":
        told = f"It is proposed to appoint {k.din} as Director of the Company under section 152 of the Companies Act, 2013."
        res = f"RESOLVED THAT under section 152 and other applicable provisions of the Companies Act, 2013 and the rules made under it, {k.din}, {fits} is appointed as Director of the Company from {start}."
    elif x.how == "vacancy":
        gone = f.who(x.place_of) if x.place_of else "[name of the one who left]"
        told = f"The Board appointed {k.din} as Director on {day(first) if first else '[date]'} under section 161(4) of the Companies Act, 2013, in the place of {gone}. That section asks for the approval of the members at the next general meeting."
        res = f"RESOLVED THAT under section 161(4) and other applicable provisions of the Companies Act, 2013, the appointment of {k.din} as Director by the Board on {day(first) if first else '[date]'}, to fill the casual vacancy caused by the {x.left_why or '[reason]'} of {gone}, is approved."
    elif not k.new:
        told = f"The Board appointed {k.din} as {POST[x.how]} on {day(first) if first else '[date]'}. Since {k.name} has reached the age of 70, section 196(3) of the Companies Act, 2013 asks for a special resolution. [Why this person should be appointed at this age.]"
        res = f"RESOLVED THAT under section 196(3) and other applicable provisions of the Companies Act, 2013, the appointment of {k.din}, who has reached the age of 70 years, as {POST[x.how]} of the Company for {x.years or '[number]'} years from {day(k.begins) if k.begins else '[date]'}, on the terms approved by the Board, is approved."
    own = members(f, min(m["on"], f.today)).get(x.who or 0, 0)
    more = [f"{why}" if why else "[The experience of the person.]", "The consent in Form DIR-2 and the declaration in Form DIR-8 are open to members at the registered office." if k.new else "",
            f"{k.name} holds {inr(own) if own else 'no'} shares in the Company" + (f", and {x.relative}." if x.relative else ".")]
    told += f"\n{' '.join(y for y in more if y)}\nExcept {k.name} and relatives of {k.name}, no Director, key manager or relative of theirs has an interest in this resolution. The Board recommends it to the members."
    return give(k.title if x.how != "additional" else f"Appointment of {k.name} as Director", told, "The Chairperson explained why the appointment is proposed.", f"{res}\nRESOLVED FURTHER THAT any Director of the Company is authorised to file Form DIR-12 with the Registrar of Companies, where it is needed, and to do all that is needed for this.")


# ---- papers -------------------------------------------------------------------------------------------------------------------------------------
def _sign(k: Case, on: date | None, post: str = "") -> E:
    return sign([k.name, *([post] if post else []), f"DIN: {k.man.get('din') or '[DIN]'}"], [f"Date: {day(on) if on else ''}", "Place:"])


def dir2(k: Case) -> list[E]:
    f, x = k.f, k.x
    n = [y for y in x.firms if y.director and not y.until]
    box = lambda on: "[x]" if on else "[  ]"
    top = [y for y in n if y.nature]
    return [c("FORM DIR-2", 13, after=1), c("Consent to act as a director of a company", after=1), c("(Pursuant to section 152(5) and rule 8 of Companies (Appointment and Qualification of Directors) Rules, 2014)", 10, False),
            p(f"To\n{f.name}\n{f.office(f.today) or '[registered office]'}"), p("**Subject: Consent to act as a director**", align="L"), p(f"I, {k.name}, hereby give my consent to act as director of {f.name}, pursuant to sub-section (5) of section 152 of the Companies Act, 2013 and certify that I am not disqualified to become a director under the Companies Act, 2013."),
            t([["1", "Director Identification Number (DIN)", k.ask("din", "DIN")], ["2", "Name (in full)", k.name], ["3", "Father’s Name (in full)", k.ask("father", "father’s name")], ["4", "Address", k.ask("address", "address")], ["5", "E-mail id", k.ask("email", "email")], ["6", "Mobile no.", k.ask("mobile", "mobile")], ["7", "Income-tax PAN", k.ask("pan", "PAN")], ["8", "Occupation", k.ask("occupation", "occupation")],
               ["9", "Date of birth", dmy(k.born) if k.born else "[date of birth]"], ["10", "Nationality", k.ask("nationality", "nationality")],
               ["11", "No. of companies in which I am already a Director and out of such companies the names of the companies in which I am a Managing Director, Chief Executive Officer, Whole time Director, Secretary, Chief Financial Officer, Manager", f"{len(n)}. " + ("; ".join(f"{y.name}: {y.what}" for y in top) if top else "None of these posts")],
               ["12", "Particulars of membership No. and Certificate of practice No. if the applicant is a member of any professional Institute", x.institute or "NIL"]], [1, 8.5, 6.5], head=False),
            BR, h("Declaration"), p("(i) I declare that I have not been convicted of any offence in connection with the promotion, formation or management of any company or LLP and have not been found guilty of any fraud or misfeasance or of any breach of duty to any company under this Act or any previous company law in the last five years. I further declare that if appointed my total Directorship in all the companies shall not exceed the prescribed number of companies in which a person can be appointed as a Director."),
            p(f"(ii) {box(x.clearance == 'no')}  I am not required to obtain the security clearance from the Ministry of Home Affairs, Government of India before seeking appointment as director.\n      {box(x.clearance == 'yes')}  I am required to obtain the security clearance from the Ministry of Home Affairs, Government of India before seeking appointment as director and the same has been obtained and is attached.", align="L"),
            _sign(k, x.dir2_on), p("**Attachments**\n1. Proof of identity\n2. Proof of residence", align="L")]


def dir8(k: Case) -> list[E]:
    f, x, s = k.f, k.x, k.before
    back = (x.dir8_on or f.today) - timedelta(days=3 * 365 + 1)
    rows = [[y.name, dmy(y.since) if y.since else "[date]", dmy(y.until) if y.until else "-"] for y in x.firms if y.director and (not y.until or y.until >= back)]
    return [c("FORM DIR-8", after=0), c("Intimation by Director", after=0), c("(Pursuant to Section 164(2) and rule 14(1) of Companies (Appointment and Qualification of Directors) Rules, 2014)", 10, False),
            t([["Registration No. of Company", f.cin or "[CIN]"], ["Nominal Capital", rs(sum((v["shares"] * v["face"] for v in s.classes.values()), D(0)))], ["Paid-up Capital", rs(s.paid_up())], ["Name of Company", f.name], ["Address of its Registered Office", f.office(f.today) or "[registered office]"]], [6, 10], head=False), p(f"To\nThe Board of Directors of {f.name}"),
            p(f"I, {k.name}, son/daughter/wife of {k.ask('father', 'father’s name')}, resident of {k.ask('address', 'address')}, proposed to be appointed as director in the company hereby give notice that I am/was a director in the following companies during the last three years:"),
            t([["Name of the Company", "Date of Appointment", "Date of Cessation"], *(rows or [["Nil", "-", "-"]])], [8.4, 3.8, 3.8]), p("I further confirm that I have not incurred disqualification under section 164(2) of the Companies Act, 2013 in any of the above companies, in the previous financial year, and that I, at present, stand free from any disqualification from being a director."), _sign(k, x.dir8_on)]


def mbp1(k: Case) -> list[E]:
    live = [y for y in k.x.firms if not y.until]
    rows = [[str(i), y.name, y.what, y.holding or "-", dmy(y.since) if y.since else "[date]"] for i, y in enumerate(live, 1)]
    return [c("FORM MBP - 1", after=0), c("Notice of interest by director", after=0), c("(Pursuant to section 184 (1) and rule 9(1))", 10, False), p(f"To\nThe Board of Directors\n{k.f.name}"), p("Dear Sir(s)"),
            p(f"I, {k.name}, son/daughter/spouse of {k.ask('father', 'father’s name')}, resident of {k.ask('address', 'address')}, being a director in the company hereby give notice of my interest or concern in the following company or companies, bodies corporate, firms or other association of individuals:"),
            t([["Sl. No.", "Names of the Companies/ bodies corporate/ firms/ association of individuals", "Nature of interest or concern / Change in interest or concern", "Shareholding", "Date on which interest or concern arose / changed"], *(rows or [["1", "Nil", "-", "-", "-"]])], [1.4, 5.2, 4, 2.7, 2.7]), _sign(k, k.x.mbp_on, POST[k.x.how].split(" (")[0])]


def letter(k: Case) -> list[E]:
    f, x = k.f, k.x
    on, m = k.begins or f.today, k.general if k.main == "general" else k.board
    who = "members" if k.main == "general" else "Board of Directors"
    last = {"additional": f"Up to the next Annual General Meeting, to be held by {day(agm_by(f, on))}. The members will be asked to appoint you as Director", "members": "Until you leave or are removed under the Act and the articles of association", "vacancy": f"Up to {day(x.term) if x.term else 'the end of the term of the Director whose place you take'}. The members will be asked to approve it at the next general meeting",
            "nominee": f"Until {x.named_by or '[who names you]'} withdraws the nomination", "alternate": f"Until {f.who(x.place_of)} returns to India"}.get(x.how, f"{x.years or '[number]'} years from {day(on)}")
    pay = f"{rs(x.pay)} a month" if x.pay else "No salary. Travel and other costs of meetings are paid back" if x.pay == 0 or k.new else "[pay]"
    post = POST[x.how].split(" (")[0]
    return [*letterhead(f, f.today), p(day(f.today), align="R"), p(f"To\n{k.name}\n{k.ask('address', 'address')}"), p(f"**Subject: Appointment as {post}**", align="L"), p(f"Dear {k.name},", align="L"),
            p(f"We are glad to inform you that the {who} of {f.name} appointed you as {post} from {day(on)}, at the meeting held on {day(m['on']) if m else '[date]'}. The terms are:"),
            t([["Post", f"{post}, {'in full-time service' if x.fulltime or not k.new else 'not in full-time service'}"], ["How long", last], ["Payment", pay], ["Duties", "Those of a Director under section 166 of the Companies Act, 2013: to act within the articles, in good faith and with care, and to avoid a conflict of interest"], ["To tell the Company", "Any change in your interest in other companies or firms in Form MBP-1, any disqualification in Form DIR-8, and any change of address"], ["Keep private", "The information of the Company, also after you leave"]], [4, 12], head=False),
            p("Please sign and return the copy of this letter to say that you accept the appointment."), p(_for(f), after=0), sign(f.signer(x.by, f.today)), p("I accept the appointment on these terms.", after=0), sign([k.name], ["Date:", "Place:"])]


def fields(k: Case, part: str) -> list[list[str]]:
    """What Form DIR-12 asks, for the first form and for the change to Director."""
    f, x = k.f, k.x
    again = part == "general" and x.how == "additional" or not k.new
    m = k.general if part == "general" else k.board
    on = (m["on"] if m else None) if part == "general" and x.how == "additional" else k.begins
    post = "Director" if part == "general" and k.new else {"vacancy": "Director appointed in casual vacancy"}.get(x.how, POST[x.how])
    was = "Additional Director" if k.new else k.sits or "Director"
    full = x.fulltime or not k.new
    firms = [y for y in x.firms if not y.until]
    out = [["CIN", f.cin or "[CIN]"], ["Company and registered office", f"{f.name}, {f.office(f.today) or '[registered office]'}"], ["DIN", k.ask("din", "DIN")], ["Name", k.name], ["Reason", "Change in designation" if again else "Appointment"], *([["From", was]] if again else []), ["Designation", post], ["Category", x.category or "[category]"], ["Executive or not", "Executive" if full else "Non-executive"],
           ["Date of the change" if again else "Date of appointment", day(on) if on else "[date]"], *([["Alternate to", f.who(x.place_of)]] if x.how == "alternate" else []), *([["Nominee of", x.named_by]] if x.how == "nominee" else []), ["Email", k.ask("email", "email")],
           *([["Interest in other entities", "; ".join(f"{y.name}, {y.what}{', ' + y.holding if y.holding else ''}" for y in firms) or "None"]] if k.new and not again else []),
           ["Resolution", f"{'Members' if part == 'general' else 'Board of Directors'}, {day(m['on']) if m else '[date]'}"], ["Signed by", f"{f.who(x.by)}, DIN {f.people[x.by]['din'] or '[DIN]'}, with digital signature" if x.by in f.people else "[a Director]"], ["Certificate of a CA, CS or CMA", "Not needed for a small company" if f.small else "Needed"]]
    return out


def parts(k: Case) -> list[str]:
    """The DIR-12 forms of this appointment."""
    return ["general"] if k.main == "general" else ["board", *(["general"] if k.x.how == "additional" else [])]


def form(k: Case) -> list[E]:
    f = k.f
    es = [c(f.name.upper(), 14, after=1), c("DETAILS FOR FORM DIR-12", after=1), c("To copy into the form on the MCA site. The app does not file it", 10, False, 10)]
    for i, part in enumerate(parts(k)):
        by = k.filed.get(part)
        es += [h(("Form DIR-12" if len(parts(k)) == 1 else "Second form, for the change to Director" if i else "First form, for the Additional Director") + (f". Last date {day(by['by'])}" if by else "")), t(fields(k, part), [6, 10], head=False)]
    return [*es, h("To keep ready as PDF"), p("\n".join(f"{i}. {y}" for i, y in enumerate([*(["Form DIR-2 with proof of identity and residence", "Form DIR-8 and Form MBP-1"] if k.new else []), "Certified copy of the resolution", "Letter of appointment"], 1)), align="L")]


def entry(k: Case) -> list[E]:
    f, man = k.f, k.man
    s = f.at(f.today)
    rows = [[d["post"], dmy(d["approved_on"]) if d["approved_on"] else "-", dmy(d["from"]), dmy(d["to"]) if d["to"] else "", d["reason"]] for d in s.directors if d["who"] == k.x.who]
    held = [f"{inr(n)} {cls} shares" for (who, cls), n in s.holders().items() if who == k.x.who]
    return [c(f.name.upper(), 14, after=1), c("REGISTER OF DIRECTORS AND KEY MANAGERIAL PERSONNEL", after=1), c("Section 170 of the Companies Act, 2013 and rule 17 of the Companies (Appointment and Qualification of Directors) Rules, 2014", 10, False, 10),
            t([["DIN", k.ask("din", "DIN")], ["Present name and surname in full", k.name], ["Any former name or surname in full", man.get("former") or "None"], ["Father’s, mother’s and spouse’s name", k.ask("father", "father’s name")], ["Date of birth", dmy(k.born) if k.born else "[date of birth]"], ["Residential address", k.ask("address", "address")], ["Nationality", k.ask("nationality", "nationality")], ["Occupation", k.ask("occupation", "occupation")], ["PAN", k.ask("pan", "PAN")]], [7, 9], head=False),
            h("Posts"), t([["Post", "Date of the Board resolution", "From", "To", "Reason"], *(rows or [["", "", "", "", ""]])], [4, 3.6, 2.7, 2.7, 3]), h("Shares held in this Company"), p(joined(held) + "." if held else "None.")]


def no_din(k: Case) -> list[E]:
    by = k.f.who(k.x.by) if k.x.by else "[name]"
    return [c("WORDS FOR THE BOARD, TO GET A DIN"), p("For a Board meeting before Form DIR-3 is filed. Add it to the agenda as an item in your own words."),
            *quoted(f"RESOLVED THAT the Board proposes to appoint {k.name}, who has no Director Identification Number, as Director of the Company, and that {by}, Director, is authorised to sign and file Form DIR-3 for the allotment of the number.")]


def papers(k: Case) -> list[Paper]:
    first, after = "From the new Director", "After the appointment"
    over = k.done(k.main) == "passed"
    wait = "" if over else "After the decision is recorded"
    out = []
    if k.x.who and not k.man.get("din"):
        out.append(Paper("din", "Words for the Board, to get a DIN", "Before the appointment", lambda: no_din(k)))
    if k.new:
        out += [Paper("dir2", "Form DIR-2, consent to act as Director", first, lambda: dir2(k), False), Paper("dir8", "Form DIR-8, not disqualified", first, lambda: dir8(k), False), Paper("mbp1", "Form MBP-1, interest in other companies", first, lambda: mbp1(k), False)]
    if "lost" in (k.done("board"), k.done("general")) and not over:
        return out
    return [*out, Paper("letter", "Letter of appointment", after, lambda: letter(k), later=wait), Paper("dir12", "Details for Form DIR-12", after, lambda: form(k), later=wait), Paper("entry", "Entry in the register of Directors", after, lambda: entry(k), False, later=wait)]
