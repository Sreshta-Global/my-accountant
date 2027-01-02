"""ROC > Compliances > Share transfer: a sale, a gift, or after a death, from the first paper to the new certificate. Annual filing is in roc_year."""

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
from app.models import Client, RocEvent, RocMeeting, RocWork, RocYear
from app.roc import deals as dl
from app.roc import paper as pp
from app.roc import record as rc
from app.roc import yearly as yr

router = APIRouter(prefix="/api/roc", tags=["roc"])


def _open(ctx: Ctx, cid: int, action: str = "view", lock: bool = False) -> tuple[Client, yr.File, list[RocEvent]]:
    base._client(ctx, cid, action)
    c, f, _, events = ry._open(ctx, cid, ry._fy_for(ctx, cid, date.today()), action, lock)
    return c, f, events


def _one(ctx: Ctx, wid: int, action: str = "view") -> tuple[RocWork, Client, yr.File, dl.Case]:
    w = ctx.db.get(RocWork, wid)
    if w is None or w.kind != "transfer":
        raise HTTPException(404, "This share transfer is not there any more")
    c, f, events = _open(ctx, w.client_id, action, lock=action != "view")
    ctx.db.refresh(w)
    return w, c, f, ry._case(ctx, c, f, events, w)


def _kept(ctx: Ctx, cid: int, wid: int) -> dict[str, list[dict]]:
    kept = ry._kept(ctx, cid)
    return {key: kept.get(f"w{wid}:{key}", []) for key in dl.KEPT}


def _free(w: RocWork, k: dl.Case) -> None:
    """What the Board was told stays as it was told."""
    if k.decided:
        raise HTTPException(409, "The decision of the Board is recorded, so this can't be changed. Undo it first.")
    if k.meeting and k.meeting["held"]:
        raise HTTPException(409, "The Board meeting is recorded as held with this transfer, so it can't be changed. Undo that on the page of the meeting first.")


# ---- all companies -------------------------------------------------------------------------------------------------------------------
@router.get("/transfers")
def transfers(ctx: Ctx = Depends(current_ctx)):
    """Every share transfer the person may see, those with something to do first."""
    rows = [r for r in base._all(ctx)[0] if r["type"] == "private_company"]
    out = []
    works: dict[int, list[RocWork]] = {}
    for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id.in_([r["id"] for r in rows] or [0]), RocWork.kind == "transfer").order_by(RocWork.id.desc())):
        works.setdefault(w.client_id, []).append(w)
    for r in rows:
        if r["id"] not in works:
            continue
        c, f, events = _open(ctx, r["id"])
        kept = ry._kept(ctx, c.id)
        for w in works[c.id]:
            k = ry._case(ctx, c, f, events, w)
            mine = {y: kept.get(f"w{w.id}:{y}", []) for y in dl.KEPT}
            out.append({"id": w.id, "client": c.id, "name": c.name, "small": c.small_company, "how": dl.HOW[k.x.how], "shares": f"{rc.inr(k.x.shares)} {dl.share(k.x.cls)}" if k.x.shares else "", "giver": f.people[k.x.giver]["name"] if k.x.giver in f.people else "", "to": f.people[k.x.to]["name"] if k.x.to in f.people else "",
                        "delete": ry.stand(ctx, c.id, ry.over(k, mine), ry.recorded(k, mine)), "came": k.came, "decided": k.decided, **dl.state(k, mine)})
    out.sort(key=lambda x: (not x["open"], x["by"] or date.max))
    return {"transfers": out, "companies": [{"id": r["id"], "name": r["name"], "can": any(has_permission(ctx, r["id"], m, "prepare") for m in FILE_MODULES)} for r in sorted(rows, key=lambda r: r["name"])]}


@router.post("/clients/{cid}/transfers")
def add(cid: int, ctx: Ctx = Depends(current_ctx)):
    c, f, _ = _open(ctx, cid, "prepare", lock=True)
    s = f.at(f.today)
    if not s.lots:
        raise HTTPException(409, "There are no shareholders in the company record yet. Record them first.")
    held = {x.cls for x in s.lots}
    first = next((d["who"] for d in f.board(f.today)), None)
    w = RocWork(firm_id=c.firm_id, client_id=c.id, kind="transfer", data={"deal": dl.Deal(cls=held.pop() if len(held) == 1 else "", by=first).model_dump(mode="json")}, created_by=ctx.user.id)
    ctx.db.add(w)
    ctx.db.flush()
    base._log(ctx, "transfer_add", c, "roc_work", w.id)
    return {"id": w.id}


