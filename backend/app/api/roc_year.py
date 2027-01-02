"""ROC > Compliances: the annual filing of a private limited company. Its papers are made here; the app never files, signs, pays, or dates a meeting back."""

import io
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, select

from app.api import roc as base
from app.api.payroll import _file
from app.api.statements import _presented
from app.core import logo
from app.core.deps import FILE_MODULES, Ctx, current_ctx, has_permission, require, require_firm_admin
from app.fs import service as fss
from app.models import Client, FsSet, RocDone, RocEvent, RocFile, RocMeeting, RocWork, RocYear
from app.payroll import template as tp
from app.payroll.sheets import plain_sheet
from app.portal import files
from app.roc import calling as cl
from app.roc import deals as dl
from app.roc import due as du
from app.roc import leaving as lv
from app.roc import passing as pz
from app.roc import paper as pp
from app.roc import record as rc
from app.roc import seats as st
from app.roc import standard as sd
from app.roc import placing as pg
from app.roc import yearly as yr

router = APIRouter(prefix="/api/roc", tags=["roc"])
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
LIB = {"appoint": st, "leave": lv, "pass": pz, "place": pg, "call": cl}  # the works that go to the Board, the members or both, in one shape
Seated = st.Case | lv.Case | pz.Case | pg.Case | cl.Case
PARTS = ("board", "general", "allot", "own", "entry", "paid", "warn", "take", "after")  # of a seated work: what each meeting decided, and the entry in the register where it stands apart
FY = r"^20\d\d-\d\d$"
KEPT = {"photo": "Photo of the directors at the registered office", "accounts": "Signed financial statements", "audit": "Signed Auditors' report", "report": "Signed Board's Report", "aoc4": "AOC-4 as filed, with its challan", "mgt7": "MGT-7 or 7A as filed, with its challan"}


# ---- putting a year together --------------------------------------------------------------------------------------------------
def _meet(m: RocMeeting, held: bool) -> dict:
    return {**yr.Meet.model_validate({k: v for k, v in m.data.items() if k != "edited"}).model_dump(mode="json"), "edited": m.data.get("edited"), "notice_on": date.fromisoformat(m.data["notice_on"]) if m.data.get("notice_on") else None, "id": m.id, "type": m.type, "on": m.on, "fy": m.fy, "held": held, "event": m.event_id}


def _meetings(ctx: Ctx, cid: int, events: list[RocEvent]) -> list[dict]:
    """Those made here, and those of the company record that have no papers yet (id None)."""
    live = {e.id: e for e in events if e.kind == "meeting" and e.confirmed_at and not e.cancelled_at}
    rows = list(ctx.db.scalars(select(RocMeeting).where(RocMeeting.client_id == cid).order_by(RocMeeting.on, RocMeeting.id)))
    out = [_meet(m, m.event_id in live) for m in rows]
    mine = {m.event_id for m in rows}
    bare = yr.Meet().model_dump(mode="json")
    return sorted([*out, *({**bare, "place": e.data.get("place") or "", "id": None, "type": e.data["type"], "on": e.on, "fy": e.data.get("fy"), "held": True, "event": e.id} for i, e in live.items() if i not in mine)], key=lambda m: m["on"])


def _year(ctx: Ctx, cid: int, fy: str) -> RocYear | None:
    return ctx.db.scalar(select(RocYear).where(RocYear.client_id == cid, RocYear.fy == fy).execution_options(populate_existing=True))


def _carried(ctx: Ctx, cid: int, fy: str) -> dict:
    """Answers that seldom change, from the year before. They are shown, and count once the year is started."""
    was = _year(ctx, cid, du.fy(int(fy[:4]) - 1))
    return {k: v for k, v in ((was.data.get("answers") or {}) if was else {}).items() if k in (*yr.CARRY, "format") and v is not None}


def _open(ctx: Ctx, cid: int, fy: str, action: str = "view", lock: bool = False) -> tuple[Client, yr.File, RocYear | None, list[RocEvent]]:
    c = base._client(ctx, cid, action, lock)
    if c.entity_type != "private_company":
        raise HTTPException(400, "This page is for private limited companies")
    r, events = base._company(ctx, c), base._events(ctx, c.id)
    inc, today = date.fromisoformat(r.data["incorporated"]), date.today()
    start = int(fy[:4])
    if du.fy(start) != fy or not max(du.FIRST_FY, du.first_fy(inc)) <= start <= du.fy_of(today):
        raise HTTPException(404, "This year is not followed here")
    y, sure, seen = _year(ctx, c.id, fy), base._sure(events), {}

    def at(on: date) -> rc.State:
        on = max(on, inc)
        if on not in seen:
            seen[on] = base._replay(c, sure, on)
        return seen[on]

    data = y.data if y else {"answers": _carried(ctx, c.id, fy)}
    f = yr.File(name=c.name, cin=r.data.get("cin", ""), email=r.data.get("email", ""), phone=r.data.get("phone", ""), small=c.small_company, inc=inc, year=start, answers=data.get("answers") or {}, fig=data.get("figures"), people=base._people(ctx, c.id), at=at,
                office=lambda on: base._office(r, at(on)), meetings=_meetings(ctx, c.id, events), words=data.get("words") or {}, today=today)
    f.work = lambda i, m, k: _words_of(ctx, c, f, events, i, m, k)
    f.tables = lambda i, m, k: _tables_of(ctx, c, f, events, i, m, k)
    return c, f, y, events


# ---- share transfers, and Directors who come and go, on the agenda of a meeting -----------------------------------------------------------------------------
def _work_meeting(f: yr.File, wid: int) -> dict | None:
    return next((m for m in f.meetings if any(x.get("work") == wid for x in m["items"])), None)


def _words_of(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent], wid: int, m: dict, key: str) -> dict:
    w = ctx.db.get(RocWork, wid) if wid else None
    if w is None or w.client_id != c.id:
        return {"title": "[work that is not here any more]"}
    if w.kind in LIB:
        return LIB[w.kind].words(_seat(ctx, c, f, events, w), m, key)
    return dl.words(_case(ctx, c, f, events, w), m)


def _tables_of(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent], wid: int, m: dict, key: str) -> list:
    w = ctx.db.get(RocWork, wid)
    return pg.tables(_seat(ctx, c, f, events, w), m, key) if w is not None and w.client_id == c.id and w.kind == "place" else []


def decides(kind: str, key: str) -> bool:
    """Whether this item of the agenda is the one that is decided. The others only go along."""
    return key == kind or kind == "place" and key == "place_allot" or kind == "call" and key in cl.Case.keys


def part_of(key: str, board: bool) -> str:
    if key in cl.Case.keys:
        return next(p for p, v in cl.ITEM.items() if v == key)
    return "allot" if key == "place_allot" else "board" if board else "general"


def _case(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent], w: RocWork) -> dl.Case:
    """A share transfer with its numbers: those told to the Board once the meeting is held, and until then the next ones free."""
    x, pin, m = dl.Deal.model_validate(w.data.get("deal") or {}), w.data.get("pinned") or {}, _work_meeting(f, w.id)
    sure = base._sure(events)
    e = next((e for e in sure if e.id == w.event_id and e.cancelled_at is None), None)
    if e:
        before = base._replay(c, [y for y in sure if (y.on, y.pos or 0) < (e.on, e.pos or 0)])
    else:
        before = f.at(min(m["on"], f.today) if m else f.today)
    k = dl.Case(id=w.id, x=x, f=f, before=before, meeting=m, event=e.id if e else None, decided="approved" if e else "refused" if w.data.get("refused") else None)
    top = max((int(p["folio"]) for p in f.people.values() if (p["folio"] or "").isdigit()), default=0)
    k.folio = (f.people.get(x.to) or {}).get("folio") or str(top + 1)
    if e:
        k.nos, k.cert, k.rest = e.data["nos"], e.data["cert"], e.data["new_certs"]
        done = base._done(ctx, c.id).get(f"certs:{e.id}")
        k.given = done["on"] if done else None
    elif pin:
        k.nos, k.cert, k.rest = pin["nos"], pin["cert"], pin["rest"]
    elif x.giver and x.to and x.shares and x.cls:
        try:
            full = base._try(c, events, "transfer", min(m["on"], f.today) if m else f.today, rc.typed("transfer", _entry(x)).model_dump(mode="json"))[0]
            k.nos, k.cert, k.rest = full["nos"], full["cert"], full["new_certs"]
        except HTTPException as y:
            k.bad = y.detail
        if k.nos and any(y.cert is None and y.who == x.giver and y.cls == x.cls and any(a <= y.b and y.a <= b for a, b in rc.spans(k.nos)) for y in before.lots):
            k.bad = "These shares are in demat. The depository makes the transfer. Record it under Company record when its statement shows it"
    return k


