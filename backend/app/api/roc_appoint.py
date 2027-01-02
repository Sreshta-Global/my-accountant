"""ROC > Compliances > Appointment of directors: from the consent to Form DIR-12. Share transfers are in roc_work, annual filing in roc_year."""

import io
import zipfile
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from app.api import roc as base
from app.api import roc_edit as ed
from app.api import roc_year as ry
from app.api.payroll import _file
from app.core import logo
from app.core.deps import FILE_MODULES, Ctx, current_ctx, has_permission
from app.models import Client, RocEvent, RocMeeting, RocWork
from app.payroll.sheets import plain_sheet
from app.roc import paper as pp
from app.roc import record as rc
from app.roc import seats as st
from app.roc import yearly as yr

router = APIRouter(prefix="/api/roc", tags=["roc"])
Part = Literal["board", "general"]


def _open(ctx: Ctx, cid: int, action: str = "view", lock: bool = False) -> tuple[Client, yr.File, list[RocEvent]]:
    base._client(ctx, cid, action)
    c, f, _, events = ry._open(ctx, cid, ry._fy_for(ctx, cid, date.today()), action, lock)
    return c, f, events


def _one(ctx: Ctx, wid: int, action: str = "view", kind: str = "appoint") -> tuple[RocWork, Client, yr.File, ry.Seated]:
    w = ctx.db.get(RocWork, wid)
    if w is None or w.kind != kind:
        raise HTTPException(404, "This is not there any more")
    c, f, events = _open(ctx, w.client_id, action, lock=action != "view")
    ctx.db.refresh(w)
    return w, c, f, ry._seat(ctx, c, f, events, w)


def _kept(ctx: Ctx, cid: int, wid: int, kind: str = "appoint") -> dict[str, list[dict]]:
    kept = ry._kept(ctx, cid)
    return {key: kept.get(f"w{wid}:{key}", []) for key in ry.LIB[kind].KEPT}


def _main(k: ry.Seated) -> dict | None:
    return k.general if k.main == "general" else k.board


def _item(k: ry.Seated, m: dict) -> int | None:
    return next((i for i, y in enumerate(m["items"]) if y.get("work") == k.id and y["key"] in getattr(k, "keys", (k.key,))), None)


@router.get("/appointments")
def appointments(ctx: Ctx = Depends(current_ctx)):
    """Every appointment the person may see, those with something to do first."""
    rows = [r for r in base._all(ctx)[0] if r["type"] == "private_company"]
    works: dict[int, list[RocWork]] = {}
    for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id.in_([r["id"] for r in rows] or [0]), RocWork.kind == "appoint").order_by(RocWork.id.desc())):
        works.setdefault(w.client_id, []).append(w)
    out = []
    for cid, ws in works.items():
        c, f, events = _open(ctx, cid)
        now, kept = len(f.board(f.today)), ry._kept(ctx, cid)
        for w in ws:
            k = ry._seat(ctx, c, f, events, w)
            mine = {y: kept.get(f"w{w.id}:{y}", []) for y in st.KEPT}
            out.append({"delete": ry.stand(ctx, c.id, ry.over(k, mine), ry.recorded(k, mine)), "id": w.id, "client": c.id, "name": c.name, "now": now, "who": k.name if k.x.who else "", "din": k.man.get("din") or "", "how": st.HOW[k.x.how], "start": k.begins, "form": any(not y["done"] for y in k.filed.values()), "members": k.done("board") == "passed" and bool(k.asks) and not k.done("general"), **st.state(k, _kept(ctx, c.id, w.id))})
    out.sort(key=lambda x: (not x["open"], x["by"] or date.max))
    return {"appointments": out, "companies": [{"id": r["id"], "name": r["name"], "can": any(has_permission(ctx, r["id"], m, "prepare") for m in FILE_MODULES)} for r in sorted(rows, key=lambda r: r["name"])]}


@router.post("/clients/{cid}/appointments")
def add(cid: int, ctx: Ctx = Depends(current_ctx)):
    c, f, _ = _open(ctx, cid, "prepare", lock=True)
    first = next((d["who"] for d in f.board(f.today)), None)
    if first is None:
        raise HTTPException(409, "There are no Directors in the company record yet. Record them first.")
    w = RocWork(firm_id=c.firm_id, client_id=c.id, kind="appoint", data={"seat": st.Seat(by=first).model_dump(mode="json")}, created_by=ctx.user.id)
    ctx.db.add(w)
    ctx.db.flush()
    base._log(ctx, "appoint_add", c, "roc_work", w.id)
    return {"id": w.id}


