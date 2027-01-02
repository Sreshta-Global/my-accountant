"""ROC > Compliances > Forfeiture of shares: the call, the money, the notice, the forfeiture, and what becomes of the shares. Its meetings work as those of an appointment (roc_appoint)."""

import io
import zipfile
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from app.api import roc as base
from app.api import roc_appoint as ap
from app.api import roc_edit as ed
from app.api import roc_place as pl
from app.api import roc_year as ry
from app.api.payroll import _file
from app.core import logo
from app.core.deps import FILE_MODULES, Ctx, current_ctx, has_permission
from app.models import Client, RocEvent, RocMeeting, RocWork
from app.roc import calling as cl
from app.roc import paper as pp
from app.roc import record as rc
from app.roc import yearly as yr

router = APIRouter(prefix="/api/roc", tags=["roc"])
Part = Literal["board", "warn", "take", "after"]


def _one(ctx: Ctx, wid: int, action: str = "view") -> tuple[RocWork, Client, yr.File, cl.Case]:
    return ap._one(ctx, wid, action, "call")


def _kept(ctx: Ctx, cid: int, wid: int) -> dict[str, list[dict]]:
    return ap._kept(ctx, cid, wid, "call")


@router.get("/calls")
def calls(ctx: Ctx = Depends(current_ctx)):
    """Every call and forfeiture the person may see, those with something to do first."""
    rows = [r for r in base._all(ctx)[0] if r["type"] == "private_company"]
    works: dict[int, list[RocWork]] = {}
    for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id.in_([r["id"] for r in rows] or [0]), RocWork.kind == "call").order_by(RocWork.id.desc())):
        works.setdefault(w.client_id, []).append(w)
    out = []
    for cid, ws in works.items():
        c, f, events = ap._open(ctx, cid)
        kept = ry._kept(ctx, cid)
        for w in ws:
            k = ry._seat(ctx, c, f, events, w)
            mine = {y: kept.get(f"w{w.id}:{y}", []) for y in cl.KEPT}
            owe = [f.who(i) for i in k.owing()] if k.lines else []
            left = k.total - sum((min(k.came(i), y["due"]) for i, y in k.lines.items()), rc.D(0))
            free = k.done("take") == "passed" and k.done("after") != "passed"
            out.append({"delete": ry.stand(ctx, c.id, ry.over(k, mine), ry.recorded(k, mine)), "id": w.id, "client": c.id, "name": c.name, "what": f"{rc.inr(k.number)} {k.share}" if k.number else "", "how": {"call": k.x.name, "made": k.x.name, "fixed": "due on a fixed day"}[k.x.why], "each": k.x.each, "left": left, "owing": owe[:3], "more": max(0, len(owe) - 3),
                        "late": bool(owe and k.x.pay_by and k.x.pay_by < f.today and not k.done("take") and (k.x.why != "call" or k.done("board") == "passed")), "decide": bool(k.done("warn") == "passed" and not k.done("take") and k.until and k.until < f.today and owe), "free": free, **{("overdue" if n == "late" else n): v for n, v in cl.state(k, mine).items()}})
    out.sort(key=lambda x: (not x["open"], x["by"] or date.max))
    return {"calls": out, "companies": [{"id": r["id"], "name": r["name"], "can": any(has_permission(ctx, r["id"], m, "prepare") for m in FILE_MODULES)} for r in sorted(rows, key=lambda r: r["name"])]}