def _seat(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent], w: RocWork) -> Seated:
    """An appointment, a leaving or a resolution, with its meetings and what was decided there."""
    lib, live = LIB[w.kind], {e.id: e for e in base._sure(events)}
    on = lambda board: next((m for m in f.meetings if (m["type"] == "Board") == board and any(i.get("work") == w.id and i["key"] not in lib.ASIDE for i in m["items"])), None)
    marks = {part: v for part, v in (w.data.get("marks") or {}).items() if v["event"] is None or v["event"] in live}
    more = {"before": f.at(f.today), "board": on(True), "general": on(False), "marks": marks}
    if w.kind == "place":
        return _placing(ctx, c, f, events, w, live, more)
    if w.kind == "call":
        return _calling(ctx, c, f, events, w, live, more)
    if w.kind == "pass":
        return _passing(ctx, c, f, events, w, live, more)
    k = st.Case(id=w.id, x=st.Seat.model_validate(w.data.get("seat") or {}), f=f, **more) if w.kind == "appoint" else lv.Case(id=w.id, x=lv.Leave.model_validate(w.data.get("seat") or {}), f=f, settled=w.data.get("settled") or [], **more)
    first = next((live[v["event"]] for v in (marks.get(part) for part in PARTS) if v and v["event"]), None)
    if first:
        k.before = base._replay(c, [y for y in base._sure(events) if (y.on, y.pos or 0) < (first.on, first.pos or 0)])
    elif k.begins:
        k.before = f.at(min(k.begins, f.today))
        if w.kind == "leave" and k.seat is None:  # the post is the one held on the last day
            k.before = f.at(f.today) if any(d["who"] == k.x.who for d in f.at(f.today).sitting()) else k.before
    if any(v["event"] for v in marks.values()):
        due = {d["key"]: d for d in du.dues(f.at(f.today), events, c.entity_type, c.small_company, f.inc, base._done(ctx, c.id), base._rules(ctx, c.firm_id), f.today)}
        k.filed = {part: {"key": key, "by": due[key]["by"], "done": due[key]["done"]} for part, v in marks.items() if v["event"] and (key := f"dir12:{v['event']}") in due}
    return k


def _passing(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent], w: RocWork, live: dict[int, RocEvent], more: dict) -> pz.Case:
    """A resolution. What it asks the Registrar for hangs on its entries in the company record."""
    x, done, rules = pz.Res.model_validate(w.data.get("res") or {}), base._done(ctx, c.id), base._rules(ctx, c.firm_id)
    s = sd.of(x.key, x.who, rules.get("words") or {}) or sd.OWN[x.who]
    k = pz.Case(id=w.id, x=x, s=s, f=f, circ=pz.Circ.model_validate(w.data.get("circ") or {}), own=pz.Own.model_validate(w.data.get("own") or {}), ticks=w.data.get("ticks") or [], known=done, loose=f.loose, **more)
    if k.main == "general" and k.general and k.board is None:  # called by the Board together with another resolution of that meeting
        mates = {y.get("work") for y in k.general["items"] if y["key"] == "pass"}
        k.board = next((m for m in f.meetings if m["type"] == "Board" and any(y["key"] == "pass_call" and y.get("work") in mates for y in m["items"])), None)
    ids = [v["event"] for v in more["marks"].values() if v["event"]]
    if ids:
        first = min((live[i] for i in ids), key=lambda e: (e.on, e.pos or 0))
        k.before = base._replay(c, [y for y in base._sure(events) if (y.on, y.pos or 0) < (first.on, first.pos or 0)])
        k.filed = {d["key"]: {"key": d["key"], "form": d["form"], "what": d["what"], "by": d["by"], "done": d["done"]} for d in du.dues(f.at(f.today), events, c.entity_type, c.small_company, f.inc, done, rules, f.today) if d["event"] in ids}
    elif k.begins:
        k.before = f.at(min(k.begins, f.today))
    m = k.general if k.main == "general" else k.board if k.main == "board" else None
    k.signed = bool(m and m["id"] and _signed_id(ctx, c.id, m["id"]))
    return k


def _placing(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent], w: RocWork, live: dict[int, RocEvent], more: dict) -> pg.Case:
    """A private placement, with its three meetings and the numbers of the new shares."""
    d, done = w.data, base._done(ctx, c.id)
    has = lambda key, board: next((m for m in f.meetings if (m["type"] == "Board") == board and any(y.get("work") == w.id and y["key"] == key for y in m["items"])), None)  # noqa: E731
    x = pg.Offer.model_validate(d.get("offer") or {})
    k = pg.Case(id=w.id, x=x, f=f, **{**more, "board": has("place", True), "general": has("place", False)}, allot=has("place_allot", True), letter=pg.Letter.model_validate(d.get("letter") or {}), sent=[pg.Sent.model_validate(y) for y in d.get("sent") or []], money=[pg.Receipt.model_validate(y) for y in d.get("money") or []], back=[pg.Return_.model_validate(y) for y in d.get("back") or []], gone=d.get("gone"))
    marks, sure = more["marks"], base._sure(events)
    made = live.get((marks.get("allot") or {}).get("event"))
    if made:
        k.before = base._replay(c, [y for y in sure if (y.on, y.pos or 0) < (made.on, made.pos or 0)])
    day = made.on if made else f.today
    for e in sure:
        if e.kind == "allot" and e.cancelled_at is None and e.on <= day and (made is None or (e.on, e.pos or 0) < (made.on, made.pos or 0)):
            a = rc.typed("allot", e.data)
            face = rc.D(str((k.before.classes.get(a.cls) or {"face": 0})["face"]))
            k.past.append({"on": e.on, "how": a.how, "cls": a.cls, "shares": sum(y.shares for y in a.lines), "face": face, "price": a.price if a.price is not None or a.how != "subscribed" else face, "for": next((y.noncash for y in a.lines if y.noncash), "") or ("Bonus shares" if a.how == "bonus" else "Cash")})
    if ids := {v["event"]: p for p, v in marks.items() if v["event"]}:
        for y in du.dues(f.at(f.today), events, c.entity_type, c.small_company, f.inc, done, base._rules(ctx, c.firm_id), f.today):
            if y["event"] in ids:
                k.filed["certs" if y["rule"] == "certs" else ids[y["event"]]] = {"key": y["key"], "form": y["form"], "by": y["by"], "done": y["done"]}
    folio = {i: (p["folio"] or "") for i, p in f.people.items()}
    top = max((int(n) for n in folio.values() if n.isdigit()), default=0)
    lines = made.data["lines"] if made else d.get("pinned")
    if not lines and k.alloc and x.cls and x.price is not None:
        on = min(k.allot["on"], f.today) if k.allot else f.today
        try:
            lines = base._try(c, events, "allot", on, rc.typed("allot", pg.entry(k)).model_dump(mode="json"))[0]["lines"]
        except HTTPException as y:
            k.bad = y.detail
    for y in lines or []:
        if not folio.get(y["to"]):
            top += 1
            folio[y["to"]] = str(top)
        k.rows.append({"to": y["to"], "folio": folio[y["to"]], "shares": y["shares"], "nos": y["nos"], "cert": y["cert"]})
    year, went = du.fy_of(min((y.on for y in k.sent), default=f.today)), min((y.on for y in k.sent), default=None)
    for o in ctx.db.scalars(select(RocWork).where(RocWork.client_id == c.id, RocWork.kind == "place", RocWork.id != w.id)):
        of, sent, m = pg.Offer.model_validate(o.data.get("offer") or {}), o.data.get("sent") or [], o.data.get("marks") or {}
        if ("pref" in of.cls.lower()) == k.pref:
            k.mates += sum(du.fy_of(date.fromisoformat(y["on"])) == year for y in sent)
        if sent and "allot" not in m and not o.data.get("gone") and (went is None or date.fromisoformat(sent[0]["on"]) <= went):
            k.busy = f"{rc.inr(sum(y.shares or 0 for y in of.lines))} {of.cls.lower()} shares, letters of {rc.dmy(date.fromisoformat(sent[0]['on']))}"
    return k