def _meet(ctx: Ctx, f: yr.File, k: ry.Seated, m: dict | None, kept: dict) -> dict | None:
    if m is None:
        return None
    n = _item(k, m)
    return {**ry._meeting_out(f, m, kept), "item": n, "told": {y: v for y, v in yr.told(f, m, m["items"][n]).items() if y in ("title", "note", "minutes", "resolution")} if n is not None else None, "result": m["items"][n]["result"] if n is not None else None, "kind": m["items"][n]["kind"] if n is not None else None,
            "extra": [yr.told(f, m, y)["title"] for y in m["items"] if y.get("work") == k.id and y["key"] not in getattr(k, "keys", (k.key,))], "papers": [{"key": p.key, "name": p.name, "later": p.later, "left": pp.blanks(p.make())} for p in yr.papers_of(f, m)], "ready": bool(m["start"] and m["end"] and m["chair"]), "notice_on": m["notice_on"]}


@router.get("/appointments/{wid}")
def appointment(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    files, kept = _kept(ctx, c.id, w.id), ry._kept(ctx, c.id)
    main = _main(k)
    said = {**(w.data.get("marks") or {})}
    gone = [e.cancel_reason for v in said.values() if v["event"] and (e := ctx.db.get(RocEvent, v["event"])) and e.cancelled_at]
    after = f.at(f.today).sitting() if k.marks else k.before.sitting()
    rows = [{"who": f.who(d["who"]), "post": d["post"], "since": d["from"], "new": d["who"] == k.x.who} for d in after if "director" in d["post"].lower()]
    if not k.marks and k.x.who:
        rows = [r for r in rows if not r["new"]] + [{"who": k.name, "post": st.POST[k.x.how], "since": k.begins, "new": True}]
    can_meet = lambda board: [{"id": y["id"], "on": y["on"], "no": y["no"] or y["type"], "held": y["held"]} for y in reversed(f.meetings) if (y["type"] == "Board") == board and y["id"] and not ry._signed_id(ctx, c.id, y["id"]) and (not y["held"] or board and ctx.is_firm_admin)]
    gone += [v for v in (w.data.get("undone") or {}).values()]
    return {
        "delete": ry.stand(ctx, c.id, ry.over(k, files), ry.recorded(k, files)), "id": w.id, "edited": w.data.get("edited"), "client": c.id, "name": c.name, "small": c.small_company, "title": k.title, "how": st.HOW[k.x.how], "who": k.name, "seat": k.x.model_dump(mode="json"), "can": {a: any(has_permission(ctx, c.id, y, a) for y in FILE_MODULES) for a in ("prepare", "approve")}, "new": k.new, "main": k.main, "asks": k.asks,
        "marks": {p: v["result"] for p, v in k.marks.items()}, "since": k.begins, "locked": bool(k.marks or main and main["held"]), "cancelled": gone[-1] if gone else None, "state": st.state(k, files), "steps": st.steps(k, files), "checks": st.checks(k), "directors_after": rows,
        "papers": [{"key": p.key, "name": p.name, "group": p.group, "later": p.later, "left": [] if p.later else pp.blanks(p.make())} for p in st.papers(k)], "board": _meet(ctx, f, k, k.board, kept), "general": _meet(ctx, f, k, k.general, kept),
        "words": {"board": st.words(k, k.board or {"type": "Board", "on": f.today}, "appoint" if k.main == "board" else "appoint_call"), "general": st.words(k, k.general or {"type": "EGM", "on": f.today}, "appoint") if k.asks else None}, "meetings": {"board": can_meet(True), "general": can_meet(False)},
        "forms": [{"part": p, "title": "Form DIR-12" if len(st.parts(k)) == 1 else "First form, for the Additional Director" if p == "board" else "Second form, for the change to Director", "rows": st.fields(k, p), "ready": k.done(p) == "passed", **(k.filed.get(p) or {"key": None, "by": None, "done": None})} for p in st.parts(k)],
        "people": list(f.people.values()), "directors": [d["who"] for d in f.board(f.today)], "kinds": st.HOW, "kept": [{"key": y, "name": n, "files": files[y]} for y, n in st.KEPT.items() if k.new or y not in ("dir2", "dir8", "mbp1")],
    }


@router.put("/appointments/{wid}")
def change(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    why = body.pop("edit_reason", None)

    def apply() -> None:
        _change(ctx, w, c, f, k, body)

    if ed.locked(k):
        return ed.rework(ctx, w, why, apply)
    apply()
    return {"ok": True}


def _change(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: ry.Seated, body: dict) -> None:
    try:
        d = st.Seat.model_validate(body)
    except ValidationError as e:
        raise HTTPException(400, base._words(e)) from e
    if not {i for i in (d.who, d.by, d.place_of) if i} <= set(f.people):
        raise HTTPException(400, "Choose a person from the list")
    if d.who and f.people[d.who]["kind"] == "body":
        raise HTTPException(400, "Only a person can be a Director, not a company or a firm")
    if d.who and d.who == d.place_of:
        raise HTTPException(400, "The same person can't be both")
    for day, name in ((d.dir2_on, "Form DIR-2"), (d.dir8_on, "Form DIR-8"), (d.mbp_on, "Form MBP-1"), (d.named_on, "the letter")):
        if day and day > f.today:
            raise HTTPException(400, f"The date of {name} is in the future. Type it after it is signed.")
    if any(y.since and y.until and y.until < y.since for y in d.firms):
        raise HTTPException(400, "A company or firm ends before it starts. Check the dates.")
    was = k.main
    w.data = {**w.data, "seat": d.model_dump(mode="json")}
    k.x = d
    if was != k.main or not k.asks and k.general:
        if k.board and k.board["held"] or k.general and k.general["held"]:
            raise HTTPException(409, "A meeting for this is recorded as held, so the kind can't be changed like this. Undo that on the page of the meeting first.")
        _take_off(ctx, k, "board")
        _take_off(ctx, k, "general")
    base._log(ctx, "appoint", c, "roc_work", w.id)


@router.delete("/appointments/{wid}")
def drop(wid: int, background: BackgroundTasks, body: ry.DropIn | None = None, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    return ry.drop_work(ctx, w, c, f, k, _kept(ctx, c.id, w.id), body, background)


@router.post("/appointments/{wid}/files/{key}")
def keep(wid: int, key: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    w, c, _, _ = _one(ctx, wid, "prepare")
    if key not in st.KEPT:
        raise HTTPException(404, "Not found")
    return base._keep(ctx, c, file, register=f"w{w.id}:{key}")


# ---- its meetings ------------------------------------------------------------------------------------------------------------------------------
class MeetingIn(BaseModel):
    meeting: int | None = None  # one that is here already
    on: date | None = None  # or a new one: a Board meeting, or an EGM


def _take_off(ctx: Ctx, k: ry.Seated, part: str) -> None:
    if old := getattr(k, part):
        m = ctx.db.get(RocMeeting, old["id"])
        m.data = {**m.data, "items": [y for y in m.data["items"] if y.get("work") != k.id]}


def _call(ctx: Ctx, k: ry.Seated, mid: int) -> None:
    """The Board calls the members' meeting: on its agenda, while that meeting is not held yet. Resolutions of one meeting are called together."""
    mates = {y.get("work") for y in ctx.db.get(RocMeeting, mid).data["items"] if y["key"] == "pass"}
    if k.board and any(y["key"] == "pass_call" and y.get("work") in mates for y in k.board["items"]):
        return
    if not k.board or k.board["held"] or any(y.get("work") == k.id and y["key"] == f"{k.key}_call" for y in k.board["items"]):
        return
    m = ctx.db.get(RocMeeting, k.board["id"])
    m.data = {**m.data, "items": [*m.data["items"], yr.Item(key=f"{k.key}_call", work=k.id).model_dump(mode="json")]}


@router.post("/appointments/{wid}/{part}/meeting")
def put_on_agenda(wid: int, part: Part, body: MeetingIn, ctx: Ctx = Depends(current_ctx)):
    return on_agenda(ctx, *_one(ctx, wid, "prepare"), part, body)


def on_agenda(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: ry.Seated, part: str, body: MeetingIn) -> dict:
    lib = ry.LIB[w.kind]
    if k.done(part) or (now := getattr(k, part)) and now["held"]:
        raise HTTPException(409, "The meeting for this is recorded as held. Undo that on its page first.")
    if part == "general" and not k.asks:
        raise HTTPException(400, "This kind doesn't need the members")
    if part == "general" and k.main == "board" and k.done("board") != "passed" and not k.board:
        raise HTTPException(400, "Choose the Board meeting first")
    if (body.meeting is None) == (body.on is None):
        raise HTTPException(400, "Choose a meeting, or type the date of a new one")
    if body.meeting:
        x = next((y for y in f.meetings if y["id"] == body.meeting and (y["type"] == "Board") == (part != "general")), None)
        if x is None:
            raise HTTPException(404, "This meeting is not there any more")
        if ry._signed_id(ctx, c.id, x["id"]) or x["held"] and part == "general":
            raise HTTPException(409, "The minutes of this meeting are final, so nothing can be added")
        if x["held"]:
            ed.boss(ctx)
        on, mid = x["on"], x["id"]
    else:
        on, x = body.on, None
    if part == "general" and k.board and on < k.board["on"]:
        raise HTTPException(400, f"The Board meeting is on {rc.dmy(k.board['on'])}. The members' meeting comes after it.")
    if part == "board" and k.general and on > k.general["on"]:
        raise HTTPException(400, f"The members' meeting is on {rc.dmy(k.general['on'])}. The Board meeting comes before it.")
    if part == k.main and (why := lib.bad(k, on)):
        raise HTTPException(400, why)
    if x is None:
        mid = ry.add_meeting(c.id, ry._fy_for(ctx, c.id, on), ry.NewMeetingIn(type="EGM" if part == "general" else "Board", on=on), ctx)["id"]
    _take_off(ctx, k, part)
    m = ctx.db.get(RocMeeting, mid)
    if part == "general" and x is None:  # a new EGM has only an empty item
        m.data = {**m.data, "items": []}
    m.data = {**m.data, "items": [*m.data["items"], *(y.model_dump(mode="json") for y in lib.agenda(k, part))]}
    ctx.db.flush()
    if x and x["held"]:  # its minutes are not signed yet: the words are kept as for the other items
        _, _, f, now = ry._one(ctx, mid, "prepare")
        ry._pin(ctx, c, f, base._events(ctx, c.id), {**now, "items": [y for y in now["items"] if y.get("work") == w.id]})
        m.data = {**m.data, "items": [yr.told(f, now, y) for y in m.data["items"]]}
    if part == "general":
        _call(ctx, k, mid)
    base._log(ctx, f"{w.kind}_meeting", c, "roc_work", w.id, part=part, meeting=mid)
    return {"meeting": mid}


@router.delete("/appointments/{wid}/{part}/meeting")
def take_off_agenda(wid: int, part: Part, ctx: Ctx = Depends(current_ctx)):
    return off_agenda(ctx, *_one(ctx, wid, "prepare"), part)


def off_agenda(ctx: Ctx, w: RocWork, c: Client, _: yr.File, k: ry.Seated, part: str) -> dict:
    now = getattr(k, part)
    if k.done(part):
        raise HTTPException(409, "The decision is recorded. Undo it first.")
    if now is None:
        raise HTTPException(409, "It is not on the agenda of a meeting")
    if ry._signed_id(ctx, c.id, now["id"]):
        raise HTTPException(409, "The signed minutes of this meeting are kept, so it stays there")
    if now["held"]:
        ed.boss(ctx)
    _take_off(ctx, k, part)
    if part == "general" and k.board and not k.board["held"] and k.main == "board":
        m = ctx.db.get(RocMeeting, k.board["id"])
        m.data = {**m.data, "items": [y for y in m.data["items"] if not (y.get("work") == k.id and y["key"] == f"{k.key}_call")]}
    base._log(ctx, f"{w.kind}_meeting", c, "roc_work", w.id, part=part, meeting=None)
    return {"ok": True}


class DecideIn(BaseModel):
    really: bool  # the person says that the meeting decided this on its day
    passed: bool = True


def settle_meeting(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: ry.Seated, part: str, body: DecideIn) -> None:
    """The result goes into the minutes, and the meeting is recorded as held if it was not."""
    now = getattr(k, part)
    if k.done(part):
        raise HTTPException(409, "The decision is already recorded")
    if now is None or (n := _item(k, now)) is None:
        raise HTTPException(400, "Put it on the agenda of a meeting first")
    if not body.really:
        raise HTTPException(400, "Confirm that the meeting decided this")
    if part == "general" and k.main == "board" and k.done("board") != "passed":
        raise HTTPException(409, "Record the decision of the Board first")
    if now["on"] > f.today:
        raise HTTPException(400, "The day of the meeting is still to come")
    lost = now["items"][n]["result"] == "lost"
    if body.passed == lost:
        if ry._signed_id(ctx, c.id, now["id"]):
            raise HTTPException(409, f"The signed minutes say that it was {'not ' if lost else ''}passed")
        m = ctx.db.get(RocMeeting, now["id"])
        m.data = {**m.data, "items": [{**y, "result": "unanimous" if body.passed else "lost"} if i == n else y for i, y in enumerate(m.data["items"]) if body.passed or i == n or not (y.get("work") == w.id) or y["key"] in ("place_value", "place_money")]}
        ctx.db.flush()
        if body.passed and now["held"]:
            _, _, f, x = ry._one(ctx, now["id"], "approve")
            ry._pin(ctx, c, f, base._events(ctx, c.id), x)
    if not now["held"]:
        ry.held(now["id"], ry.HeldIn(really=True), ctx)
        ctx.db.flush()


@router.post("/appointments/{wid}/{part}/decide")
def decide(wid: int, part: Part, body: DecideIn, ctx: Ctx = Depends(current_ctx)):
    """The meeting decided. An appointment is entered in the register of Directors; a meeting not yet recorded as held is recorded too."""
    w, c, f, k = _one(ctx, wid, "approve")
    settle_meeting(ctx, w, c, f, k, part, body)
    w, c, f, k = _one(ctx, wid, "approve")
    _decided(ctx, w, c, f, k, part, body.passed)
    return {"ok": True}


def _decided(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: ry.Seated, part: str, passed: bool) -> None:
    now, made = getattr(k, part), []
    if passed and (part == k.main or k.x.how == "additional"):
        on = k.begins if part == k.main else now["on"]
        if on > f.today:
            raise HTTPException(400, f"The appointment is from {rc.dmy(on)}. Record it on that day or later.")
        sits = next((d["post"] for d in f.at(on).sitting() if d["who"] == k.x.who), None)
        if part == "general" and k.main == "board" and sits != "Additional Director":
            raise HTTPException(409, f"{k.name} is not an Additional Director on {rc.dmy(on)} in the company record")
        if not k.new and (sits is None or "director" not in sits.lower()):
            raise HTTPException(409, f"{k.name} is not a Director on {rc.dmy(on)}. Record the appointment as Director first.")
        made.append(_enter(ctx, c, "director_in", on, {"who": k.x.who, "post": "Director" if part == "general" else st.POST[k.x.how], "approved_on": now["on"] if part == "board" else None}))
        if k.new and part == k.main:
            known = {(y["director"], y["firm"].lower()) for y in f.at(f.today).interests}
            made += [_enter(ctx, c, "interest", on, {"director": k.x.who, "firm": y.name, "nature": y.what, "holding": y.holding}) for y in k.x.firms if not y.until and (k.x.who, y.name.lower()) not in known]
    w.data = {**w.data, "marks": {**{p: v for p, v in (w.data.get("marks") or {}).items() if p in k.marks}, part: {"result": "passed" if passed else "lost", "event": made[0] if made else None, "more": made[1:], "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}, "undone": {p: v for p, v in (w.data.get("undone") or {}).items() if p != part}}
    base._log(ctx, "appoint_decided", c, "roc_work", w.id, part=part, passed=passed, on=now["on"], events=made)


def _again(ctx: Ctx, w: RocWork, was: dict) -> None:
    for part in ("board", "general"):
        if v := was["marks"].get(part):
            _decided(ctx, *_one(ctx, w.id, "approve"), part, v["result"] == "passed")
            ctx.db.flush()


ed.AGAIN["appoint"] = _again


def _enter(ctx: Ctx, c: Client, kind: str, on: date, data: dict) -> int:
    r, events = base._company(ctx, c), base._events(ctx, c.id)
    full, _, _, pos = base._try(c, events, kind, on, base._typed(ctx, c, r, base.EventIn(kind=kind, on=on, data=data)))
    e = RocEvent(firm_id=c.firm_id, client_id=c.id, kind=kind, on=on, data=full, created_by=ctx.user.id, pos=pos, confirmed_by=ctx.user.name, confirmed_at=datetime.now(timezone.utc))
    ctx.db.add(e)
    ctx.db.flush()
    return e.id


@router.post("/appointments/{wid}/{part}/undo")
def undo(wid: int, part: Part, body: base.ReasonIn, ctx: Ctx = Depends(current_ctx)):
    """Recorded by mistake. The entries are cancelled and stay to be seen, with the reason. The meeting stays as held."""
    w, c, _, k = _one(ctx, wid, "approve")
    ed.boss(ctx)
    if not k.done(part):
        raise HTTPException(409, "No decision is recorded")
    if part == "board" and k.done("general"):
        raise HTTPException(409, "The decision of the members is recorded too. Undo that first.")
    if (k.filed.get(part) or {}).get("done"):
        raise HTTPException(409, "Form DIR-12 is marked as filed. Take that mark away first.")
    mark = k.marks[part]
    for i in [*reversed(mark["more"]), *([mark["event"]] if mark["event"] else [])]:
        if (e := ctx.db.get(RocEvent, i)) and e.cancelled_at is None:
            base.cancel(i, body, ctx)
    w.data = {**w.data, "marks": {p: v for p, v in w.data["marks"].items() if p != part}, "undone": {**(w.data.get("undone") or {}), part: " ".join(body.reason.split())}}
    base._log(ctx, "appoint_undo", c, "roc_work", w.id, part=part, reason=body.reason)
    return {"ok": True}


# ---- papers ----------------------------------------------------------------------------------------------------------------------------------------
def _sheet(k: ry.Seated) -> bytes:
    return plain_sheet("DIR-12", ["Form", "What the form asks", "Value"], [[str(i), *row] for i, p in enumerate(st.parts(k), 1) for row in st.fields(k, p)])


@router.get("/appointments/{wid}/papers/{key}.{kind}")
def paper(wid: int, key: str, kind: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    p = next((p for p in st.papers(k) if p.key == key and not p.later), None)
    if p is None:
        raise HTTPException(404, "This paper is not in the list any more. Open the page again.")
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper=key)
    return _file(ry._make(c, f, p.make(), p.name, kind, ry._own(ctx, c) if p.own else None, logo.of(c)), f"{p.name} {c.name}.{kind}", base.PDF if kind == "pdf" else ry.DOCX)


@router.get("/appointments/{wid}/dir12.xlsx")
def sheet(wid: int, ctx: Ctx = Depends(current_ctx)):
    _, c, _, k = _one(ctx, wid)
    return _file(_sheet(k), f"DIR-12 {c.name}.xlsx")


@router.get("/appointments/{wid}/papers.zip")
def all_papers(wid: int, ctx: Ctx = Depends(current_ctx)):
    """Every paper that can be made now, in Word and as a PDF, with those of the meetings."""
    w, c, f, k = _one(ctx, wid)
    own, mark, out = ry._own(ctx, c), logo.of(c), io.BytesIO()
    lot = [p for p in st.papers(k) if not p.later]
    for m in (k.board, k.general):
        if m:
            there = [p for p in yr.papers_of(f, m) if not p.later]
            lot += there
            n = _item(k, m)
            if m["held"] and n is not None and m["items"][n]["result"] != "lost":
                lot.append(yr.Paper("extract", "Extract of the resolution", there[0].group, lambda m=m, n=n: yr.extract(f, m, [n], k.x.by, f.today)))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in lot:
            es = p.make()
            for kind in ("docx", "pdf"):
                z.writestr(f"{p.group}/{p.name}.{kind}", ry._make(c, f, es, p.name, kind, own if p.own else None, mark))
        if k.done(k.main) == "passed":
            z.writestr("After the appointment/DIR-12.xlsx", _sheet(k))
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper="all")
    return _file(out.getvalue(), f"Appointment of a Director {c.name}.zip", "application/zip")
