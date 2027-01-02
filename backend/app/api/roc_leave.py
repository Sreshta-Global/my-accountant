"""ROC > Compliances > Retirement of directors: a Director leaves, from the letter to Form DIR-12. Its meetings work as those of an appointment (roc_appoint)."""

import io
import zipfile
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from app.api import roc as base
from app.api import roc_appoint as ap
from app.api import roc_edit as ed
from app.api import roc_year as ry
from app.api.payroll import _file
from app.core import logo
from app.core.deps import FILE_MODULES, Ctx, current_ctx, has_permission
from app.models import Client, RocEvent, RocMeeting, RocWork
from app.payroll.sheets import plain_sheet
from app.roc import leaving as lv
from app.roc import paper as pp
from app.roc import record as rc
from app.roc import yearly as yr

router = APIRouter(prefix="/api/roc", tags=["roc"])


def _one(ctx: Ctx, wid: int, action: str = "view") -> tuple[RocWork, Client, yr.File, lv.Case]:
    return ap._one(ctx, wid, action, "leave")


def _kept(ctx: Ctx, cid: int, wid: int) -> dict[str, list[dict]]:
    return ap._kept(ctx, cid, wid, "leave")


@router.get("/leavings")
def leavings(ctx: Ctx = Depends(current_ctx)):
    """Every Director who leaves or left, in the companies the person may see; those with something to do first."""
    rows = [r for r in base._all(ctx)[0] if r["type"] == "private_company"]
    works: dict[int, list[RocWork]] = {}
    for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id.in_([r["id"] for r in rows] or [0]), RocWork.kind == "leave").order_by(RocWork.id.desc())):
        works.setdefault(w.client_id, []).append(w)
    out = []
    for cid, ws in works.items():
        c, f, events = ap._open(ctx, cid)
        kept = ry._kept(ctx, cid)
        for w in ws:
            k = ry._seat(ctx, c, f, events, w)
            mine = {y: kept.get(f"w{w.id}:{y}", []) for y in lv.KEPT}
            out.append({"delete": ry.stand(ctx, c.id, ry.over(k, mine), ry.recorded(k, mine)), "id": w.id, "client": c.id, "name": c.name, "now": len(f.board(f.today)), "after": len(k.left) if k.x.who else None, "who": k.name if k.x.who else "", "din": k.man.get("din") or "", "how": lv.HOW[k.x.how], "last": k.begins, "entered": bool(k.done("entry")), "form": any(not y["done"] for y in k.filed.values()), **lv.state(k, mine)})
    out.sort(key=lambda x: (not x["open"], x["by"] or date.max))
    return {"leavings": out, "companies": [{"id": r["id"], "name": r["name"], "can": any(has_permission(ctx, r["id"], m, "prepare") for m in FILE_MODULES)} for r in sorted(rows, key=lambda r: r["name"])]}


@router.post("/clients/{cid}/leavings")
def add(cid: int, ctx: Ctx = Depends(current_ctx)):
    c, f, _ = ap._open(ctx, cid, "prepare", lock=True)
    if not f.board(f.today):
        raise HTTPException(409, "There are no Directors in the company record yet. Record them first.")
    w = RocWork(firm_id=c.firm_id, client_id=c.id, kind="leave", data={"seat": lv.Leave().model_dump(mode="json")}, created_by=ctx.user.id)
    ctx.db.add(w)
    ctx.db.flush()
    base._log(ctx, "leave_add", c, "roc_work", w.id)
    return {"id": w.id}