def _calling(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent], w: RocWork, live: dict[int, RocEvent], more: dict) -> cl.Case:
    """A call on shares, with its Board meetings, the payments entered, and the shares that are forfeited, re-issued or given back."""
    d, sure, marks = w.data, base._sure(events), dict(more["marks"])
    paid = {int(i): e for i, e in ((d.get("marks") or {}).get("paid") or {}).get("who", {}).items() if e in live}
    marks.pop("paid", None)
    if paid:
        ids = list(paid.values())
        marks["paid"] = {"result": "passed", "event": ids[0], "more": ids[1:], "who": {str(i): e for i, e in paid.items()}}
    has = {p: next((m for m in f.meetings if m["type"] == "Board" and any(y.get("work") == w.id and y["key"] == v for y in m["items"])), None) for p, v in cl.ITEM.items()}
    x = cl.Call.model_validate(d.get("call") or {})
    own = {i for v in marks.values() for i in (v["event"], *(v.get("more") or [])) if i}
    day = has["board"]["on"] if x.why == "call" and has["board"] else x.pay_by if x.why != "call" and x.pay_by else f.today
    try:
        before = base._replay(c, [y for y in sure if y.id not in own], min(day, f.today))
    except rc.Bad:
        before = f.at(min(day, f.today))
    read = lambda key, model: [model.model_validate(y) for y in d.get(key) or []]  # noqa: E731
    k = cl.Case(id=w.id, x=x, f=f, before=before, **has, marks=marks, last=date.fromisoformat(d["last"]) if d.get("last") else None, more=d.get("more") or [], letters=read("letters", cl.Went), notices=read("notices", cl.Went), money=read("money", cl.Receipt), fates=read("fates", cl.Fate), entered=paid)
    for o in ctx.db.scalars(select(RocWork).where(RocWork.client_id == c.id, RocWork.kind == "call", RocWork.id != w.id)):
        y = cl.Call.model_validate(o.data.get("call") or {})
        if y.why == "call" and y.cls == x.cls and ((o.data.get("marks") or {}).get("board") or {}).get("result") == "passed":
            k.others.append({"name": y.name, "pay_by": y.pay_by})
    if not (x.each and x.now is not None and k.lines):
        return k

    def enter(part: str, on: date, wants: list[tuple[str, dict]]) -> list[dict]:
        """The entries with their numbers, one after the other, as they would be made on that day."""
        out, all_ = [], list(events)
        for kind, data in wants:
            try:
                full, _, _, pos = base._try(c, all_, kind, on, rc.typed(kind, data).model_dump(mode="json"))
            except HTTPException as y:
                k.bad[part] = y.detail
                return []
            out.append(full)
            all_.append(base._New(kind, on, full, pos, -len(all_)))
        return out

    made = lambda part: [live[i].data for i in (marks[part]["event"], *(marks[part].get("more") or [])) if i in live]  # noqa: E731
    took = k.done("take") == "passed"
    if took or k.warn:
        on = min(k.take["on"], f.today) if k.take else f.today
        rows = made("take") if took else enter("take", on, [("reduce", cl.take_entry(k, i)) for i in k.owing(on)])
        if took:
            one = live[marks["take"]["event"]]
            then = base._replay(c, [y for y in sure if (y.on, y.pos or 0) < (one.on, one.pos or 0)])
        else:
            then = f.at(on)
        for y in rows:
            span = rc.spans(y["nos"])
            mine = [z for z in then.lots if z.who == y["giver"] and z.cls == x.cls and any(a <= z.b and z.a <= b for a, b in span)]
            k.lost.append({"who": y["giver"], "shares": y["shares"], "nos": span, "paid": x.now, "certs": sorted({z.cert for z in mine if z.cert}, key=lambda v: (len(v), v)), "rest": y["new_certs"]})
    if took and k.moving and (k.done("after") == "passed" or not cl.lacks(k, "after")):
        pin, by = d.get("pinned") or {}, {}
        if k.done("after") == "passed":
            by = {y["nos"]: y for y in made("after")}
        else:
            on = max(k.take["on"], min(k.after["on"], f.today) if k.after else f.today)
            wants = [cl.after_entry(k, y, pin.get(str(y.who), "")) for y in k.moving if y.who in k.lines]
            by = {y["nos"]: y for y in enter("after", on, wants)}
        for y in k.moving:
            if z := by.get(cl.take_entry(k, y.who)["nos"]):
                k.went.append({"who": y.who, "what": y.what, "to": y.to or y.who, "shares": z["shares"], "nos": z["nos"], "cert": z["cert"]})
        if k.done("after") == "passed":
            ids = {i: live[i].data["cert"] for i in (marks["after"]["event"], *(marks["after"].get("more") or [])) if i in live}
            for y in du.dues(f.at(f.today), events, c.entity_type, c.small_company, f.inc, base._done(ctx, c.id), base._rules(ctx, c.firm_id), f.today):
                if y["event"] in ids and y["rule"] == "certs":
                    k.filed[ids[y["event"]]] = {"key": y["key"], "form": "The certificate", "by": y["by"], "done": y["done"]}
    return k


def _entry(x: dl.Deal, pin: dict | None = None) -> dict:
    """The entry for the company record."""
    out = {"how": x.how, "cls": x.cls, "giver": x.giver, "to": x.to, "shares": x.shares, "nos": x.nos, "price": x.price if x.how == "transfer" else None, "endorse": x.endorse}
    if x.how != "transmission":
        out |= {"sh4_date": x.sh4_date, "sh4_received": x.sh4_received}
    return out | ({"nos": pin["nos"], "cert": pin["cert"], "balance_cert": next(iter(pin["rest"].values()), "")} if pin else {})


def _pin(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent], m: dict) -> None:
    """The meeting was held: what the Board was told of each transfer stays as it was told."""
    for y in m["items"]:
        w = ctx.db.get(RocWork, y["work"]) if y.get("work") else None
        if w is None:
            continue
        if w.kind in LIB:
            k, lib = _seat(ctx, c, f, events, w), LIB[w.kind]
            if not decides(w.kind, y["key"]) or y["result"] == "lost" or w.kind not in ("place", "call") and (m["type"] == "Board") != (k.main == "board"):
                continue
            if w.kind in ("place", "call"):
                part = part_of(y["key"], m["type"] == "Board")
                if miss := lib.lacks(k, part):
                    raise HTTPException(400, f"{k.title}: still to type: {yr.joined(miss)}")
                if why := lib.bad(k, m["on"], part):
                    raise HTTPException(400, why)
                if part == "after" and k.went:
                    base._folios(ctx, c, [z["to"] for z in k.went])
                    w.data = {**w.data, "pinned": {str(z["who"]): z["cert"] for z in k.went}}
                if part == "allot":
                    base._folios(ctx, c, list(k.alloc))
                    w.data = {**w.data, "pinned": [{n: r[n] for n in ("to", "shares", "nos", "cert")} for r in k.rows]}
                continue
            if miss := lib.lacks(k):
                raise HTTPException(400, f"{k.title}: still to type: {yr.joined(miss)}")
            if why := lib.bad(k, m["on"]):
                raise HTTPException(400, why)
            continue
        k = _case(ctx, c, f, events, w)
        if miss := dl.lacks(k):
            raise HTTPException(400, f"{k.title}: still to type: {yr.joined(miss)}")
        if k.came > m["on"]:
            raise HTTPException(400, f"{k.title}: the Company received the papers on {rc.dmy(k.came)}, after this meeting")
        if k.x.board == "refuse" and not (k.x.reason.strip() and k.x.refuse_article):
            raise HTTPException(400, f"{k.title}: type the reason for refusing, and the article it is under")
        if k.bad:
            raise HTTPException(409, f"{k.title}: {k.bad}")
        if k.x.board == "approve":
            base._folios(ctx, c, [k.x.to])
        w.data = {**w.data, "pinned": {"nos": k.nos, "cert": k.cert, "rest": k.rest}}


def _works_in(ctx: Ctx, f: yr.File, x: dict) -> dict[int, tuple[RocWork, bool]]:
    """The works on the agenda, and whether each is decided at this meeting."""
    out = {}
    for y in x["items"]:
        if w := ctx.db.get(RocWork, y["work"]) if y.get("work") else None:
            if w.kind in LIB:
                v = (w.data.get("marks") or {}).get(part_of(y["key"], x["type"] == "Board"))
                e = ctx.db.get(RocEvent, v["event"]) if v and v["event"] else None
                out[w.id] = (w, out.get(w.id, (w, False))[1] or decides(w.kind, y["key"]) and bool(v) and (e is None or e.cancelled_at is None))
                continue
            e = ctx.db.get(RocEvent, w.event_id) if w.event_id else None
            out[w.id] = (w, bool(w.data.get("refused") or e and e.cancelled_at is None))
    return out


# ---- done, and deleted ------------------------------------------------------------------------------------------------------------------------
class DropIn(BaseModel):
    reason: str = Field("", max_length=500)


def filed(ctx: Ctx, cid: int, fy: str) -> bool:
    done = base._done(ctx, cid)
    return f"aoc4:{fy}" in done or f"mgt7:{fy}" in done


def over(k: dl.Case | Seated, files: dict[str, list]) -> bool:
    """A work is done, and locked, once nothing is left, or once something of it went out: a form filed, or the certificates given."""
    if not isinstance(k, dl.Case):
        return any(x["done"] for x in k.filed.values()) or not LIB[k.key].state(k, files)["open"]
    return bool(k.given) or not dl.state(k, files)["open"]


def look(ctx: Ctx, c: Client, w: RocWork) -> tuple[dl.Case | Seated, bool]:
    c, f, _, events = _open(ctx, c.id, _fy_for(ctx, c.id, date.today()))
    kept = _kept(ctx, c.id)
    k = (_seat if w.kind in LIB else _case)(ctx, c, f, events, w)
    return k, over(k, {y: kept.get(f"w{w.id}:{y}", []) for y in (LIB[w.kind].KEPT if w.kind in LIB else dl.KEPT)})


