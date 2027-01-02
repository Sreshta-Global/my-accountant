"""ROC: changing what was passed at a meeting. Only a Super Admin does it, and gives the reason; the others are sent to their reporting partner.

A change in the facts cancels the entries of the decision in the company record, where they stay to be seen with the reason, and enters them again as changed.
The minutes follow: words typed by hand stay, unless the change itself touches them. Signed papers and filed forms kept here are left as they are.
"""

from collections.abc import Callable
from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select, update

from app.api import roc as base
from app.api import roc_year as ry
from app.core.deps import Ctx
from app.models import Client, RocDone, RocEvent, RocFile, RocMeeting, RocWork
from app.roc import calling as cl
from app.roc import deals as dl
from app.roc import passing as pz
from app.roc import placing as pg
from app.roc import yearly as yr

WORDS = ("title", "note", "minutes", "resolution")
AGAIN: dict[str, Callable[[Ctx, RocWork, dict], None]] = {}  # how each kind of work records its decision again


def boss(ctx: Ctx) -> None:
    if not ctx.is_firm_admin:
        raise HTTPException(403, base.PARTNER)


def allow(ctx: Ctx, why) -> str:
    boss(ctx)
    why = " ".join(str(why or "").split())
    if len(why) < 3:
        raise HTTPException(400, "Type the reason for the change")
    return why[:500]


def _seat(ctx: Ctx, w: RocWork, loose: bool = False):
    c, f, _, events = ry._open(ctx, w.client_id, ry._fy_for(ctx, w.client_id, date.today()))
    f.loose = loose
    return c, f, events, (ry._seat if w.kind in ry.LIB else ry._case)(ctx, c, f, events, w)


def locked(k) -> bool:
    """Passed: decided, or its meeting is recorded as held."""
    if isinstance(k, dl.Case):
        return bool(k.decided or k.meeting and k.meeting["held"])
    if k.key == "call":
        return bool(k.marks) or any(m and m["held"] for m in (getattr(k, p) for p in k.parts))
    m = k.general if k.main == "general" else k.board if k.main == "board" else None
    return bool(k.marks or m and m["held"])


def _facts(k) -> tuple:
    """What the company record has of it. While this stays, only papers change."""
    x = k.x
    if isinstance(k, dl.Case):
        return (ry._entry(x), x.board, x.board == "refuse" and bool(x.reason.strip() and x.refuse_article))
    if k.key == "pass":
        return (x.who, x.how, x.cls, k.title, x.section, pz.mgt14(k), pz.entry_of(k))
    if k.key == "place":
        return (pg.entry(k) | {"lines": k.alloc}, k.x.paid_in, k.x.given, k.title)
    if k.key == "call":
        return cl.facts(k)
    if k.key == "appoint":
        return (x.how, x.who, k.begins, [y.model_dump() for y in x.firms])
    return (x.how, x.who, k.begins, x.received_on)


def _spoken(ctx: Ctx, f: yr.File, only: set[int] | None = None, mid: int | None = None) -> dict[tuple[int, int], dict]:
    """The app's own words for the items of held meetings, as they would be made now."""
    return {(m["id"], i): yr.words(f, m, y) for m in f.meetings if m["id"] and (m["held"] if mid is None else m["id"] == mid) for i, y in enumerate(m["items"]) if only is None or y.get("work") in only}


def _as_kept(ctx: Ctx, keys) -> dict[tuple[int, int], dict]:
    return {(mid, i): ctx.db.get(RocMeeting, mid).data["items"][i] for mid, i in keys}


def _say(ctx: Ctx, kept: dict, was: dict, now: dict) -> None:
    """The words that the change touches are taken new. All others stay as they are kept in the minutes."""
    for (mid, i), new in now.items():
        old, item = was.get((mid, i)) or {}, kept[(mid, i)]
        m = ctx.db.get(RocMeeting, mid)
        says = {n: new[n] if new[n] != old.get(n) or item.get(n) is None else item[n] for n in WORDS if n in new}
        m.data = {**m.data, "items": [{**y, **says} if j == i else y for j, y in enumerate(m.data["items"])]}
    ctx.db.flush()


def _pull(ctx: Ctx, w: RocWork, k, why: str) -> dict:
    """Takes the decision back, to record it again as changed."""
    if isinstance(k, dl.Case):
        ids, was = [k.event] if k.event else [], {"decided": k.decided}
    else:
        ids, was = [i for p in reversed(ry.PARTS) if p in k.marks for i in (*reversed(k.marks[p].get("more") or []), k.marks[p]["event"]) if i], {"marks": k.marks}
    was["events"] = [(ctx.db.get(RocEvent, i).kind, i) for i in ids]
    for i in ids:
        base.cancel(i, base.ReasonIn(reason=why), ctx)
    w.data = {n: v for n, v in w.data.items() if n not in ("marks", "refused", "pinned")}
    w.event_id = None
    ctx.db.flush()
    return was


def _mine(ctx: Ctx, w: RocWork) -> list[int]:
    return [i for v in reversed(list((w.data.get("marks") or {}).values())) for i in (*reversed(v.get("more") or []), v["event"]) if i] + ([w.event_id] if w.event_id else [])


def _carry(ctx: Ctx, cid: int, old: list[tuple[str, int]], new: list[int]) -> None:
    """Forms marked as filed, and papers kept with an entry, go over to the entry that takes its place."""
    left = [(ctx.db.get(RocEvent, i).kind, i) for i in new]
    for kind, i in old:
        j = next((j for n, j in left if n == kind), None)
        if j is None:
            continue
        left.remove((kind, j))
        for d in ctx.db.scalars(select(RocDone).where(RocDone.client_id == cid, RocDone.key.endswith(f":{i}", autoescape=True))):
            d.key = f"{d.key.rsplit(':', 1)[0]}:{j}"
        ctx.db.execute(update(RocFile).where(RocFile.client_id == cid, RocFile.event_id == i).values(event_id=j))
    ctx.db.flush()


