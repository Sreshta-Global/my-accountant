"""ROC > Compliances > Private placement: from the offer to the share certificates. Its meetings work as those of an appointment (roc_appoint)."""

import io
import zipfile
from collections.abc import Callable
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import select

from app.api import roc as base
from app.api import roc_appoint as ap
from app.api import roc_edit as ed
from app.api import roc_year as ry
from app.api.payroll import _file
from app.core import logo
from app.core.deps import FILE_MODULES, Ctx, current_ctx, has_permission
from app.models import Client, RocEvent, RocWork, RocYear
from app.payroll.sheets import plain_sheet
from app.roc import due as du
from app.roc import paper as pp
from app.roc import placing as pg
from app.roc import record as rc
from app.roc import yearly as yr

router = APIRouter(prefix="/api/roc", tags=["roc"])
Part = Literal["board", "general", "allot"]
PARTS = ("board", "general", "allot")


def _one(ctx: Ctx, wid: int, action: str = "view") -> tuple[RocWork, Client, yr.File, pg.Case]:
    return ap._one(ctx, wid, action, "place")


def _kept(ctx: Ctx, cid: int, wid: int) -> dict[str, list[dict]]:
    return ap._kept(ctx, cid, wid, "place")


@router.get("/placements")
def placements(ctx: Ctx = Depends(current_ctx)):
    """Every private placement the person may see, those with something to do first."""
    rows = [r for r in base._all(ctx)[0] if r["type"] == "private_company"]
    works: dict[int, list[RocWork]] = {}
    for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id.in_([r["id"] for r in rows] or [0]), RocWork.kind == "place").order_by(RocWork.id.desc())):
        works.setdefault(w.client_id, []).append(w)
    out = []
    for cid, ws in works.items():
        c, f, events = ap._open(ctx, cid)
        kept = ry._kept(ctx, cid)
        for w in ws:
            k = ry._seat(ctx, c, f, events, w)
            mine = {y: kept.get(f"w{w.id}:{y}", []) for y in pg.KEPT}
            form = k.filed.get("allot")
            out.append({"delete": ry.stand(ctx, c.id, ry.over(k, mine), ry.recorded(k, mine)), "id": w.id, "client": c.id, "name": c.name, "small": c.small_company, "what": f"{rc.inr(k.number)} {k.share}" if k.number else "", "persons": len(k.x.lines), "amount": k.total,
                        "allot": bool(k.money) and not k.done("allot") and not k.gone, "form": bool(form and not form["done"]), "allotted": k.allot["on"] if k.done("allot") == "passed" else None, **pg.state(k, mine)})
    out.sort(key=lambda x: (not x["open"], x["by"] or date.max))
    return {"placements": out, "companies": [{"id": r["id"], "name": r["name"], "can": any(has_permission(ctx, r["id"], m, "prepare") for m in FILE_MODULES)} for r in sorted(rows, key=lambda r: r["name"])]}


@router.post("/clients/{cid}/placements")
def add(cid: int, ctx: Ctx = Depends(current_ctx)):
    c, f, _ = ap._open(ctx, cid, "prepare", lock=True)
    s, board = f.at(f.today), [d["who"] for d in f.board(f.today)]
    if not s.lots or not board:
        raise HTTPException(409, "There are no shareholders or no Directors in the company record yet. Record them first.")
    own = {y.who for y in s.lots}
    x = pg.Offer(cls=next((n for n in s.classes if "pref" not in n.lower()), ""), by=board[0], promoters=[i for i in board if i in own], demat=not c.small_company)
    w = RocWork(firm_id=c.firm_id, client_id=c.id, kind="place", data={"offer": x.model_dump(mode="json")}, created_by=ctx.user.id)
    ctx.db.add(w)
    ctx.db.flush()
    base._log(ctx, "place_add", c, "roc_work", w.id)
    return {"id": w.id}


