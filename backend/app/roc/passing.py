"""One resolution on its way: what is typed, its words, how it is passed (a meeting, by circulation, or consent in writing), the checks, the steps and the papers.

The Board and the members pass it at a meeting of app.roc.yearly, in the shape of app.roc.seats. A circulation, and the meeting or the consents of a class of shareholders,
of the creditors or the debenture holders are kept with the resolution itself ("own" among the marks)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property
from typing import Annotated, Any, Literal

from pydantic import Field

from app.roc import paper as pp
from app.roc import standard as sd
from app.roc.paper import E, c, h, p, paras, sign, t
from app.roc.record import D, Pid, State, Text, Typed, dmy, inr
from app.roc.yearly import Clock, File, Item, Long, Paper, _for, _numbered, clock, day, extract, joined, letterhead, quoted, rs, top

KEPT = {"minutes": "Signed minutes, or the signed circulation", "consents": "Signed replies, consents or letters", "papers": "Papers placed before the meeting", "form": "Forms as filed, with the challan", "other": "Other papers"}
ASIDE: tuple[str, ...] = ()
WORD = "this resolution"
NEED = {"special": "Votes for have to be at least three times the votes against", "consent34": "Holders of three fourths in value have to agree", "arrange": "A majority in number, with three fourths in value of those who vote, has to agree", "ninety": "Creditors with nine tenths in value have to agree", "twothirds": "Creditors with two thirds in value have to agree", "each": "It binds only those who agree and sign"}
NAME = {"preference": ("holder", "holders", "Shares"), "creditors": ("creditor", "creditors", "Amount due (Rs.)"), "debenture": ("holder", "holders", "Amount (Rs.)")}


class Res(Typed):
    who: Literal["board", "members", "preference", "creditors", "debenture"] = "board"
    key: Annotated[Text, Field(max_length=30)] = "own"
    how: Literal["meeting", "circulation", "consent"] = "meeting"
    cls: Annotated[Text, Field(max_length=60)] = ""  # of shares
    values: dict[Annotated[str, Field(max_length=30)], str | list[int] | None] = Field(default={}, max_length=40)
    why: Long = ""  # for the notice, the minutes and the explanatory statement
    title: Annotated[Text, Field(max_length=300)] | None = None  # None: the words of the standard resolution
    text: Long | None = None
    kind: Literal["ordinary", "special"] = "ordinary"  # of the members; a standard resolution has its own
    section: Annotated[Text, Field(max_length=200)] = ""  # for Form MGT-14, of one in own words
    interested: list[Pid] = Field(default=[], max_length=20)
    by: Pid | None = None  # signs the extract, the notice and the form


class Reply(Typed):
    who: Pid
    vote: Literal["yes", "no", "meeting"]
    on: date


class Circ(Typed):
    no: Annotated[Text, Field(max_length=30)] = ""
    sent_on: date | None = None
    reply_by: date | None = None
    why: Annotated[Text, Field(max_length=500)] = ""  # why it can't wait for a meeting
    replies: list[Reply] = Field(default=[], max_length=50)


class Holder(Typed):
    name: Annotated[Text, Field(min_length=1, max_length=200)]
    folio: Annotated[Text, Field(max_length=20)] = ""
    value: Annotated[Decimal, Field(gt=0, lt=10**13, decimal_places=2)]
    came: Literal["", "person", "proxy"] = ""
    by: Annotated[Text, Field(max_length=200)] = ""  # who came for it
    vote: Literal["", "yes", "no"] = ""  # at the meeting, or the consent
    on: date | None = None  # of the consent


class Own(Typed):
    """The meeting of a class or of creditors, or their consents."""
    on: date | None = None
    start: Clock | None = None
    end: Clock | None = None
    place: Text = ""
    notice_on: date | None = None
    chair: Annotated[Text, Field(max_length=200)] = ""
    said: Long = ""  # what was told and discussed
    first: Annotated[Text, Field(max_length=200)] = ""  # who proposed
    second: Annotated[Text, Field(max_length=200)] = ""
    holders: list[Holder] = Field(default=[], max_length=1000)


@dataclass
class Case:
    id: int
    x: Res
    s: sd.Standard
    f: File
    before: State
    board: dict | None = None
    general: dict | None = None
    marks: dict[str, dict] = field(default_factory=dict)  # board, general, own: {result, event, more, on}
    filed: dict[str, dict] = field(default_factory=dict)  # due: {key, form, by, done}
    ticks: list[str] = field(default_factory=list)
    circ: Circ = field(default_factory=Circ)
    own: Own = field(default_factory=Own)
    known: dict = field(default_factory=dict)  # marks of forms of the company
    signed: bool = False
    loose: bool = False  # its words as they would be made now, to change what is passed
    key = "pass"

    @property
    def main(self) -> str:
        return "board" if self.x.who == "board" and self.x.how == "meeting" else "general" if self.x.who == "members" else "own"

    @property
    def asks(self) -> str | None:
        return (self.s.kind if self.s.key != "own" else self.x.kind) if self.x.who == "members" else None

    @property
    def begins(self) -> date | None:
        """The day it was passed, or is to be."""
        if self.main == "own":
            if self.marks.get("own"):
                return date.fromisoformat(self.marks["own"]["on"])
            return self.own.on if self.x.who != "board" else None
        m = self.general if self.main == "general" else self.board
        return m["on"] if m else None

    def done(self, part: str) -> str | None:
        return (self.marks.get(part) or {}).get("result")

    @property
    def entered(self) -> bool:
        return bool(self.marks.get("entry"))

    def fixed(self, what: str) -> str | None:
        """What was decided keeps its words, also when the standard words change later."""
        if self.loose:
            return None
        if self.main == "own":
            return (self.marks.get("own") or {}).get(what)
        m = self.general if self.main == "general" else self.board
        y = next((y for y in m["items"] if y.get("work") == self.id and y["key"] == "pass"), None) if m and m["held"] else None
        return y.get({"text": "resolution"}.get(what, what)) if y else None

    @property
    def title(self) -> str:
        return self.fixed("title") or self.x.title or self.s.title or "[title of the resolution]"

    @property
    def classes(self) -> list[str]:
        return list(self.before.classes)

    def signer(self, i: int) -> str:
        return f"{self.f.who(i)} (DIN {self.f.people[i]['din']})" if i in self.f.people and self.f.people[i]["din"] else self.f.who(i)

    @cached_property
    def vals(self) -> dict[str, str]:
        f, x, s = self.f, self.x, self.before
        out: dict[str, str] = {"company": f.name, "cin": f.cin, "incorporated": day(f.inc), "office": f.office(f.today), "each": "", "above": ""}
        out["directors"] = joined([self.signer(d["who"]) for d in s.sitting() if "director" in d["post"].lower()])
        out["first_end"] = day(date(f.inc.year + 1, 3, 31))  # formed in January to March: the first books run to the next year
        first = [r for r in s.rows if r.other is None and r.got and r.on <= f.inc + timedelta(days=60)]
        out["subscribers"] = "; ".join(f"{inr(r.shares)} {r.cls} shares of {rs(s.classes[r.cls]['face'])} each by {f.who(r.who)}" + (f" (folio {f.people[r.who]['folio']})" if f.people.get(r.who, {}).get("folio") else "") for r in first if r.cls in s.classes)
        cap = lambda cs: joined([f"{inr(v['shares'])} {k} shares of {rs(v['face'])} each" for k, v in cs.items()])
        out["old_capital"] = f"{rs(sum(v['shares'] * v['face'] for v in s.classes.values()))}, divided into {cap(s.classes)}" if s.classes else ""
        for a in self.s.asks:
            out |= self._value(a)
        if x.cls and x.cls in s.classes:
            out |= {"cls": x.cls, "cls_shares": inr(s.issued(x.cls)), "cls_face": rs(s.classes[x.cls]["face"])}
        elif x.cls:
            out["cls"] = x.cls
        if (new := self.new_classes()):
            out["new_capital"] = f"{rs(sum(v['shares'] * v['face'] for v in new.values()))}, divided into {cap(new)}"
        if self.own.holders and x.who == "creditors":
            out["total"] = rs(sum(y.value for y in self.own.holders))
        who = x.values.get("who")
        if len(who if isinstance(who, list) else []) > 1 and out.get("mode") == "severally" and out.get("limit"):
            out["each"], out["above"] = "each ", ", and jointly above that"
        if "mode" in out and len(who if isinstance(who, list) else []) + bool(x.values.get("who_other")) < 2:
            out["mode"] = ""
        return {k: v for k, v in out.items() if v or k in ("mode", "each", "above")}

    def raw(self, key: str) -> Any:
        v = self.x.values.get(key)
        if v in (None, "", []):
            a = next((a for a in self.s.asks if a.key == key), None)
            return a.default or None if a else None
        return v

    def _value(self, a: sd.Ask) -> dict[str, str]:
        v = self.raw(a.key)
        if a.kind == "signers":
            ids = [i for i in (v if isinstance(v, list) else []) if i in self.f.people]
            other = str(self.x.values.get(f"{a.key}_other") or "").strip()
            n = len(ids) + bool(other)
            if not n:
                return {f"{a.key}_is": ", is authorised", f"{a.key}_are": ", is authorised"}
            posts = {i: next((d["post"] for d in self.before.sitting() if d["who"] == i), "") for i in ids}
            if len(ids) == n and len(set(posts.values())) == 1 and posts[ids[0]]:
                one = posts[ids[0]]
                name = joined([self.signer(i) for i in ids]) + f", {one if n == 1 else one + 's'}"
            else:
                name = joined([self.signer(i) + (f", {posts[i]}" if posts[i] else "") for i in ids] + ([other] if other else []))
            return {a.key: name, f"{a.key}_is": ", is authorised" if n == 1 else ", are severally authorised", f"{a.key}_are": ", is authorised" if n == 1 else ", are authorised"}
        if v is None or isinstance(v, list):
            return {}
        v = str(v).strip()
        try:
            if a.kind == "date":
                return {a.key: day(date.fromisoformat(v))}
            if a.kind == "money":
                return {a.key: rs(D(v))}
            if a.kind == "number":
                return {a.key: inr(D(v))}
            if a.kind == "rate":
                return {a.key: "no interest" if D(v) == 0 else f"{D(v):f}%"}
            if a.kind == "person":
                return {a.key: self.signer(int(v))} if int(v) in self.f.people else {}
        except (ValueError, ArithmeticError):
            return {}
        return {a.key: v.rstrip(".") if a.kind == "long" else v}

    def new_classes(self) -> dict[str, dict]:
        """The authorised capital after an increase."""
        cls, n = self.x.values.get("cls"), self.x.values.get("shares")
        if self.s.effect != "capital" or not isinstance(cls, str) or cls not in self.before.classes or not str(n or "").isdigit():
            return {}
        return {k: {**v, "shares": int(n) if k == cls else v["shares"]} for k, v in self.before.classes.items()}

    def words(self, text: str) -> str:
        ask = {a.key: a.label.replace(" ₹", "") for a in self.s.asks}
        return sd.fill(text, self.vals, lambda n: f"[{(ask.get(n) or sd.AUTO.get(n) or n)[:1].lower() + (ask.get(n) or sd.AUTO.get(n) or n)[1:]}]").replace("at no interest a year", "without interest")

    @property
    def text(self) -> str:
        if (was := self.fixed("text")) is not None:
            return was
        if self.x.text is not None:
            return self.x.text
        return self.words(self.s.text) or sd.R + "[the words of the resolution]."

    @property
    def unit(self) -> str:
        return NAME[self.x.who][1] if self.x.who in NAME else ""

    @property
    def circular(self) -> bool:
        return self.x.who == "board" and self.x.how == "circulation"


def lacks(k: Case) -> list[str]:
    """Without these it can't be passed."""
    out = [] if (k.x.title or k.s.title) else ["the title"]
    out += [x.strip("[]") for x in pp.blanks([p(k.text)])]
    if k.x.who == "preference" and not k.x.cls:
        out.append("the class of shares")
    if k.s.effect == "capital" and (new := k.new_classes()) and any(v["shares"] <= k.before.classes[c_]["shares"] for c_, v in new.items() if c_ == k.x.values.get("cls")) and not k.entered:
        out.append("a number of shares above the present one")
    return list(dict.fromkeys(out))