def _note(w: RocWork | RocMeeting, ctx: Ctx, why: str) -> None:
    w.data = {**w.data, "edited": {"by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat(), "why": why}}


def rework(ctx: Ctx, w: RocWork, why, apply: Callable[[], None], force: bool = False) -> dict:
    """Changes a work that is passed. `apply` is the change as it is made to one still open."""
    why = allow(ctx, why)
    c, f, _, k = _seat(ctx, w, True)
    was, facts, main, before = _spoken(ctx, f, {w.id}), _facts(k), getattr(k, "main", ""), w.data
    kept = _as_kept(ctx, was)
    apply()
    ctx.db.flush()
    c, f, events, k = _seat(ctx, w, True)
    if getattr(k, "main", "") != main:
        raise HTTPException(409, "Who decides it can't be changed once it is passed. Take the decision back first.")
    taken = None
    lib = dl if isinstance(k, dl.Case) else ry.LIB[w.kind]
    if miss := lib.lacks(k):
        raise HTTPException(400, f"Still to type: {yr.joined(miss)}")
    if force or facts != _facts(k):
        taken = _pull(ctx, w, k, why)
        c, f, events, k = _seat(ctx, w, True)
        for m in [m for m in f.meetings if m["id"] and m["held"]]:
            ry._pin(ctx, c, f, events, {**m, "items": [y for y in m["items"] if y.get("work") == w.id]})
        ctx.db.flush()
        c, f, events, k = _seat(ctx, w, True)
    _say(ctx, kept, was, _spoken(ctx, f, {w.id}))
    if taken and (taken.get("decided") or taken.get("marks")):
        AGAIN[w.kind](ctx, w, taken)
        ctx.db.flush()
        _carry(ctx, w.client_id, taken["events"], _mine(ctx, w))
        _say(ctx, kept, was, _spoken(ctx, _seat(ctx, w, True)[1], {w.id}))
    elif not taken and w.kind == "pass" and (own := (w.data.get("marks") or {}).get("own")):
        w.data = {**w.data, "marks": {**w.data["marks"], "own": {**own, "title": k.title, "text": k.text}}}
    _note(w, ctx, why)
    base._log(ctx, f"{w.kind}_edit", c, "roc_work", w.id, reason=why, entered_again=bool(taken and taken["events"]), before={n: v for n, v in before.items() if n in ("seat", "deal", "res", "circ", "own")})
    return {"ok": True}


def meeting(ctx: Ctx, c: Client, m: RocMeeting, x: dict, on: date, data: dict, why: str) -> None:
    """Changes a meeting that is held. With another day, the decisions made there are recorded again on that day."""
    before, was_on, moved = m.data, m.on, on != m.on
    title = lambda items: {y["work"]: y["title"] for y in items if y.get("work") and y["key"] == "pass"}  # noqa: E731
    old, new = title(x["items"]), title(data["items"])
    works = [w for i in dict.fromkeys(y["work"] for y in data["items"] if y.get("work")) if (w := ctx.db.get(RocWork, i))]
    m.data = data
    ctx.db.flush()
    kept = {(m.id, i): y for i, y in enumerate(data["items"])}
    was = _spoken(ctx, _fresh(ctx, m), mid=m.id) if moved else {}
    taken = []
    for w in reversed(works):
        k = _seat(ctx, w)[3]
        if getattr(k, "main", "") != "own" and (moved or old.get(w.id) != new.get(w.id)):  # a circulation is only noted at a meeting
            taken.append((w, _pull(ctx, w, k, why)))
    if moved:
        event = ("meeting", m.event_id)
        base.cancel(m.event_id, base.ReasonIn(reason=why), ctx)
        m.event_id, m.on = None, on
        ctx.db.flush()
        _say(ctx, kept, was, _spoken(ctx, _fresh(ctx, m), mid=m.id))
        ry.held(m.id, ry.HeldIn(really=True), ctx)
        ctx.db.flush()
        _carry(ctx, c.id, [event], [m.event_id])
    for w, t in reversed(taken):
        if t.get("decided") or t.get("marks"):
            AGAIN[w.kind](ctx, w, t)
            ctx.db.flush()
            _carry(ctx, c.id, t["events"], _mine(ctx, w))
    if moved:
        _say(ctx, kept, was, _spoken(ctx, _fresh(ctx, m), mid=m.id))
        for w in works:
            k = _seat(ctx, w)[3]
            if w.kind == "call":
                days = [getattr(k, p)["on"] for p in k.parts if getattr(k, p)]
                if days != sorted(days):
                    raise HTTPException(400, "The Board makes the call, approves the notice and forfeits the shares in this order. Check the date.")
            if not isinstance(k, dl.Case) and k.main != "own" and k.board and k.general and k.board["on"] > k.general["on"]:
                raise HTTPException(400, "The Board meeting comes before the members' meeting. Check the date.")
            if getattr(k, "allot", None) and k.general and k.general["on"] > k.allot["on"]:
                raise HTTPException(400, "The shares are allotted after the members' meeting. Check the date.")
    _note(m, ctx, why)
    base._log(ctx, "meeting_edit", c, "roc_meeting", m.id, reason=why, was_on=was_on, on=on, before=before)


def _fresh(ctx: Ctx, m: RocMeeting) -> yr.File:
    f = ry._open(ctx, m.client_id, m.fy or ry._fy_for(ctx, m.client_id, m.on))[1]
    f.loose = True
    return f