# ---- one transfer -----------------------------------------------------------------------------------------------------------------------
def _accounts(ctx: Ctx, c: Client, k: dl.Case) -> dict | None:
    """Assets and liabilities of the last year whose accounts are here, to begin the fair value with."""
    for y in ctx.db.scalars(select(RocYear).where(RocYear.client_id == c.id).order_by(RocYear.fy.desc())):
        if fig := (y.data or {}).get("figures"):
            end = date(int(y.fy[:4]) + 1, 3, 31)
            net = k.f.at(end).paid_up() + rc.D(fig["cur"]["reserves"])
            whole = max((rc.D(x["cur"]) for x in fig.get("lines") or [] if x["of"] == "Balance sheet" and x["total"]), default=rc.D(0))
            split = whole >= net > 0
            return {"fy": y.fy, "on": end, "a": whole if split else max(net, rc.D(0)), "l": whole - net if split else max(-net, rc.D(0)), "split": split}
    return None


@router.get("/transfers/{wid}")
def transfer(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    x, m, files = k.x, k.meeting, _kept(ctx, c.id, w.id)
    meet = None
    if m:
        kept = ry._kept(ctx, c.id)
        n = next(i for i, y in enumerate(m["items"]) if y.get("work") == w.id)
        meet = {**ry._meeting_out(f, m, kept), "item": n, "told": {y: v for y, v in yr.told(f, m, m["items"][n]).items() if y in ("title", "minutes", "resolution")}, "result": m["items"][n]["result"], "papers": [{"key": p.key, "name": p.name, "later": p.later, "left": pp.blanks(p.make())} for p in yr.papers_of(f, m)],
                "ready": bool(m["start"] and m["end"] and m["chair"]), "notice_on": m["notice_on"]}
    rows = []
    if x.cls:
        both = [i for i in (x.giver, x.to) if i]
        move = {x.giver: -(x.shares or 0), x.to: x.shares or 0} if x.giver and x.to and not k.bad and k.decided != "refused" else {}
        whole = k.before.issued(x.cls)
        for i in sorted({*(y.who for y in k.before.lots if y.cls == x.cls), *both}, key=lambda i: f.who(i)):
            was = k.before.held(i, x.cls)
            rows.append([f.who(i), was, was + move.get(i, 0), f"{(was + move.get(i, 0)) * 100 / whole:.2f}%" if whole else ""])
    certs = []
    if k.event:
        mine = k.old if x.endorse else [k.cert, *k.rest.values()]
        certs = [{"no": y["no"], "cls": y["cls"], "who": f.who(y["who"]), "shares": rc.size(y["nos"]), "nos": rc.said(y["nos"]), "ended": y["ended"]} for no in mine for y in f.at(f.today).certs if y["no"] == no and y["cls"] == x.cls]
    e = ctx.db.get(RocEvent, w.event_id) if w.event_id else None
    v = dl.fair(k)
    return {
        "delete": ry.stand(ctx, c.id, ry.over(k, files), ry.recorded(k, files)), "edited": w.data.get("edited"), "id": w.id, "client": c.id, "name": c.name, "small": c.small_company, "title": k.title, "how": dl.HOW[x.how], "deal": x.model_dump(mode="json"), "can": {a: any(has_permission(ctx, c.id, y, a) for y in FILE_MODULES) for a in ("prepare", "approve")},
        "decided": k.decided, "decided_on": m["on"] if k.decided and m else None, "locked": bool(k.decided or m and m["held"]), "event": k.event, "given": k.given, "certs_by": dl.month(k.came) if k.came else None, "cancelled": e.cancel_reason if e and e.cancelled_at else None,
        "numbers": {"nos": k.numbers if k.nos else "", "cert": k.cert, "rest": k.rest, "old": k.old, "folio": k.folio}, "stamp": dl.stamp(k), "fair": v, "accounts": _accounts(ctx, c, k), "state": dl.state(k, files), "steps": dl.steps(k, files), "checks": dl.checks(k),
        "papers": [{"key": p.key, "name": p.name, "group": p.group, "later": p.later, "left": [] if p.later else pp.blanks(p.make())} for p in dl.papers(k)], "holders": rows, "certs": certs, "meeting": meet, "words": dl.words(k, m or {"on": f.today}),
        "meetings": [{"id": y["id"], "on": y["on"], "no": y["no"], "held": y["held"]} for y in reversed(f.meetings) if y["type"] == "Board" and y["id"] and (not y["held"] or ctx.is_firm_admin) and not (k.came and y["on"] < k.came) and not ry._signed_id(ctx, c.id, y["id"])],
        "people": list(f.people.values()), "directors": [y["who"] for y in f.board(f.today)], "classes": list(k.before.classes), "kept": [{"key": y, "name": n, "files": files[y]} for y, n in dl.KEPT.items() if y == "other" or (y == "claim") == (x.how == "transmission") and (y != "offer" or x.offer == "yes")],
    }


@router.put("/transfers/{wid}")
def change(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    why = body.pop("edit_reason", None)

    def apply() -> None:
        _change(ctx, w, c, f, k, body)

    if ed.locked(k):
        return ed.rework(ctx, w, why, apply)
    apply()
    return {"ok": True}


def _change(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: dl.Case, body: dict) -> None:
    try:
        d = dl.Deal.model_validate(body)
    except ValidationError as e:
        raise HTTPException(400, base._words(e)) from e
    if not {i for i in (d.giver, d.to, d.by) if i} <= set(f.people):
        raise HTTPException(400, "Choose a person from the list")
    if d.giver and d.giver == d.to:
        raise HTTPException(400, "The same person can't give and get the shares")
    if d.cls and d.cls not in f.at(f.today).classes:
        raise HTTPException(400, "Choose the class of shares from the list")
    for day, name in ((d.offer_on, "offer"), (d.replied_on, "replies"), (d.sh4_date, "Form SH-4"), (d.sh4_received, "receipt"), (d.died_on, "death"), (d.claim_on, "claim")):
        if day and day > f.today:
            raise HTTPException(400, f"The date of the {name} is in the future. Type it after it has happened.")
    for a, b, text in ((d.sh4_date, d.sh4_received, "Form SH-4 was received before it was signed"), (d.died_on, d.claim_on, "The claim is before the death"), (d.offer_on, d.reply_by, "The last day to reply is before the offer"), (d.offer_on, d.replied_on, "The replies are before the offer")):
        if a and b and b < a:
            raise HTTPException(400, f"{text}. Check the dates.")
    try:
        rc.spans(d.nos)
    except rc.Bad as e:
        raise HTTPException(400, str(e)) from e
    w.data = {**w.data, "deal": d.model_dump(mode="json")}
    base._log(ctx, "transfer", c, "roc_work", w.id)


@router.delete("/transfers/{wid}")
def drop(wid: int, background: BackgroundTasks, body: ry.DropIn | None = None, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    return ry.drop_work(ctx, w, c, f, k, _kept(ctx, c.id, w.id), body, background)


@router.post("/transfers/{wid}/files/{key}")
def keep(wid: int, key: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    w, c, _, _ = _one(ctx, wid, "prepare")
    if key not in dl.KEPT:
        raise HTTPException(404, "Not found")
    return base._keep(ctx, c, file, register=f"w{w.id}:{key}")


# ---- its Board meeting ---------------------------------------------------------------------------------------------------------------------
class MeetingIn(BaseModel):
    meeting: int | None = None  # one that is here already
    on: date | None = None  # or a new one


def _take_off(ctx: Ctx, k: dl.Case) -> None:
    if k.meeting:
        m = ctx.db.get(RocMeeting, k.meeting["id"])
        m.data = {**m.data, "items": [y for y in m.data["items"] if y.get("work") != k.id]}


@router.post("/transfers/{wid}/meeting")
def put_on_agenda(wid: int, body: MeetingIn, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    _free(w, k)
    if (body.meeting is None) == (body.on is None):
        raise HTTPException(400, "Choose a meeting, or type the date of a new one")
    if body.meeting:
        x = next((y for y in f.meetings if y["id"] == body.meeting and y["type"] == "Board"), None)
        if x is None:
            raise HTTPException(404, "This meeting is not there any more")
        if ry._signed_id(ctx, c.id, x["id"]):
            raise HTTPException(409, "The signed minutes of this meeting are kept, so nothing can be added")
        if x["held"]:
            ed.boss(ctx)
        on, mid = x["on"], x["id"]
    else:
        on, x = body.on, None
    if k.came and on < k.came:
        raise HTTPException(400, f"The Company received the papers on {rc.dmy(k.came)}. The Board meeting comes after that.")
    if x is None:
        mid = ry.add_meeting(c.id, ry._fy_for(ctx, c.id, on), ry.NewMeetingIn(type="Board", on=on), ctx)["id"]
    if k.meeting and k.meeting["id"] == mid:
        return {"meeting": mid}
    _take_off(ctx, k)
    m = ctx.db.get(RocMeeting, mid)
    board = {d["who"] for d in f.board(min(on, f.today))}
    item = yr.Item(key="transfer", work=w.id, interested=[i for i in (k.x.giver, k.x.to) if i in board]).model_dump(mode="json")
    m.data = {**m.data, "items": [*m.data["items"], item]}
    ctx.db.flush()
    if x and x["held"]:  # its minutes are not signed yet: the words are kept as for the other items
        _, _, f, now = ry._one(ctx, mid, "prepare")
        ry._pin(ctx, c, f, base._events(ctx, c.id), {**now, "items": [item]})
        f.people = base._people(ctx, c.id)
        m.data = {**m.data, "items": [yr.told(f, now, y) for y in m.data["items"]]}
    base._log(ctx, "transfer_meeting", c, "roc_work", w.id, meeting=mid)
    return {"meeting": mid}


@router.delete("/transfers/{wid}/meeting")
def take_off_agenda(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, _, k = _one(ctx, wid, "prepare")
    if k.decided:
        raise HTTPException(409, "The decision of the Board is recorded. Undo it first.")
    if k.meeting is None:
        raise HTTPException(409, "It is not on the agenda of a meeting")
    if ry._signed_id(ctx, c.id, k.meeting["id"]):
        raise HTTPException(409, "The signed minutes of this meeting are kept, so it stays there")
    if k.meeting["held"]:
        ed.boss(ctx)
    _take_off(ctx, k)
    w.data = {y: v for y, v in w.data.items() if y != "pinned"}
    base._log(ctx, "transfer_meeting", c, "roc_work", w.id, meeting=None)
    return {"ok": True}


@router.post("/transfers/{wid}/decide")
def decide(wid: int, body: ry.HeldIn, ctx: Ctx = Depends(current_ctx)):
    """The Board decided. An approval is entered in the register of members on the day of the meeting; a meeting not yet recorded as held is recorded too."""
    w, c, f, k = _one(ctx, wid, "approve")
    if k.decided:
        raise HTTPException(409, "The decision is already recorded")
    if k.meeting is None:
        raise HTTPException(400, "Put it on the agenda of a Board meeting first")
    item = next(y for y in k.meeting["items"] if y.get("work") == w.id)
    if item["result"] == "lost":
        raise HTTPException(400, "The resolution is marked as not passed. If the Board refused, choose Refuse here, so that the minutes give the reason.")
    if not body.really:
        raise HTTPException(400, "Confirm that the Board decided this at its meeting")
    if not k.meeting["held"]:
        ry.held(k.meeting["id"], body, ctx)
        ctx.db.flush()
        w, c, f, k = _one(ctx, wid, "approve")
    pin = w.data.get("pinned")
    if pin is None:
        raise HTTPException(409, "The meeting was recorded before this transfer was complete. Undo it on the page of the meeting, and record it again.")
    if k.x.board == "refuse":
        w.data = {**w.data, "refused": {"by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}
        base._log(ctx, "transfer_refused", c, "roc_work", w.id, on=k.meeting["on"])
        return {"ok": True}
    on, r, events = k.meeting["on"], base._company(ctx, c), base._events(ctx, c.id)
    data = base._typed(ctx, c, r, base.EventIn(kind="transfer", on=on, data=ry._entry(k.x, pin)))
    full, _, _, pos = base._try(c, events, "transfer", on, data)
    if (full["nos"], full["cert"], full["new_certs"]) != (pin["nos"], pin["cert"], pin["rest"]):
        raise HTTPException(409, "The certificate numbers told to the Board are not free any more. Undo the meeting on its page and record it again, so that the minutes have the right numbers.")
    e = RocEvent(firm_id=c.firm_id, client_id=c.id, kind="transfer", on=on, data=full, created_by=ctx.user.id, pos=pos, confirmed_by=ctx.user.name, confirmed_at=datetime.now(timezone.utc))
    ctx.db.add(e)
    ctx.db.flush()
    base._folios(ctx, c, [k.x.to])
    w.event_id = e.id
    base._log(ctx, "transfer_approved", c, "roc_work", w.id, on=on, event=e.id)
    return {"ok": True}


ed.AGAIN["transfer"] = lambda ctx, w, was: decide(w.id, ry.HeldIn(really=True), ctx)


@router.post("/transfers/{wid}/undo")
def undo(wid: int, body: base.ReasonIn, ctx: Ctx = Depends(current_ctx)):
    """Recorded by mistake. The entry in the register is cancelled and stays to be seen, with the reason. The meeting stays as held."""
    w, c, _, k = _one(ctx, wid, "approve")
    ed.boss(ctx)
    if not k.decided:
        raise HTTPException(409, "No decision is recorded")
    if k.given:
        raise HTTPException(409, "The certificates are marked as given. Take that mark away first.")
    if k.event:
        base.cancel(k.event, body, ctx)
    w.data = {y: v for y, v in w.data.items() if y != "refused"}
    base._log(ctx, "transfer_undo", c, "roc_work", w.id, reason=body.reason)
    return {"ok": True}


# ---- papers ----------------------------------------------------------------------------------------------------------------------------------
@router.get("/transfers/{wid}/papers/{key}.{kind}")
def paper(wid: int, key: str, kind: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    p = next((p for p in dl.papers(k) if p.key == key and not p.later), None)
    if p is None:
        raise HTTPException(404, "This paper is not in the list any more. Open the page again.")
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper=key)
    return _file(ry._make(c, f, p.make(), p.name, kind, ry._own(ctx, c) if p.own else None, logo.of(c)), f"{p.name} {c.name}.{kind}", base.PDF if kind == "pdf" else ry.DOCX)


@router.get("/transfers/{wid}/papers.zip")
def all_papers(wid: int, ctx: Ctx = Depends(current_ctx)):
    """Every paper that can be made now, in Word and as a PDF, with those of the Board meeting and the certificates."""
    w, c, f, k = _one(ctx, wid)
    own, mark, out = ry._own(ctx, c), logo.of(c), io.BytesIO()
    lot = [p for p in dl.papers(k) if not p.later]
    if m := k.meeting:
        lot += [p for p in yr.papers_of(f, m) if not p.later]
        if m["held"]:
            n = next(i for i, y in enumerate(m["items"]) if y.get("work") == w.id)
            lot.append(yr.Paper("extract", "Extract of the resolution", f"Board meeting {rc.dmy(m['on'])}", lambda: yr.extract(f, m, [n], k.x.by, f.today)))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in lot:
            es = p.make()
            for kind in ("docx", "pdf"):
                z.writestr(f"{p.group}/{p.name}.{kind}", ry._make(c, f, es, p.name, kind, own if p.own else None, mark))
        if k.event:
            live = {y["no"] for y in f.at(f.today).certs if y["cls"] == k.x.cls and y["ended"] is None}
            for no in [k.cert, *k.rest.values()]:
                if no in live:
                    z.writestr(f"After the decision/Share certificate {no.replace('/', '-')}.pdf", base.certificate(c.id, k.x.cls, no, ctx).body)
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper="all")
    return _file(out.getvalue(), f"Share transfer {c.name}.zip", "application/zip")