@router.get("/leavings/{wid}")
def leaving(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    files, kept, main, x = _kept(ctx, c.id, w.id), ry._kept(ctx, c.id), ap._main(k), k.x
    gone = [e.cancel_reason for v in (w.data.get("marks") or {}).values() if v["event"] and (e := ctx.db.get(RocEvent, v["event"])) and e.cancelled_at] + list((w.data.get("undone") or {}).values())
    rows = [{"who": f.who(d["who"]), "post": d["post"], "since": d["from"], "leaves": d["who"] == x.who} for d in k.before.sitting() if "director" in d["post"].lower()]
    can_meet = lambda board: [{"id": y["id"], "on": y["on"], "no": y["no"] or y["type"], "held": y["held"]} for y in reversed(f.meetings) if (y["type"] == "Board") == board and y["id"] and not ry._signed_id(ctx, c.id, y["id"]) and (not y["held"] or board and ctx.is_firm_admin) and (board or x.how != "rotation" or y["type"] == "AGM")]  # noqa: E731
    form = lambda part, title, mark: {"part": part, "title": title, "rows": lv.fields(k, part), "ready": bool(k.done("entry")), "need": lv._proof(k) if part == "entry" else ["Letter of resignation", "Proof that it was sent", "Receipt by the Company, if it was given"], **mark}  # noqa: E731
    return {
        "delete": ry.stand(ctx, c.id, ry.over(k, files), ry.recorded(k, files)), "edited": w.data.get("edited"), "id": w.id, "client": c.id, "name": c.name, "small": c.small_company, "title": k.title, "how": lv.HOW[x.how], "who": k.name, "seat": x.model_dump(mode="json"), "can": {a: any(has_permission(ctx, c.id, y, a) for y in FILE_MODULES) for a in ("prepare", "approve")}, "main": k.main, "asks": k.asks, "free": k.free,
        "marks": {p: v["result"] for p, v in k.marks.items()}, "last": k.begins, "locked": bool(k.marks or main and main["held"]), "cancelled": gone[-1] if gone and not k.done("entry") else None, "state": lv.state(k, files), "steps": lv.steps(k, files), "checks": lv.checks(k), "directors": rows, "few": bool(x.who) and x.how != "post" and len(k.left) < 2, "lacks": lv.lacks(k),
        "papers": [{"key": p.key, "name": p.name, "group": p.group, "later": p.later, "left": [] if p.later else pp.blanks(p.make())} for p in lv.papers(k)], "board": ap._meet(ctx, f, k, k.board, kept), "general": ap._meet(ctx, f, k, k.general, kept),
        "words": {"board": lv.words(k, k.board or {"type": "Board", "on": f.today}, "leave" if k.main == "board" else "leave_call"), "general": lv.words(k, k.general or {"type": "AGM" if x.how == "rotation" else "EGM", "on": f.today}, "leave") if k.asks else None}, "meetings": {"board": can_meet(True), "general": can_meet(False)},
        "forms": [form("entry", "Form DIR-12, by the Company", k.filed.get("entry") or {"key": None, "by": None, "done": None}), *([form("dir11", "Form DIR-11, by the Director", {"key": None, "by": lv.dir11_by(k), "done": None})] if x.how == "resign" else [])],
        "people": list(f.people.values()), "sitting": [d["who"] for d in f.board(f.today)], "holders": list(yr.members(f, f.today)), "voters": [{"id": y["who"], "name": f.who(y["who"]), "shares": yr.members(f, k.general["on"]).get(y["who"], 0)} for y in k.general["present"] if y["how"] != "absent"] if k.general and k.general["on"] <= f.today else [], "kinds": lv.HOW, "grounds": lv.GROUNDS, "settle": [{"key": y, "name": n, "done": y in k.settled, "open": y in lv.open_ends(k)} for y, n in lv.SETTLE.items()],
        "report": lv.report(k), "kept": [{"key": y, "name": n, "files": files[y]} for y, n in lv.KEPT.items() if x.how == "removal" or y not in ("notice", "reply") if x.how in ("resign", "post", "nominee") or y not in ("letter", "receipt")],
    }


@router.put("/leavings/{wid}")
def change(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    why = body.pop("edit_reason", None)

    def apply() -> None:
        _change(ctx, w, c, f, k, body)

    if ed.locked(k):
        return ed.rework(ctx, w, why, apply)
    apply()
    return {"ok": True}


def _change(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: lv.Case, body: dict) -> None:
    try:
        d = lv.Leave.model_validate(body)
    except ValidationError as e:
        raise HTTPException(400, base._words(e)) from e
    if not {i for i in (d.who, d.by, d.member) if i} <= set(f.people):
        raise HTTPException(400, "Choose a person from the list")
    if d.who and d.who != k.x.who and d.who not in {x["who"] for x in f.board(f.today)}:
        raise HTTPException(400, "Choose one of the Directors")
    for day, name in ((d.letter_on, "the letter"), (d.received_on, "its receipt"), (d.copy_on, "the copy")):
        if day and day > f.today:
            raise HTTPException(400, f"The date of {name} is in the future. Type it after that day.")
    if d.how in ("death", "absent", "disqualified") and d.ends and d.ends > f.today:
        raise HTTPException(400, "This date is in the future")
    was = k.main
    w.data = {**w.data, "seat": d.model_dump(mode="json")}
    k.x = d
    if was != k.main:
        if k.board and k.board["held"] or k.general and k.general["held"]:
            raise HTTPException(409, "A meeting for this is recorded as held, so the kind can't be changed like this. Undo that on the page of the meeting first.")
        ap._take_off(ctx, k, "board")
        ap._take_off(ctx, k, "general")
    elif k.board and not k.board["held"]:  # ending the signing at the bank comes and goes with the answers
        m, want = ctx.db.get(RocMeeting, k.board["id"]), {y.key: y for y in lv.agenda(k, "board")}
        items = [y for y in m.data["items"] if y.get("work") != w.id or y["key"] in want]
        have = {y["key"] for y in items if y.get("work") == w.id}
        m.data = {**m.data, "items": [*items, *(y.model_dump(mode="json") for n, y in want.items() if n not in have and n in lv.ASIDE)]}
    base._log(ctx, "leave", c, "roc_work", w.id)


class SettleIn(BaseModel):
    done: list[Literal["bank", "portals", "guarantee", "loan", "handover"]] = Field(max_length=5)


@router.put("/leavings/{wid}/settle")
def settle(wid: int, body: SettleIn, ctx: Ctx = Depends(current_ctx)):
    """What is settled with the Director. This goes on after the office ended."""
    w, c, _, k = _one(ctx, wid, "prepare")
    if ry.over(k, _kept(ctx, c.id, w.id)) and not set(k.settled) <= set(body.done):
        base._super(ctx)
    w.data = {**w.data, "settled": sorted(set(body.done))}
    base._log(ctx, "leave_settle", c, "roc_work", w.id, done=w.data["settled"])
    return {"ok": True}


@router.delete("/leavings/{wid}")
def drop(wid: int, background: BackgroundTasks, body: ry.DropIn | None = None, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    return ry.drop_work(ctx, w, c, f, k, _kept(ctx, c.id, w.id), body, background)


@router.post("/leavings/{wid}/files/{key}")
def keep(wid: int, key: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    w, c, _, _ = _one(ctx, wid, "prepare")
    if key not in lv.KEPT:
        raise HTTPException(404, "Not found")
    return base._keep(ctx, c, file, register=f"w{w.id}:{key}")


# ---- its meetings, and the register ------------------------------------------------------------------------------------------------------------
@router.post("/leavings/{wid}/{part}/meeting")
def put_on_agenda(wid: int, part: ap.Part, body: ap.MeetingIn, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    if part == "general" and k.x.how == "rotation" and (not body.meeting or not any(y["id"] == body.meeting and y["type"] == "AGM" for y in f.meetings)):
        raise HTTPException(400, "Directors retire by turn at the AGM. Make the AGM in the annual filing first, and choose it here.")
    return ap.on_agenda(ctx, w, c, f, k, part, body)


@router.delete("/leavings/{wid}/{part}/meeting")
def take_off_agenda(wid: int, part: ap.Part, ctx: Ctx = Depends(current_ctx)):
    return ap.off_agenda(ctx, *_one(ctx, wid, "prepare"), part)


class DecideIn(ap.DecideIn):
    heard: bool = False  # the Director was given the chance to be heard
    against: list[int] = Field(default=[], max_length=500)  # members present who voted against the removal


def _mark(w: RocWork, ctx: Ctx, part: str, **more) -> None:
    w.data = {**w.data, "marks": {**(w.data.get("marks") or {}), part: {"event": None, "more": [], "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat(), **more}}, "undone": {p: v for p, v in (w.data.get("undone") or {}).items() if p != part}}


def _enter(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: lv.Case, approved: date | None) -> None:
    """The last day goes into the register of Directors, or the change of post."""
    if miss := lv.lacks(k):
        raise HTTPException(400, f"Still to type: {yr.joined(miss)}")
    on = k.begins
    if on > f.today:
        raise HTTPException(400, f"The last day is {rc.dmy(on)}. Record it on that day or later.")
    if not any(d["who"] == k.x.who and "director" in d["post"].lower() for d in f.at(on).sitting()):
        raise HTTPException(409, f"{k.name} is not a Director on {rc.dmy(on)} in the company record")
    if k.x.how == "post":
        e = ap._enter(ctx, c, "director_in", on, {"who": k.x.who, "post": "Director", "approved_on": approved})
    else:
        e = ap._enter(ctx, c, "director_out", on, {"who": k.x.who, "reason": lv.WHY[k.x.how], "told_on": k.x.received_on if k.x.how == "resign" else None})
    _mark(w, ctx, "entry", result="passed", event=e)


@router.post("/leavings/{wid}/{part}/decide")
def decide(wid: int, part: ap.Part, body: DecideIn, ctx: Ctx = Depends(current_ctx)):
    """The Board noted it, or the members decided. Where the office has ended by then, the last day is entered too."""
    w, c, f, k = _one(ctx, wid, "approve")
    now, x = getattr(k, part), k.x
    if x.how == "removal" and part == "general" and body.really and now and now["on"] <= f.today and not k.done(part):
        if not body.heard:
            raise HTTPException(400, "Confirm that the Director was given the chance to be heard. Without it the removal is not valid.")
        own = yr.members(f, now["on"])
        came = [y["who"] for y in now["present"] if y["how"] != "absent"]
        if not set(body.against) <= set(came):
            raise HTTPException(400, "Choose those who voted against from the members present")
        no = sum(own.get(i, 0) for i in body.against)
        yes = sum(own.get(i, 0) for i in came) - no
        if body.passed and yes <= no:
            raise HTTPException(400, f"Shares for: {rc.inr(yes)}. Shares against: {rc.inr(no)}. An ordinary resolution needs more for than against.")
        if (n := ap._item(k, now)) is not None and not ry._signed_id(ctx, c.id, now["id"]):
            m = ctx.db.get(RocMeeting, now["id"])
            told = f"Votes for: {len(came) - len(body.against)} members, {rc.inr(yes)} shares. Votes against: {len(body.against)}, {rc.inr(no)} shares."
            m.data = {**m.data, "items": [{**y, "result": ("majority" if no else "unanimous") if body.passed else "lost", "dissent": told if no or not body.passed else ""} if i == n else y for i, y in enumerate(m.data["items"])]}
            ctx.db.flush()
            w, c, f, k = _one(ctx, wid, "approve")
    ap.settle_meeting(ctx, w, c, f, k, part, body)
    w, c, f, k = _one(ctx, wid, "approve")
    now = getattr(k, part)
    _mark(w, ctx, part, result="passed" if body.passed else "lost")
    if body.passed and not k.done("entry") and (not k.free or k.begins and k.begins <= f.today):
        _enter(ctx, w, c, f, k, now["on"])
    base._log(ctx, "leave_decided", c, "roc_work", w.id, part=part, passed=body.passed, on=now["on"])
    return {"ok": True}


@router.post("/leavings/{wid}/enter")
def enter(wid: int, body: ry.HeldIn, ctx: Ctx = Depends(current_ctx)):
    """The office ended by law or by the letter: the last day is entered without waiting for the Board."""
    w, c, f, k = _one(ctx, wid, "approve")
    if k.done("entry"):
        raise HTTPException(409, "It is already in the register")
    if not k.free:
        raise HTTPException(409, "Record the decision of the meeting first")
    if not body.really:
        raise HTTPException(400, "Confirm that the office ended on this day")
    if why := lv.bad(k, max(f.today, k.begins or f.today)):
        raise HTTPException(400, why)
    _enter(ctx, w, c, f, k, None)
    base._log(ctx, "leave_entered", c, "roc_work", w.id, on=k.begins)
    return {"ok": True}


def _again(ctx: Ctx, w: RocWork, was: dict) -> None:
    told = {p: {**v, "event": None, "more": []} for p, v in was["marks"].items() if p != "entry"}
    w.data = {**w.data, "marks": told}
    ctx.db.flush()
    if "entry" not in was["marks"]:
        return
    w, c, f, k = _one(ctx, w.id, "approve")
    if k.free and (bad := lv.bad(k, max(f.today, k.begins or f.today))):
        raise HTTPException(400, bad)
    _enter(ctx, w, c, f, k, (getattr(k, k.main) or {}).get("on") if k.main in told else None)


ed.AGAIN["leave"] = _again


@router.post("/leavings/{wid}/{part}/undo")
def undo(wid: int, part: Literal["board", "general", "entry"], body: base.ReasonIn, ctx: Ctx = Depends(current_ctx)):
    """Recorded by mistake. The entry is cancelled and stays to be seen, with the reason. The meeting stays as held."""
    w, c, _, k = _one(ctx, wid, "approve")
    ed.boss(ctx)
    if not k.done(part):
        raise HTTPException(409, "Nothing is recorded here")
    if part == "entry" and not k.free:
        raise HTTPException(409, "Undo the decision of the meeting. The entry goes with it.")
    parts = [part] if k.free else [part, *(["entry"] if k.done("entry") else [])]
    if "entry" in parts:
        if (k.filed.get("entry") or {}).get("done"):
            raise HTTPException(409, "Form DIR-12 is marked as filed. Take that mark away first.")
        base.cancel(k.marks["entry"]["event"], body, ctx)
    why = " ".join(body.reason.split())
    w.data = {**w.data, "marks": {p: v for p, v in w.data["marks"].items() if p not in parts}, "undone": {**(w.data.get("undone") or {}), **dict.fromkeys(parts, why)}}
    base._log(ctx, "leave_undo", c, "roc_work", w.id, part=part, reason=body.reason)
    return {"ok": True}


# ---- papers ----------------------------------------------------------------------------------------------------------------------------------------
def _sheet(k: lv.Case) -> bytes:
    return plain_sheet("DIR-12", ["Form", "What the form asks", "Value"], [["DIR-12", *y] for y in lv.fields(k)] + ([["DIR-11", *y] for y in lv.fields(k, "dir11")] if k.x.how == "resign" else []))


@router.get("/leavings/{wid}/papers/{key}.{kind}")
def paper(wid: int, key: str, kind: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    p = next((p for p in lv.papers(k) if p.key == key and not p.later), None)
    if p is None:
        raise HTTPException(404, "This paper is not in the list any more. Open the page again.")
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper=key)
    return _file(ry._make(c, f, p.make(), p.name, kind, ry._own(ctx, c) if p.own else None, logo.of(c)), f"{p.name} {c.name}.{kind}", base.PDF if kind == "pdf" else ry.DOCX)


@router.get("/leavings/{wid}/dir12.xlsx")
def sheet(wid: int, ctx: Ctx = Depends(current_ctx)):
    _, c, _, k = _one(ctx, wid)
    return _file(_sheet(k), f"DIR-12 {c.name}.xlsx")


@router.get("/leavings/{wid}/papers.zip")
def all_papers(wid: int, ctx: Ctx = Depends(current_ctx)):
    """Every paper that can be made now, in Word and as a PDF, with those of the meetings."""
    w, c, f, k = _one(ctx, wid)
    own, mark, out = ry._own(ctx, c), logo.of(c), io.BytesIO()
    lot = [p for p in lv.papers(k) if not p.later]
    for m in (k.board, k.general):
        if m:
            there = [p for p in yr.papers_of(f, m) if not p.later]
            lot += there
            which = [i for i, y in enumerate(m["items"]) if y.get("work") == w.id and y["result"] != "lost"]
            if m["held"] and which:
                lot.append(yr.Paper("extract", "Extract of the resolution", there[0].group, lambda m=m, which=which: yr.extract(f, m, which, k.x.by if k.x.by in {d["who"] for d in f.at(f.today).sitting()} else None, f.today)))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in lot:
            es = p.make()
            for kind in ("docx", "pdf"):
                z.writestr(f"{p.group}/{p.name}.{kind}", ry._make(c, f, es, p.name, kind, own if p.own else None, mark))
        if k.done("entry"):
            z.writestr("After the office ends/DIR-12.xlsx", _sheet(k))
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper="all")
    return _file(out.getvalue(), f"A Director leaves {c.name}.zip", "application/zip")