def stand(ctx: Ctx, cid: int, done: bool, recorded: bool) -> dict:
    """For the page: whether it is done, whether this person may delete it, and whether a reason is asked for."""
    need = "approve" if recorded else "prepare"
    return {"done": done, "may": ctx.is_firm_admin or not done and any(has_permission(ctx, cid, m, need) for m in FILE_MODULES), "reason": done or recorded}


def may_drop(ctx: Ctx, cid: int, done: bool, recorded: bool, body: DropIn | None) -> str:
    """Raises unless this person may delete it. Gives the reason."""
    if done:
        base._super(ctx)
    if recorded:
        base._client(ctx, cid, "approve")
    why = " ".join((body.reason if body else "").split())
    if (done or recorded) and len(why) < 3:
        raise HTTPException(400, "Type the reason for deleting it")
    return why


def drop_files(ctx: Ctx, cid: int, register: str, background: BackgroundTasks) -> int:
    """The papers kept under a register name, or under all that begin with it (a name ending in a colon)."""
    which = RocFile.register.startswith(register, autoescape=True) if register.endswith(":") else RocFile.register == register
    rows = list(ctx.db.scalars(select(RocFile).where(RocFile.client_id == cid, which)))
    background.add_task(files.remove, [x.storage_key for x in rows])
    for x in rows:
        ctx.db.delete(x)
    return len(rows)


def recorded(k: dl.Case | Seated, files: dict[str, list]) -> bool:
    """More than a draft: decided, held, or with signed papers."""
    meets = (k.meeting,) if isinstance(k, dl.Case) else [getattr(k, p) for p in getattr(k, "parts", ("board", "general"))]
    return bool(k.decided if isinstance(k, dl.Case) else k.marks) or any(m and m["held"] for m in meets) or any(files.values())


def drop_work(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: dl.Case | Seated, files: dict[str, list], body: DropIn | None, background: BackgroundTasks) -> dict:
    """Deletes a work. Its entries in the registers are cancelled with the reason, and stay to be seen there;
    the minutes of a meeting that was held keep their words, as an item of their own."""
    done = over(k, files)
    why = may_drop(ctx, c.id, done, recorded(k, files), body)
    if not isinstance(k, dl.Case):
        ids = [i for p in reversed(PARTS) if p in k.marks for i in (*reversed(k.marks[p].get("more") or []), k.marks[p]["event"]) if i]
    else:
        ids = [k.event] if k.event else []
    for m in [m for m in f.meetings if m["id"] and any(y.get("work") == w.id for y in m["items"])]:
        row = ctx.db.get(RocMeeting, m["id"])
        mine = lambda y: y.get("work") == w.id  # noqa: E731
        also = "".join(f"\n{a}: {b}" for a, b in pg.facts(k)) if w.kind == "place" and m["held"] and m["type"] != "Board" else ""  # the tables of the statement go with the work
        keep = lambda y: {**(told := yr.told(f, m, y)), "note": told["note"] + also, "key": "own", "work": None}  # noqa: E731
        row.data = {**row.data, "items": [(keep(y) if mine(y) else y) for y in row.data["items"] if m["held"] or not mine(y)]}
    for i in ids:
        ctx.db.execute(delete(RocDone).where(RocDone.client_id == c.id, RocDone.key.in_([f"{rule}:{i}" for rule in ("certs", "pas3", "dir12", "mgt14", "sh7", "inc22", "adt1")])))
    ctx.db.flush()
    for i in ids:
        if (e := ctx.db.get(RocEvent, i)) and e.cancelled_at is None:
            base.cancel(i, base.ReasonIn(reason=why), ctx)
    papers = drop_files(ctx, c.id, f"w{w.id}:", background)
    base._log(ctx, f"{w.kind}_delete", c, "roc_work", w.id, title=k.title, reason=why or None, done=done, entries=ids, papers=papers, data=w.data)
    ctx.db.delete(w)
    return {"ok": True}


def _forms(ctx: Ctx, c: Client, f: yr.File, events: list[RocEvent]) -> dict[str, dict]:
    ds = du.dues(f.at(f.today), events, c.entity_type, c.small_company, f.inc, base._done(ctx, c.id), base._rules(ctx, c.firm_id), f.today)
    return {d["rule"]: d for d in ds if d["key"] in (f"aoc4:{f.fy}", f"mgt7:{f.fy}")}


def _kept(ctx: Ctx, cid: int) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for x in ctx.db.scalars(select(RocFile).where(RocFile.client_id == cid, RocFile.register.is_not(None)).order_by(RocFile.id)):
        out.setdefault(x.register, []).append({"id": x.id, "name": x.filename, "by": x.added_by, "at": x.added_at})
    return out


def _steps(f: yr.File, forms: dict[str, dict], kept: dict[str, list]) -> list[dict]:
    """What is to be done, in order: {text, done, by, note, tab}."""
    left, agm, acc = yr.left(f.answers, f.full), f.agm, f.accounts
    last = f.last_agm_day
    signed = [k for k in ("accounts", "audit", "report") if not kept.get(f"y{f.fy}:{k}")]
    out = [
        {"text": "Bring in the accounts of the year", "done": bool(f.fig), "note": {"statements": "From Financial statements", "draft": "From a draft in Financial statements", "typed": "Typed"}[f.fig["source"]] if f.fig else "", "tab": "information"},
        {"text": "Answer the questions", "done": not left, "note": f"{len(left)} left" if left else "", "tab": "information"},
        {"text": "Board meeting that approves the accounts and the Board's Report", "done": bool(acc and acc["held"]), "note": rc.dmy(acc["on"]) if acc else "", "tab": "board"},
        {"text": "Keep the signed accounts, Auditors' report and Board's Report", "done": not signed, "note": f"{3 - len(signed)} of 3 kept", "tab": "documents"},
        {"text": "Send the notice of the AGM", "done": bool(agm and (agm["held"] or agm["notice_on"] and agm["notice_on"] <= f.today)), "by": (agm["on"] if agm else last) - timedelta(days=22), "note": "", "tab": "agm"},
        {"text": "Hold the AGM", "done": bool(agm and agm["held"]), "by": last, "note": rc.dmy(agm["on"]) if agm else "", "tab": "agm"},
        {"text": "Sign the minutes of the AGM", "done": bool(agm and agm["id"] and kept.get(f"meeting:{agm['id']}")), "by": agm["on"] + timedelta(days=30) if agm else None, "note": "", "tab": "agm"},
    ]
    if f.answers.get("aud_ends") == "yes":
        there = bool(agm and any(x["on"] == agm["on"] for x in f.at(f.today).auditors))
        out.append({"text": "Record the new Auditors in the company record. ADT-1 is then shown there", "done": there, "by": agm["on"] + timedelta(days=15) if agm else None, "note": "", "tab": "record"})
    for k, name in (("aoc4", "File AOC-4"), ("mgt7", f"File {'MGT-7A' if f.small else 'MGT-7'}")):
        d = forms.get(k)
        out.append({"text": name, "done": bool(d and d["done"]), "by": d["by"] if d else None, "note": f"SRN {d['done']['srn']}" if d and d["done"] else "", "tab": "filing"})
    return [{"by": None, **x, "late": bool(x.get("by") and not x["done"] and x["by"] < f.today)} for x in out]


def _meeting_out(f: yr.File, m: dict, kept: dict[str, list], full: bool = False) -> dict:
    held = m["held"]
    out = {"edited": m.get("edited"), **{k: m[k] for k in ("id", "type", "on", "fy", "held", "event", "no", "start", "end", "place")}}
    out |= {"title": f"Meeting No. {m['no']}" if m["type"] == "Board" and m["no"] else "Board meeting" if m["type"] == "Board" else yr.title_of(f, m) if m["type"] == "EGM" or m["fy"] else "AGM", "files": kept.get(f"meeting:{m['id']}", []) if m["id"] else [], "items": len(m["items"]), "came": [sum(x["how"] != "absent" for x in m["present"]), len(m["present"])]}
    if m["id"]:
        cs = yr.checks(f, m)
        out |= {"look": sum(x["ok"] is False for x in cs), "dates": [{**x, "late": x["by"] < f.today and held and not out["files"]} for x in yr.by_days(m)]}
    if full:
        on = min(m["on"], f.today)
        should = [d["who"] for d in f.board(on)] if m["type"] == "Board" else list(yr.members(f, on))
        out |= {"data": {k: m[k] for k in yr.Meet.model_fields}, "told": [{k: x[k] for k in ("title", "note", "minutes", "resolution")} for x in (yr.told(f, m, y) for y in m["items"])], "auto": [yr.words(f, m, y) for y in m["items"]], "checks": cs, "should": should, "shares": {} if m["type"] == "Board" else yr.members(f, on),
                "library": [{"key": k, "label": v} for k, v in (yr.BOARD_ITEMS if m["type"] == "Board" else yr.AGM_ITEMS if m["type"] == "AGM" else {"own": "A resolution, in your own words"}).items()],
                "papers": [{"key": p.key, "name": p.name, "later": p.later, "left": pp.blanks(p.make())} for p in yr.papers_of(f, m)], "last_day": f.last_agm_day if m["type"] == "AGM" else None}
    return out