@router.post("/clients/{cid}/calls")
def add(cid: int, ctx: Ctx = Depends(current_ctx)):
    c, f, _ = ap._open(ctx, cid, "prepare", lock=True)
    s, board = f.at(f.today), [d["who"] for d in f.board(f.today)]
    if not s.lots or not board:
        raise HTTPException(409, "There are no shareholders or no Directors in the company record yet. Record them first.")
    part = next((y for y in s.lots if y.paid < rc.D(str(s.classes[y.cls]["face"]))), None)
    had = ctx.db.scalars(select(RocWork).where(RocWork.client_id == c.id, RocWork.kind == "call")).all()
    made = sum(((w.data.get("marks") or {}).get("board") or {}).get("result") == "passed" for w in had)
    x = cl.Call(cls=part.cls if part else next(iter(s.classes), ""), now=part.paid if part else None, by=board[0], name=["first call", "second call", "third call"][made] if made < 3 else "final call")
    w = RocWork(firm_id=c.firm_id, client_id=c.id, kind="call", data={"call": x.model_dump(mode="json")}, created_by=ctx.user.id)
    ctx.db.add(w)
    ctx.db.flush()
    base._log(ctx, "call_add", c, "roc_work", w.id)
    return {"id": w.id}


def _fixed(k: cl.Case) -> bool:
    """What is typed of the call itself is passed."""
    m = getattr(k, k.main)
    return bool(k.marks or m and m["held"])


def _past(k: cl.Case, part: str) -> bool:
    m = getattr(k, part)
    return bool(k.done(part) or m and m["held"])