def bad(k: Case, on: date) -> str | None:
    return None


def room(k: Case) -> list[int]:
    """The Directors who vote on a circulation."""
    on = min(k.circ.sent_on or k.f.today, k.f.today)
    return [d["who"] for d in k.f.board(on) if d["who"] not in k.x.interested]


def tally(k: Case) -> dict:
    """{ok, text, on, ...}: whether it is passed by the votes typed, and the day."""
    if k.circular:
        who, all_ = room(k), len(k.f.board(min(k.circ.sent_on or k.f.today, k.f.today)))
        rs_ = sorted((r for r in k.circ.replies if r.who in who), key=lambda r: r.on)
        yes, need = [r for r in rs_ if r.vote == "yes"], len(who) // 2 + 1
        meet, third = sum(r.vote == "meeting" for r in k.circ.replies), -(-all_ // 3)
        out = {"yes": len(yes), "no": sum(r.vote == "no" for r in rs_), "meeting": meet, "all": len(who), "need": need, "on": yes[need - 1].on if len(yes) >= need else None}
        if meet and meet >= third:
            return {**out, "ok": False, "text": f"{meet} of {all_} Directors want it decided at a meeting. One third is enough, so it goes to a meeting"}
        return {**out, "ok": len(yes) >= need, "text": f"{len(yes)} of {len(who)} Directors agree. {need} are needed"}
    hs, need = k.own.holders, k.s.need
    meeting = k.x.how == "meeting"
    if not meeting and need == "special":
        need = "consent34"
    total = sum((y.value for y in hs), D(0))
    here = [y for y in hs if y.came] if meeting else hs
    yes, no = [y for y in here if y.vote == "yes"], [y for y in here if y.vote == "no"]
    a, b = sum((y.value for y in yes), D(0)), sum((y.value for y in no), D(0))
    part = lambda v, of_: f"{v * 100 / of_:.2f}%" if of_ else "0.00%"
    ok = {"special": a > 0 and a >= 3 * b, "consent34": total > 0 and a * 4 >= total * 3, "arrange": len(yes) > len(no) and a > 0 and a * 4 >= (a + b) * 3, "ninety": total > 0 and a * 10 >= total * 9, "twothirds": total > 0 and a * 3 >= total * 2, "each": bool(yes)}[need]
    last = max((y.on for y in yes if y.on), default=None)
    return {"ok": ok, "yes": len(yes), "no": len(no), "all": len(hs), "for": a, "against": b, "total": total, "need": NEED[need], "rule": need, "on": k.own.on if meeting else last, "text": f"For: {len(yes)} of {len(hs)} {k.unit}, {inr(a)} of {inr(total)}, which is {part(a, total)} in {'value' if k.x.who != 'preference' else 'shares'}. Against: {len(no)}, {inr(b)}"}


def files_by(k: Case) -> date | None:
    return next((d["by"] for d in k.filed.values() if not d["done"]), None)


def checks(k: Case) -> list[dict]:
    x, f, s, out = k.x, k.f, k.s, []
    add = lambda ok, text: out.append({"ok": ok, "text": text})
    if miss := lacks(k):
        add(None, f"Still to type: {joined(miss[:8])}{' and more' if len(miss) > 8 else ''}")
    passed = k.done(k.main)
    if x.who == "board":
        if "circulation" not in s.how:
            add(x.how == "meeting", "This can be passed only at a Board meeting, not by circulation")
        elif s.key != "own":
            add(True, "It can be passed at a meeting or by circulation")
        elif k.circular:
            add(None, "Some matters need a meeting, section 179(3): to borrow, invest, give loans, issue shares, approve the accounts and the Board's Report, or go into a new business")
    if x.who == "members" and not passed:
        add(None, "An explanatory statement goes with the notice, section 102" if k.x.why.strip() else "Type why it is proposed. It goes into the explanatory statement, section 102")
    if s.section or x.section:
        add(None, "Form MGT-14 within 30 days after it is passed, section 117" if k.asks == "special" or x.who == "preference" else "No Form MGT-14 for this")
    elif x.who == "board" and not s.effect and not s.after:
        add(True, "No form to file with the Registrar for this")
    if k.circular:
        r = tally(k)
        if k.circ.sent_on and k.circ.reply_by:
            gap = (k.circ.reply_by - k.circ.sent_on).days
            add(0 < gap <= 7, f"{gap} days to reply. Not more than 7 days are given, SS-1")
        if k.circ.replies and not passed:
            add(r["ok"], r["text"])
        if x.interested:
            add(None, "An interested Director does not vote on it, and is not counted")
        add(None, "It goes to every Director in India and abroad with the papers, and is noted at the next Board meeting")
    if k.main == "own" and not k.circular:
        o = k.own
        if x.who == "preference" and x.how == "meeting":
            if o.on and o.notice_on:
                clear = (o.on - o.notice_on).days - 1
                add(clear >= 21, f"{clear} clear days between the notice and the meeting. 21 are needed")
            came = [y for y in o.holders if y.came == "person"]
            part, all_ = sum((y.value for y in o.holders if y.came), D(0)), sum((y.value for y in o.holders), D(0))
            if came and all_:
                add((len(came) >= 2 or len(o.holders) == 1) and part * 3 >= all_, f"{len(came)} in person, with {part * 100 / all_:.2f}% of the class. Usual articles ask for two persons with one third of the class")
        if x.who == "preference" and x.cls:
            there = k.before.issued(x.cls)
            mine = sum((y.value for y in o.holders), D(0))
            if o.holders:
                add(mine == there, f"The list adds up to {inr(mine)} shares" + ("" if mine == there else f". The register shows {inr(there)}"))
        if o.holders and not passed and any(y.vote for y in o.holders):
            r = tally(k)
            add(r["ok"], f"{r['text']}. {r['need']}")
        if not o.holders:
            add(None, f"Add the {k.unit}" + (" with what is due to each" if x.who == "creditors" else ""))
    for y in s.look:
        if not passed:
            add(None, y)
    if s.last and not passed:
        by = f.inc + timedelta(days=s.last)
        if by >= f.today - timedelta(days=366):
            add(None if by >= f.today else False, f"To be done by {day(by)}, {s.last} days from incorporation")
    for d in k.filed.values():
        if not d["done"] and d["by"] < f.today:
            add(False, f"{d['form']} was due by {day(d['by'])}. A late fee applies")
    return out


def todo(k: Case) -> list[dict]:
    """The work after it is passed that has no form of its own here: {key, text, by, done}."""
    on, out = k.begins, []
    for i, (text, base, days) in enumerate(k.s.after):
        by = (on if base == "pass" else k.f.inc) + timedelta(days=days) if days and (on or base == "inc") else None
        out.append({"key": str(i), "text": text, "by": by, "done": str(i) in k.ticks or k.s.key == "inc20a" and "inc20a" in k.known})
    return out


def steps(k: Case, files: dict[str, list]) -> list[dict]:
    """In order: {text, note, by, done, tab}."""
    x, out, today = k.x, [], k.f.today
    add = lambda text, done, note="", by=None, tab="details", key="": out.append({"text": text, "done": bool(done), "note": note, "by": by, "tab": tab, "late": bool(by and not done and by < today), "tick": key})
    add("Fill in the resolution", not lacks(k), k.title if x.title or k.s.title else "")
    said = lambda part, m: (f"Meeting of {day(m['on'])}" + ("" if k.done(part) or not m["held"] else ", held. Its decision is to be recorded")) if m else ""
    first = k.f.inc + timedelta(days=k.s.last) if k.s.last else None
    won = k.done(k.main)
    if k.main == "general" and (k.general is None or k.general["type"] == "EGM" or k.board):
        add("Board meeting that calls the members’ meeting", k.board and k.board["held"], said("board", k.board), None, "board")
    if k.main in ("board", "general"):
        m = k.general if k.main == "general" else k.board
        add("Not passed" if won == "lost" else "Passed" if won else "Board meeting" if k.main == "board" else "Members’ meeting", won, said(k.main, m), first, "board" if k.main == "board" else "members")
    elif k.circular:
        add("Sent to all the Directors", k.circ.sent_on, f"On {day(k.circ.sent_on)}" if k.circ.sent_on else "", first, "own")
        add("Not passed" if won == "lost" else "Passed by circulation" if won else "Replies of the Directors", won, tally(k)["text"] if k.circ.sent_on else "", k.circ.reply_by if not won else None, "own")
    elif x.how == "meeting":
        add(f"Notice sent to the {k.unit}", k.own.notice_on, f"On {day(k.own.notice_on)}" if k.own.notice_on else "", None, "own")
        add("Not passed" if won == "lost" else "Passed" if won else f"Meeting of the {k.unit}", won, f"On {day(k.own.on)}" if k.own.on else "", None, "own")
    else:
        add("Not agreed" if won == "lost" else "Agreed in writing" if won else f"Consents of the {k.unit}", won, tally(k)["text"] if k.own.holders else "", None, "own")
    if won == "lost":
        return out
    if k.s.effect:
        what = {"capital": "the new authorised capital", "office": "the new registered office", "auditor": "the Auditors"}[k.s.effect]
        at = _from(k)
        add(f"Company record: {what}", k.entered, "Written by the app" if not at or at <= today else f"On {day(at)} or later, with the button on the page of the meeting", None, "after")
    for d in k.filed.values():
        add(f"File {d['form']}", d["done"], f"SRN {d['done']['srn']}" if d["done"] else "You file it on the MCA site, and type the SRN here", d["by"], "after")
    if not won and not k.filed and (k.asks == "special" or x.who == "preference") and (k.s.section or x.section):
        add("File MGT-14", False, "Within 30 days after it is passed", None, "after")
    for d in todo(k):
        add(d["text"], d["done"], "", d["by"] if not d["done"] else None, "after", d["key"])
    if k.circular:
        add("Noted at the next Board meeting", k.board and k.board["held"], said("board", k.board).split(",")[0] if k.board else "", None, "own")
    if k.main == "own":
        add("Signed copy kept", files.get("minutes") or files.get("consents"), "Under Documents", k.begins + timedelta(days=30) if won and x.how == "meeting" and k.begins else None, "documents")
    else:
        add("Minutes signed", k.signed, "Keep the signed copy on the page of the meeting", k.begins + timedelta(days=30) if won and k.begins else None, "documents")
    return out


def _from(k: Case) -> date | None:
    """The day a change for the company record counts from."""
    v = k.x.values.get("from")
    if k.s.effect == "office" and isinstance(v, str) and v:
        try:
            return max(date.fromisoformat(v), k.begins or date.min)
        except ValueError:
            return None
    return k.begins


def entry_of(k: Case) -> tuple[str, date, dict] | None:
    """The change for the company record: (kind, day, what)."""
    on = _from(k)
    if not k.s.effect or on is None:
        return None
    if k.s.effect == "capital":
        return "capital", on, {"rows": [{"cls": c_, "face": str(v["face"]), "shares": v["shares"]} for c_, v in k.new_classes().items()]}
    if k.s.effect == "office":
        return "office", on, {"address": k.vals.get("address", "")}
    return "auditor", on, {"name": k.vals.get("firm", ""), "frn": k.vals.get("frn", "")[:20], "until": "First Annual General Meeting"}


def state(k: Case, files: dict[str, list]) -> dict:
    rows = steps(k, files)
    left = next((s for s in rows if not s["done"]), None)
    if left is None:
        return {"text": "Not passed" if k.done(k.main) == "lost" else "Finished", "by": None, "late": False, "open": False}
    due = min((s for s in rows if s["by"] and not s["done"]), key=lambda s: s["by"], default=left)
    return {"text": left["text"], "by": due["by"], "late": due["late"], "open": True}


# ---- words for the meetings ---------------------------------------------------------------------------------------------------------------
def agenda(k: Case, part: str) -> list[Item]:
    if part == "general":
        return [Item(key="pass", work=k.id, kind=k.asks or "ordinary")]
    if k.main == "general":
        return [Item(key="pass_call", work=k.id)]
    if k.main == "own":
        return [Item(key="pass_note", work=k.id)]
    return [Item(key="pass", work=k.id, interested=interested(k))]


def interested(k: Case) -> list[int]:
    v = str(k.x.values.get("director") or k.x.values.get("lender") or "")
    return list(dict.fromkeys([*k.x.interested, *([int(v)] if v.isdigit() and int(v) in k.f.people else [])]))


def words(k: Case, m: dict, key: str) -> dict[str, str]:
    f, x, s = k.f, k.x, k.s
    give = lambda title, note="", minutes="", resolution="": {"title": title, "note": note, "minutes": minutes, "resolution": resolution}
    why = x.why.strip()
    if key == "pass_call":
        g = k.general
        when, what = f"on {day(g['on'], True)}" if g else "on [date]", "the Annual General Meeting" if g and g["type"] == "AGM" else "an Extraordinary General Meeting"
        names = joined([f.work(y["work"], g, "pass")["title"] if y["work"] != k.id else k.title for y in g["items"] if y["key"] == "pass" and y.get("work")]) if g else k.title
        by = g.get("notice_by") if g else None
        who = k.signer(by or x.by) if (by or x.by) in f.people else "[a Director]"
        at = g["place"] if g and g["place"] else "the registered office of the Company"
        return give("Calling a meeting of the members", f"To call {what} {when}, for: {names or k.title}.", f"The Chairperson said that the following needs the approval of the members: {names or k.title}. The draft notice with the explanatory statement was placed before the Board.",
                    f"RESOLVED THAT {what} of the members be held {when} at {clock(g['start'] if g else None)} at {at}, that the draft notice is approved, and that {who}, Director, is authorised to sign and send it.")
    if key == "pass_note":
        r = tally(k)
        on = k.begins
        return give(f"Resolution by circulation No. {k.circ.no or '[number]'}", f"To note the resolution passed by circulation: {k.title}.", f"The Board noted that the resolution by circulation No. {k.circ.no or '[number]'}, {k.title}, was sent to all the Directors on {day(k.circ.sent_on) if k.circ.sent_on else '[date]'} and was {'not passed' if k.done('own') == 'lost' else 'passed on ' + (day(on) if on else '[date]')}, with {r['yes']} for and {r['no']} against. Its text is:\n{k.text}")
    if m["type"] == "Board":
        return give(k.title, k.words(s.note) or why or "The draft resolution is enclosed.", "\n".join(y for y in (k.words(s.minutes), why) if y) or "The Chairperson explained the proposal.", k.text)
    touch = joined([f.who(i) for i in x.interested])
    stake = f"{touch} {'is' if len(x.interested) == 1 else 'are'} interested in this resolution. No other Director, key manager or relative of theirs has an interest in it, other than through their shares." if touch else "No Director, key manager or relative of theirs has an interest in this resolution, other than through their shares."
    return give(k.title, f"{why or '[Why the resolution is proposed.]'}\n{stake} The papers are open to members at the registered office. The Board recommends the resolution.", "The Chairperson explained why the resolution is proposed.", k.text)


# ---- papers -------------------------------------------------------------------------------------------------------------------------------------
def _head(k: Case, title: str, sub: str = "") -> list[E]:
    f = k.f
    return [*top(c(f.name.upper(), 14, after=0), c(f"CIN: {f.cin or '[CIN]'}", 10, False, 10)), c(title, after=2 if sub else 7), *([c(sub, 10, False, 10)] if sub else [])]


def _by(k: Case, on: date | None = None) -> E:
    return sign(k.f.signer(k.x.by, min(on or k.f.today, k.f.today)), [f"Date: {day(on) if on else ''}", "Place:"])


def draft(k: Case) -> list[E]:
    who = {"board": "the Board of Directors", "members": "the members"}.get(k.x.who, f"the {sd.WHO[k.x.who].lower()}")
    return [*_head(k, "DRAFT RESOLUTION", f"For {who}. {'Special' if k.asks == 'special' else 'Ordinary'} resolution" if k.asks else f"For {who}"), h(k.title), *quoted(k.text), *([h("Why"), *paras(k.x.why)] if k.x.why.strip() else [])]


def _where(k: Case) -> str:
    return k.own.place or f"the registered office of the Company, {k.f.office(k.f.today) or '[address]'}"


def _copy_signs(k: Case) -> list[E]:
    """The specimen signatures, for the bank."""
    ids = k.x.values.get("who")
    rows = [[k.f.who(i), next((d["post"] for d in k.before.sitting() if d["who"] == i), "")] for i in (ids if isinstance(ids, list) else []) if i in k.f.people]
    if other := str(k.x.values.get("who_other") or "").strip():
        rows.append([a.strip() for a in (other + ",").split(",")][:2])
    how = k.vals.get("mode") or ""
    how = f"{how.capitalize() or 'Alone'}" + (f", up to {k.vals['limit']}" if k.vals.get("limit") else "") + (", jointly above" if k.vals.get("above") else "")
    return [p("The signatures of the persons authorised are:"), t([["Name", "Post", "How", "Specimen signature"], *([*r, how, "\n"] for r in rows)], [3.8, 2.7, 4.8, 4.7])] if rows else []


def certified(k: Case) -> list[E]:
    """The copy for the bank, an office or the Registrar, whichever way it was passed."""
    f = k.f
    sign_by = k.x.by if k.x.by in {d["who"] for d in f.at(f.today).sitting()} else None
    extra = _copy_signs(k) if any("bank" in y[0].lower() for y in k.s.after) else []
    if k.main != "own":
        m = k.general if k.main == "general" else k.board
        n = next(i for i, y in enumerate(m["items"]) if y.get("work") == k.id and y["key"] == "pass")
        es = extract(f, m, [n], sign_by, f.today)
        return [*es[:-2], *extra, *es[-2:]]
    o, on = k.own, day(k.begins, True) if k.begins else "[date]"
    how = f"Resolution by circulation No. {k.circ.no or '[number]'} of the Board of Directors of {f.name}, passed on {on} under section 175 of the Companies Act, 2013." if k.circular else f"Resolution of the {k.unit} of {f.name}, passed at their meeting held on {on} at {clock(o.start)} at {_where(k)}." if k.x.how == "meeting" else f"Resolution to which the {k.unit} of {f.name} agreed in writing, the last consent needed being of {on}."
    return [*letterhead(f, f.today), c("CERTIFIED TRUE COPY", 13, after=3), p(f"**{how}**"), h(k.title), *quoted(k.text), *extra, p(f"Certified to be a true copy.\n{_for(f)}", after=0), sign(f.signer(sign_by, f.today), [f"Date: {day(f.today)}", "Place:"])]


def circulation(k: Case) -> list[E]:
    f, o = k.f, k.circ
    sent = o.sent_on
    n, all_ = len(room(k)), len(f.board(min(sent or f.today, f.today)))
    return [*letterhead(f, min(sent or f.today, f.today)), p(day(sent) if sent else "[date]", align="R"), p("To\nAll the Directors"), c(f"RESOLUTION BY CIRCULATION NO. {o.no or '[number]'}"), c("Section 175 of the Companies Act, 2013", 10, False, 10), p("Dear Sir or Madam,", align="L"),
            p("The resolution below is sent to all the Directors in draft, with the papers." + (f" {o.why}" if o.why else " It is sent by circulation because the matter can't wait for the next Board meeting.")), *([h("Note"), *paras(k.x.why)] if k.x.why.strip() else []), h(k.title), *quoted(k.text), h("Reply"),
            p(f"Please tick, sign and return this page, or reply by email, by **{day(o.reply_by) if o.reply_by else '[date]'}**. A Director who does not reply is taken as not voting. The resolution is passed when {n // 2 + 1} of the {n} Directors entitled to vote agree. If {-(-all_ // 3)} or more of the Directors ask for it, the matter goes to a meeting."), t([["For", "Against", "To be decided at a meeting"], ["\n", "\n", "\n"]], [5.3, 5.3, 5.4]),
            *([p(f"Interested, and not voting: {joined([f.who(i) for i in k.x.interested])}.")] if k.x.interested else []), sign(["Name of the Director:", "", "Signature:", "Date:"], ["By order of the Board", _for(f), "", *f.signer(k.x.by, min(sent or f.today, f.today))])]


def replies(k: Case) -> list[E]:
    """The record of a circulation."""
    f, o, r = k.f, k.circ, tally(k)
    say = {"yes": "For", "no": "Against", "meeting": "To be decided at a meeting"}
    got = {y.who: y for y in o.replies}
    rows = [[f.who(d["who"]), f.people[d["who"]]["din"], "Interested, does not vote" if d["who"] in k.x.interested else say[got[d["who"]].vote] if d["who"] in got else "No reply", dmy(got[d["who"]].on) if d["who"] in got else ""] for d in f.board(min(o.sent_on or f.today, f.today))]
    return [*_head(k, f"RESOLUTION BY CIRCULATION NO. {o.no or '[number]'}", "Section 175 of the Companies Act, 2013"), p(f"Sent to all the Directors on {day(o.sent_on) if o.sent_on else '[date]'}, with replies asked by {day(o.reply_by) if o.reply_by else '[date]'}."), h(k.title), *quoted(k.text), h("Replies"), t([["Director", "DIN", "Reply", "On"], *rows], [5.5, 3, 5, 2.5]),
            p(f"{r['yes']} for and {r['no']} against. {'The resolution was not passed.' if k.done('own') == 'lost' else f'The resolution was passed on {day(k.begins)}.' if k.begins else ''}"), sign(["Date of entry in the minutes book:", "", "Date of signing:", "Place:"], ["Chairperson"])]


def _class(k: Case) -> str:
    return {"preference": f"HOLDERS OF THE {(k.x.cls or '[CLASS]').upper()} SHARES", "creditors": "CREDITORS", "debenture": f"HOLDERS OF THE {(k.vals.get('name') or 'DEBENTURES').upper()}"}[k.x.who]


def _list(k: Case, empty: bool = False) -> E:
    one, _, what = NAME[k.x.who]
    rows = [[str(i), y.name, y.folio, inr(y.value)] for i, y in enumerate(k.own.holders, 1)]
    return t([["No.", one.capitalize(), "Folio", what], *(rows or [["", "[the list]", "", ""]]), ["", "Total", "", inr(sum((y.value for y in k.own.holders), D(0)))]], [1.5, 8, 2.5, 4], right=(3,), strong=(len(rows or [1]) + 1,))


def _note(k: Case) -> list[str]:
    who = k.x.who
    vote = {"preference": f"Only holders of the {k.x.cls or '[class]'} shares vote at this meeting. Each has one vote for every share.", "creditors": f"Each creditor votes for the amount due to it{' on ' + k.vals['as_on'] if k.vals.get('as_on') else ''}. A firm or a company sends a letter that names who will vote.", "debenture": "Each holder votes for the amount of the debentures it holds."}[who]
    out = [vote, *(["A holder may appoint a proxy, who need not be a holder. The form has to reach the registered office 48 hours before the meeting."] if who != "creditors" else [])]
    if who == "preference" and "consent" in k.s.how:
        out.append("Instead of a meeting, holders of at least three fourths of these shares may give their consent in writing. The form is enclosed.")
    if k.s.need == "each":
        out.append("This is an agreement between the Company and its creditors. It binds only the creditors who agree and sign. An arrangement that binds all the creditors needs a meeting called by the Tribunal under section 230 of the Companies Act, 2013, and its approval.")
    if k.s.need == "arrange":
        out.append("The meeting is held under the order of the Tribunal. The resolution is passed when a majority in number, with three fourths in value of those who vote, agree.")
    return out


def notice(k: Case) -> list[E]:
    f, o = k.f, k.own
    sent = o.notice_on
    what = "SEPARATE MEETING" if k.x.who == "preference" else "MEETING"
    form = "the following as a special resolution" if k.s.need == "special" else "the following resolution"
    return [*letterhead(f, min(sent or f.today, f.today)), p(day(sent) if sent else "[date of the notice]", align="R"), p(f"To\nThe {_class(k).lower() if k.x.who == 'creditors' else _class(k).capitalize() if k.x.who == 'debenture' else 'holders of the ' + (k.x.cls or '[class]') + ' shares'}"), c(f"NOTICE OF THE {what} OF THE {_class(k)}"),
            p(f"Notice is given that a {what.lower()} of the {'holders of the ' + (k.x.cls or '[class]') + ' shares' if k.x.who == 'preference' else k.unit} of {f.name} will be held on **{day(o.on, True) if o.on else '[date]'} at {clock(o.start).rstrip('.')}.** at {_where(k)}, to consider and, if thought fit, to pass {form}:"), *quoted(k.text),
            p(f"By order of the Board\n{_for(f)}", after=0), _by(k, sent), h("Notes"), *(p(f"{i}.  {y}", .6) for i, y in enumerate(_note(k), 1)), h("Explanatory statement"), *(paras(k.x.why) or [p("[Why the resolution is proposed, and the interest of the Directors in it.]")]), *([h("Annexure: list of creditors"), _list(k)] if k.x.who == "creditors" else [])]


def sheet(k: Case) -> list[E]:
    o, (one, _, what) = k.own, NAME[k.x.who]
    return [*_head(k, f"ATTENDANCE AND VOTES, MEETING OF THE {_class(k)}"), p(f"Held on {day(o.on, True) if o.on else '[date]'} at {clock(o.start)} at {_where(k)}."), t([["No.", one.capitalize(), what, "Who came", "Vote", "Signature"], *([str(i), y.name, inr(y.value), "", "", "\n"] for i, y in enumerate(o.holders, 1))], [1.2, 4.8, 3, 2.8, 1.7, 2.9], right=(2,)), sign(["Chairperson", o.chair or "[name]"])]


def minutes(k: Case) -> list[E]:
    o, r, (one, many, what) = k.own, tally(k), NAME[k.x.who]
    came = [y for y in o.holders if y.came]
    got = sum((y.value for y in came), D(0))
    how = lambda y: ("In person" if y.came == "person" else "By proxy" if k.x.who != "creditors" else "By letter of authority") + (f", {y.by}" if y.by else "")
    chair = o.chair or "[name]"
    parts = [("Chairperson", [p(f"{chair} was elected as Chairperson of the meeting and took the chair.")]), ("Notice", [p(f"The notice dated {day(o.notice_on) if o.notice_on else '[date]'} was taken as read with the consent of those present.")])]
    result = "was not passed" if k.done("own") == "lost" else "was passed"
    votes = f"{r['yes']} {many if r['yes'] != 1 else one} with {inr(r['for'])} voted for the resolution" + (f", and {r['no']} with {inr(r['against'])} against it" if r["no"] else ", and none against it") + f". The resolution {result}."
    parts.append((k.title, [*(paras(o.said) or [p("The proposal was explained, and the questions of those present were answered.")]), p(f"The following was put to the meeting{' as a **special resolution**' if k.s.need == 'special' else ''}, proposed by {o.first or '[name]'} and seconded by {o.second or '[name]'}:"), *quoted(k.text), p(votes), *([p("It binds the creditors who agreed and sign below.")] if k.s.need == "each" and k.done("own") != "lost" else [])]))
    parts.append(("Close of the meeting", [p(f"There being no other business, the meeting ended at {clock(o.end, 'time it ended')} with a vote of thanks to the Chairperson.")]))
    out = [*_head(k, f"MINUTES OF THE {'SEPARATE ' if k.x.who == 'preference' else ''}MEETING OF THE {_class(k)}"), p(f"Held on **{day(o.on, True) if o.on else '[date]'}** at {_where(k)}. The meeting started at {clock(o.start)} and ended at {clock(o.end, 'time it ended').rstrip('.')}."), h("Present"), t([["Name", "How", what, "Vote"], *([y.name, how(y), inr(y.value), {"yes": "For", "no": "Against"}.get(y.vote, "")] for y in came)], [5, 5, 3.8, 2.2], right=(2,)) if came else p("[who was present]"),
           p(f"They are {len(came)} of {len(o.holders)} {many}, with {inr(got)} of {inr(r['total'])}, which is {got * 100 / r['total'] if r['total'] else 0:.2f}%.")]
    es = _numbered(out, parts)
    if k.s.need == "each":
        es.append(t([["Who agrees", "Signature and seal"], *([y.name, "\n"] for y in came if y.vote == "yes")], [7, 9]))
    return [*es, sign(["Date of entry in the minutes book:", "", "Date of signing:", "Place:"], ["Chairperson", chair])]


def consents(k: Case) -> list[E]:
    """One page for each who agrees, and the list for the Company."""
    f, o, (one, many, what) = k.f, k.own, NAME[k.x.who]
    es: list[E] = []
    law = {"preference": "Section 48 of the Companies Act, 2013" if k.s.key != "class_new" else "Section 55(3) of the Companies Act, 2013", "creditors": "Section 230(9) of the Companies Act, 2013. To be given as an affidavit" if k.s.need == "ninety" else "", "debenture": "Under the debenture trust deed"}[k.x.who]
    title = "LETTER OF NO OBJECTION" if k.s.key == "no_objection" else f"CONSENT OF A {one.upper()}"
    hold = lambda y: f"hold {inr(y.value)} {k.x.cls or '[class]'} shares{f' (folio {y.folio})' if y.folio else ''} of the Company" if k.x.who == "preference" else f"have {rs(y.value)} due to me or us from the Company{' on ' + k.vals['as_on'] if k.vals.get('as_on') else ''}" if k.x.who == "creditors" else f"hold {k.vals.get('name') or 'debentures'} of {rs(y.value)} of the Company"
    for y in o.holders:
        es += [*([pp.BR] if es else []), c(title, after=1 if law else 7), *([c(law, 10, False, 10)] if law else []), p(f"To\nThe Board of Directors\n{f.name}\n{f.office(f.today) or '[registered office]'}"), p(f"I or we, **{y.name}**, {hold(y)}. I or we read the proposal of the Company and agree to the following:"), *quoted(k.text), p("This is for all that I or we hold." if k.x.who != "creditors" else "This is for the whole amount due to me or us."), sign([y.name, *([f"Folio {y.folio}"] if y.folio else [])], ["Date:", "Place:"])]
    r = tally(k)
    need = {"consent34": ("three fourths", D(3) / 4), "ninety": ("nine tenths", D(9) / 10), "twothirds": ("two thirds", D(2) / 3)}.get(r["rule"])
    rows = [[y.name, inr(y.value), dmy(y.on) if y.on and y.vote == "yes" else ""] for y in o.holders]
    return [*es, *([pp.BR] if es else []), c("FOR THE COMPANY: CONSENTS RECEIVED"), t([[one.capitalize(), what, "Consent received on"], *(rows or [["[the list]", "", ""]]), ["Total", inr(r["total"]), ""], *([[f"Needed: {need[0]}", inr(-(-r["total"] * need[1] // 1)), ""]] if need else [])], [8, 4, 4], right=(1,), strong=(len(rows or [1]) + 1,))]


def form(k: Case) -> list[list[str]]:
    """What Form MGT-14 asks."""
    f = k.f
    m = k.general if k.main == "general" else None
    sent = m["notice_on"] if m else k.own.notice_on
    d = next((d for d in k.filed.values() if d["form"] == "MGT-14"), None)
    return [["CIN", f.cin or "[CIN]"], ["Name and registered office", f"{f.name}, {f.office(f.today) or '[registered office]'}"], ["Filed for", "Resolution passed by the members" if k.x.who == "members" else "Resolution agreed to by a class of members"], ["Date of the notice", day(sent) if sent else "Consent in writing, no meeting" if k.x.how == "consent" else "[date]"], ["Date the resolution was passed", day(k.begins) if k.begins else "[date]"],
            ["Section", k.s.section if k.s.key != "own" else k.x.section or "[section]"], ["Kind of resolution", "Special resolution" if k.asks == "special" or k.s.need == "special" and k.x.how == "meeting" else "Consent of the class" if k.x.who == "preference" else "Ordinary resolution"], ["Passed by", "Members in general meeting" if k.x.who == "members" else f"Holders of the {k.x.cls} shares"], ["Subject", k.title], ["Signed by", f"{f.who(k.x.by)}, DIN {f.people[k.x.by]['din'] or '[DIN]'}, with digital signature" if k.x.by in f.people else "[a Director]"], ["Last date", f"{day(d['by'])}, 30 days from the date it was passed" if d else "30 days from the date it is passed"]]


def mgt14(k: Case) -> bool:
    return k.asks == "special" or k.x.who == "preference"


def form_paper(k: Case) -> list[E]:
    return [*_head(k, "DETAILS FOR FORM MGT-14", "To copy into the form on the MCA site. The app does not file it"), t(form(k), [6, 10], head=False), h("To keep ready as PDF"), p("1. Certified copy of the resolution with the explanatory statement" + ("\n2. The changed memorandum or articles" if k.s.key in ("articles", "objects", "name") else ""), align="L")]


def papers(k: Case) -> list[Paper]:
    a, b = "Before", "After it is passed"
    won = k.done(k.main)
    wait = "" if won == "passed" else "After it is passed"
    out = [Paper("draft", "Draft resolution", a, lambda: draft(k))]
    if k.circular:
        out += [Paper("circulation", "Circulation with reply slip, for every Director", a, lambda: circulation(k)), Paper("replies", "Record of the circulation, for the minutes book", b, lambda: replies(k), later="" if won else "After it is decided")]
    elif k.main == "own":
        if k.x.how == "meeting":
            out += [Paper("notice", "Notice with explanatory statement" + (" and list of creditors" if k.x.who == "creditors" else ""), a, lambda: notice(k)), Paper("sheet", "Attendance and votes", a, lambda: sheet(k), False), Paper("minutes", "Full minutes", b, lambda: minutes(k), later="" if won else "After the meeting is held")]
        if "consent" in k.s.how:
            out.append(Paper("consents", "Letters of no objection, one for each" if k.s.key == "no_objection" else "Consent in writing, one for each", a, lambda: consents(k), False))
    if won != "lost":
        out.append(Paper("copy", "Extract for the bank, with specimen signatures" if any("bank" in y[0].lower() for y in k.s.after) and k.x.who == "board" else "Extract, certified true copy", b, lambda: certified(k), later=wait))
        if mgt14(k):
            out.append(Paper("mgt14", "Details for Form MGT-14", b, lambda: form_paper(k), later=wait))
    return out