# ---- all private companies ------------------------------------------------------------------------------------------------------------
@router.get("/compliances")
def compliances(fy: str | None = None, ctx: Ctx = Depends(current_ctx)):
    """Every company by type, with where its annual filing stands."""
    today = date.today()
    now = du.fy_of(today)
    years = [du.fy(y) for y in range(now, du.FIRST_FY - 1, -1)]
    fy = fy if fy in years else du.fy(max(du.FIRST_FY, now - 1))
    rows, rest = base._all(ctx)
    ids = [r["id"] for r in rows] or [0]
    started = {y.client_id: y.data for y in ctx.db.scalars(select(RocYear).where(RocYear.client_id.in_(ids), RocYear.fy == fy))}
    meets: dict[int, list[RocMeeting]] = {}
    for m in ctx.db.scalars(select(RocMeeting).where(RocMeeting.client_id.in_(ids), RocMeeting.fy == fy)):
        meets.setdefault(m.client_id, []).append(m)
    live: dict[int, list[RocEvent]] = {}
    for e in ctx.db.scalars(select(RocEvent).where(RocEvent.client_id.in_(ids), RocEvent.kind == "meeting", RocEvent.confirmed_at.is_not(None), RocEvent.cancelled_at.is_(None))):
        live.setdefault(e.client_id, []).append(e)
    clients = {c.id: c for c in ctx.db.scalars(select(Client).where(Client.id.in_(ids)))}
    out = []
    for r in rows:
        c, rec = clients[r["id"]], base._company(ctx, clients[r["id"]])
        if int(fy[:4]) < du.first_fy(date.fromisoformat(rec.data["incorporated"])):
            continue
        events = base._events(ctx, c.id)
        ds = [d for d in du.dues(base._replay(c, base._sure(events)), events, c.entity_type, c.small_company, date.fromisoformat(rec.data["incorporated"]), base._done(ctx, c.id), base._rules(ctx, c.firm_id), today) if d["key"].endswith(f":{fy}")]
        row = {"id": c.id, "name": c.name, "type": c.entity_type, "small": c.small_company, "id_no": r["id_no"], "forms": [{"form": d["form"], "by": d["by"], "state": d["state"], "srn": (d["done"] or {}).get("srn")} for d in ds if d["rule"] != "agm"]}
        if c.entity_type == "private_company":
            data, es = started.get(c.id) or {}, {e.id: e for e in live.get(c.id, [])}
            full = not c.small_company or (data.get("answers") or {}).get("format") != "short"
            board = next((m for m in meets.get(c.id, []) if m.type == "Board"), None)
            agm = next((m for m in meets.get(c.id, []) if m.type == "AGM"), None)
            held = next((e for e in es.values() if e.data["type"] == "AGM" and e.data.get("fy") == fy), None)
            row |= {"agm_last": next((d["by"] for d in ds if d["rule"] == "agm"), date(int(fy[:4]) + 1, 12, 31) if int(fy[:4]) == du.first_fy(date.fromisoformat(rec.data["incorporated"])) else date(int(fy[:4]) + 1, 9, 30)), "started": c.id in started or bool(meets.get(c.id)), "accounts": bool(data.get("figures")), "left": len(yr.left(data.get("answers") or {}, full)), "board": {"on": board.on, "held": board.event_id in es} if board else None, "agm": {"on": held.on, "held": True} if held else {"on": agm.on, "held": False} if agm else None}
            kept = any(k.startswith(f"y{fy}:") for k in _kept(ctx, c.id))
            plan = any(m.event_id not in es and not any(x.get("work") for x in m.data["items"]) for m in meets.get(c.id, []))
            row["delete"] = {**stand(ctx, c.id, filed(ctx, c.id, fy), kept), "any": c.id in started or kept or plan}
        out.append(row)
    return {"fy": fy, "years": years, "companies": out, "not_started": rest}


# ---- one year ------------------------------------------------------------------------------------------------------------------------------
@router.get("/clients/{cid}/years/{fy}")
def year(cid: int, fy: str, ctx: Ctx = Depends(current_ctx)):
    c, f, y, events = _open(ctx, cid, fy)
    forms, kept = _forms(ctx, c, f, events), _kept(ctx, c.id)
    books = []
    if may := has_permission(ctx, c.id, "statements", "view"):
        books = [{"id": s.id, "status": s.status, "from": s.period_from, "to": s.period_to} for s in ctx.db.scalars(select(FsSet).where(FsSet.client_id == c.id, FsSet.period_to == f.end).order_by(FsSet.status.desc(), FsSet.id.desc()))]
    asks = yr.asked(f.answers, f.full)
    lot = yr.papers(f)
    mine = [m for m in f.meetings if yr.of_year(f, m) or m["type"] == "Board" and f.begin <= m["on"] <= f.end]
    own = base._rules(ctx, c.firm_id).get("paper")
    sitting = {d["who"] for d in f.board(min(yr.report_day(f), f.today))}
    return {
        "name": c.name, "fy": f.fy, "small": c.small_company, "full": f.full, "started": y is not None, "last_agm_day": f.last_agm_day, "begin": f.begin, "end": f.end, "can": {a: any(has_permission(ctx, c.id, m, a) for m in FILE_MODULES) for a in ("prepare", "approve")},
        "years": [du.fy(x) for x in range(du.fy_of(f.today), max(du.FIRST_FY, du.first_fy(f.inc)) - 1, -1)], "answers": f.answers, "questions": [{"key": q.key, "ask": q.ask, "kind": q.kind, "group": q.group, "hint": q.hint, "need": q.need, "options": q.options} for q in asks], "left": [q.key for q in yr.left(f.answers, f.full)],
        "figures": {**{k: f.fig[k] for k in ("cur", "pri")}, "sums": {k: yr.sums(f.fig[k]) for k in ("cur", "pri")}, "source": f.fig["source"], "by": f.fig.get("by"), "at": f.fig.get("at"), "lines": len(f.fig.get("lines") or [])} if f.fig else None, "books": books, "sees_books": may,
        "people": [{"id": i, "name": p["name"]} for i, p in f.people.items()], "directors": sorted(sitting), "sections": [{"key": x["key"], "title": x["title"], "text": x["text"], "changed": x["changed"], "table": x["table"].rows if x["table"] else None} for x in yr.sections(f)],
        "meetings": [_meeting_out(f, m, kept) for m in mine], "checks": yr.year_checks(f), "steps": _steps(f, forms, kept), "papers": [{"key": p.key, "name": p.name, "group": p.group, "later": p.later, "left": pp.blanks(p.make())} for p in lot],
        "forms": forms, "aoc4": yr.aoc4_fields(f), "mgt7": yr.mgt7_fields(f), "kept": [{"key": k, "name": v, "files": kept.get(f"y{f.fy}:{k}", [])} for k, v in KEPT.items()], "format": {"name": own["name"]} if own else None, "filed": any(x["done"] for x in forms.values()),
        "delete": {**stand(ctx, c.id, any(x["done"] for x in forms.values()), any(kept.get(f"y{f.fy}:{k}") for k in KEPT)), "any": _begun(f, y, kept)},
    }


def _begun(f: yr.File, y: RocYear | None, kept: dict[str, list]) -> bool:
    """Something of the year can be deleted: what was typed, a paper, or a meeting not held yet."""
    return y is not None or any(kept.get(f"y{f.fy}:{k}") for k in KEPT) or bool(_planned(f))


def _planned(f: yr.File) -> list[dict]:
    """The year's own meetings that were not held, without the work of others on them."""
    return [m for m in f.meetings if m["id"] and m["fy"] == f.fy and not m["held"] and not any(x.get("work") for x in m["items"])]


@router.delete("/clients/{cid}/years/{fy}")
def drop_year(cid: int, fy: str, background: BackgroundTasks, body: DropIn | None = None, ctx: Ctx = Depends(current_ctx)):
    """Deletes what was made for the annual filing of a year. Meetings that were held stay in the company record."""
    c, f, y, _ = _open(ctx, cid, fy, "prepare", lock=True)
    kept, done = _kept(ctx, c.id), filed(ctx, c.id, fy)
    if not done and not _begun(f, y, kept):
        raise HTTPException(404, "There is nothing to delete for this year")
    why = may_drop(ctx, c.id, done, any(kept.get(f"y{fy}:{k}") for k in KEPT), body)
    meets = [m["id"] for m in _planned(f)]
    ctx.db.execute(delete(RocDone).where(RocDone.client_id == c.id, RocDone.key.in_([f"aoc4:{fy}", f"mgt7:{fy}"])))
    ctx.db.execute(delete(RocMeeting).where(RocMeeting.id.in_(meets or [0])))
    papers = drop_files(ctx, c.id, f"y{fy}:", background)
    base._log(ctx, "year_delete", c, "client", c.id, fy=fy, reason=why or None, done=done, papers=papers, meetings=meets, data={k: v for k, v in (y.data or {}).items() if k != "figures"} if y else None)
    if y is not None:
        ctx.db.delete(y)
    return {"ok": True}