@router.get("/calls/{wid}")
def call(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    files, kept, x, now = _kept(ctx, c.id, w.id), ry._kept(ctx, c.id), k.x, f.at(f.today)
    ids = [i for v in (w.data.get("marks") or {}).values() for i in (v["event"], *(v.get("more") or [])) if i]
    gone = [e.cancel_reason for i in ids if (e := ctx.db.get(RocEvent, i)) and e.cancelled_at] + list((w.data.get("undone") or {}).values())
    used = {m["id"] for p in cl.PARTS if (m := getattr(k, p))}
    meets = [{"id": y["id"], "on": y["on"], "no": y["no"] or y["type"], "held": y["held"]} for y in reversed(f.meetings) if y["type"] == "Board" and y["id"] and y["id"] not in used and not ry._signed_id(ctx, c.id, y["id"]) and (not y["held"] or ctx.is_firm_admin)]
    when = {"board": None, "warn": x.pay_by, "take": k.until, "after": k.take["on"] if k.take else None}
    told = lambda p: cl.words(k, getattr(k, p) or {"type": "Board", "on": f.today}, cl.ITEM[p])  # noqa: E731
    rows = []
    for i, y in k.lines.items():
        rows.append({"who": i, "name": f.who(i), "folio": (f.people.get(i) or {}).get("folio") or "", "shares": y["shares"], "nos": rc.said(y["nos"]), "due": y["due"], "before": (x.now or 0) * y["shares"], "came": k.came(i), "full": k.full(i), "interest": k.interest(i, k.paid_on(i) or f.today), "entered": i in k.entered, "taken": i in k.taken, "email": (f.people.get(i) or {}).get("email") or ""})
    lost = {y["who"]: y["shares"] for y in k.lost}
    was = {i: now.held(i, x.cls) + (lost.get(i, 0) if k.taken else 0) for i in {*(y.who for y in now.lots if y.cls == x.cls), *(lost if k.taken else ())}} if k.done("after") != "passed" else {}
    after = {i: n - lost.get(i, 0) for i, n in was.items()}
    whole = sum(after.values())
    paid = [{"cls": n, "face": v["face"], "paid": p, "shares": sum(y.b - y.a + 1 for y in now.lots if y.cls == n and y.paid == p), "who": sorted({y.who for y in now.lots if y.cls == n and y.paid == p})} for n, v in now.classes.items() for p in sorted({y.paid for y in now.lots if y.cls == n}) if p < rc.D(str(v["face"]))]
    return {
        "delete": ry.stand(ctx, c.id, ry.over(k, files), ry.recorded(k, files)), "edited": w.data.get("edited"), "id": w.id, "client": c.id, "name": c.name, "small": c.small_company, "title": k.title, "what": f"{rc.inr(k.number)} {k.share}" if k.number else "", "number": k.number, "total": k.total, "face": k.face,
        "call": x.model_dump(mode="json"), "main": k.main, "last": k.last, "until": k.until, "more": k.more, "letters": [y.model_dump(mode="json") for y in k.letters], "notices": [y.model_dump(mode="json") for y in k.notices], "money": [y.model_dump(mode="json") for y in k.money], "fates": [y.model_dump(mode="json") for y in k.fates],
        "can": {a: any(has_permission(ctx, c.id, y, a) for y in FILE_MODULES) for a in ("prepare", "approve")}, "marks": {p: v["result"] for p, v in k.marks.items()}, "locked": ed.locked(k), "fixed": _fixed(k), "past": {p: _past(k, p) for p in cl.PARTS}, "cancelled": gone[-1] if gone else None, "state": cl.state(k, files), "steps": cl.steps(k, files), "checks": cl.checks(k),
        "papers": [{"key": p.key, "name": p.name, "group": p.group, "later": p.later, "left": [] if p.later else pp.blanks(p.make())} for p in cl.papers(k)], "lines": rows, "owing": k.owing(), "enter": k.to_enter, "lost": [{**y, "nos": rc.said(y["nos"])} for y in k.lost], "went": [{**y, "nos": rc.said(rc.spans(y["nos"])), "name": f.who(y["to"])} for y in k.went],
        "holders": [{"who": f.who(i), "before": n, "after": after[i], "part": f"{after[i] * 100 / whole:.2f}%" if whole else "", "gone": i in lost} for i, n in sorted(was.items(), key=lambda y: f.who(y[0]))] if lost else [], "interest": {str(i): k.interest(i, k.until or f.today) for i in k.owing()}, "floors": {str(y.who): cl.floor(k, y) for y in k.fates},
        **{p: ap._meet(ctx, f, k, getattr(k, p), kept) for p in cl.PARTS}, "words": {p: told(p) for p in cl.PARTS}, "meetings": {p: [y for y in meets if when[p] is None or y["on"] >= when[p]] for p in cl.PARTS},
        "certs": [{"no": n, "name": next((f.who(y["to"]) for y in k.went if y["cert"] == n), ""), "shares": next((y["shares"] for y in k.went if y["cert"] == n), 0), **{z: v[z] for z in ("key", "by", "done")}} for n, v in k.filed.items()], "certificates": [{"no": y["cert"], "cls": x.cls, "who": f.who(y["to"]), "shares": y["shares"], "nos": rc.said(rc.spans(y["nos"]))} for y in k.went if y["cert"] and k.done("after") == "passed"],
        "articles": [{"key": n, "what": v[1], "usual": v[0]} for n, v in cl.ARTICLES.items()], "part_paid": paid, "people": list(f.people.values()), "directors": [d["who"] for d in f.board(f.today)], "kept": [{"key": y, "name": n, "files": files[y]} for y, n in cl.KEPT.items() if y != "call" or x.why != "call"],
    }


@router.put("/calls/{wid}")
def change(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    d = pl._read(cl.Call, {n: v for n, v in body.items() if n != "edit_reason"})

    def apply() -> None:
        now = f.at(f.today)
        if not {*d.only, *([d.by] if d.by else [])} <= set(f.people):
            raise HTTPException(400, "Choose a person from the list")
        if d.cls and d.cls not in now.classes:
            raise HTTPException(400, "Choose the class of shares from the authorised capital")
        if d.cls and d.now is not None and d.each and d.now + d.each > rc.D(str(now.classes[d.cls]["face"])):
            raise HTTPException(400, f"More than the face value of {yr.rs(now.classes[d.cls]['face'])} would be paid on each share")
        if d.why == "made" and d.made_on and (d.made_on > f.today or d.pay_by and d.pay_by < d.made_on):
            raise HTTPException(400, "The day of the call is in the future, or after the last day to pay. Check the dates.")
        if d.why == "fixed" and d.pay_by and d.pay_by > f.today:
            raise HTTPException(400, "The day the money was due is in the future")
        w.data = {**w.data, "call": d.model_dump(mode="json")}
        ctx.db.flush()
        after = _one(ctx, wid)[3]
        if {y.who for y in [*k.money, *k.notices, *k.letters]} - set(after.lines):
            raise HTTPException(409, "A member who got a letter or a notice, or who paid, can't be taken out")
        if over := [f.who(i) for i, y in after.lines.items() if after.came(i) > y["due"]]:
            raise HTTPException(409, f"{yr.joined(over)} paid more than is asked now. Correct the money received first.")
        base._log(ctx, "call", c, "roc_work", w.id)

    return pl._edit(ctx, w, k, body, apply, _fixed(k))


# ---- letters, money, the notice ------------------------------------------------------------------------------------------------------------------
def _went(k: cl.Case, f: yr.File, rows: list[cl.Went], first: date, ask: str) -> None:
    if not {y.who for y in rows} <= set(k.lines) or len({y.who for y in rows}) != len(rows):
        raise HTTPException(400, "Choose the members of this call, each one once")
    for y in rows:
        if y.on > f.today or y.got and y.got > f.today:
            raise HTTPException(400, "The date is in the future. Record it after it has happened.")
        if y.on < first:
            raise HTTPException(400, f"{ask} on {rc.dmy(first)}. Nothing can go before that.")
        if y.got and y.got < y.on:
            raise HTTPException(400, f"It can't reach {f.who(y.who)} before it was sent")


@router.put("/calls/{wid}/letters")
def letters(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    """Which call letter went when, and how."""
    w, c, f, k = _one(ctx, wid, "prepare")
    rows = pl._read(list[cl.Went], body.get("rows"))

    def apply() -> None:
        if k.x.why != "call" or k.done("board") != "passed":
            raise HTTPException(409, "Call letters go after the Board has made the call")
        _went(k, f, rows, k.board["on"], "The Board made the call")
        w.data = {**w.data, "letters": [y.model_dump(mode="json") for y in rows]}
        base._log(ctx, "call_letters", c, "roc_work", w.id, sent=len(rows))

    return pl._edit(ctx, w, k, body, apply, _past(k, "warn"))


@router.put("/calls/{wid}/money")
def money(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    rows = pl._read(list[cl.Receipt], body.get("rows"))
    old, new = [y.model_dump(mode="json") for y in k.money], [y.model_dump(mode="json") for y in rows]
    other = [y for y in old if y not in new] + [y for y in new if y not in old]
    # a row that the register, or a decision of the Board, stands on is passed
    stand = any(y["who"] in k.entered or any(_past(k, p) and date.fromisoformat(y["on"]) <= getattr(k, p)["on"] for p in ("warn", "take", "after") if getattr(k, p)) for y in other)

    def apply() -> None:
        if k.x.why == "call" and k.done("board") != "passed":
            raise HTTPException(409, "The Board has not made the call yet")
        first = k.board["on"] if k.x.why == "call" else k.x.made_on
        for y in rows:
            if y.who not in k.lines:
                raise HTTPException(400, "Choose the members of this call")
            if y.on > f.today:
                raise HTTPException(400, "The date is in the future")
            if first and y.on < first:
                raise HTTPException(400, f"The call was made on {rc.dmy(first)}. Money can't come before that.")
        for i in {y.who for y in rows}:
            if sum(y.amount for y in rows if y.who == i) > k.lines[i]["due"]:
                raise HTTPException(400, f"{f.who(i)} has to pay {yr.rs(k.lines[i]['due'])}. Type interest in its own column.")
        w.data = {**w.data, "money": new}
        ctx.db.flush()
        after = _one(ctx, wid)[3]
        if short := [f.who(i) for i in k.entered if not after.full(i)]:
            raise HTTPException(409, f"The payment of {yr.joined(short)} is in the register. Take that entry away first.")
        base._log(ctx, "call_money", c, "roc_work", w.id, rows=len(rows), total=sum(y.amount for y in rows))

    return pl._edit(ctx, w, k, body, apply, stand)


class SureIn(BaseModel):
    really: bool


@router.post("/calls/{wid}/paid")
def enter_paid(wid: int, body: SureIn, ctx: Ctx = Depends(current_ctx)):
    """Those who paid the whole call: the register of members then shows the new amount paid on each share."""
    w, c, f, k = _one(ctx, wid, "approve")
    if not body.really:
        raise HTTPException(400, "Confirm that the money is in the bank account")
    if not k.to_enter:
        raise HTTPException(409, "There is no full payment left to enter")
    if miss := cl.lacks(k):
        raise HTTPException(400, f"Still to type: {yr.joined(miss)}")
    _pay(ctx, w, c, k, k.to_enter)
    return {"ok": True}


def _pay(ctx: Ctx, w: RocWork, c: Client, k: cl.Case, who: list[int]) -> None:
    made = {**{str(i): e for i, e in k.entered.items()}}
    for i in sorted(who, key=lambda i: k.paid_on(i)):
        made[str(i)] = ap._enter(ctx, c, "call_paid", k.paid_on(i), cl.paid_entry(k, i))
    ids = list(made.values())
    w.data = {**w.data, "marks": {**{p: v for p, v in (w.data.get("marks") or {}).items() if p in k.marks}, "paid": {"result": "passed", "event": ids[0], "more": ids[1:], "who": made, "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}, "undone": {p: v for p, v in (w.data.get("undone") or {}).items() if p != "paid"}}
    base._log(ctx, "call_paid", c, "roc_work", w.id, who=who, events=ids)


class LastIn(BaseModel):
    last: date | None = None
    edit_reason: str | None = None


@router.put("/calls/{wid}/last")
def last_day(wid: int, body: LastIn, ctx: Ctx = Depends(current_ctx)):
    """The last day to pay that the notice gives."""
    w, c, f, k = _one(ctx, wid, "prepare")

    def apply() -> None:
        if body.last and k.x.pay_by and body.last <= k.x.pay_by:
            raise HTTPException(400, f"The money was due on {rc.dmy(k.x.pay_by)}. The notice gives a later day.")
        w.data = {**w.data, "last": body.last.isoformat() if body.last else None}
        ctx.db.flush()
        after = _one(ctx, wid)[3]
        if body.last and after.warn and (why := cl.bad(after, after.warn["on"], "warn")):
            raise HTTPException(400, why)
        base._log(ctx, "call_last", c, "roc_work", w.id, last=body.last)

    return pl._edit(ctx, w, k, body.model_dump(), apply, _past(k, "warn"))


@router.put("/calls/{wid}/notices")
def notices(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    """When the notice went, and when it got there."""
    w, c, f, k = _one(ctx, wid, "prepare")
    rows = pl._read(list[cl.Went], body.get("rows"))

    def apply() -> None:
        if k.done("warn") != "passed":
            raise HTTPException(409, "The notice goes after the Board has approved it")
        _went(k, f, rows, k.warn["on"], "The Board approved the notice")
        w.data = {**w.data, "notices": [y.model_dump(mode="json") for y in rows]}
        ctx.db.flush()
        after = _one(ctx, wid)[3]
        if after.take and after.done("take") and (why := cl.bad(after, after.take["on"], "take")):
            raise HTTPException(400, why)
        base._log(ctx, "call_notices", c, "roc_work", w.id, sent=len(rows))

    return pl._edit(ctx, w, k, body, apply, _past(k, "take"))


@router.put("/calls/{wid}/fates")
def fates(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    """What is done with the forfeited shares of each former holder."""
    w, c, f, k = _one(ctx, wid, "prepare")
    rows = pl._read(list[cl.Fate], body.get("rows"))

    def apply() -> None:
        if not k.taken:
            raise HTTPException(409, "The Board has not forfeited the shares yet")
        if not {y.who for y in rows} <= k.taken or len({y.who for y in rows}) != len(rows):
            raise HTTPException(400, "Choose the forfeited shares, each of them once")
        for y in rows:
            if y.to and y.to not in f.people:
                raise HTTPException(400, "Choose a person from the list")
            if y.what == "reissue":
                if y.to == y.who:
                    raise HTTPException(400, f"To give the shares back to {f.who(y.who)}, choose that the forfeiture is cancelled")
                if y.paid is not None and y.paid > k.face:
                    raise HTTPException(400, f"Not more than the face value of {yr.rs(k.face)} can be counted as paid")
                if y.price is not None and (low := cl.floor(k, y)) is not None and y.price < low:
                    raise HTTPException(400, f"The lowest price is {yr.rs(low)}. With the {yr.rs(k.x.now)} paid before, each share then has the {yr.rs(y.paid)} that is counted as paid")
                if y.on and not k.take["on"] <= y.on <= f.today:
                    raise HTTPException(400, "The price can't come before the forfeiture, or in the future")
        keep = [y if y.what == "reissue" else cl.Fate(who=y.who, what=y.what) for y in rows]
        if _past(k, "after") and not any(y.what != "keep" for y in keep):
            raise HTTPException(409, "The Board decided on these shares. Undo that first.")
        w.data = {**w.data, "fates": [y.model_dump(mode="json") for y in keep]}
        ctx.db.flush()
        if k.after and not k.done("after") and not any(y.what != "keep" for y in keep):
            ap._take_off(ctx, k, "after")
        base._log(ctx, "call_fates", c, "roc_work", w.id, rows=[y.what for y in keep])

    return pl._edit(ctx, w, k, body, apply, _past(k, "after"))


@router.delete("/calls/{wid}")
def drop(wid: int, background: BackgroundTasks, body: ry.DropIn | None = None, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    return ry.drop_work(ctx, w, c, f, k, _kept(ctx, c.id, w.id), body, background)


@router.post("/calls/{wid}/files/{key}")
def keep(wid: int, key: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    w, c, _, _ = _one(ctx, wid, "prepare")
    if key not in cl.KEPT:
        raise HTTPException(404, "Not found")
    return base._keep(ctx, c, file, register=f"w{w.id}:{key}")


# ---- its meetings ------------------------------------------------------------------------------------------------------------------------------
def _ready(k: cl.Case, part: str) -> None:
    need = {"warn": ("board", "The Board makes the call first") if k.x.why == "call" else None, "take": ("warn", "The Board approves the notice first"), "after": ("take", "The Board forfeits the shares first")}.get(part)
    if part == "board" and k.x.why != "call":
        raise HTTPException(409, "The money was asked before, so the Board makes no call here")
    if need and k.done(need[0]) != "passed":
        raise HTTPException(409, need[1])


@router.post("/calls/{wid}/{part}/meeting")
def put_on_agenda(wid: int, part: Part, body: ap.MeetingIn, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    _ready(k, part)
    if any((m := getattr(k, p)) and m["id"] == body.meeting for p in cl.PARTS if p != part and body.meeting):
        raise HTTPException(400, "Another step of this work is on the agenda of this meeting. Choose a later one.")
    on = next((m["on"] for m in f.meetings if m["id"] == body.meeting), None) if body.meeting else body.on
    if on and part != "board" and (why := cl.bad(k, on, part)):
        raise HTTPException(400, why)
    return ap.on_agenda(ctx, w, c, f, k, part, body)


@router.delete("/calls/{wid}/{part}/meeting")
def take_off_agenda(wid: int, part: Part, ctx: Ctx = Depends(current_ctx)):
    return ap.off_agenda(ctx, *_one(ctx, wid, "prepare"), part)


@router.post("/calls/{wid}/{part}/decide")
def decide(wid: int, part: Part, body: ap.DecideIn, ctx: Ctx = Depends(current_ctx)):
    """The Board decided. A forfeiture, a re-issue and a forfeiture cancelled go into the register of members."""
    w, c, f, k = _one(ctx, wid, "approve")
    _ready(k, part)
    m = getattr(k, part)
    if body.passed and m:
        if miss := cl.lacks(k, part):
            raise HTTPException(400, f"Still to type: {yr.joined(miss)}")
        if why := cl.bad(k, m["on"], part):
            raise HTTPException(409, why)
    ap.settle_meeting(ctx, w, c, f, k, part, body)
    _decided(ctx, *_one(ctx, wid, "approve"), part, body.passed)
    return {"ok": True}


def _decided(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: cl.Case, part: str, passed: bool) -> None:
    now, made = getattr(k, part), []
    if passed:
        if why := cl.bad(k, now["on"], part):
            raise HTTPException(409, why)
        if part == "take":
            made = [ap._enter(ctx, c, "reduce", now["on"], cl.take_entry(k, i)) for i in k.owing(now["on"])]
        if part == "after":
            cert = {y["who"]: y["cert"] for y in k.went}
            base._folios(ctx, c, [y["to"] for y in k.went])
            for y in k.moving:
                kind, data = cl.after_entry(k, y, cert.get(y.who, ""))
                made.append(ap._enter(ctx, c, kind, now["on"], data))
    w.data = {**w.data, "marks": {**{p: v for p, v in (w.data.get("marks") or {}).items() if p in k.marks}, part: {"result": "passed" if passed else "lost", "event": made[0] if made else None, "more": made[1:], "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}, "undone": {p: v for p, v in (w.data.get("undone") or {}).items() if p != part}}
    base._log(ctx, "call_decided", c, "roc_work", w.id, part=part, passed=passed, on=now["on"], events=made)


def _again(ctx: Ctx, w: RocWork, was: dict) -> None:
    for part in ("board", "paid", "warn", "take", "after"):
        if not (v := was["marks"].get(part)):
            continue
        now = _one(ctx, w.id, "approve")
        if part == "paid":
            who = [int(i) for i in v["who"]]
            if short := [now[2].who(i) for i in who if not now[3].full(i)]:
                raise HTTPException(409, f"After this change {yr.joined(short)} has not paid in full, and the register says so. Change the money first.")
            _pay(ctx, w, now[1], now[3], who)
        else:
            _decided(ctx, *now, part, v["result"] == "passed")
        ctx.db.flush()


ed.AGAIN["call"] = _again


class TimeIn(BaseModel):
    really: bool
    until: date


@router.post("/calls/{wid}/time")
def more_time(wid: int, body: TimeIn, ctx: Ctx = Depends(current_ctx)):
    """The Board gave more time instead of forfeiting. The meeting keeps that resolution, and the forfeiture waits for another one."""
    w, c, f, k = _one(ctx, wid, "approve")
    if k.done("take") or not k.take:
        raise HTTPException(409, "Put the forfeiture on the agenda of a meeting first, and record there that more time is given")
    m = k.take
    if not body.really:
        raise HTTPException(400, "Confirm that the meeting decided this")
    if m["on"] > f.today:
        raise HTTPException(400, "The day of the meeting is still to come")
    if ry._signed_id(ctx, c.id, m["id"]):
        raise HTTPException(409, "The signed minutes of this meeting are kept, so they stay as they are")
    if body.until <= m["on"]:
        raise HTTPException(400, f"The new last day comes after the meeting of {rc.dmy(m['on'])}")
    row = ctx.db.get(RocMeeting, m["id"])
    says = cl.time_words(k, body.until)
    row.data = {**row.data, "items": [{**y, **says, "key": "own", "work": None, "result": "unanimous"} if y.get("work") == w.id else y for y in row.data["items"]]}
    w.data = {**w.data, "more": [*k.more, {"on": m["on"].isoformat(), "until": body.until.isoformat(), "meeting": m["id"]}]}
    ctx.db.flush()
    if not m["held"]:
        ry.held(m["id"], ry.HeldIn(really=True), ctx)
    base._log(ctx, "call_time", c, "roc_work", w.id, on=m["on"], until=body.until)
    return {"ok": True}


@router.delete("/calls/{wid}/time")
def less_time(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, _, k = _one(ctx, wid, "approve")
    ed.boss(ctx)
    if not k.more or k.done("take"):
        raise HTTPException(409, "No time given later is recorded, or the shares are forfeited since")
    w.data = {**w.data, "more": k.more[:-1]}
    base._log(ctx, "call_time_undo", c, "roc_work", w.id)
    return {"ok": True}


@router.post("/calls/{wid}/{part}/undo")
def undo(wid: int, part: Literal["board", "paid", "warn", "take", "after"], body: base.ReasonIn, ctx: Ctx = Depends(current_ctx)):
    """Recorded by mistake. The entries are cancelled and stay to be seen, with the reason. The meeting stays as held."""
    w, c, _, k = _one(ctx, wid, "approve")
    ed.boss(ctx)
    if not k.done(part):
        raise HTTPException(409, "No decision is recorded")
    later = {"board": ("paid", "warn", "take", "after"), "paid": (), "warn": ("take", "after"), "take": ("after",), "after": ()}[part]
    if any(k.done(p) for p in later):
        raise HTTPException(409, "A later decision or payment is recorded too. Undo that first.")
    if part == "board" and (k.letters or k.money) or part == "warn" and k.notices or part == "take" and any(y.on >= k.take["on"] for y in k.money if y.who in k.taken):
        raise HTTPException(409, "Letters or money that came after it are typed. Take them out first.")
    if any(y["done"] for y in k.filed.values()):
        raise HTTPException(409, "The new certificate is marked as given. Take that mark away first.")
    v = k.marks[part]
    for i in (*reversed(v.get("more") or []), v["event"]):
        if i:
            base.cancel(i, body, ctx)
    w.data = {**w.data, "marks": {p: z for p, z in w.data["marks"].items() if p != part}, "undone": {**(w.data.get("undone") or {}), part: " ".join(body.reason.split())}}
    if part == "take":
        w.data = {n: z for n, z in w.data.items() if n != "fates"}
    base._log(ctx, "call_undo", c, "roc_work", w.id, part=part, reason=body.reason)
    return {"ok": True}


# ---- papers ----------------------------------------------------------------------------------------------------------------------------------------
@router.get("/calls/{wid}/papers/{key}.{kind}")
def paper(wid: int, key: str, kind: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    p = next((p for p in cl.papers(k) if p.key == key and not p.later), None)
    if p is None:
        raise HTTPException(404, "This paper is not in the list any more. Open the page again.")
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper=key)
    return _file(ry._make(c, f, p.make(), p.name, kind, ry._own(ctx, c) if p.own else None, logo.of(c)), f"{p.name} {c.name}.{kind}", base.PDF if kind == "pdf" else ry.DOCX)


@router.get("/calls/{wid}/papers.zip")
def all_papers(wid: int, ctx: Ctx = Depends(current_ctx)):
    """Every paper that can be made now, in Word and as a PDF, with those of the meetings."""
    w, c, f, k = _one(ctx, wid)
    own, mark, out = ry._own(ctx, c), logo.of(c), io.BytesIO()
    lot = [p for p in cl.papers(k) if not p.later]
    by = k.x.by if k.x.by in {d["who"] for d in f.at(f.today).sitting()} else None
    for part in cl.PARTS:
        if m := getattr(k, part):
            there = [p for p in yr.papers_of(f, m) if not p.later]
            lot += there
            which = [i for i, y in enumerate(m["items"]) if y.get("work") == w.id and y["result"] != "lost"]
            if m["held"] and which:
                lot.append(yr.Paper("extract", "Extract of the resolutions", there[0].group, lambda m=m, which=which: yr.extract(f, m, which, by, f.today)))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in lot:
            es = p.make()
            for kind in ("docx", "pdf"):
                z.writestr(f"{p.group}/{p.name}.{kind}", ry._make(c, f, es, p.name, kind, own if p.own else None, mark))
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper="all")
    return _file(out.getvalue(), f"Forfeiture of shares {c.name}.zip", "application/zip")
