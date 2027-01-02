"""ROC > Company record: a director or a shareholder typed by mistake is deleted by a Super Admin. The entries that put them there are cancelled with the
reason, and stay to be seen in the register as cancelled. An allotment to others as well keeps the others."""

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select

from app.api import roc as base
from app.core.deps import Ctx, current_ctx
from app.models import Client, RocEvent, RocMeeting, RocPerson, RocWork
from app.roc import record as rc

router = APIRouter(prefix="/api/roc", tags=["roc"])
What = Literal["directors", "holders"]


def _made(ctx: Ctx, cid: int) -> set[int]:
    """The entries that a meeting or a compliance wrote: they go with it."""
    out = set(ctx.db.scalars(select(RocMeeting.event_id).where(RocMeeting.client_id == cid, RocMeeting.event_id.is_not(None))))
    for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id == cid)):
        out |= {w.event_id, *(i for v in (w.data.get("marks") or {}).values() for i in (v.get("event"), *(v.get("more") or [])))}
    return out - {None}


def _plan(ctx: Ctx, c: Client, what: str, p: RocPerson) -> tuple[list[RocEvent], list[RocEvent], list[RocEvent]]:
    """(entries to cancel, allotments that go on without this person, drafts to delete)"""
    events = [e for e in base._events(ctx, c.id) if e.cancelled_at is None]
    names = base._names(base._people(ctx, c.id))
    cancel, part, drafts = [], [], []
    if what == "directors":
        mine = [e for e in events if e.kind in ("director_in", "director_out") and e.data.get("who") == p.id]
    else:
        swaps = {x["event"] for x in base._replay(c, base._sure(events)).swaps if x["who"] == p.id}
        mine = [e for e in events if e.id in swaps or (e.kind == "allot" and any(x["to"] == p.id for x in e.data["lines"])) or (e.kind in ("transfer", "reduce", "reissue") and p.id in (e.data.get("giver"), e.data.get("to")))
                or (e.kind in ("call_paid", "restore", "demat") and e.data.get("who") == p.id)]
    if not mine:
        raise HTTPException(404, f"{p.name} has no entry as {'director' if what == 'directors' else 'shareholder'}")
    for e in mine:
        if e.confirmed_at is None:
            drafts.append(e)
        elif e.kind == "transfer" and e.data["giver"] == p.id:
            to = names.get(e.data["to"], "another shareholder")
            raise HTTPException(409, f"{p.name} gave shares to {to} on {rc.dmy(e.on)}, so the shares of {to} come from here. If that transfer is wrong, delete {to} first or cancel the transfer under History.")
        else:
            (part if e.kind == "allot" and any(x["to"] != p.id for x in e.data["lines"]) else cancel).append(e)
    if made := [e for e in (*cancel, *part) if e.id in _made(ctx, c.id)]:
        raise HTTPException(409, f"{rc.KINDS[made[0].kind][1]} of {rc.dmy(made[0].on)} was recorded by a meeting or a compliance. Delete it there, under ROC, Compliances, and {p.name} goes with it.")
    gone, fewer = {e.id for e in cancel}, {e.id: _without(e, p.id) for e in part}
    try:
        base._replay(c, [base._New(e.kind, e.on, fewer.get(e.id, e.data), e.pos, e.id) for e in base._sure(events) if e.id not in gone])
    except rc.Bad as x:
        raise HTTPException(409, f"A later entry depends on {p.name}. Cancel that one first, under History. {x}") from x
    return cancel, part, drafts


def _without(e: RocEvent, pid: int) -> dict:
    return {**e.data, "lines": [x for x in e.data["lines"] if x["to"] != pid]}


def _who(ctx: Ctx, cid: int, pid: int) -> tuple[Client, RocPerson]:
    c = base._client(ctx, cid, "prepare", lock=True)
    if not ctx.is_firm_admin:
        raise HTTPException(403, "This is recorded in the register. Contact your reporting partner to delete it.")
    p = ctx.db.get(RocPerson, pid)
    if p is None or p.client_id != c.id:
        raise HTTPException(404, "This person is not there any more")
    return c, p


@router.get("/clients/{cid}/remove/{what}/{pid}")
def look(cid: int, what: What, pid: int, ctx: Ctx = Depends(current_ctx)):
    """What goes, before it is deleted."""
    c, p = _who(ctx, cid, pid)
    cancel, part, drafts = _plan(ctx, c, what, p)
    names = base._names(base._people(ctx, c.id))
    say = lambda e, more: {"on": e.on, "title": rc.line(e, names)[0], "more": more}  # noqa: E731
    return {"name": p.name, "entries": [*(say(e, "") for e in cancel), *(say(e, "The others in this allotment stay") for e in part), *(say(e, "Draft") for e in drafts)]}


@router.delete("/clients/{cid}/remove/{what}/{pid}")
def remove(cid: int, what: What, pid: int, body: base.ReasonIn, background: BackgroundTasks, ctx: Ctx = Depends(current_ctx)):
    c, p = _who(ctx, cid, pid)
    why = " ".join(body.reason.split())
    if len(why) < 3:
        raise HTTPException(400, "Type the reason")
    cancel, part, drafts = _plan(ctx, c, what, p)
    off = {"cancelled_by": ctx.user.name, "cancelled_at": datetime.now(timezone.utc), "cancel_reason": why}
    for e in part:  # the entry as it was stays as cancelled. The one that goes on keeps its papers and the marks of its forms
        was = {k: getattr(e, k) for k in ("firm_id", "client_id", "kind", "on", "data", "source", "pos", "created_by", "created_at", "confirmed_by", "confirmed_at")}
        ctx.db.add(RocEvent(**was, **off))
        e.data, e.confirmed_by = _without(e, p.id), ctx.user.name
    for e in cancel:
        for k, v in off.items():
            setattr(e, k, v)
    for e in drafts:
        base.drop_event(e.id, background, ctx)
    ctx.db.flush()
    base._log(ctx, "remove", c, "roc_person", p.id, name=p.name, was=what, entries=[e.id for e in cancel], less=[e.id for e in part], reason=why)
    return {"ok": True}