def _change(ctx: Ctx, cid: int, fy: str) -> tuple[Client, yr.File, RocYear, dict]:
    """The year to be changed, started if need be. Once AOC-4 is filed it stays as filed."""
    c, f, y, events = _open(ctx, cid, fy, "prepare", lock=True)
    if filed(ctx, c.id, fy):
        raise HTTPException(409, "A form of this year is marked as filed, so this stays as it is. Only a Super Admin can take the mark away, on the Filing tab.")
    if y is None:
        y = RocYear(firm_id=c.firm_id, client_id=c.id, fy=fy, data={"answers": f.answers})
        ctx.db.add(y)
    return c, f, y, {"answers": {}, "figures": None, "words": {}, **(y.data or {})}


class AnswersIn(BaseModel):
    answers: dict[str, Any] = Field(max_length=80)


@router.put("/clients/{cid}/years/{fy}/answers")
def save_answers(cid: int, fy: str, body: AnswersIn, ctx: Ctx = Depends(current_ctx)):
    """Only what is sent changes."""
    c, f, y, data = _change(ctx, cid, fy)
    new = dict(data["answers"])
    for k, v in body.answers.items():
        if k == "format" and v in ("full", "short"):
            if v == "short" and not c.small_company:
                raise HTTPException(400, "The shorter report is only for small companies")
            new[k] = v
        elif k in yr.BY:
            try:
                new[k] = yr.check_answer(k, v, set(f.people))
            except ValueError as x:
                raise HTTPException(400, str(x)) from x
        else:
            raise HTTPException(400, "This question is not there any more. Open the page again.")
    if new.get("sign1") and new.get("sign1") == new.get("sign2"):
        raise HTTPException(400, "Two different Directors sign the report")
    y.data = {**data, "answers": new}
    base._log(ctx, "year", c, "client", c.id, fy=fy, answers=sorted(k for k in new if new[k] != data["answers"].get(k)))
    return {"ok": True}