def _years(ctx: Ctx, c: Client, f: yr.File, on: date) -> list[dict]:
    """What the accounts kept here say of the last three years."""
    books = {y.fy: fig for y in ctx.db.scalars(select(RocYear).where(RocYear.client_id == c.id)) if (fig := (y.data or {}).get("figures"))}
    last = du.fy_of(on) - 1
    out = []
    for start in range(last, last - 3, -1):
        if start < du.first_fy(f.inc):
            continue
        name = du.fy(start)
        fig, side = (books[name], "cur") if name in books else (books[du.fy(start + 1)], "pri") if du.fy(start + 1) in books else (None, "")
        row: dict = {"fy": name}
        if fig:
            s = yr.sums(fig[side])
            lines = [(y["label"].lower(), rc.D(y[side])) for y in fig.get("lines") or [] if y["of"] == "Balance sheet" and not y["total"]]
            whole = max((rc.D(y[side]) for y in fig.get("lines") or [] if y["of"] == "Balance sheet" and y["total"]), default=None)
            pick = lambda *ws, lines=lines: sum((v for n, v in lines if any(w in n for w in ws)), rc.D(0))  # noqa: E731
            cap = f.at(date(start + 1, 3, 31)).paid_up()
            row |= {"pbt": s["pbt"], "pat": s["pat"], "interest": s["finance"], "capital": cap, "reserves": s["reserves"]}
            if whole and lines:
                debt, fixed, stock, cash = pick("borrowing"), pick("property, plant", "fixed asset", "intangible", "capital work"), pick("inventor", "stock"), pick("cash")
                row |= {"borrowings": debt, "others": whole - cap - s["reserves"] - debt, "fixed": fixed, "stock": stock, "cash": cash, "receivables": whole - fixed - stock - cash}
        out.append({n: str(v) if isinstance(v, rc.D) else v for n, v in row.items()})
    return out


def _book(ctx: Ctx, c: Client, f: yr.File) -> dict | None:
    """Book value of an equity share in the last accounts kept here."""
    for y in ctx.db.scalars(select(RocYear).where(RocYear.client_id == c.id).order_by(RocYear.fy.desc())):
        if fig := (y.data or {}).get("figures"):
            on = date(int(y.fy[:4]) + 1, 3, 31)
            s = f.at(on)
            n = sum(z.b - z.a + 1 for z in s.lots if "pref" not in z.cls.lower())
            pref = sum(((z.b - z.a + 1) * z.paid for z in s.lots if "pref" in z.cls.lower()), rc.D(0))
            return {"on": on, "each": round((s.paid_up() - pref + rc.D(fig["cur"]["reserves"])) / n, 2)} if n else None
    return None