@router.put("/clients/{cid}/years/{fy}/figures")
def save_figures(cid: int, fy: str, body: yr.Figures, ctx: Ctx = Depends(current_ctx)):
    c, _, y, data = _change(ctx, cid, fy)
    y.data = {**data, "figures": {**body.model_dump(mode="json"), "source": "typed", "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}
    base._log(ctx, "year", c, "client", c.id, fy=fy, figures="typed")
    return {"ok": True}


class TakeIn(BaseModel):
    set: int


@router.post("/clients/{cid}/years/{fy}/figures/take")
def take_figures(cid: int, fy: str, body: TakeIn, ctx: Ctx = Depends(current_ctx)):
    """Copies the figures out of Financial statements. A later change there is not followed: take them again."""
    c, f, y, data = _change(ctx, cid, fy)
    require(ctx, c.id, "statements", "view")
    s = ctx.db.get(FsSet, body.set)
    if s is None or s.client_id != c.id or s.period_to != f.end:
        raise HTTPException(404, "These financial statements are not there any more")
    r = _presented(s.final_result if s.status == "final" and s.final_result else fss.compute(ctx.db, s)[0], s)
    got = yr.from_statements(r)
    if not any(yr.D(v) for k in ("cur", "pri") for v in got[k].values()):
        raise HTTPException(409, "These financial statements have no figures yet. Bring in the trial balance there first.")
    y.data = {**data, "figures": {**got, "lines": yr.lines_of(r), "parts": yr.parts_of(r), "source": "statements" if s.status == "final" else "draft", "set": s.id, "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}
    base._log(ctx, "year", c, "client", c.id, fy=fy, figures=s.id)
    return {"ok": True}


class WordsIn(BaseModel):
    key: str = Field(max_length=20)
    text: str | None = Field(None, max_length=8000)  # none takes the app's own words back


@router.put("/clients/{cid}/years/{fy}/report")
def save_words(cid: int, fy: str, body: WordsIn, ctx: Ctx = Depends(current_ctx)):
    c, f, y, data = _change(ctx, cid, fy)
    if body.key not in {x["key"] for x in yr.sections(f)}:
        raise HTTPException(404, "This part is not in the report")
    words = {k: v for k, v in data["words"].items() if k != body.key}
    if body.text is not None:
        words[body.key] = body.text.strip()
    y.data = {**data, "words": words}
    base._log(ctx, "year", c, "client", c.id, fy=fy, report=body.key)
    return {"ok": True}


@router.post("/clients/{cid}/years/{fy}/files/{key}")
def keep_paper(cid: int, fy: str, key: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    c, _, _, _ = _open(ctx, cid, fy, "prepare")
    if key not in KEPT:
        raise HTTPException(404, "Not found")
    return base._keep(ctx, c, file, register=f"y{fy}:{key}")


# ---- meetings ---------------------------------------------------------------------------------------------------------------------------------
class NewMeetingIn(BaseModel):
    type: Literal["Board", "AGM", "EGM"]
    on: date
    accounts: bool = False  # of a Board meeting: it approves the accounts of this year
    event: int | None = None  # a meeting of the company record, to get its papers


def _alone(ctx: Ctx, f: yr.File, type_: str, fy: str | None, me: int | None = None) -> None:
    if fy and any(m["type"] == type_ and m["fy"] == fy and (me is None or m["id"] != me) for m in f.meetings):
        raise HTTPException(409, f"The AGM for FY {fy} is already here" if type_ == "AGM" else f"The Board meeting that approves the accounts of FY {fy} is already here")


def _list(f: yr.File, type_: str, on: date) -> list[dict]:
    on = min(on, f.today)
    return [{"who": i, "how": "person", "by": ""} for i in ([d["who"] for d in f.board(on)] if type_ == "Board" else yr.members(f, on))]


@router.post("/clients/{cid}/years/{fy}/meetings")
def add_meeting(cid: int, fy: str, body: NewMeetingIn, ctx: Ctx = Depends(current_ctx)):
    c, f, _, events = _open(ctx, cid, fy, "prepare", lock=True)
    on, type_, event = body.on, body.type, None
    if body.event:
        event = next((m for m in f.meetings if m["event"] == body.event and m["id"] is None), None)
        if event is None:
            raise HTTPException(409, "This meeting already has its papers. Open the page again.")
        on, type_ = event["on"], event["type"]
    if on < f.inc:
        raise HTTPException(400, f"The date is before the incorporation on {rc.dmy(f.inc)}")
    if on > f.today + timedelta(days=400):
        raise HTTPException(400, "The date is too far ahead")
    of = fy if type_ == "AGM" or type_ == "Board" and body.accounts else None
    if of and on <= f.end:
        raise HTTPException(400, f"The accounts are approved after the year ends on {rc.dmy(f.end)}")
    if event is None or type_ == "Board":
        _alone(ctx, f, type_, of)
    start = du.fy_of(on)
    n = sum(m["type"] == "Board" and du.fy_of(m["on"]) == start and m["on"] < on for m in f.meetings) + 1
    data = yr.Meet(no=f"{n:02d}/{du.fy(start)}" if type_ == "Board" else "", place=event["place"] if event else "", present=_list(f, type_, on), items=yr.usual(f, type_, on, bool(of)))
    m = RocMeeting(firm_id=c.firm_id, client_id=c.id, type=type_, on=on, fy=of, data=data.model_dump(mode="json"), event_id=body.event if event else None, created_by=ctx.user.id)
    ctx.db.add(m)
    ctx.db.flush()
    base._log(ctx, "meeting_add", c, "roc_meeting", m.id, type=type_, on=on)
    return {"id": m.id}


def _fy_for(ctx: Ctx, cid: int, on: date) -> str:
    """The year whose page shows a meeting of this day."""
    first = du.first_fy(date.fromisoformat(base._company(ctx, ctx.db.get(Client, cid)).data["incorporated"]))
    return du.fy(max(du.FIRST_FY, first, min(du.fy_of(on), du.fy_of(date.today()))))


def _one(ctx: Ctx, mid: int, action: str = "view") -> tuple[RocMeeting, Client, yr.File, dict]:
    m = ctx.db.get(RocMeeting, mid)
    if m is None:
        raise HTTPException(404, "This meeting is not there any more")
    base._client(ctx, m.client_id, action, lock=action != "view")
    ctx.db.refresh(m)
    c, f, _, _ = _open(ctx, m.client_id, m.fy or _fy_for(ctx, m.client_id, m.on), action)
    return m, c, f, next(x for x in f.meetings if x["id"] == m.id)


@router.get("/meetings/{mid}")
def meeting(mid: int, ctx: Ctx = Depends(current_ctx)):
    m, c, f, x = _one(ctx, mid)
    return {**_meeting_out(f, x, _kept(ctx, c.id), True), "delete": stand(ctx, c.id, _signed(ctx, m), x["held"]), "client": c.id, "name": c.name, "year": f.fy, "can": {a: any(has_permission(ctx, c.id, k, a) for k in FILE_MODULES) for a in ("prepare", "approve")}, "people": [{"id": i, "name": p["name"], "folio": p["folio"]} for i, p in f.people.items()]}


class MeetingIn(BaseModel):
    on: date
    data: dict
    why: str = Field("", max_length=500)  # the reason, once the meeting is held


def _signed(ctx: Ctx, m: RocMeeting) -> bool:
    return _signed_id(ctx, m.client_id, m.id)


def _signed_id(ctx: Ctx, cid: int, mid: int) -> bool:
    return ctx.db.scalar(select(RocFile.id).where(RocFile.client_id == cid, RocFile.register == f"meeting:{mid}").limit(1)) is not None


@router.put("/meetings/{mid}")
def change_meeting(mid: int, body: MeetingIn, ctx: Ctx = Depends(current_ctx)):
    from app.api import roc_edit as ed

    m, c, f, x = _one(ctx, mid, "prepare")
    signed = _signed(ctx, m)
    why = ed.allow(ctx, body.why) if x["held"] or signed else ""
    try:
        d = yr.Meet.model_validate(body.data)
    except ValidationError as e:
        raise HTTPException(400, base._words(e)) from e
    if body.on < f.inc or body.on > f.today + timedelta(days=400):
        raise HTTPException(400, "The date is not right")
    if m.fy and body.on <= f.end:
        raise HTTPException(400, f"The accounts are approved after the year ends on {rc.dmy(f.end)}")
    ids = {i for i in (d.chair, d.notice_by) if i} | {p.who for p in d.present} | {i for y in d.items for i in (y.by, y.second, *y.interested) if i}
    if not ids <= set(f.people):
        raise HTTPException(400, "Choose a person from the list")
    if len({p.who for p in d.present}) != len(d.present):
        raise HTTPException(400, "The same person is there twice")
    if d.end and d.start and d.end < d.start:
        raise HTTPException(400, "The meeting ends before it starts")
    there = _works_in(ctx, f, x)
    asked = [(y.key, y.work) for y in d.items if y.work or y.key in yr.WORKS]
    if len(set(asked)) != len(asked) or not set(asked) <= {(y["key"], y["work"]) for y in x["items"] if y.get("work") in there}:
        raise HTTPException(400, "This is put on the agenda from its own page, such as a share transfer or an appointment")
    for i, (w, decided) in there.items():
        mine = next((y for y in d.items if y.work == i and decides(w.kind, y.key)), None)
        lost = w.kind in LIB and w.data["marks"][next(part_of(y["key"], m.type == "Board") for y in x["items"] if y.get("work") == i and decides(w.kind, y["key"]))]["result"] == "lost" if decided else False
        if decided and (mine is None or (mine.result == "lost") != lost or mine.resolution is not None and not mine.resolution.strip()):
            raise HTTPException(409, f"The decision on {LIB[w.kind].WORD if w.kind in LIB else 'this share transfer'} is recorded, so it stays in the minutes as it is. Undo it on its own page first.")
        if mine is None and w.data.get("pinned"):
            w.data = {k: v for k, v in w.data.items() if k != "pinned"}
    known = yr.BOARD_ITEMS if m.type == "Board" else {**yr.AGM_ITEMS}
    if any(y.key not in known and y.key not in yr.WORKS for y in d.items):
        raise HTTPException(400, "This item is not in the list")
    data = d.model_dump(mode="json")
    if x["held"]:
        now = {**x, **data, "notice_on": d.notice_on}
        _valid(f, now, body.on)
        data["items"] = [yr.told(f, now, y) for y in data["items"]]
        ed.meeting(ctx, c, m, x, body.on, data, why)
        return {"ok": True}
    m.on, m.data = body.on, data
    base._log(ctx, "meeting", c, "roc_meeting", m.id, on=m.on)
    return {"ok": True}


@router.delete("/meetings/{mid}")
def drop_meeting(mid: int, background: BackgroundTasks, body: DropIn | None = None, ctx: Ctx = Depends(current_ctx)):
    """One that was held is taken out of the company record too, where the entry stays to be seen as cancelled. With signed minutes it is done."""
    m, c, f, x = _one(ctx, mid, "prepare")
    signed = _signed(ctx, m)
    why = may_drop(ctx, c.id, signed, x["held"], body)
    works = _works_in(ctx, f, x)
    if any(decided for _, decided in works.values()):
        raise HTTPException(409, "The decision on a share transfer, an appointment or a Director who leaves is recorded for this meeting. Delete that on its own page first.")
    if x["held"]:
        if m.fy and filed(ctx, c.id, m.fy):
            raise HTTPException(409, f"The annual filing of FY {m.fy} is done with this meeting. Delete that first, on its own page.")
        for w, _ in works.values():
            w.data = {k: v for k, v in w.data.items() if k != "pinned"}
        base.cancel(m.event_id, base.ReasonIn(reason=why), ctx)
    papers = drop_files(ctx, c.id, f"meeting:{m.id}", background)
    base._log(ctx, "meeting_delete", c, "roc_meeting", m.id, type=m.type, on=m.on, reason=why or None, done=signed, papers=papers, data=m.data)
    ctx.db.delete(m)
    return {"ok": True}


def _valid(f: yr.File, x: dict, on: date) -> None:
    """Without these it was no valid meeting."""
    if on > f.today:
        raise HTTPException(400, "The day of the meeting is still to come")
    came = [y for y in x["present"] if y["how"] != "absent" and (x["type"] == "Board" or y["how"] != "proxy")]
    need = max(2, -(-len(f.board(on)) // 3)) if x["type"] == "Board" else 2
    if len(came) < need:
        raise HTTPException(400, f"The quorum is {need} and {len(came)} were present. Without it the meeting was not valid.")
    if not (x["chair"] and x["start"] and x["end"]):
        raise HTTPException(400, "Fill in who took the chair, and when the meeting started and ended")
    if x["chair"] not in {y["who"] for y in came}:
        raise HTTPException(400, "The one in the chair is not in the list of those present")


class HeldIn(BaseModel):
    really: bool  # the person says that it was held on this day


@router.post("/meetings/{mid}/held")
def held(mid: int, body: HeldIn, ctx: Ctx = Depends(current_ctx)):
    """Puts the meeting into the company record, so the due dates go by it. The words of the minutes stay from here as they are."""
    m, c, f, x = _one(ctx, mid, "approve")
    if x["held"]:
        raise HTTPException(409, "This meeting is already recorded as held")
    if not body.really:
        raise HTTPException(400, "Confirm that the meeting was held on this day")
    _valid(f, x, m.on)
    if m.type == "AGM" and not m.fy:
        raise HTTPException(400, "The year of the AGM is missing")
    _pin(ctx, c, f, base._events(ctx, c.id), x)
    f.people = base._people(ctx, c.id)
    r = base._company(ctx, c)
    ev = base.EventIn(kind="meeting", on=m.on, data={"type": m.type, "fy": m.fy if m.type == "AGM" else None, "place": x["place"], "note": x["no"]})
    data = base._typed(ctx, c, r, ev)
    full, _, _, pos = base._try(c, base._events(ctx, c.id), "meeting", m.on, data)
    e = RocEvent(firm_id=c.firm_id, client_id=c.id, kind="meeting", on=m.on, data=full, created_by=ctx.user.id, pos=pos, confirmed_by=ctx.user.name, confirmed_at=datetime.now(timezone.utc))
    ctx.db.add(e)
    ctx.db.flush()
    m.event_id, m.data = e.id, {**m.data, "items": [yr.told(f, x, y) for y in x["items"]]}
    base._log(ctx, "meeting_held", c, "roc_meeting", m.id, type=m.type, on=m.on, event=e.id)
    return {"ok": True}


@router.post("/meetings/{mid}/undo")
def undo(mid: int, body: base.ReasonIn, ctx: Ctx = Depends(current_ctx)):
    """It was recorded as held by mistake: the entry in the company record is cancelled with the reason."""
    from app.api import roc_edit as ed

    m, c, f, x = _one(ctx, mid, "approve")
    ed.boss(ctx)
    if not x["held"]:
        raise HTTPException(409, "This meeting is not recorded as held")
    if _signed(ctx, m):
        raise HTTPException(409, "The signed minutes are kept here. Take them away first.")
    done = base._done(ctx, c.id)
    if m.fy and (f"aoc4:{m.fy}" in done or f"mgt7:{m.fy}" in done):
        raise HTTPException(409, "A form of this year is marked as filed with this meeting, so it stays")
    works = _works_in(ctx, f, x)
    if any(decided for _, decided in works.values()):
        raise HTTPException(409, "The decision on a share transfer, an appointment or a Director who leaves is recorded for this meeting. Undo it on its own page first.")
    items = [{**y, **dict.fromkeys(yr.words(f, x, y))} if y.get("work") and all(y.get(k) == v for k, v in yr.words(f, x, y).items()) else y for y in x["items"]]  # the app's words follow the transfer again
    base.cancel(m.event_id, body, ctx)
    m.event_id, m.data = None, {**m.data, "items": items}
    for w, _ in works.values():
        w.data = {k: v for k, v in w.data.items() if k != "pinned"}
    return {"ok": True}


@router.post("/meetings/{mid}/files")
def keep_minutes(mid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    m, c, _, x = _one(ctx, mid, "prepare")
    if not x["held"]:
        raise HTTPException(409, "Record the meeting as held first")
    return base._keep(ctx, c, file, register=f"meeting:{m.id}")


# ---- papers --------------------------------------------------------------------------------------------------------------------------------------
def _own(ctx: Ctx, c: Client) -> bytes | None:
    r = base._rules(ctx, c.firm_id).get("paper")
    return files.load(r["storage_key"]) if r else None


def _make(c: Client, f: yr.File, es: list[pp.E], title: str, kind: str, own: bytes | None, mark: bytes | None) -> bytes:
    if kind == "pdf":
        return pp.pdf(es, title, c.name, mark)
    if own:
        return pp.in_format(own, es, {k: v for k, v in (("company", c.name), ("cin", f.cin), ("address", f.office(f.today))) if v}, mark)
    return pp.word(es, mark)


def _sheet(f: yr.File, form: str) -> tuple[str, bytes]:
    name = "AOC-4" if form == "aoc4" else "MGT-7A" if f.small else "MGT-7"
    return f"{name} {f.fy}", plain_sheet(name, ["Part", "What the form asks", "Value", "From"], [[x["part"], x["label"], x["value"], x["from"]] for x in (yr.aoc4_fields if form == "aoc4" else yr.mgt7_fields)(f)])


@router.get("/clients/{cid}/years/{fy}/papers/{key}.{kind}")
def get_year_paper(cid: int, fy: str, key: str, kind: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    c, f, _, _ = _open(ctx, cid, fy)
    p = next((p for p in yr.papers(f) if p.key == key), None)
    if p is None:
        raise HTTPException(404, "This paper is not in the list any more. Open the page again.")
    base._log(ctx, "paper_download", c, "client", c.id, fy=fy, paper=key)
    return _file(_make(c, f, p.make(), p.name, kind, _own(ctx, c) if p.own else None, logo.of(c)), _named(p, c.name, kind), base.PDF if kind == "pdf" else DOCX)


def _named(p: yr.Paper, who: str, kind: str) -> str:
    return f"{'' if p.group == 'The year' else p.group + ' '}{p.name}{' ' + who if who else ''}.{kind}"


@router.get("/clients/{cid}/years/{fy}/papers.zip")
def get_papers(cid: int, fy: str, ctx: Ctx = Depends(current_ctx)):
    """Every paper of the year in Word and as a PDF, and the sheets for the two forms. Minutes of a meeting still to come are left out."""
    c, f, _, _ = _open(ctx, cid, fy)
    own, mark, out = _own(ctx, c), logo.of(c), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        used: dict[str, int] = {}
        for p in yr.papers(f):
            if p.later:
                continue
            es, group = p.make(), p.group.replace("/", "-")
            n = used[f"{group}/{p.name}"] = used.get(f"{group}/{p.name}", 0) + 1
            for kind in ("docx", "pdf"):
                z.writestr(f"{group}/{p.name}{f' {n}' if n > 1 else ''}.{kind}", _make(c, f, es, p.name, kind, own if p.own else None, mark))
        for form in ("aoc4", "mgt7"):
            name, data = _sheet(f, form)
            z.writestr(f"Filing/{name}.xlsx", data)
    base._log(ctx, "paper_download", c, "client", c.id, fy=fy, paper="all")
    return _file(out.getvalue(), f"Annual filing {fy} {c.name}.zip", "application/zip")


@router.get("/clients/{cid}/years/{fy}/{form}.xlsx")
def get_sheet(cid: int, fy: str, form: Literal["aoc4", "mgt7"], ctx: Ctx = Depends(current_ctx)):
    c, f, _, _ = _open(ctx, cid, fy)
    name, data = _sheet(f, form)
    return _file(data, f"{name} {c.name}.xlsx")


def _extract(f: yr.File, x: dict, items: str, by: int | None, on: date | None) -> list[pp.E]:
    try:
        which = sorted({int(i) for i in items.split(",") if i})
    except ValueError as e:
        raise HTTPException(400, "Choose the resolutions") from e
    if not which or which[0] < 0 or which[-1] >= len(x["items"]):
        raise HTTPException(400, "Choose at least one resolution")
    if any(x["items"][i]["result"] == "lost" or not yr.told(f, x, x["items"][i])["resolution"].strip() for i in which):
        raise HTTPException(400, "Choose only items with a resolution that was passed")
    if not x["held"]:
        raise HTTPException(409, "An extract is given after the meeting is held")
    if by is not None and by not in {d["who"] for d in f.at(on or f.today).sitting()}:
        raise HTTPException(400, "The one who certifies must be a Director or Secretary on that date")
    if on and not x["on"] <= on <= f.today:
        raise HTTPException(400, "The date of the copy must be between the meeting and today")
    return yr.extract(f, x, which, by, on)


@router.get("/meetings/{mid}/extract.{kind}")
def get_extract(mid: int, kind: Literal["pdf", "docx"], items: str = "", by: int | None = None, on: date | None = None, ctx: Ctx = Depends(current_ctx)):
    m, c, f, x = _one(ctx, mid)
    es = _extract(f, x, items, by, on)
    base._log(ctx, "paper_download", c, "roc_meeting", m.id, paper="extract", items=items)
    return _file(_make(c, f, es, "Extract of minutes", kind, _own(ctx, c), logo.of(c)), f"Extract {m.type} {rc.dmy(m.on)} {c.name}.{kind}", base.PDF if kind == "pdf" else DOCX)


@router.get("/meetings/{mid}/papers/{key}.{kind}")
def get_meeting_paper(mid: int, key: str, kind: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    m, c, f, x = _one(ctx, mid)
    p = next((p for p in yr.papers_of(f, x) if p.key == key), None)
    if p is None:
        raise HTTPException(404, "This paper is not in the list any more. Open the page again.")
    base._log(ctx, "paper_download", c, "roc_meeting", m.id, paper=key)
    return _file(_make(c, f, p.make(), p.name, kind, _own(ctx, c) if p.own else None, logo.of(c)), _named(p, c.name, kind), base.PDF if kind == "pdf" else DOCX)


@router.get("/meetings/{mid}/text")
def minutes_text(mid: int, ctx: Ctx = Depends(current_ctx)):
    """The full minutes, to read on the screen."""
    _, _, f, x = _one(ctx, mid)
    return [{"kind": e.kind, "text": e.text, "rows": e.rows, "indent": e.indent, "right": e.right, "align": e.align} for e in yr.minutes(f, x)]


# ---- the firm's own Word format ----------------------------------------------------------------------------------------------------------------------
@router.get("/format")
def get_format(ctx: Ctx = Depends(current_ctx)):
    r = base._rules(ctx, ctx.firm_id).get("paper") if ctx.firm_id else None
    return {"name": r["name"] if r else None, "has": r["has"] if r else [], "can_change": ctx.is_firm_admin}


@router.get("/format/file")
def format_file(ctx: Ctx = Depends(current_ctx)):
    r = base._rules(ctx, ctx.firm_id).get("paper") if ctx.firm_id else None
    if r is None:
        raise HTTPException(404, "There is no format here")
    return files.send(r["name"], r["storage_key"])


@router.put("/format")
def put_format(background: BackgroundTasks, file: UploadFile = File(...), ctx: Ctx = Depends(require_firm_admin)):
    if ctx.firm_id is None:
        raise HTTPException(404, "No firm")
    name, data = files.read_now(file)
    if not name.lower().endswith(".docx"):
        raise HTTPException(400, "Send a Word file (.docx)")
    try:
        has = pp.check_format(data)
        pp.in_format(data, [pp.p("Text"), pp.t([["a", "b"], ["1", "2"]], [8, 8]), pp.sign(["A"], ["B"])], {"company": "A"})
    except tp.Bad as x:
        raise HTTPException(400, str(x)) from x
    was = base._rules(ctx, ctx.firm_id).get("paper")
    base._rule(ctx, "paper", {**files.save(ctx.firm_id, name, data), "name": name, "has": has})
    if was:
        background.add_task(files.remove, [was["storage_key"]])
    return {"ok": True}


@router.delete("/format")
def drop_format(background: BackgroundTasks, ctx: Ctx = Depends(require_firm_admin)):
    was = base._rules(ctx, ctx.firm_id).get("paper") if ctx.firm_id else None
    if was:
        ctx.db.execute(delete(base.RocRule).where(base.RocRule.firm_id == ctx.firm_id, base.RocRule.key == "paper"))
        base.audit(ctx.db, ctx.user, "roc.rule", "roc_rule", "paper", before={"name": was["name"]}, after=None)
        background.add_task(files.remove, [was["storage_key"]])
    return {"ok": True}