@router.get("/placements/{wid}")
def placement(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    files, kept, x = _kept(ctx, c.id, w.id), ry._kept(ctx, c.id), k.x
    gone = [e.cancel_reason for v in (w.data.get("marks") or {}).values() if v["event"] and (e := ctx.db.get(RocEvent, v["event"])) and e.cancelled_at] + list((w.data.get("undone") or {}).values())
    used = {m["id"] for m in (k.board, k.allot) if m}
    can_meet = lambda board: [{"id": y["id"], "on": y["on"], "no": y["no"] or y["type"], "held": y["held"]} for y in reversed(f.meetings) if (y["type"] == "Board") == board and y["id"] and y["id"] not in used and not ry._signed_id(ctx, c.id, y["id"]) and (not y["held"] or board and ctx.is_firm_admin)]  # noqa: E731
    now = f.at(f.today)
    got = {r["to"]: r["shares"] for r in k.rows} if k.allot or k.money or not k.cash else {y.who: y.shares or 0 for y in x.lines}
    was: dict[int, int] = {}
    for y in k.before.lots:
        if y.cls == x.cls:
            was[y.who] = was.get(y.who, 0) + y.b - y.a + 1
    whole = sum(was.values()) + sum(got.values())
    holders = [{"who": f.who(i), "before": was.get(i, 0), "after": was.get(i, 0) + got.get(i, 0), "part": f"{(was.get(i, 0) + got.get(i, 0)) * 100 / whole:.2f}%" if whole else "", "new": i in got} for i in sorted({*was, *got}, key=lambda i: (i in got, f.who(i)))]
    special = {"type": "EGM", "on": f.today}
    told = lambda part, m, key: pg.words(k, m or ({"type": "Board", "on": f.today} if part != "general" else special), key)  # noqa: E731
    sent = bool(k.sent)
    return {
        "delete": ry.stand(ctx, c.id, ry.over(k, files), ry.recorded(k, files)), "edited": w.data.get("edited"), "id": w.id, "client": c.id, "name": c.name, "small": c.small_company, "title": k.title, "what": f"{rc.inr(k.number)} {k.share}" if k.number else "", "number": k.number, "total": k.total, "pref": k.pref, "cash": k.cash,
        "offer": x.model_dump(mode="json"), "letter": k.letter.model_dump(mode="json"), "asks": [{"key": key, "ask": v[0], "hint": v[1]} for key, v in pg.ASKS.items()], "unasked": sum(key not in k.letter.answers for key in pg.ASKS), "sent": [y.model_dump(mode="json") for y in k.sent], "money": [y.model_dump(mode="json") for y in k.money], "back": [y.model_dump(mode="json") for y in k.back], "gone": k.gone,
        "can": {a: any(has_permission(ctx, c.id, y, a) for y in FILE_MODULES) for a in ("prepare", "approve")}, "marks": {p: v["result"] for p, v in k.marks.items()}, "locked": ed.locked(k), "fixed": bool(k.done("allot") or k.allot and k.allot["held"]), "letters_fixed": sent, "cancelled": gone[-1] if gone else None, "state": pg.state(k, files), "steps": pg.steps(k, files), "checks": pg.checks(k),
        "letters_by": k.letters_by, "allot_by": k.allot_by, "back_by": k.back_by, "refunds": k.refunds, "interest": {str(y.who): pg.interest(k, y.who, next((z.on for z in k.back if z.who == y.who), f.today)) for y in k.money}, "mgt14": ((k.filed.get("general") or {}).get("done") or {}).get("on"),
        "papers": [{"key": p.key, "name": p.name, "group": p.group, "later": p.later, "left": [] if p.later else pp.blanks(p.make())} for p in pg.papers(k)], "holders": holders, "rows": [{**r, "who": f.who(r["to"]), "nos": rc.said(rc.spans(r["nos"])) if r["nos"] else ""} for r in k.rows], "facts": pg.facts(k), "pattern": pg.pattern(k).rows,
        **{p: ap._meet(ctx, f, k, getattr(k, p), kept) for p in PARTS}, "words": {"board": told("board", k.board, "place"), "general": told("general", k.general, "place"), "allot": told("allot", k.allot, "place_allot")}, "meetings": {"board": can_meet(True), "general": can_meet(False), "allot": [y for y in can_meet(True) if not k.general or y["on"] >= k.general["on"]]},
        "forms": [{"part": p, "title": t, "rows": pg.fields(k, p), "need": pg.attach(k, p), "ready": k.done(p) == "passed", **{n: (k.filed.get(p) or {}).get(n) for n in ("key", "by", "done")}} for p, t in (("general", "Form MGT-14"), ("allot", "Form PAS-3, return of allotment"))],
        "certs": {n: k.filed["certs"][n] for n in ("key", "by", "done")} if "certs" in k.filed else None, "certificates": [{"no": y["no"], "cls": y["cls"], "who": f.who(y["who"]), "shares": rc.size(y["nos"]), "nos": rc.said(y["nos"])} for r in (k.rows if k.done("allot") == "passed" else []) for y in now.certs if r["cert"] and y["no"] == r["cert"] and y["cls"] == x.cls],
        "later": pg.later(k), "book": _book(ctx, c, f), "years": _years(ctx, c, f, k.board["on"] if k.board else f.today), "stamp": pg.stamp(k), "people": list(f.people.values()), "directors": [d["who"] for d in f.board(f.today)], "holder_ids": sorted({y.who for y in now.lots}), "classes": [{"name": n, "face": v["face"]} for n, v in now.classes.items()],
        "kept": [{"key": y, "name": n, "files": files[y]} for y, n in pg.KEPT.items() if k.cash or y not in ("apply", "bank")],
    }


def _edit(ctx: Ctx, w: RocWork, k: pg.Case, body: dict, apply: Callable[[], None], fixed: bool) -> dict:
    """What is passed is edited by a Super Admin, with the reason."""
    why = body.get("edit_reason")
    if fixed:
        return ed.rework(ctx, w, why, apply)
    apply()
    return {"ok": True}


def _read(model, body):
    try:
        return TypeAdapter(model).validate_python(body)
    except ValidationError as e:
        raise HTTPException(400, base._words(e)) from e


@router.put("/placements/{wid}")
def change(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    d = _read(pg.Offer, {n: v for n, v in body.items() if n != "edit_reason"})

    def apply() -> None:
        ids = [y.who for y in d.lines]
        if not {*ids, *d.promoters, *([d.by] if d.by else [])} <= set(f.people):
            raise HTTPException(400, "Choose a person from the list")
        if len(set(ids)) != len(ids):
            raise HTTPException(400, "The same person is there twice")
        if d.cls and d.cls not in f.at(f.today).classes:
            raise HTTPException(400, "Choose the class of shares from the authorised capital")
        if d.opens and d.closes and d.closes < d.opens:
            raise HTTPException(400, "The offer closes before it opens. Check the dates.")
        for day, name in ((d.value_on, "the value"), (d.report_on, "the valuation report")):
            if day and day > f.today:
                raise HTTPException(400, f"The date of {name} is in the future. Type it after the report is signed.")
        if d.value_on and d.report_on and d.report_on < d.value_on:
            raise HTTPException(400, "The valuation report is older than the day of the value. Check the dates.")
        if {y.who for y in k.sent} - set(ids) or {y.who for y in k.money} - set(ids):
            raise HTTPException(409, "A person who got an offer letter, or who paid, can't be taken out")
        if d.paid_in != k.x.paid_in and (k.money or k.sent):
            raise HTTPException(409, "The offer letters are sent, so how the shares are paid for can't be changed")
        w.data = {**w.data, "offer": d.model_dump(mode="json")}
        base._log(ctx, "place", c, "roc_work", w.id)

    return _edit(ctx, w, k, body, apply, ed.locked(k))


@router.put("/placements/{wid}/letter")
def letter(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    """What only the offer letter asks. Once a letter is sent, it stays as it was sent."""
    w, c, _, k = _one(ctx, wid, "prepare")
    d = _read(pg.Letter, {n: v for n, v in body.items() if n != "edit_reason"})
    if len({y.fy for y in d.years}) != len(d.years):
        raise HTTPException(400, "The same year is there twice")
    if k.sent:
        ed._note(w, ctx, ed.allow(ctx, body.get("edit_reason")))
    w.data = {**w.data, "letter": d.model_dump(mode="json")}
    base._log(ctx, "place_letter", c, "roc_work", w.id, reason=body.get("edit_reason") if k.sent else None)
    return {"ok": True}


@router.delete("/placements/{wid}")
def drop(wid: int, background: BackgroundTasks, body: ry.DropIn | None = None, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    return ry.drop_work(ctx, w, c, f, k, _kept(ctx, c.id, w.id), body, background)


@router.post("/placements/{wid}/files/{key}")
def keep(wid: int, key: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    w, c, _, _ = _one(ctx, wid, "prepare")
    if key not in pg.KEPT:
        raise HTTPException(404, "Not found")
    return base._keep(ctx, c, file, register=f"w{w.id}:{key}")


# ---- the letters, and the money ---------------------------------------------------------------------------------------------------------------
@router.put("/placements/{wid}/sent")
def sent(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    """Which letter went when, and how."""
    w, c, f, k = _one(ctx, wid, "prepare")
    rows = _read(list[pg.Sent], body.get("rows"))

    def apply() -> None:
        mgt = (k.filed.get("general") or {}).get("done")
        if not {y.who for y in rows} <= {y.who for y in k.x.lines} or len({y.who for y in rows}) != len(rows):
            raise HTTPException(400, "Choose the persons of this offer, each one once")
        if {y.who for y in k.money} - {y.who for y in rows}:
            raise HTTPException(409, "A person who paid has got a letter. It stays in the list.")
        if rows and k.done("general") != "passed":
            raise HTTPException(409, "No offer letter can go before the members pass the special resolution")
        if rows and not mgt:
            raise HTTPException(409, "No offer letter can go before Form MGT-14 is filed. Mark it as filed first, under Forms.")
        for y in rows:
            if y.on > f.today:
                raise HTTPException(400, "The date is in the future. Record a letter after it went.")
            if y.on < mgt["on"]:
                raise HTTPException(400, f"Form MGT-14 was filed on {rc.dmy(mgt['on'])}. A letter can't go before that.")
        if rows and not (k.x.opens and k.x.closes):
            raise HTTPException(400, "Type under Details from when to when the offer is open")
        if k.busy and not k.sent:
            raise HTTPException(409, f"Another offer is still open: {k.busy}. Allot or withdraw that one first.")
        w.data = {**w.data, "sent": [y.model_dump(mode="json") for y in rows]}
        base._log(ctx, "place_sent", c, "roc_work", w.id, sent=len(rows))

    if k.gone and not ctx.is_firm_admin:
        raise HTTPException(409, "The offer is withdrawn")
    return _edit(ctx, w, k, body, apply, bool(k.allot and k.allot["held"] or k.done("allot")))


@router.put("/placements/{wid}/money")
def money(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    rows = _read(list[pg.Receipt], body.get("rows"))

    def apply() -> None:
        went = {y.who: y.on for y in k.sent}
        if not k.cash:
            raise HTTPException(400, "These shares are not paid for in money")
        for y in rows:
            if y.who not in went:
                raise HTTPException(400, "Only a person whose offer letter is recorded as sent can apply")
            if y.on > f.today:
                raise HTTPException(400, "The date is in the future")
            if y.on < went[y.who]:
                raise HTTPException(400, f"The offer letter of {f.who(y.who)} went on {rc.dmy(went[y.who])}. Money can't come before that.")
        if {y.who for y in k.back} - {y.who for y in rows}:
            raise HTTPException(409, "Money that is paid back stays in the list")
        w.data = {**w.data, "money": [y.model_dump(mode="json") for y in rows]}
        base._log(ctx, "place_money", c, "roc_work", w.id, rows=len(rows), total=sum(y.amount for y in rows))

    return _edit(ctx, w, k, body, apply, bool(k.allot and k.allot["held"] or k.done("allot")))


@router.put("/placements/{wid}/back")
def back(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    """Money paid back to those who got no shares."""
    w, c, f, k = _one(ctx, wid, "prepare")
    rows = _read(list[pg.Return_], body.get("rows"))
    if not k.refunds:
        raise HTTPException(409, "Record first that the shares are not allotted, or that the offer is withdrawn")
    if pg.steps(k, {})[-1]["done"]:  # all of it is paid back, so this is finished
        base._super(ctx)
    for y in rows:
        paid = max((z.on for z in k.money if z.who == y.who), default=None)
        if paid is None:
            raise HTTPException(400, "This person paid nothing")
        if not paid <= y.on <= f.today:
            raise HTTPException(400, "The date is before the money came, or in the future")
    if len({y.who for y in rows}) != len(rows):
        raise HTTPException(400, "The same person is there twice")
    w.data = {**w.data, "back": [y.model_dump(mode="json") for y in rows]}
    base._log(ctx, "place_back", c, "roc_work", w.id, rows=len(rows))
    return {"ok": True}


class GoneIn(BaseModel):
    on: date
    why: str = Field(min_length=3, max_length=500)


@router.post("/placements/{wid}/withdraw")
def withdraw(wid: int, body: GoneIn, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "approve")
    if k.done("general") != "passed" or k.gone:
        raise HTTPException(409, "There is no open offer")
    if k.done("allot") or k.allot and k.allot["held"]:
        raise HTTPException(409, "The Board has decided on the allotment, so the offer can't be withdrawn")
    if not k.general["on"] <= body.on <= f.today:
        raise HTTPException(400, "The date is before the special resolution, or in the future")
    if k.allot:
        ap._take_off(ctx, k, "allot")
    w.data = {**w.data, "gone": {"on": body.on.isoformat(), "why": " ".join(body.why.split())}}
    base._log(ctx, "place_withdrawn", c, "roc_work", w.id, reason=body.why)
    return {"ok": True}


@router.delete("/placements/{wid}/withdraw")
def not_withdrawn(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, _, k = _one(ctx, wid, "approve")
    ed.boss(ctx)
    if k.back:
        raise HTTPException(409, "Money is paid back already")
    w.data = {n: v for n, v in w.data.items() if n != "gone"}
    base._log(ctx, "place_open_again", c, "roc_work", w.id)
    return {"ok": True}


# ---- its meetings ------------------------------------------------------------------------------------------------------------------------------
def _before_allotment(k: pg.Case) -> None:
    if k.gone:
        raise HTTPException(409, "The offer is withdrawn")
    if k.done("general") != "passed":
        raise HTTPException(409, "The members have to pass the special resolution first")
    if not (k.filed.get("general") or {}).get("done"):
        raise HTTPException(409, "Mark Form MGT-14 as filed first, under Forms")
    if {y.who for y in k.x.lines} - {y.who for y in k.sent}:
        raise HTTPException(409, "Record first that every offer letter is sent")
    if k.cash and not k.money:
        raise HTTPException(409, "Type the money received first")


@router.post("/placements/{wid}/{part}/meeting")
def put_on_agenda(wid: int, part: Part, body: ap.MeetingIn, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    if part == "allot":
        _before_allotment(k)
        on = next((m["on"] for m in f.meetings if m["id"] == body.meeting), None) if body.meeting else body.on
        if k.board and body.meeting == k.board["id"]:
            raise HTTPException(400, "The allotment needs a meeting of its own, after the members' meeting")
        if on and on < max([k.general["on"], *(y.on for y in k.sent), *(y.on for y in k.money)]):
            raise HTTPException(400, "The shares are allotted after the special resolution, the offer letters and the money. Choose a later day.")
    elif part == "board" and k.allot and k.allot["id"] == body.meeting:
        raise HTTPException(400, "This is the meeting for the allotment")
    return ap.on_agenda(ctx, w, c, f, k, part, body)


@router.delete("/placements/{wid}/{part}/meeting")
def take_off_agenda(wid: int, part: Part, ctx: Ctx = Depends(current_ctx)):
    return ap.off_agenda(ctx, *_one(ctx, wid, "prepare"), part)


@router.post("/placements/{wid}/{part}/decide")
def decide(wid: int, part: Part, body: ap.DecideIn, ctx: Ctx = Depends(current_ctx)):
    """The meeting decided. The special resolution goes into the company record for Form MGT-14, and the allotment into the register of members."""
    w, c, f, k = _one(ctx, wid, "approve")
    if part == "allot":
        _before_allotment(k)
        if body.passed and k.bad:
            raise HTTPException(409, k.bad)
    ap.settle_meeting(ctx, w, c, f, k, part, body)
    _decided(ctx, *_one(ctx, wid, "approve"), part, body.passed)
    return {"ok": True}


def _decided(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: pg.Case, part: str, passed: bool) -> None:
    now, made = getattr(k, part), None
    if passed and part == "general":
        made = ap._enter(ctx, c, "resolution", now["on"], {"title": k.title, "by": "Members", "section": "42 and 62(1)(c), issue of shares by private placement"})
    if passed and part == "allot":
        if why := pg.bad(k, now["on"], "allot"):
            raise HTTPException(409, why)
        made = ap._enter(ctx, c, "allot", now["on"], pg.entry(k))
    w.data = {**w.data, "marks": {**{p: v for p, v in (w.data.get("marks") or {}).items() if p in k.marks}, part: {"result": "passed" if passed else "lost", "event": made, "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}, "undone": {p: v for p, v in (w.data.get("undone") or {}).items() if p != part}}
    base._log(ctx, "place_decided", c, "roc_work", w.id, part=part, passed=passed, on=now["on"], event=made)


def _again(ctx: Ctx, w: RocWork, was: dict) -> None:
    for part in PARTS:
        if v := was["marks"].get(part):
            _decided(ctx, *_one(ctx, w.id, "approve"), part, v["result"] == "passed")
            ctx.db.flush()


ed.AGAIN["place"] = _again


@router.post("/placements/{wid}/{part}/undo")
def undo(wid: int, part: Part, body: base.ReasonIn, ctx: Ctx = Depends(current_ctx)):
    """Recorded by mistake. The entry is cancelled and stays to be seen, with the reason. The meeting stays as held."""
    w, c, _, k = _one(ctx, wid, "approve")
    ed.boss(ctx)
    if not k.done(part):
        raise HTTPException(409, "No decision is recorded")
    if any(k.done(p) for p in PARTS[PARTS.index(part) + 1:]):
        raise HTTPException(409, "A later decision is recorded too. Undo that first.")
    if part == "general" and (k.sent or k.gone):
        raise HTTPException(409, "The offer letters are recorded as sent, or the offer is withdrawn. Take that away first.")
    if part == "allot" and k.back:
        raise HTTPException(409, "Money is recorded as paid back. Take that away first.")
    if any((k.filed.get(p) or {}).get("done") for p in ([part] if part != "allot" else ["allot", "certs"])):
        raise HTTPException(409, "A form is marked as filed, or the certificates as given. Take that mark away first.")
    if e := k.marks[part]["event"]:
        base.cancel(e, body, ctx)
    w.data = {**w.data, "marks": {p: v for p, v in w.data["marks"].items() if p != part}, "undone": {**(w.data.get("undone") or {}), part: " ".join(body.reason.split())}}
    base._log(ctx, "place_undo", c, "roc_work", w.id, part=part, reason=body.reason)
    return {"ok": True}


# ---- papers ----------------------------------------------------------------------------------------------------------------------------------------
def _sheet(k: pg.Case) -> bytes:
    return plain_sheet("Forms", ["Form", "What the form asks", "Value"], [[name, *row] for p, name in (("general", "MGT-14"), ("allot", "PAS-3")) for row in pg.fields(k, p)])


@router.get("/placements/{wid}/papers/{key}.{kind}")
def paper(wid: int, key: str, kind: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    p = next((p for p in pg.papers(k) if p.key == key and not p.later), None)
    if p is None:
        raise HTTPException(404, "This paper is not in the list any more. Open the page again.")
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper=key)
    return _file(ry._make(c, f, p.make(), p.name, kind, ry._own(ctx, c) if p.own else None, logo.of(c)), f"{p.name} {c.name}.{kind}", base.PDF if kind == "pdf" else ry.DOCX)


@router.get("/placements/{wid}/forms.xlsx")
def sheet(wid: int, ctx: Ctx = Depends(current_ctx)):
    _, c, _, k = _one(ctx, wid)
    return _file(_sheet(k), f"MGT-14 and PAS-3 {c.name}.xlsx")


@router.get("/placements/{wid}/papers.zip")
def all_papers(wid: int, ctx: Ctx = Depends(current_ctx)):
    """Every paper that can be made now, in Word and as a PDF, with those of the meetings."""
    w, c, f, k = _one(ctx, wid)
    own, mark, out = ry._own(ctx, c), logo.of(c), io.BytesIO()
    lot = [p for p in pg.papers(k) if not p.later]
    by = k.x.by if k.x.by in {d["who"] for d in f.at(f.today).sitting()} else None
    for part in PARTS:
        if m := getattr(k, part):
            there = [p for p in yr.papers_of(f, m) if not p.later]
            lot += there
            which = [i for i, y in enumerate(m["items"]) if y.get("work") == w.id and y["result"] != "lost" and y["key"] != "place_money"]
            if m["held"] and which:
                lot.append(yr.Paper("extract", "Extract of the resolutions", there[0].group, lambda m=m, which=which: yr.extract(f, m, which, by, f.today)))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in lot:
            es = p.make()
            for kind in ("docx", "pdf"):
                z.writestr(f"{p.group}/{p.name}.{kind}", ry._make(c, f, es, p.name, kind, own if p.own else None, mark))
        if k.done("general") == "passed":
            z.writestr("After the allotment/MGT-14 and PAS-3.xlsx", _sheet(k))
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper="all")
    return _file(out.getvalue(), f"Private placement {c.name}.zip", "application/zip")
